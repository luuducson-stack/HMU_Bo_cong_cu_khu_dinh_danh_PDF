"""Queue database: jobs table, enqueue, claim, stage results, locks and source snapshots.

Each PDF is an independent case, never a shared seed pool.
"""

from contextlib import contextmanager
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

from hmu import system
from hmu.errors import record_error_event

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


class QueueLimits:
    MAX_JOBS = 3
    OCR_BUDGET = 4
    RENDER_BUDGET = 3
    WORKER_PEAK_BYTES = int(0.5 * GIB)  # fallback when a row has no page count
    # Per-file RAM estimate = BASE + pages * PER_PAGE + OCR_PER_PROCESS * ocr_processes, clamped to [MIN, MAX].
    # Sources: perf_baseline (Task 1, sampled task RSS): native150 89 MiB, native300 112 MiB -> worker Python peak
    # ~112 MiB, doubled for the prepare/export/verify transient (BASE); slope (112-89)/150 = 0.15 MiB per page, rounded
    # up (PER_PAGE); benchmarks/README.md: real 71-page scan with 4 OCR workers peaked at ~697 MiB, so
    # (697-112)/4 = 146 MiB per OCR process, rounded up (OCR_PER_PROCESS). MAX stays above the old 512 MiB constant.
    BASE_WORKER_PEAK_BYTES = 224 * 1024**2
    PAGE_PEAK_BYTES = 256 * 1024
    OCR_PROCESS_PEAK_BYTES = 160 * 1024**2
    MIN_WORKER_PEAK_BYTES = 256 * 1024**2
    MAX_WORKER_PEAK_BYTES = GIB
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
    if system.MAX_PATH is None:
        return
    over = len(str(job_dir)) + JOB_INNER_PATH - system.MAX_PATH
    if over > 0:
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
        if row['state'] != 'CANCELLING' and result.get('state') == 'NEEDS_REVIEW' and 'reviewed_pages' not in result:
            result = {**result, 'reviewed_pages': _reviewed_pages(row, result.get('revision'))}
        _write_stage_result(con, row, {'state': 'CANCELLED'} if row['state'] == 'CANCELLING' else result)


def _reviewed_pages(row, revision):
    """Pages already approved in review.json: a re-export ("Xuất PDF thử") keeps a hand review, so the queue must too."""
    try:
        review = json.loads((Path(row['job_dir']) / 'review' / 'review.json').read_text(encoding='utf8'))
    except (OSError, ValueError, TypeError):
        return 0
    if review.get('revision') != revision:
        return 0
    return sum(1 for page in review.get('pages', []) if page.get('reviewed'))


def pause_queue(db_path: Path) -> None:
    with _db(db_path) as con:
        con.execute("INSERT OR REPLACE INTO settings VALUES ('paused','1')")


def resume_queue(db_path: Path) -> None:
    with _db(db_path) as con:
        con.execute("INSERT OR REPLACE INTO settings VALUES ('paused','0')")


def recover_queue(db_path: Path) -> dict:
    # Caller owns the coordinator lock: no live worker may still publish here.
    from hmu.jobs import store
    from hmu.qc import content_digest, verifier_fingerprint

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
                review = store.ensure_job(root / 'review')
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


@contextmanager
def queue_lock(db_path, busy='Queue already has a running coordinator'):
    path = Path(db_path).resolve().with_suffix('.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b'0')
            stream.flush()
        try:
            system.try_lock(stream)
        except OSError as exc:
            raise RuntimeError(busy) from exc
        try:
            yield
        finally:
            system.unlock(stream)
