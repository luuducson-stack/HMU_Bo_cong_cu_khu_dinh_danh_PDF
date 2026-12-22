"""Coordinator: admits one worker process per file within the RAM, disk and OCR budgets, reaps it and records its result."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time

from hmu import REPO_ROOT, system
from hmu.batch.store import (
    GIB,
    QueueLimits,
    RUNNING,
    STATES,
    _queue_snapshot,
    claim_next,
    finish_worker,
    get_job,
    list_jobs,
    queue_lock,
    recover_queue,
    set_stage_result,
    worker_timeout,
)
from hmu.errors import record_error_event


def can_admit(*, available_ram, batch_rss, next_peak, free_disk, reserved_disk, total_ram, power_ok=True):
    return (
        power_ok
        and available_ram - next_peak >= max(GIB, 0.1 * total_ram)
        and batch_rss + next_peak <= 0.5 * total_ram
        and free_disk - reserved_disk >= QueueLimits.MIN_FREE_DISK_BYTES
    )


def peak_estimate(row: dict, *, ocr_workers: int) -> int:
    """RAM to reserve for one worker. The worker always passes `ocr_workers` (prepare and verify OCR on up to that many
    processes at any page count); `1 if pages < 64` holds only because the UI queue runs ocr_workers=1."""
    pages = row.get('pages')
    if type(pages) is not int or pages <= 0:
        return QueueLimits.WORKER_PEAK_BYTES
    ocr_processes = 1 if pages < 64 else ocr_workers
    estimate = (
        QueueLimits.BASE_WORKER_PEAK_BYTES
        + pages * QueueLimits.PAGE_PEAK_BYTES
        + ocr_processes * QueueLimits.OCR_PROCESS_PEAK_BYTES
    )
    return max(QueueLimits.MIN_WORKER_PEAK_BYTES, min(QueueLimits.MAX_WORKER_PEAK_BYTES, estimate))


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


def worker_command(request: Path) -> list[str]:
    """The worker runs as a module of the hmu package, so it starts with cwd=REPO_ROOT."""
    return [sys.executable, '-X', 'utf8', '-m', 'hmu.batch.worker', '--request', str(request)]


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
    from hmu import ocr
    from hmu.jobs import store

    last_message = ''
    admitted = 0
    while pending and len(active) < jobs and not stop_event.is_set():
        peak = peak_estimate(pending[0], ocr_workers=ocr_workers)  # pending is in claim order (created, id)
        if not can_admit(**stats, next_peak=peak, reserved_disk=disk_reserve):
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
        store.save_json(
            request,
            dict(
                job=row,
                ocr_workers=ocr_workers,
                render_workers=render_workers,
                ocr_fingerprint=ocr.ocr_settings_fingerprint(),
            ),
        )
        try:
            managed = system.ManagedProcess(worker_command(request), work_root / f'worker_{attempt}.log', cwd=REPO_ROOT)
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
        peak = peak_estimate(row, ocr_workers=ocr_workers)  # the claimed row, should it differ from the peeked one
        stats['available_ram'] -= peak
        stats['batch_rss'] += peak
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
    from hmu.jobs import store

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
    awake_notice = ''  # keep_awake's own word on a refusal; shown in the status while the coordinator runs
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
        message = last_message or (awake_notice if pid else '')
        snapshot = (pid, len(active), jobs, maximum, message)
        if (
            not force
            and snapshot == status_snapshot
            and now_mono - status_written < QueueLimits.HEARTBEAT_WRITE_SECONDS
        ):
            return
        store.save_json(
            root / 'coordinator_status.json',
            dict(
                pid=pid,
                heartbeat=time.time(),
                active=len(active),
                requested_jobs=jobs,
                max_active_jobs=maximum,
                peak_sampled_rss_bytes=peak,
                message=message,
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
                        stats = system.resources(root)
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
                        awake_notice = stack.enter_context(system.keep_awake()) or ''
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

    root = Path(db_path).resolve().parent
    root.mkdir(parents=True, exist_ok=True)
    with (root / 'coordinator.log').open('ab') as log:
        process = subprocess.Popen(
            [
                sys.executable,
                '-X',
                'utf8',
                '-m',
                'hmu.batch',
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
            cwd=REPO_ROOT,
            **system.background_popen_kwargs(),
        )
    return process.pid
