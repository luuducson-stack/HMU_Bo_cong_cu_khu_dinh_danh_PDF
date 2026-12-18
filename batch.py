"""Local durable queue; each PDF is an independent case, never a shared seed pool."""

from contextlib import contextmanager, ExitStack, nullcontext
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import threading
import time
import batch_runtime
from error_pipeline import record_error_event, vi_message


RUNNING = {'PREPARING', 'EXPORTING', 'VERIFYING'}
STATES = RUNNING | {'QUEUED', 'NEEDS_REVIEW', 'READY', 'FAILED', 'CANCELLING', 'CANCELLED', 'DUPLICATE', 'DELETING'}
GIB = 1024**3
STATE_REASONS = {
    'QUEUED': 'Chưa xử lý xong',
    'FAILED': 'Xử lý lỗi; cần thử lại',
    'CANCELLED': 'Đã hủy xử lý',
    'DUPLICATE': 'Trùng nội dung; duyệt và xuất bản gốc',
    'DELETING': 'Đang xóa dữ liệu làm việc',
}
SOURCE_CHANGED = 'File nguồn đã đổi nội dung sau khi vào hàng đợi; bấm "Thêm vào hàng đợi" để xử lý bản mới'
CATEGORY_ORDER = ('BLOCKED', 'NOT_EXPORTABLE', 'NEEDS_EYE', 'RUNNING', 'READY_TO_APPROVE', 'APPROVED', 'RELEASED')


class QueueLimits:
    MAX_JOBS = 3
    OCR_BUDGET = 4
    RENDER_BUDGET = 3
    WORKER_PEAK_BYTES = int(0.5 * GIB)
    PAGE_DISK_ESTIMATE_BYTES = 2 * 1024**2
    MIN_FREE_DISK_BYTES = 2 * GIB
    MAX_ATTEMPTS = 2
    BASE_TIMEOUT_SECONDS = 900
    SECONDS_PER_PAGE = 15
    POLL_INTERVAL_SECONDS = 0.1
    RESOURCE_POLL_SECONDS = 1.0
    DISK_POLL_SECONDS = 2.0
    HEARTBEAT_WRITE_SECONDS = 5.0
    HEARTBEAT_STALE_SECONDS = 30.0
    MAX_BULK_ITEMS = 2000


_INITIALIZED_SCHEMAS = {}
# PyMuPDF is not thread-safe and the warning-list GETs run outside the server lock.
_FITZ_LOCK = threading.Lock()


def _ensure_schema(path: Path) -> None:
    try:
        stat = path.stat()
        stamp = (stat.st_dev, stat.st_ino)
        if _INITIALIZED_SCHEMAS.get(path) == stamp:
            return
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    try:
        con.execute('PRAGMA journal_mode=WAL')
        con.execute('PRAGMA synchronous=NORMAL')
        con.execute('''CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, source_path TEXT NOT NULL, source_name TEXT NOT NULL,
            source_sha256 TEXT NOT NULL, pages INTEGER NOT NULL, state TEXT NOT NULL,
            job_dir TEXT NOT NULL, duplicate_of TEXT, revision INTEGER NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '',
            created REAL NOT NULL, updated REAL NOT NULL, result_json TEXT NOT NULL DEFAULT '{}',
            target_folder TEXT NOT NULL DEFAULT '',
            UNIQUE(source_path, source_sha256))''')
        con.execute('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        cols = [col[1] for col in con.execute("PRAGMA table_info(jobs)").fetchall()]
        if 'target_folder' not in cols:
            con.execute("ALTER TABLE jobs ADD COLUMN target_folder TEXT NOT NULL DEFAULT ''")
        con.commit()
    finally:
        con.close()
    stat = path.stat()
    _INITIALIZED_SCHEMAS[path] = (stat.st_dev, stat.st_ino)


@contextmanager
def _db(path, *, write=True):
    path = Path(path).resolve()
    if str(path).startswith('\\\\'):
        raise ValueError('Queue database must be on a local disk')
    _ensure_schema(path)
    con = sqlite3.connect(path, timeout=10, isolation_level=None if write else 'DEFERRED')
    con.row_factory = sqlite3.Row
    try:
        if write:
            con.execute('BEGIN IMMEDIATE')
        yield con
        if write:
            con.commit()
    except BaseException:
        if write and con.in_transaction:
            con.rollback()
        raise
    finally:
        con.close()


def _record(row):
    result = dict(row)
    result['result'] = json.loads(result.pop('result_json'))
    return result


def _sha(path):
    digest = hashlib.sha256()  # hashlib.file_digest would be shorter but needs Python 3.11
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


_SHA_CACHE = {}


def _current_sha(path):
    """sha256 of a source file as it is on disk now (None when gone), re-read only when its size or mtime moved."""
    try:
        stat = os.stat(path)
        stamp = (stat.st_size, stat.st_mtime_ns)
        hit = _SHA_CACHE.get(path)
        if not hit or hit[0] != stamp:
            hit = _SHA_CACHE[path] = (stamp, _sha(path))
    except OSError:
        return None
    return hit[1]


def outdated_rows(rows):
    """{id: replaced} of the rows whose source file now holds other content than what was queued.

    replaced is True when another row of the same path holds the current content, so this one is only history.
    A source that is gone is not outdated: the queue's own copy is all there is.
    """
    now = {path: _current_sha(path) for path in {r['source_path'] for r in rows}}
    held = {r['source_path'] for r in rows if now[r['source_path']] == r['source_sha256']}
    return {r['id']: r['source_path'] in held for r in rows if now[r['source_path']] not in (None, r['source_sha256'])}


def worker_timeout(pages: int, override: float | None = None) -> float:
    if override is not None:
        return override
    return max(QueueLimits.BASE_TIMEOUT_SECONDS, max(1, int(pages or 1)) * QueueLimits.SECONDS_PER_PAGE)


def discover_sources(root):
    root = Path(root).resolve(strict=True)
    if root.is_file():
        if root.suffix.lower() != '.pdf':
            raise ValueError('Select a PDF or directory')
        return [root]
    excluded = {'hmu_jobs', '.git', '.venv', 'exports', '.export_staging'}
    result = []
    for directory, children, files in os.walk(root, followlinks=False):
        children[:] = [n for n in sorted(children) if n.lower() not in excluded and not Path(directory, n).is_symlink()]
        for name in sorted(files):
            p = Path(directory, name)
            if p.suffix.lower() == '.pdf' and not p.is_symlink() and p.resolve().is_relative_to(root):
                result.append(p.resolve())
    return result


JOB_INNER_PATH = 80  # longest path below a job folder, e.g. review/exports/<id>/CASE_<id>_DRAFT.qc.json (~76)


def _check_job_path(job_dir):
    """Refuse queue data Windows cannot hold: a too-deep tool folder otherwise fails later with a raw WinError."""
    over = len(str(job_dir)) + JOB_INNER_PATH - 259
    if os.name == 'nt' and over > 0:
        raise ValueError(
            f'Thư mục công cụ HMU nằm ở đường dẫn quá dài nên Windows không lưu nổi dữ liệu làm việc '
            f'(cần rút ngắn ít nhất {over} ký tự): chuyển cả thư mục công cụ sang đường dẫn ngắn hơn, '
            'ví dụ C:\\HMU, rồi mở lại.'
        )


def enqueue(db_path: Path, sources: list[Path], *, target_folders: dict | list | None = None) -> list[str]:
    import fitz

    root = Path(db_path).resolve().parent
    if sources:
        _check_job_path(root / 'jobs' / secrets.token_hex(16))
    prepared = []
    for i, value in enumerate(sources):
        source = Path(value).resolve(strict=True)
        if not source.is_file() or source.suffix.lower() != '.pdf':
            raise ValueError('Input must be a PDF file')
        if source.is_relative_to(root):
            raise ValueError('Do not enqueue queue data or output')
        target_folder = ''
        if isinstance(target_folders, dict):
            target_folder = str(target_folders.get(str(source)) or target_folders.get(source) or '')
        elif isinstance(target_folders, (list, tuple)) and i < len(target_folders):
            target_folder = str(target_folders[i] or '')
        digest = _sha(source)
        pages = 0
        error = ''
        err_record = None
        report_root = root.parent if root.name in {'batch', 'queue'} else root
        try:
            with fitz.open(source) as doc:
                if doc.is_encrypted:
                    raise ValueError('Encrypted PDF')
                pages = len(doc)
                if not pages:
                    raise ValueError('Empty PDF')
        except Exception as exc:
            err_record = record_error_event(
                report_root,
                exc,
                stage='BATCH_ENQUEUE',
                source_file=source.name,
                category='FILE_ERROR',
            )
            rc = err_record.get('root_cause') or f"{type(exc).__name__}: {exc}"
            error = f'PDF hỏng, trống hoặc có mật khẩu; cần kiểm tra nguồn. (Gốc lỗi: {rc})'
        prepared.append((source, target_folder, digest, pages, error, err_record))
    ids = []
    with _db(db_path) as con:
        # Windows clock ticks ~15ms: ties would fall back to the random id and break FIFO order and duplicate-original choice.
        last_created = con.execute('SELECT coalesce(max(created),0) FROM jobs').fetchone()[0]
        for source, target_folder, digest, pages, error, err_record in prepared:
            old = con.execute(
                'SELECT id,state,target_folder FROM jobs WHERE source_path=? AND source_sha256=?', (str(source), digest)
            ).fetchone()
            if old:
                if old['state'] == 'DELETING':
                    raise ValueError('Mục đang xóa; hoàn tất xóa trước khi thêm lại nguồn')
                if target_folder and old['target_folder'] != target_folder:
                    con.execute('UPDATE jobs SET target_folder=? WHERE id=?', (target_folder, old['id']))
                if old['state'] == 'FAILED' and err_record:
                    con.execute(
                        'UPDATE jobs SET error=?,result_json=?,updated=? WHERE id=?',
                        (
                            error,
                            json.dumps(
                                {'error_detail': {**err_record, 'job_id': old['id'], 'queue_id': old['id']}},
                                ensure_ascii=False,
                            ),
                            time.time(),
                            old['id'],
                        ),
                    )
                ids.append(old['id'])
                continue
            duplicate = con.execute(
                "SELECT id FROM jobs WHERE source_sha256=? AND duplicate_of IS NULL AND state NOT IN ('FAILED','DELETING') ORDER BY created LIMIT 1",
                (digest,),
            ).fetchone()
            ident = secrets.token_hex(16)
            now = last_created = max(time.time(), last_created + 1e-6)
            state = 'FAILED' if error else ('DUPLICATE' if duplicate else 'QUEUED')
            res_json = (
                json.dumps({'error_detail': {**err_record, 'job_id': ident, 'queue_id': ident}}, ensure_ascii=False)
                if err_record
                else '{}'
            )
            con.execute(
                '''INSERT INTO jobs
                (id,source_path,source_name,source_sha256,pages,state,job_dir,duplicate_of,error,created,updated,result_json,target_folder)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (
                    ident,
                    str(source),
                    source.name,
                    digest,
                    pages,
                    state,
                    str(root / 'jobs' / ident),
                    duplicate['id'] if duplicate else None,
                    error,
                    now,
                    now,
                    res_json,
                    target_folder,
                ),
            )
            ids.append(ident)
    return ids


def get_job(db_path: Path, job_id: str) -> dict:
    if not isinstance(job_id, str) or not re.fullmatch(r'[0-9a-f]{32}', job_id):
        raise ValueError('Invalid queue job ID')
    with _db(db_path, write=False) as con:
        row = con.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row is None:
            raise ValueError('Unknown queue job')
        return _record(row)


_SUMMARY_FIELDS = '''id,source_path,source_name,source_sha256,pages,state,job_dir,duplicate_of,
    revision,attempts,error,created,updated,target_folder,
    json_object('output',json_extract(result_json,'$.output'),
      'machine_seconds',json_extract(result_json,'$.machine_seconds'),
      'reviewed_pages',coalesce(json_extract(result_json,'$.reviewed_pages'),0),
      'error_detail',json_extract(result_json,'$.error_detail'),
      'verification',json_object('status',json_extract(result_json,'$.verification.status'),
        'finding_count',coalesce(json_array_length(result_json,'$.verification.findings'),0),
        'unreadable_count',coalesce(json_array_length(result_json,'$.verification.unreadable_pages'),0),
        'unreadable_pages',json(coalesce(json_extract(result_json,'$.verification.unreadable_pages'),'[]')),
        -- page/kind/reason only (never the finding text) so the 2s poll stays free of PHI; capped for big reports
        'issues',json((SELECT json_group_array(json_object('page',json_extract(f.value,'$.page'),
            'kind',json_extract(f.value,'$.kind'),'reason',json_extract(f.value,'$.reason')))
            FROM (SELECT value FROM json_each(result_json,'$.verification.findings') LIMIT 40) AS f)))) AS result_json'''


def list_jobs(db_path: Path, *, details=True) -> list[dict]:
    with _db(db_path, write=False) as con:
        fields = '*' if details else _SUMMARY_FIELDS
        return [_record(r) for r in con.execute(f'SELECT {fields} FROM jobs ORDER BY created,id')]


def _queue_snapshot(db_path: Path) -> tuple[list[dict], bool]:
    with _db(db_path, write=False) as con:
        rows = [_record(r) for r in con.execute(f'SELECT {_SUMMARY_FIELDS} FROM jobs ORDER BY created,id')]
        paused = con.execute("SELECT value FROM settings WHERE key='paused'").fetchone()
        return rows, bool(paused and paused['value'] == '1')


def claim_next(db_path: Path) -> dict | None:
    with _db(db_path) as con:
        paused = con.execute("SELECT value FROM settings WHERE key='paused'").fetchone()
        if paused and paused['value'] == '1':
            return None
        row = con.execute("SELECT * FROM jobs WHERE state='QUEUED' ORDER BY created,id LIMIT 1").fetchone()
        if row is None:
            return None
        con.execute(
            "UPDATE jobs SET state='PREPARING', attempts=attempts+1, updated=? WHERE id=?", (time.time(), row['id'])
        )
        return _record(con.execute('SELECT * FROM jobs WHERE id=?', (row['id'],)).fetchone())


def set_stage_result(db_path: Path, job_id: str, *, expected_state: str, result: dict) -> None:
    with _db(db_path) as con:
        row = con.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row is None or row['state'] != expected_state:
            raise ValueError('Queue state changed')
        _write_stage_result(con, row, result)


def _write_stage_result(con, row, result):
    state = result.get('state')
    if state not in STATES or state in {'READY', 'DUPLICATE', 'DELETING'}:
        raise ValueError('Worker cannot publish READY or duplicate decisions')
    revision = result.get('revision', row['revision'])
    if type(revision) is not int or revision < row['revision']:
        raise ValueError('Review revision changed')
    pages = result['pages'] if type(result.get('pages')) is int and result['pages'] > 0 else row['pages']
    con.execute(
        'UPDATE jobs SET state=?,revision=?,pages=?,result_json=?,error=?,updated=? WHERE id=?',
        (
            state,
            revision,
            pages,
            json.dumps(result, ensure_ascii=False),
            str(result.get('error', '')),
            time.time(),
            row['id'],
        ),
    )


def finish_worker(db_path, job_id, result):
    # Call only after owned process teardown; cancellation and completion commit atomically.
    with _db(db_path) as con:
        row = con.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row is None or row['state'] not in RUNNING | {'CANCELLING'}:
            raise ValueError('Queue state changed')
        _write_stage_result(con, row, {'state': 'CANCELLED'} if row['state'] == 'CANCELLING' else result)


def pause_queue(db_path: Path) -> None:
    with _db(db_path) as con:
        con.execute("INSERT OR REPLACE INTO settings VALUES ('paused','1')")


def resume_queue(db_path: Path) -> None:
    with _db(db_path) as con:
        con.execute("INSERT OR REPLACE INTO settings VALUES ('paused','0')")


def recover_queue(db_path: Path) -> dict:
    # Caller owns the coordinator lock: no live worker may still publish here.
    import engine
    from output_qc import content_digest, verifier_fingerprint

    counts = {'requeued': 0, 'reconciled': 0}
    for row in list_jobs(db_path, details=False):
        if row['state'] == 'CANCELLING':
            set_stage_result(db_path, row['id'], expected_state='CANCELLING', result={'state': 'CANCELLED'})
            continue
        if row['state'] not in RUNNING:
            continue
        result = None
        root = Path(row['job_dir'])
        for request_path in root.glob('request_*.json'):
            try:
                request = json.loads(request_path.read_text(encoding='utf8'))['job']
                if request['attempts'] != row['attempts'] or request['id'] != row['id']:
                    continue
                candidate = json.loads((root / f"result_{request['attempt_id']}.json").read_text(encoding='utf8'))
                pdf = Path(candidate['output']).resolve()
                qc = candidate['verification']
                review = engine.ensure_job(root / 'review')
                if (
                    candidate['source_sha256'] == row['source_sha256']
                    and candidate['attempt_id'] == request['attempt_id']
                    and candidate['state'] == 'NEEDS_REVIEW'
                    and candidate['revision'] == review['revision']
                    and candidate['engine_job_id'] == review['job_id']
                    and pdf.is_relative_to((root / 'review' / 'exports').resolve())
                    and _sha(pdf) == qc['pdf_sha256']
                    and qc['content_sha256'] == content_digest(review)
                    and qc['verifier_fingerprint'] == verifier_fingerprint()
                ):
                    result = candidate
                    break
            except (OSError, ValueError, KeyError):
                continue
        set_stage_result(db_path, row['id'], expected_state=row['state'], result=result or {'state': 'QUEUED'})
        counts['reconciled' if result else 'requeued'] += 1
    return counts


def snapshot_source(row: dict) -> Path:
    root = Path(row['job_dir']).resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / 'source_private.pdf'
    if target.exists():
        if _sha(target) != row['source_sha256']:
            raise ValueError('Source snapshot changed')
        return target
    source = Path(row['source_path'])
    if _sha(source) != row['source_sha256']:
        raise ValueError('Source changed since enqueue')
    pending = root / 'source_private.pending'
    shutil.copyfile(source, pending)
    if _sha(pending) != row['source_sha256']:
        raise ValueError('Source changed during copy')
    os.replace(pending, target)
    return target


def can_admit(*, available_ram, batch_rss, next_peak, free_disk, reserved_disk, total_ram, power_ok=True):
    return (
        power_ok
        and available_ram - next_peak >= max(GIB, 0.1 * total_ram)
        and batch_rss + next_peak <= 0.5 * total_ram
        and free_disk - reserved_disk >= QueueLimits.MIN_FREE_DISK_BYTES
    )


def disk_reservation(rows):
    remaining = 0
    for row in rows:
        if row['state'] not in RUNNING | {'QUEUED', 'CANCELLING'}:
            continue
        source = Path(row['source_path'])
        root = Path(row['job_dir'])
        estimate = row['pages'] * QueueLimits.PAGE_DISK_ESTIMATE_BYTES + (
            source.stat().st_size if source.exists() else 0
        )
        used = 0
        if root.exists():
            for p in root.rglob('*'):
                try:
                    if p.is_file():
                        used += p.stat().st_size
                except FileNotFoundError:
                    pass  # Publication may rename a complete staging directory.
        remaining += max(0, estimate - used)
    return remaining


@contextmanager
def queue_lock(db_path, busy='Queue already has a running coordinator'):
    path = Path(db_path).resolve().with_suffix('.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError(busy) from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def _sync_worker_progress(db_path: Path, row: dict, attempt_id: str) -> None:
    progress_path = Path(row['job_dir']) / 'progress.json'
    if not progress_path.exists():
        return
    try:
        progress = json.loads(progress_path.read_text(encoding='utf8'))
    except (OSError, json.JSONDecodeError):
        return  # Progress is advisory; the final worker result remains mandatory.
    stage = progress.get('stage')
    if progress.get('attempt_id') == attempt_id and stage in RUNNING and stage != row['state']:
        try:
            set_stage_result(
                db_path, row['id'], expected_state=row['state'], result={'state': stage, 'revision': row['revision']}
            )
        except ValueError:
            if get_job(db_path, row['id'])['state'] == row['state']:
                raise


def _reap_active_workers(db_path: Path, active: dict, by_id: dict, timeout_seconds: float | None) -> bool:
    mutated = False
    for ident, work in list(active.items()):
        row = by_id.get(ident) or get_job(db_path, ident)
        code = work['process'].process.poll()
        if row['state'] in {'CANCELLING', 'CANCELLED'}:
            work['process'].close()
            del active[ident]
            if row['state'] == 'CANCELLING':
                finish_worker(db_path, ident, {'state': 'CANCELLED'})
            mutated = True
            continue
        deadline = worker_timeout(row.get('pages', 1), timeout_seconds)
        timed_out = code is None and time.monotonic() - work['started'] > deadline
        if timed_out:
            work['process'].close()
            code = work['process'].process.poll()
        if code is None:
            _sync_worker_progress(db_path, row, work['attempt_id'])
            continue
        work['process'].close()
        del active[ident]
        mutated = True
        result_path = Path(row['job_dir']) / f"result_{work['attempt_id']}.json"
        if code == 0 and result_path.exists():
            result = json.loads(result_path.read_text(encoding='utf8'))
            if result.get('attempt_id') != work['attempt_id'] or result.get('source_sha256') != row['source_sha256']:
                raise ValueError('Worker result identity mismatch')
            finish_worker(db_path, ident, result)
        else:
            error_path = Path(row['job_dir']) / f"error_{work['attempt_id']}.json"
            if error_path.exists():
                try:
                    error = json.loads(error_path.read_text(encoding='utf8'))
                except Exception:
                    error = {'message': f'Worker stopped with exit {code}', 'retryable': True}
            else:
                log_path = Path(row['job_dir']) / f"worker_{work['attempt_id']}.log"
                log_tail = ''
                if log_path.is_file():
                    try:
                        lines = [
                            ln.strip()
                            for ln in log_path.read_text(encoding='utf8', errors='replace').splitlines()
                            if ln.strip()
                        ]
                        if lines:
                            log_tail = lines[-1]
                    except Exception:
                        pass
                err_msg = (
                    f'Quá thời gian xử lý ({deadline:.0f} giây) nên đã dừng file này'
                    if timed_out
                    else f'Worker stopped with exit {code}' + (f' (Gốc lỗi: {log_tail})' if log_tail else '')
                )
                err_record = record_error_event(
                    Path(db_path).resolve().parent.parent,
                    RuntimeError(err_msg),
                    stage='BATCH_WORKER',
                    source_file=row.get('source_name'),
                    job_id=ident,
                    queue_id=ident,
                    root_cause=log_tail or ('' if timed_out else f'Worker exit code {code}'),
                )
                error = {**err_record, 'retryable': True}
            retry = bool(error.get('retryable')) and row['attempts'] < QueueLimits.MAX_ATTEMPTS
            msg_out = error.get('message', '')
            rc_out = error.get('root_cause', '')
            if (
                rc_out and rc_out not in msg_out and (not msg_out or msg_out not in rc_out)
            ):  # never "X (Gốc lỗi: Type: X)"
                msg_out = f"{msg_out} (Gốc lỗi: {rc_out})" if msg_out else rc_out
            finish_worker(
                db_path, ident, {'state': 'QUEUED' if retry else 'FAILED', 'error': msg_out, 'error_detail': error}
            )
    return mutated


def _admit_pending_workers(
    db_path: Path,
    active: dict,
    pending: list[dict],
    *,
    jobs: int,
    ocr_workers: int,
    render_workers: int,
    stats: dict,
    disk_reserve: int,
    stop_event,
) -> tuple[str, int]:
    import sys
    import engine
    from batch_runtime import ManagedProcess

    last_message = ''
    admitted = 0
    while pending and len(active) < jobs and not stop_event.is_set():
        if not can_admit(**stats, next_peak=QueueLimits.WORKER_PEAK_BYTES, reserved_disk=disk_reserve):
            last_message = (
                'Chờ cắm nguồn điện để chạy không giám sát.'
                if not stats.get('power_ok', True)
                else 'Chờ đủ RAM hoặc dung lượng; các file đã xong vẫn có thể duyệt.'
            )
            break
        row = claim_next(db_path)
        if row is None:
            break
        attempt = secrets.token_hex(12)
        row['attempt_id'] = attempt
        work_root = Path(row['job_dir'])
        work_root.mkdir(parents=True, exist_ok=True)
        request = work_root / f'request_{attempt}.json'
        engine.save_json(
            request,
            dict(
                job=row,
                ocr_workers=ocr_workers,
                render_workers=render_workers,
                ocr_fingerprint=engine.ocr_settings_fingerprint(),
            ),
        )
        try:
            managed = ManagedProcess(
                [
                    sys.executable,
                    '-X',
                    'utf8',
                    str(Path(__file__).with_name('batch_worker.py')),
                    '--request',
                    str(request),
                ],
                work_root / f'worker_{attempt}.log',
            )
        except Exception as exc:
            err = record_error_event(
                Path(db_path).parent.parent,
                exc,
                stage='BATCH_WORKER',
                source_file=row.get('source_name'),
                job_id=row['id'],
                queue_id=row['id'],
            )
            set_stage_result(
                db_path,
                row['id'],
                expected_state='PREPARING',
                result={'state': 'FAILED', 'error': err['message'], 'error_detail': err},
            )
            raise
        active[row['id']] = dict(process=managed, attempt_id=attempt, started=time.monotonic())
        pending = [r for r in pending if r['id'] != row['id']]
        stats['available_ram'] -= QueueLimits.WORKER_PEAK_BYTES
        stats['batch_rss'] += QueueLimits.WORKER_PEAK_BYTES
        admitted += 1
    return last_message, admitted


def run_queue(
    db_path: Path,
    *,
    jobs=2,
    ocr_workers=1,
    render_workers=1,
    stop_event=None,
    timeout_seconds=None,
) -> dict:
    import threading
    import engine
    from batch_runtime import keep_awake, resources

    if type(jobs) is not int or not 1 <= jobs <= QueueLimits.MAX_JOBS:
        raise ValueError('Batch supports 1 or 2 concurrent files')
    if (
        type(ocr_workers) is not int
        or not 1 <= ocr_workers <= QueueLimits.OCR_BUDGET
        or jobs * ocr_workers > QueueLimits.OCR_BUDGET
    ):
        raise ValueError('Total OCR worker budget is 4')
    if (
        type(render_workers) is not int
        or not 1 <= render_workers <= QueueLimits.RENDER_BUDGET
        or jobs * render_workers > QueueLimits.RENDER_BUDGET
    ):
        raise ValueError('Total render worker budget is 2')
    stop_event = stop_event or threading.Event()
    db_path = Path(db_path).resolve()
    root = db_path.parent
    active = {}
    started = time.perf_counter()
    maximum = 0
    peak = 0
    last_message = ''
    stats = None
    stats_checked = 0.0
    disk_checked = 0.0
    disk_reserve = 0
    disk_scope = None
    status_snapshot = None
    status_written = 0.0

    def publish_status(pid, *, force=False):
        nonlocal status_snapshot, status_written
        now_mono = time.monotonic()
        snapshot = (pid, len(active), jobs, maximum, last_message)
        if (
            not force
            and snapshot == status_snapshot
            and now_mono - status_written < QueueLimits.HEARTBEAT_WRITE_SECONDS
        ):
            return
        engine.save_json(
            root / 'coordinator_status.json',
            dict(
                pid=pid,
                heartbeat=time.time(),
                active=len(active),
                requested_jobs=jobs,
                max_active_jobs=maximum,
                peak_sampled_rss_bytes=peak,
                message=last_message,
            ),
        )
        status_snapshot = snapshot
        status_written = now_mono

    with queue_lock(db_path):
        recover_queue(db_path)
        with ExitStack() as stack:
            awake_active = False
            try:
                while not stop_event.is_set():
                    rows, paused = _queue_snapshot(db_path)
                    if active:
                        by_id = {r['id']: r for r in rows}
                        if _reap_active_workers(db_path, active, by_id, timeout_seconds):
                            rows, paused = _queue_snapshot(db_path)
                    pending = [r for r in rows if r['state'] == 'QUEUED']
                    now_mono = time.monotonic()
                    need_admit = bool(pending and not paused and len(active) < jobs)
                    if (
                        stats is None
                        or need_admit
                        or (active and now_mono - stats_checked >= QueueLimits.RESOURCE_POLL_SECONDS)
                    ):
                        stats = resources(root)
                        stats_checked = now_mono
                        peak = max(peak, stats['batch_rss'])
                    # Reserve unfinished outputs and retained review previews, not just the next PDF.
                    scope = tuple(
                        (r['id'], r['state']) for r in rows if r['state'] in RUNNING | {'QUEUED', 'CANCELLING'}
                    )
                    if need_admit and (scope != disk_scope or now_mono - disk_checked >= QueueLimits.DISK_POLL_SECONDS):
                        disk_reserve = disk_reservation(rows)
                        disk_checked = now_mono
                        disk_scope = scope
                        stats['free_disk'] = shutil.disk_usage(root).free
                    last_message = ''
                    if need_admit:
                        last_message, _ = _admit_pending_workers(
                            db_path,
                            active,
                            pending,
                            jobs=jobs,
                            ocr_workers=ocr_workers,
                            render_workers=render_workers,
                            stats=stats,
                            disk_reserve=disk_reserve,
                            stop_event=stop_event,
                        )
                        maximum = max(maximum, len(active))
                    if active and not awake_active:
                        stack.enter_context(keep_awake())
                        awake_active = True
                    publish_status(os.getpid())
                    if not active and (not pending or paused):
                        break
                    stop_event.wait(QueueLimits.POLL_INTERVAL_SECONDS)
            finally:
                for work in active.values():
                    work['process'].close()
                active.clear()
                publish_status(None, force=True)
    states = {s: 0 for s in STATES}
    for row in list_jobs(db_path, details=False):
        states[row['state']] += 1
    return dict(
        seconds=time.perf_counter() - started, max_active_jobs=maximum, peak_sampled_rss_bytes=peak, states=states
    )


def run_if_idle(db_path: Path, **options) -> dict:
    """Coordinator entry point: a second launch (double click, resume right after start) exits quietly, no traceback."""
    try:
        return run_queue(db_path, **options)
    except RuntimeError as exc:
        if 'already has a running coordinator' not in str(exc):
            raise
        return {'already_running': True}


def default_jobs():
    """3 workers on 8+ logical cores (1.3-1.6x faster than 2 in the 2026-12-09 benchmark), else 2; RAM gates still apply."""
    return 3 if (os.cpu_count() or 0) >= 8 else 2


def start_background(db_path: Path, *, jobs=None, ocr_workers=1, render_workers=1):
    jobs = jobs or default_jobs()
    import subprocess
    import sys

    root = Path(db_path).resolve().parent
    root.mkdir(parents=True, exist_ok=True)
    with (root / 'coordinator.log').open('ab') as log:
        process = subprocess.Popen(
            [
                sys.executable,
                '-X',
                'utf8',
                str(Path(__file__).resolve()),
                'run',
                '--queue',
                str(Path(db_path).resolve()),
                '--jobs',
                str(jobs),
                '--ocr-workers',
                str(ocr_workers),
                '--render-workers',
                str(render_workers),
            ],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    return process.pid


@contextmanager
def review_lock(db_path, job_id):
    row = get_job(db_path, job_id)
    with queue_lock(
        Path(row['job_dir']) / 'review_operation', 'File đang có thao tác khác (duyệt/xuất); thử lại sau vài giây'
    ):
        row = get_job(db_path, job_id)
        has_review = (Path(row['job_dir']) / 'review' / 'review.json').is_file()
        if row['state'] not in {'NEEDS_REVIEW', 'READY'} and not (row['state'] == 'FAILED' and has_review):
            raise ValueError('File đang xử lý; chờ PDF để duyệt')
        yield row


class StaleOutput(ValueError):
    """The exported PDF no longer matches the review (edited, or new code): export and check again."""


def current_verification(row, expected_revision):
    import engine
    from output_qc import content_digest, verifier_fingerprint

    job = Path(row['job_dir']) / 'review'
    review = engine.ensure_job(job)
    if type(expected_revision) is not int or review['revision'] != expected_revision:
        raise ValueError('Review revision changed')
    qc = json.loads((job / 'output_verification_private.json').read_text(encoding='utf8'))
    pdf = Path(row['result']['output']).resolve()
    if (
        not pdf.is_relative_to((job / 'exports').resolve())
        or not pdf.is_file()
        or qc.get('pdf_sha256') != _sha(pdf)
        or qc.get('job_id') != review['job_id']
        or qc.get('content_sha256') != content_digest(review)
        or qc.get('policy') != review['policy']
        or qc.get('verifier_fingerprint') != verifier_fingerprint()
    ):
        raise StaleOutput('Vùng khử hoặc phiên bản QC thay đổi; cần xuất và kiểm lại')
    return review, qc, pdf


def review_issues(row, qc):
    binding = {k: qc[k] for k in ('pdf_sha256', 'content_sha256', 'verifier_fingerprint')}
    path = Path(row['job_dir']) / 'decisions_private.json'
    decisions = json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
    resolved = decisions.get('findings', {}) if decisions.get('binding') == binding else {}
    issues = list(qc['findings']) + [
        dict(
            id=f'unreadable:{pn}',
            page=pn,
            kind='OCR_UNREADABLE',
            text='OCR chưa đọc được nội dung; phải kiểm tra toàn trang PDF',
            rects=[],
        )
        for pn in qc['unreadable_pages']
    ]
    return [{**f, 'resolved': f['id'] in resolved} for f in issues], binding, resolved


def resolve_finding(db_path, job_id, *, expected_revision, finding_id, reason, reviewer):
    import engine

    if not isinstance(reason, str) or len(reason.strip()) < 5 or not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError('Ghi người duyệt và lý do xác nhận cảnh báo')
    with review_lock(db_path, job_id) as row:
        review, qc, pdf = current_verification(row, expected_revision)
        issues, binding, decisions = review_issues(row, qc)
        matches = [f for f in issues if f['id'] == finding_id]
        if len(matches) != 1:
            raise ValueError('Unknown finding')
        if not review['pages'][matches[0]['page'] - 1]['reviewed']:
            raise ValueError('Cần duyệt trang trước khi xác nhận cảnh báo')
        _save_decisions(row, binding, decisions, [finding_id], expected_revision, reason.strip(), reviewer.strip())


def _save_decisions(row, binding, decisions, finding_ids, revision, reason, reviewer):
    import engine

    for finding_id in finding_ids:
        decisions[finding_id] = dict(reason=reason, reviewer=reviewer, revision=revision, at=time.time())
    engine.save_json(Path(row['job_dir']) / 'decisions_private.json', dict(binding=binding, findings=decisions))


def _workspace_approval(row):
    path = Path(row['job_dir']) / 'workspace_approval_private.json'
    return json.loads(path.read_text(encoding='utf8')) if path.exists() else {}


def reprocess_job(db_path, job_id, *, expected_revision):
    import engine

    with review_lock(db_path, job_id) as row:
        review = engine.ensure_job(Path(row['job_dir']) / 'review')
        if review['revision'] != expected_revision:
            raise ValueError('Review revision changed')
        set_stage_result(
            db_path, job_id, expected_state=row['state'], result={'state': 'QUEUED', 'revision': expected_revision}
        )


def cancel_job(db_path, job_id):
    row = get_job(db_path, job_id)
    if row['state'] == 'DELETING':
        raise ValueError('Mục đang xóa; chỉ được thử Xóa lại để hoàn tất dọn dữ liệu')
    if row['state'] in {'READY', 'DUPLICATE', 'NEEDS_REVIEW'}:
        raise ValueError('Không hủy bản đã xuất; giữ lại để duyệt')
    set_stage_result(
        db_path,
        job_id,
        expected_state=row['state'],
        result={'state': 'CANCELLING' if row['state'] in RUNNING | {'CANCELLING'} else 'CANCELLED'},
    )


def retry_job(db_path, job_id):
    import fitz
    from batch_worker import processing_fingerprint

    row = get_job(db_path, job_id)
    if row['state'] not in {'FAILED', 'CANCELLED'}:
        raise ValueError('Chỉ thử lại file lỗi hoặc đã hủy')
    source_path = Path(row['source_path'])
    if not source_path.is_file():
        raise ValueError(f'Không tìm thấy file nguồn: {source_path}')
    current_sha = _sha(source_path)
    sha_changed = current_sha != row['source_sha256']
    pages = row['pages']
    if sha_changed or not pages:
        try:
            with fitz.open(source_path) as doc:
                if not doc.is_encrypted and len(doc) > 0:
                    pages = len(doc)
        except Exception:
            pass
    # Preserve all old generations; a changed engine or changed source must never bless an old fingerprint.
    checkpoint = Path(row['job_dir']) / 'prepare_checkpoint.json'
    compatible = (not sha_changed) and (
        not checkpoint.exists() or json.loads(checkpoint.read_text(encoding='utf8')) == processing_fingerprint(row)
    )
    new_dir = (
        Path(row['job_dir'])
        if compatible
        else Path(db_path).resolve().parent / 'jobs' / f"{job_id}_{secrets.token_hex(8)}"
    )
    _check_job_path(new_dir)
    with _db(db_path) as con:
        conflict = con.execute(
            'SELECT id FROM jobs WHERE source_path=? AND source_sha256=? AND id!=?',
            (str(source_path), current_sha, job_id),
        ).fetchone()
        sha_to_save = row['source_sha256'] if conflict else current_sha
        updated = con.execute(
            "UPDATE jobs SET state='QUEUED',source_sha256=?,pages=?,job_dir=?,revision=?,attempts=0,error='',result_json='{}',updated=? WHERE id=? AND state=?",
            (sha_to_save, pages, str(new_dir), row['revision'] if compatible else 0, time.time(), job_id, row['state']),
        ).rowcount
        if updated != 1:
            raise ValueError('Queue state changed')


def retry_jobs(db_path, job_ids) -> dict:
    if not isinstance(job_ids, list) or not 1 <= len(job_ids) <= 2000:
        raise ValueError('Chọn ít nhất một mục lỗi để thử lại')
    ordered = []
    seen = set()
    for ident in job_ids:
        if not isinstance(ident, str) or not re.fullmatch(r'[0-9a-f]{32}', ident):
            raise ValueError('Invalid queue job ID')
        if ident not in seen:
            seen.add(ident)
            ordered.append(ident)
    retried = []
    skipped = []
    for ident in ordered:
        row = get_job(db_path, ident)
        if row['state'] not in {'FAILED', 'CANCELLED'}:
            skipped.append(
                {'id': ident, 'source_name': row['source_name'], 'reason': 'Chỉ thử lại mục lỗi hoặc đã hủy'}
            )
            continue
        try:
            retry_job(db_path, ident)
            retried.append(ident)
        except Exception as exc:
            skipped.append({'id': ident, 'source_name': row['source_name'], 'reason': str(exc)})
    return {'retried': retried, 'skipped': skipped}


def _deletable_work_dir(db_path, row):
    root = Path(os.path.abspath(row['job_dir']))
    jobs = Path(os.path.abspath(db_path)).parent / 'jobs'
    if not re.fullmatch(re.escape(row['id']) + r'(?:_[0-9a-f]{16})?', root.name):
        raise ValueError('Thư mục công việc không thuộc hàng đợi; không xóa')
    if root.parent != jobs:
        # A copied tool folder keeps pointing at the original's work; that folder's own queue may still use it.
        if root.parent.name == 'jobs' and root.parent.parent.name == 'batch':
            raise ValueError(
                f'Dữ liệu làm việc thuộc thư mục công cụ khác ({root.parent.parent.parent}); '
                'mở công cụ từ thư mục đó để xóa'
            )
        raise ValueError('Thư mục công việc không thuộc hàng đợi; không xóa')
    for p in (root, *root.parents):
        if p.is_symlink() or batch_runtime.is_junction(p):
            raise ValueError('Không xóa qua liên kết/junction')
    release = row['result'].get('release', {})
    protected = [row['source_path']] + [release[k] for k in ('directory', 'output') if release.get(k)]
    if any(Path(p).resolve().is_relative_to(root) for p in protected):
        raise ValueError('Nguồn hoặc PDF bàn giao nằm trong dữ liệu làm việc; không xóa')
    if not root.exists():
        return root

    def scan_error(exc):
        raise exc

    for directory, children, files in os.walk(root, followlinks=False, onerror=scan_error):
        for name in children + files:
            p = Path(directory, name)
            if p.is_symlink() or batch_runtime.is_junction(p):
                raise ValueError('Dữ liệu làm việc chứa liên kết/junction; không xóa')
    return root


def _clear_readonly(func, path, exc):
    # Windows refuses to remove ReadOnly-flagged files/folders (WinError 5). Links were rejected beforehand.
    if not isinstance(exc, PermissionError):
        raise exc
    os.chmod(path, 0o700)
    func(path)


def delete_jobs(db_path, job_ids):
    if (
        not isinstance(job_ids, list)
        or not 1 <= len(job_ids) <= QueueLimits.MAX_BULK_ITEMS
        or any(not isinstance(i, str) or not re.fullmatch(r'[0-9a-f]{32}', i) for i in job_ids)
    ):
        raise ValueError('Chọn từ 1 đến 2000 mục hợp lệ để xóa')
    with queue_lock(Path(db_path).parent / 'delete_operation', 'Đang xóa các mục khác; thử lại sau vài giây'):
        return _delete_jobs(db_path, job_ids)


def _deletable_work_dirs(db_path, row):
    current = _deletable_work_dir(db_path, row)
    roots = {current}
    for p in current.parent.glob(row['id'] + '*'):
        if re.fullmatch(re.escape(row['id']) + r'(?:_[0-9a-f]{16})?', p.name):
            roots.add(_deletable_work_dir(db_path, {**row, 'job_dir': str(p)}))
    return sorted(roots)


def _delete_jobs(db_path, job_ids):
    selected = list(dict.fromkeys(job_ids))
    candidates = []
    skipped = []
    deleted = []
    with ExitStack() as locks:
        for ident in selected:
            row = None
            try:
                row = get_job(db_path, ident)
                if row['state'] in RUNNING | {'CANCELLING'}:
                    raise ValueError('Hủy xử lý và đợi dừng xong trước khi xóa')
                _deletable_work_dirs(db_path, row)
                root = Path(row['job_dir'])
                locks.enter_context(
                    queue_lock(
                        root / 'review_operation', 'File đang có thao tác khác (duyệt/xuất); thử lại sau vài giây'
                    )
                )
                candidates.append(row)
            except (OSError, ValueError, RuntimeError) as exc:
                skipped.append(
                    dict(id=ident, source_name=row['source_name'] if row else ident, reason=vi_message(str(exc)))
                )
        # Mark the whole selection before releasing locks, so a duplicate cannot be claimed mid-delete.
        with _db(db_path) as con:
            marked = []
            for previous in candidates:
                row = _record(con.execute('SELECT * FROM jobs WHERE id=?', (previous['id'],)).fetchone())
                if row['state'] in RUNNING | {'CANCELLING'} or row['job_dir'] != previous['job_dir']:
                    skipped.append(
                        dict(
                            id=row['id'],
                            source_name=row['source_name'],
                            reason='Trạng thái đã đổi; đợi dừng rồi thử xóa lại',
                        )
                    )
                    continue
                _deletable_work_dirs(db_path, row)
                con.execute("UPDATE jobs SET state='DELETING',updated=? WHERE id=?", (time.time(), row['id']))
                marked.append(row)
            for row in marked:
                copies = con.execute(
                    "SELECT id FROM jobs WHERE duplicate_of=? AND state!='DELETING' ORDER BY created,id", (row['id'],)
                ).fetchall()
                if copies:
                    primary = copies[0]['id']
                    con.execute(
                        "UPDATE jobs SET state='QUEUED',duplicate_of=NULL,updated=? WHERE id=?", (time.time(), primary)
                    )
                    con.execute(
                        "UPDATE jobs SET duplicate_of=?,updated=? WHERE duplicate_of=? AND id!=? AND state!='DELETING'",
                        (primary, time.time(), row['id'], primary),
                    )
    for row in marked:
        try:
            for root in _deletable_work_dirs(db_path, row):
                if root.exists():
                    batch_runtime.rmtree(root, _clear_readonly)
            with _db(db_path) as con:
                con.execute("DELETE FROM jobs WHERE id=? AND state='DELETING'", (row['id'],))
            deleted.append(row['id'])
        except (OSError, ValueError) as exc:
            with _db(db_path) as con:
                con.execute(
                    "UPDATE jobs SET error=?,updated=? WHERE id=? AND state='DELETING'",
                    (str(exc), time.time(), row['id']),
                )
            skipped.append(
                dict(id=row['id'], source_name=row['source_name'], reason='Chưa dọn xong; thử Xóa lại: ' + str(exc))
            )
    return dict(deleted=deleted, skipped=skipped)


def _approved_output(row, expected_revision):
    import engine

    review, qc, pdf = current_verification(row, expected_revision)
    if not all(p['reviewed'] for p in review['pages']):
        raise engine.ReviewError(
            'Cần duyệt tất cả trang trước khi bàn giao', pages=[p['page'] for p in review['pages'] if not p['reviewed']]
        )
    issues, _, _ = review_issues(row, qc)
    if not qc['structural_ok'] or qc['pages_checked'] != qc['pages_expected'] or any(not f['resolved'] for f in issues):
        raise ValueError('QC còn cảnh báo chưa xử lý hoặc kiểm tra thiếu trang')
    # Bound to content, not revision: a note-only save after bulk approval must not claim a page-by-page review.
    # Any marker rules out HUMAN_REVIEWED: pages stay reviewed=True after later edits although nobody saw them.
    approval = _workspace_approval(row)
    if not approval:
        status = 'HUMAN_REVIEWED'
    elif approval['content_sha256'] != qc['content_sha256']:
        status = 'BULK_THEN_EDITED'
    else:
        status = 'ACCEPTED_WARNINGS' if approval['accepted'] or approval.get('scan_pages') else 'WORKSPACE_APPROVED'
    manifest = dict(
        case_id='CASE_' + row['id'][:16],
        pages=len(review['pages']),
        source_hash=row['source_sha256'],
        output_hash=qc['pdf_sha256'],
        policy=review['policy'],
        revision=expected_revision,
        qc_status=status,
    )
    report = dict(
        pages_checked=qc['pages_checked'],
        structural_ok=qc['structural_ok'],
        verifier_fingerprint=qc['verifier_fingerprint'],
        output_hash=qc['pdf_sha256'],
        revision=expected_revision,
        human_reviewed_pages=len(review['pages']),
        adjudicated_findings=len(issues),
        status=status,
    )
    if approval:
        report.update(human_reviewed_pages=0, unverified_scan_pages=approval.get('scan_pages', []))
        if status != 'BULK_THEN_EDITED':
            report.update(approved_by=approval['reviewer'], approved_pages=len(review['pages']))
    return pdf, manifest, report


def _mark_released(con, row, released):
    con.execute(
        "UPDATE jobs SET state='READY',revision=?,result_json=?,updated=? WHERE id=?",
        (
            released['revision'],
            json.dumps({**row['result'], 'release': released}, ensure_ascii=False),
            time.time(),
            row['id'],
        ),
    )


def _unchanged_release(row, manifest):
    """The earlier hand-over of this exact output, if it is still on disk: releasing it again adds no _Copy folder."""
    prev = (row.get('result') or {}).get('release') or {}
    out = Path(prev['output']) if prev.get('output') else None
    if prev.get('revision') == manifest['revision'] and out and out.is_file() and _sha(out) == manifest['output_hash']:
        return prev
    return None


def release_job(db_path: Path, job_id: str, *, expected_revision: int, destination: Path) -> dict:
    import engine
    from delivery import source_pdf_name, resolve_target_folder_with_copy

    with review_lock(db_path, job_id) as row:
        pdf, manifest, report = _approved_output(row, expected_revision)
        destination = Path(destination).resolve()
        destination.mkdir(parents=True, exist_ok=True)
        if destination.is_relative_to((Path(row['job_dir']) / 'review').resolve()):
            raise ValueError('Không bàn giao vào cache nội bộ')
        filename = source_pdf_name(row['source_name'])
        prev = _unchanged_release(row, manifest)
        if prev:
            return prev
        if row.get('target_folder'):
            target_f = Path(row['target_folder'])
            folder_name = target_f.name
            target_folder, _, _ = resolve_target_folder_with_copy(destination, folder_name, [filename])
            folder = target_folder
        else:
            folder = destination / f"{job_id}_r{expected_revision}_{manifest['output_hash'][:12]}_named"

        if folder.exists() and (folder / filename).exists():
            try:
                if (
                    json.loads((folder / 'manifest.json').read_text(encoding='utf8')) == manifest
                    and _sha(folder / filename) == manifest['output_hash']
                ):
                    released = dict(directory=str(folder), output=str(folder / filename), revision=expected_revision)
                    with _db(db_path) as con:
                        _mark_released(con, row, released)
                    return released
            except Exception:
                pass
            if not row.get('target_folder'):
                raise ValueError('Bản bàn giao hiện có không khớp; không ghi đè')

        staging = destination / f'.pending_{job_id}_{secrets.token_hex(8)}'
        staging.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copyfile(pdf, staging / filename)
            if _sha(staging / filename) != manifest['output_hash']:
                raise ValueError('Output copy hash mismatch')
            engine.save_json(staging / 'manifest.json', manifest)
            engine.save_json(staging / 'qc.json', report)
            if folder.exists():
                try:
                    folder.rmdir()
                except OSError:
                    pass
            staging.rename(folder)
        finally:
            if staging.exists():
                shutil.rmtree(staging)
        released = dict(directory=str(folder), output=str(folder / filename), revision=expected_revision)
        with _db(db_path) as con:
            _mark_released(con, row, released)
        return released


def _blocking_issues(db_path, candidate):
    """Unresolved QC warnings of one blocked file as [{page, kind, reason}] (no finding text), best effort."""
    import engine

    if candidate['state'] not in {'NEEDS_REVIEW', 'READY'}:
        return []
    try:
        row = get_job(db_path, candidate['id'])
        review = engine.ensure_job(Path(row['job_dir']) / 'review')
        _, qc, _ = current_verification(row, review['revision'])
        issues, _, _ = review_issues(row, qc)
    except (OSError, ValueError, RuntimeError, KeyError):
        return []
    return [
        dict(page=i['page'], kind=i['kind'], reason=i.get('reason', 'unreadable_page'))
        for i in issues
        if not i['resolved']
    ]


def _merge_loose_release(staging, dest, manifests, reports, *, replace_cases=False):
    """Move staged loose PDFs into dest and add them to dest's manifest/qc lists (the patient folders keep theirs).

    replace_cases: a file written again drops its earlier qc entry too (skip-existing hand-over of a deleted file).
    """
    import engine

    for name, entries in (('manifest.json', manifests), ('qc.json', reports)):
        try:
            old = json.loads((dest / name).read_text(encoding='utf8'))['files']
        except (OSError, ValueError, KeyError, TypeError):
            old = []
        if name == 'manifest.json':
            new_files = {e['file'] for e in entries}
            old = [e for e in old if e.get('file') not in new_files]
        elif replace_cases:
            new_cases = {e['case_id'] for e in entries}
            old = [e for e in old if e.get('case_id') not in new_cases]
        engine.save_json(staging / name, dict(files=old + entries))
    for f in sorted(staging.rglob('*.pdf')):
        out = dest / f.relative_to(staging)
        out.parent.mkdir(parents=True, exist_ok=True)
        os.replace(f, out)
    for name in ('manifest.json', 'qc.json'):
        os.replace(staging / name, dest / name)


def _release_group(row, scopes):
    """(patient folder name, sub-folder path inside it) a released row is filed under."""
    from delivery import deid_key

    src = Path(row['source_path']).resolve()
    if row.get('target_folder'):
        p_name = Path(row['target_folder']).name
        # Keep sub-folders inside the patient folder ("<id>_<TÊN>/Phiếu/x.pdf") instead of flattening.
        key = deid_key(p_name)  # the destination folder may spell the name in another case or Unicode form
        home = next((a for a in src.parents[1:] if deid_key(a.name) == key), None)
        return p_name, src.parent.relative_to(home) if home else Path()
    p_name = None
    for p, directory in scopes:
        if directory and src.is_relative_to(p):
            rel = src.relative_to(p)
            p_name = rel.parts[0] if len(rel.parts) > 1 else p.name
            break
        elif not directory and src == p:
            p_name = p.parent.name
            break
    return p_name or src.parent.name, Path()


def _existing_group_folder(dest, group_name):
    """The folder of dest that deid_key equates with group_name (other case / Unicode form), else dest/group_name."""
    from delivery import deid_key

    if dest.is_dir():
        key = deid_key(group_name)
        for child in dest.iterdir():
            if child.is_dir() and deid_key(child.name) == key:
                return child.resolve()
    return (dest / group_name).resolve()


def release_folder(db_path, paths, destination, *, skip_existing=False):
    """Hand over every approved file of the paths below destination.

    skip_existing (workspace Data_Deidentified): a file whose "<patient folder>/<sub folder>/<name>" is already there is
    not written again and never gets a "_CopyN" folder; the rest joins the folder that exists. Such files come back
    in "already". In both modes a source replaced on disk is never written from its old row: the row that holds the
    current content stands for the file, and without one the file is reported as pending.
    """
    import engine
    from collections import Counter
    from delivery import (
        source_pdf_name,
        resolve_target_folder_with_copy,
        staging_folder_for,
        check_export_path_length,
        deid_key,
        index_deidentified,
    )

    if (
        not isinstance(paths, list)
        or not 1 <= len(paths) <= QueueLimits.MAX_BULK_ITEMS
        or any(not isinstance(p, str) or not p.strip().strip('"') for p in paths)
    ):
        raise ValueError('Nhập đường dẫn PDF/thư mục cần xuất')
    if not isinstance(destination, (str, Path)) or not str(destination).strip().strip('"'):
        raise ValueError('Nhập thư mục nhận PDF đã duyệt')
    roots = [Path(p.strip().strip('"')).resolve(strict=True) for p in paths]
    dest = Path(str(destination).strip().strip('"')).resolve()
    queue = Path(db_path).resolve().parent
    if dest.is_relative_to(queue) and not dest.is_relative_to(queue / 'delivered'):
        raise ValueError('Không xuất nhóm vào dữ liệu làm việc nội bộ')
    scopes = [(p, p.is_dir()) for p in roots]
    if any(dest.is_relative_to(p if directory else p.parent) for p, directory in scopes):
        raise ValueError('Chọn thư mục nhận nằm ngoài thư mục nguồn để tránh xử lý lại đầu ra')
    rows = [
        r
        for r in list_jobs(db_path, details=False)
        if any(
            Path(r['source_path']) == p or (directory and Path(r['source_path']).is_relative_to(p))
            for p, directory in scopes
        )
    ]
    if not rows:
        raise ValueError('Không có mục trong hàng đợi thuộc đường dẫn đã nhập')
    pending = []
    approved = []
    exported = []
    already = []
    comparisons = []
    released_info = {}
    target_folders_created = []
    existing = index_deidentified(dest)['files'] if skip_existing else set()
    outdated = outdated_rows(rows)
    replaced = {r['source_path'] for r in rows if r['id'] in outdated}

    with ExitStack() as locks:
        for candidate in rows:
            if outdated.get(candidate['id']):
                continue  # a newer row of the same file holds what is on disk now
            changed = candidate['id'] in outdated
            g, sub = _release_group(candidate, scopes)
            rel = sub / candidate['source_name'] if g == dest.name else Path(g) / sub / candidate['source_name']
            if skip_existing:
                if deid_key(rel.as_posix()) in existing:
                    # No lock, no QC: a file edited after its export (not READY) is flagged so the UI can warn about the old copy.
                    # The copy there came from older content: replaced on disk, or re-queued and not finished yet.
                    source_changed = changed or (candidate['source_path'] in replaced and candidate['state'] != 'READY')
                    already.append(
                        dict(
                            id=candidate['id'],
                            source_name=candidate['source_name'],
                            rel=rel.as_posix(),
                            target=str(dest / rel),
                            stale=source_changed or candidate['state'] != 'READY',
                            state=candidate['state'],
                            source_changed=source_changed,
                        )
                    )
                    continue
            try:
                if changed:
                    raise ValueError(SOURCE_CHANGED)
                if candidate['state'] == 'DUPLICATE':
                    # Say where the original is: it may sit in another patient's folder and is exported only there.
                    try:
                        original = Path(get_job(db_path, candidate['duplicate_of'])['source_path'])
                        where = str(original.relative_to(original.parents[1]))
                    except (KeyError, ValueError, TypeError, IndexError):
                        where = 'một file khác'
                    raise ValueError(
                        'Trùng nội dung với '
                        + where
                        + '; chỉ bản gốc được xuất. Nếu cần ở cả hai folder, chép tay bản đã xuất.'
                    )
                if candidate['state'] not in {'NEEDS_REVIEW', 'READY'}:
                    raise ValueError(STATE_REASONS.get(candidate['state'], 'Đang xử lý; chờ PDF và QC hoàn tất'))
                row = locks.enter_context(review_lock(db_path, candidate['id']))
                review = engine.ensure_job(Path(row['job_dir']) / 'review')
                pdf, manifest, report = _approved_output(row, review['revision'])
                name = source_pdf_name(row['source_name'])
                approved.append((row, pdf, manifest, report, name))
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                where = getattr(exc, 'where', None) or {}
                pending.append(
                    dict(
                        id=candidate['id'],
                        source_name=candidate['source_name'],
                        rel=rel.as_posix(),
                        reason=vi_message(str(exc), where),
                        issues=_blocking_issues(db_path, candidate),
                        where={**where, 'file': candidate['source_name']},
                    )
                )

        if approved:
            groups = {}
            for item in approved:
                p_name, sub = _release_group(item[0], scopes)
                groups.setdefault(p_name, []).append((*item, sub))

            # Plan and check every group first: a path Windows cannot hold must stop the export before any group is released.
            plans = []
            for group_name, group_items in groups.items():
                name_counts = Counter((sub / name).as_posix().casefold() for _, _, _, _, name, sub in group_items)
                # PDFs lying directly in Data_Root go straight into Data_Deidentified, beside the patient folders.
                loose = group_name == dest.name
                rel_paths = []
                for row, _, _, _, name, sub in group_items:
                    rel_path = sub / name
                    if name_counts[rel_path.as_posix().casefold()] > 1 or (loose and (dest / rel_path).exists()):
                        rel_path = sub / row['id'] / name
                    rel_paths.append(rel_path)
                staging_parent = dest.parent if loose else dest
                staging = staging_folder_for(staging_parent)
                check_export_path_length([dest if loose else dest / group_name, staging], rel_paths)
                plans.append((group_name, group_items, loose, rel_paths, staging_parent, staging))
            planned = []
            for group_name, group_items, loose, rel_paths, staging_parent, staging in plans:
                if loose:
                    target_folder, copied, copied_from = dest, False, None
                elif skip_existing:
                    target_folder, copied, copied_from = _existing_group_folder(dest, group_name), False, None
                else:
                    expected_names = [name for _, _, _, _, name, _ in group_items]
                    target_folder, copied, copied_from = resolve_target_folder_with_copy(
                        dest, group_name, expected_names
                    )
                check_export_path_length([target_folder], rel_paths)  # a "_CopyN" folder name is a little longer
                if copied:
                    comparisons.append(
                        {
                            "source_folder": group_name,
                            "target_folder": str(target_folder),
                            "copied_from": copied_from,
                        }
                    )
                planned.append((group_items, loose, rel_paths, staging_parent, staging, target_folder))

            for group_items, loose, rel_paths, staging_parent, staging, target_folder in planned:
                staging_parent.mkdir(parents=True, exist_ok=True)
                staging.mkdir(parents=True, exist_ok=True)
                try:
                    group_manifests = []
                    group_reports = []
                    group_exported = []
                    for (row, pdf, manifest, report, name, sub), rel_path in zip(group_items, rel_paths):
                        target_file = staging / rel_path
                        target_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(pdf, target_file)
                        if _sha(target_file) != manifest['output_hash']:
                            raise ValueError('Output copy hash mismatch')
                        group_manifests.append({**manifest, 'file': rel_path.as_posix()})
                        group_reports.append({**report, 'case_id': manifest['case_id']})
                        group_exported.append((row, manifest, target_folder / rel_path))

                    if loose:
                        _merge_loose_release(staging, dest, group_manifests, group_reports)
                    elif skip_existing and target_folder.is_dir() and any(target_folder.iterdir()):
                        _merge_loose_release(staging, target_folder, group_manifests, group_reports, replace_cases=True)
                    else:
                        engine.save_json(staging / 'manifest.json', dict(files=group_manifests))
                        engine.save_json(staging / 'qc.json', dict(files=group_reports))
                        if target_folder.exists():
                            try:
                                target_folder.rmdir()
                            except OSError:
                                pass
                        staging.rename(target_folder)

                    for row, manifest, out_p in group_exported:
                        exported.append(dict(id=row['id'], output=str(out_p)))
                        released_info[row['id']] = dict(
                            directory=str(target_folder),
                            output=str(out_p),
                            revision=manifest['revision'],
                        )
                    target_folders_created.append(target_folder)
                    # Mark each group as soon as it is on disk: a later group failing must not leave it unrecorded.
                    with _db(db_path) as con:
                        for row, manifest, _ in group_exported:
                            _mark_released(con, row, released_info[row['id']])
                finally:
                    if (
                        staging.exists()
                        and staging.resolve().parent == staging_parent
                        and not staging.is_symlink()
                        and not batch_runtime.is_junction(staging)
                    ):
                        shutil.rmtree(staging)

    folder = (
        target_folders_created[0] if len(target_folders_created) == 1 else (dest if target_folders_created else None)
    )
    return dict(
        directory=str(folder) if folder else None,
        exported=exported,
        pending=pending,
        comparisons=comparisons,
        already=already,
    )


def _warning_entry(row, source_changed=False):
    """(file of the workspace warning list, QC binding of its exported output or None). Never carries finding text."""
    import engine
    import fitz

    binding = None
    entry = dict(
        id=row['id'],
        source_name=row['source_name'],
        folder=Path(row['source_path']).parent.name,
        state=row['state'],
        category='NOT_EXPORTABLE',
        revision=row['revision'],
        issues=[],
        scan_pages=[],
        reason='',
    )
    if row['state'] in RUNNING | {'QUEUED', 'CANCELLING'}:
        entry['category'] = 'RUNNING'
    elif source_changed:
        entry['reason'] = SOURCE_CHANGED
    elif row['state'] == 'READY':
        entry['category'] = 'RELEASED'
    elif row['state'] != 'NEEDS_REVIEW':
        entry['reason'] = STATE_REASONS[row['state']]
    else:
        try:
            job = Path(row['job_dir']) / 'review'
            with _FITZ_LOCK:
                review = engine.ensure_job(job)
                entry['revision'] = review['revision']
                _, qc, _ = current_verification(row, review['revision'])
                # Scan pages (no native text, or a scan-sized image under a thin text layer) wait for an eye unless
                # the scan rules masked the whole page at prepare time. A flat printed scan keeps waiting: the text
                # rules miss card numbers, record numbers and pen signatures there (dot18). A page a person has
                # approved in the review screen no longer waits either.
                import deid_rules

                with fitz.open(job / 'working_private.pdf') as doc:
                    entry['scan_pages'] = [
                        pn
                        for pn, page in enumerate(doc, 1)
                        if not review['pages'][pn - 1].get('reviewed')
                        and review['pages'][pn - 1].get('scan_mode') != 'FULL_MASK'
                        and deid_rules.is_scan_page(
                            page,
                            json.loads((job / 'analysis_private' / f'{pn}.json').read_text(encoding='utf8'))[
                                'native_length'
                            ],
                        )
                    ]
            issues, binding, _ = review_issues(row, qc)
            entry['issues'] = [
                dict(id=i['id'], page=i['page'], kind=i['kind'], reason=i.get('reason', 'unreadable_page'))
                for i in issues
                if not i['resolved']
            ]
            # Same refusal as _approved_output: such a file can never be released.
            if not qc['structural_ok'] or qc['pages_checked'] != qc['pages_expected']:
                entry['reason'] = 'QC còn cảnh báo chưa xử lý hoặc kiểm tra thiếu trang'
            else:
                # Every page approved (by hand or by the workspace approval): waiting only for export.
                entry['category'] = (
                    'BLOCKED'
                    if entry['issues']
                    else 'APPROVED'
                    if all(p.get('reviewed') for p in review['pages'])
                    else 'NEEDS_EYE'
                    if entry['scan_pages']
                    else 'READY_TO_APPROVE'
                )
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            entry['reason'] = vi_message(str(exc))
    return entry, binding


def workspace_issues(db_path: Path, data_root: Path) -> dict:
    """Warning list of every queued file under data_root. No review_lock: read-only and must not block workers."""
    return _workspace_snapshot(db_path, data_root)[0]


def _workspace_snapshot(db_path, data_root):
    """(warning list, {job id: QC binding of the output it describes})."""
    data_root = Path(data_root).resolve()
    rows = [r for r in list_jobs(db_path, details=False) if Path(r['source_path']).is_relative_to(data_root)]
    outdated = outdated_rows(rows)
    entries = [_warning_entry(r, r['id'] in outdated) for r in rows if not outdated.get(r['id'])]
    files = [f for f, _ in entries]
    files.sort(key=lambda f: (CATEGORY_ORDER.index(f['category']), -len(f['issues']), f['source_name']))
    shared = {}
    for f in files:
        for pair in {(i['kind'], i['reason']) for i in f['issues']}:
            shared[pair] = shared.get(pair, 0) + 1
    # The binding ties consent to the exported bytes: a re-export at the same revision must change the digest.
    signature = sorted(
        [
            f['id'],
            f['revision'],
            f['state'],
            f['category'],
            sorted(i['id'] for i in f['issues']),
            f['scan_pages'],
            binding,
        ]
        for f, binding in entries
    )
    info = dict(
        data_root=str(data_root),
        digest=hashlib.sha256(json.dumps(signature).encode()).hexdigest(),
        counts={c: sum(f['category'] == c for f in files) for c in CATEGORY_ORDER},
        files=files,
        patterns=[
            dict(kind=kind, reason=reason, files=n)
            for (kind, reason), n in sorted(shared.items(), key=lambda item: (-item[1], item[0]))
            if n >= 2
        ],
    )
    return info, {f['id']: binding for f, binding in entries}


def _approve_file(db_path, entry, binding, reviewer, stamp):
    """Approve every page of one file and accept only the warnings listed in `entry`; returns how many."""
    import engine

    # One lock for check and acceptance, so nothing can change between what was shown and what is recorded.
    with review_lock(db_path, entry['id']) as row, _FITZ_LOCK:
        job = Path(row['job_dir']) / 'review'
        _, qc, _ = current_verification(row, engine.ensure_job(job)['revision'])
        issues, current, decisions = review_issues(row, qc)
        pending = [i['id'] for i in issues if not i['resolved']]
        if (
            row['state'] != 'NEEDS_REVIEW'
            or current != binding
            or not set(pending) <= {i['id'] for i in entry['issues']}
        ):
            raise ValueError('Cảnh báo đã thay đổi trong lúc duyệt; xem lại danh sách')
        previous = _workspace_approval(row)
        earlier = previous['accepted'] if previous.get('content_sha256') == qc['content_sha256'] else 0
        at = stamp.isoformat(timespec='seconds')
        marker = Path(row['job_dir']) / 'workspace_approval_private.json'
        # The marker is written first and restored last: a killed or half-undone approval keeps the weaker label.
        paths = [job / 'review.json', Path(row['job_dir']) / 'decisions_private.json', marker]
        before = [p.read_bytes() if p.exists() else None for p in paths]
        try:
            engine.save_json(
                marker,
                dict(
                    mode='WORKSPACE',
                    reviewer=reviewer,
                    at=at,
                    content_sha256=qc['content_sha256'],
                    accepted=earlier + len(pending),
                    scan_pages=entry['scan_pages'],
                ),
            )
            review = engine.approve_all_pages(job)
            revision = review['revision']
            if pending:
                _save_decisions(
                    row,
                    current,
                    decisions,
                    pending,
                    revision,
                    f'Duyệt workspace {at}: đồng ý chấp nhận cảnh báo',
                    reviewer,
                )
            # Last, and the only database write: any failure up to here is undone by restoring the files.
            set_stage_result(
                db_path,
                row['id'],
                expected_state='NEEDS_REVIEW',
                result={
                    **row['result'],
                    'state': 'NEEDS_REVIEW',
                    'revision': revision,
                    'reviewed_pages': len(review['pages']),
                    'approval': dict(
                        mode='WORKSPACE', reviewer=reviewer, at=at, revision=revision, accepted=len(pending)
                    ),
                },
            )
        except BaseException:
            for path, data in zip(paths, before):
                if data is None:
                    path.unlink(missing_ok=True)
                else:
                    engine.save_json(path, json.loads(data))
            raise
    return len(pending)


SCAN_PAGES_REASON = 'Có trang scan/ảnh chụp chưa xem: mở file, che tay rồi duyệt các trang đó'
# Reasons the consent record may quote. Any other text comes from an exception and can contain file paths.
_RECORD_REASONS = {
    *STATE_REASONS.values(),
    SOURCE_CHANGED,
    SCAN_PAGES_REASON,
    'File đang xử lý; chờ PDF để duyệt',
    'Vùng khử hoặc phiên bản QC thay đổi; cần xuất và kiểm lại',
    'QC còn cảnh báo chưa xử lý hoặc kiểm tra thiếu trang',
    'Cảnh báo đã thay đổi trong lúc duyệt; xem lại danh sách',
    'Chưa duyệt: phiên duyệt bị gián đoạn',
}


def approve_workspace(db_path: Path, data_root: Path, *, reviewer, consent, digest, report_dir: Path) -> dict:
    """Approve every exportable file under data_root, accepting exactly the warnings the digest covers."""
    reviewer = ' '.join(reviewer.split()) if isinstance(reviewer, str) else ''
    if consent is not True or len(reviewer) < 2:
        raise ValueError('Phải tích đồng ý và ghi tên người duyệt')
    info, bindings = _workspace_snapshot(db_path, data_root)
    running = info['counts']['RUNNING']
    if running:
        raise ValueError(f'Còn {running} file đang xử lý; chờ xử lý xong rồi duyệt')
    if digest != info['digest']:
        raise ValueError('Danh sách cảnh báo đã thay đổi; xem lại danh sách rồi xác nhận lại')
    # Handwriting and photos defeat the rules (dot16): unseen scan pages are masked by hand, never bulk-approved.
    todo = [
        f
        for f in info['files']
        if f['category'] in {'BLOCKED', 'NEEDS_EYE', 'READY_TO_APPROVE'} and not f['scan_pages']
    ]
    unseen = [
        f for f in info['files'] if f['category'] in {'BLOCKED', 'NEEDS_EYE', 'READY_TO_APPROVE'} and f['scan_pages']
    ]
    if not todo:
        if unseen:
            raise ValueError(SCAN_PAGES_REASON)
        raise ValueError('Không có file nào để duyệt trong workspace')
    report_dir = Path(report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now()
    report = report_dir / f'DANH_SACH_CANH_BAO_DA_DONG_Y_{stamp:%Y%m%d_%H%M%S}.md'
    while report.exists():  # Never overwrite an earlier consent record.
        report = report.with_stem(report.stem + '_2')
    approved, accepted_files, lines, handled = 0, [], [], set()
    skipped = [
        dict(id=f['id'], source_name=f['source_name'], reason=f['reason'])
        for f in info['files']
        if f['category'] == 'NOT_EXPORTABLE'
    ]
    skipped += [dict(id=f['id'], source_name=f['source_name'], reason=SCAN_PAGES_REASON) for f in unseen]

    # The CASE_ id tells same-named files apart and matches manifest.json without writing patient folder names.
    def name(f):
        return f"{f['source_name']} (CASE_{f['id'][:16]})"

    def line(f, issues):
        warnings = ', '.join(f"tr.{i['page']} {i['kind']}" for i in issues)
        return f"| {name(f)} | {f['category']} | {warnings or '-'} | {', '.join(map(str, f['scan_pages'])) or '-'} |"

    def write_record(state, column, rows):
        pending = report.with_suffix('.pending')
        pending.write_text(
            '\n'.join(
                [
                    '# Danh sách cảnh báo đã đồng ý',
                    '',
                    f'- Người duyệt: {reviewer}',
                    f'- Thời gian: {stamp:%Y-%m-%d %H:%M:%S}',
                    f"- Digest: {info['digest']}",
                    f'- Tình trạng: {state}',
                    '',
                    f'| File | Nhóm | {column} | Trang scan cần xem |',
                    '|---|---|---|---|',
                    *rows,
                    '',
                    '## Không duyệt',
                    '',
                    *(
                        [
                            f"- {name(s)}: {s['reason'] if s['reason'] in _RECORD_REASONS else 'Lỗi khi duyệt file; xem thông báo trong công cụ'}"
                            for s in skipped
                        ]
                        or ['- Không có']
                    ),
                    '',
                ]
            ),
            encoding='utf8',
        )
        os.replace(pending, report)

    # Written before the first approval: an unwritable folder accepts nothing, and a killed run keeps what was consented.
    write_record(
        'đang duyệt; bảng dưới là kế hoạch, chưa phải kết quả',
        'Cảnh báo dự kiến chấp nhận',
        [line(f, f['issues']) for f in todo],
    )
    try:
        # shortcut: files are approved one by one inside the request; run in background if large workspaces stall the UI.
        for f in todo:
            try:
                count = _approve_file(db_path, f, bindings[f['id']], reviewer, stamp)
            except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error) as exc:
                skipped.append(dict(id=f['id'], source_name=f['source_name'], reason=vi_message(str(exc))))
                handled.add(f['id'])
                continue
            handled.add(f['id'])
            approved += 1
            if count:
                accepted_files.append(dict(id=f['id'], source_name=f['source_name'], accepted=count))
            lines.append(line(f, f['issues'] if count else []))
    finally:
        skipped += [
            dict(id=f['id'], source_name=f['source_name'], reason='Chưa duyệt: phiên duyệt bị gián đoạn')
            for f in todo
            if f['id'] not in handled
        ]
        write_record('đã kết thúc', 'Cảnh báo đã chấp nhận', lines)
    return dict(approved=approved, accepted_files=accepted_files, skipped=skipped, report=str(report))


def issue_crop_png(db_path: Path, job_id: str, finding_id: str) -> bytes:
    """PNG strip of the source page around one finding, boxed in red; the working PDF is only read."""
    import engine
    import fitz

    row = get_job(db_path, job_id)
    job = Path(row['job_dir']) / 'review'
    if not row['result'].get('output') or not all(
        (job / name).is_file() for name in ('review.json', 'working_private.pdf', 'output_verification_private.json')
    ):
        raise ValueError('File này chưa có bản xử lý để xem vùng')
    with _FITZ_LOCK:
        review = engine.ensure_job(job)
        _, qc, _ = current_verification(row, review['revision'])
        issues, _, _ = review_issues(row, qc)
        finding = next((f for f in issues if f['id'] == finding_id), None)
        if finding is None:
            raise ValueError('Unknown finding')
        if not finding['rects']:
            raise ValueError('Cảnh báo này không có vùng; mở trang để xem')
        with fitz.open(stream=(job / 'working_private.pdf').read_bytes(), filetype='pdf') as doc:
            page = doc[finding['page'] - 1]
            boxes = [fitz.Rect(r) for r in finding['rects']]
            for box in boxes:
                # Finding rects are in display coordinates; drawing wants unrotated ones.
                page.draw_rect(box * page.derotation_matrix, color=(1, 0, 0), width=0.7)
            clip = (
                fitz.Rect(20, min(b.y0 for b in boxes) - 14, page.rect.width - 20, max(b.y1 for b in boxes) + 14)
                & page.rect
            )
            return page.get_pixmap(dpi=100, clip=clip, alpha=False).tobytes('png')


def main():
    import argparse

    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('enqueue', 'run', 'status', 'pause', 'resume'):
        command = commands.add_parser(name)
        command.add_argument('--queue', required=True)
        if name == 'enqueue':
            command.add_argument('--input-dir', required=True)
        if name == 'run':
            command.add_argument('--jobs', type=int, default=2)
            command.add_argument('--ocr-workers', type=int, default=1)
            command.add_argument('--render-workers', type=int, default=1)
    args = parser.parse_args()
    path = Path(args.queue)
    if args.command == 'enqueue':
        result = {'ids': enqueue(path, discover_sources(args.input_dir))}
    elif args.command == 'run':
        result = run_if_idle(path, jobs=args.jobs, ocr_workers=args.ocr_workers, render_workers=args.render_workers)
    elif args.command == 'pause':
        pause_queue(path)
        result = {'paused': True}
    elif args.command == 'resume':
        resume_queue(path)
        result = {'pid': start_background(path)}
    else:
        result = {
            'jobs': [
                {k: r[k] for k in ('id', 'pages', 'state', 'revision', 'duplicate_of')}
                for r in list_jobs(path, details=False)
            ]
        }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
