"""State shared by all requests of one server: the open job, the session file, the running task and one lock."""

import json
import secrets
import threading
import time
from contextlib import contextmanager, suppress
from pathlib import Path

import fitz

import hmu
from hmu import REPO_ROOT, batch, system
from hmu.delivery import get_workspace_config
from hmu.errors import record_error_event
from hmu.jobs import store
from hmu.jobs.store import save_json
from hmu.pdf.files import by_extension, windows_order
from hmu.web.http import Reply


class Conflict(ValueError):
    pass


class AppState:
    def __init__(self, root: Path, active: Path | None = None, repo_dir: Path | None = None):
        root = Path(root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.active = Path(active).resolve() if active else None
        self.case_root = (
            self.active.parent if self.active and (self.active.parent / 'case_manifest.json').exists() else None
        )
        self.token = secrets.token_hex(24)
        self.lock = threading.RLock()
        self.validated_jobs = {}
        self.progress = {'status': 'idle', 'task_id': None, 'progress': '', 'result': None, 'error': None}
        self.batch_db = root / 'batch' / 'queue.sqlite3'
        self.active_queue_id = None
        self.session_path = root / 'last_session.json'
        self.session_meta = {
            'selected_path': '',
            'destination': '',
            'study_id': 'HMU_CASE_0001',
            'whole_case': False,
            'active_file_index': 1,
            'active_page': 1,
            'updated_at': 0.0,
        }
        self.repo_dir = Path(repo_dir).resolve() if repo_dir else REPO_ROOT
        self.server = None  # set by create_server; /update/apply asks it to restart
        batch_db = self.batch_db
        if batch_db.exists():
            try:
                with batch.queue_lock(batch_db):
                    batch.recover_queue(batch_db)
            except Exception:
                pass

        session_path = self.session_path
        if session_path.exists():
            try:
                sess = json.loads(session_path.read_text(encoding='utf-8'))
                for k in (
                    'selected_path',
                    'destination',
                    'study_id',
                    'whole_case',
                    'active_file_index',
                    'active_page',
                    'updated_at',
                ):
                    if k in sess and sess[k] is not None:
                        self.session_meta[k] = sess[k]
                if self.active is None:
                    cand_active = Path(sess['active']).resolve() if sess.get('active') else None
                    cand_case = Path(sess['case_root']).resolve() if sess.get('case_root') else None
                    cand_queue = sess.get('active_queue_id')
                    if (
                        cand_active
                        and cand_active.is_relative_to(root)
                        and (cand_active / 'review.json').exists()
                        and (cand_active / 'working_private.pdf').exists()
                    ):
                        self.read_review(cand_active)
                        if cand_case:
                            if (
                                cand_case.is_relative_to(root)
                                and (cand_case / 'case_manifest.json').exists()
                                and cand_active.is_relative_to(cand_case)
                            ):
                                self.active = cand_active
                                self.case_root = cand_case
                        elif cand_queue:
                            row = batch.get_job(batch_db, cand_queue)
                            if (
                                row['state'] in {'NEEDS_REVIEW', 'READY'}
                                and (Path(row['job_dir']) / 'review').resolve() == cand_active
                            ):
                                self.active = cand_active
                                self.active_queue_id = cand_queue
                        else:
                            self.active = cand_active
            except Exception:
                if self.active is None:
                    self.active = None
                    self.case_root = None
                    self.active_queue_id = None
        if self.active is not None:
            self.save_session()

    def save_session(self, **updates):
        session_meta, case_root, active = self.session_meta, self.case_root, self.active
        for k, v in updates.items():
            if k in session_meta and v is not None:
                if k in {'selected_path', 'destination', 'study_id'}:
                    session_meta[k] = str(v)
                elif k == 'whole_case':
                    session_meta[k] = bool(v)
                elif k in {'active_file_index', 'active_page'} and isinstance(v, int) and v >= 1:
                    session_meta[k] = v
        if case_root and (case_root / 'case_manifest.json').is_file() and active:
            try:
                mf = json.loads((case_root / 'case_manifest.json').read_text(encoding='utf-8'))
                for item in mf.get('files', []):
                    if (case_root / item['sub_job']).resolve() == active.resolve():
                        session_meta['active_file_index'] = int(item.get('index', 1))
                        break
            except Exception:
                pass
        session_meta['updated_at'] = time.time()
        try:
            save_json(
                self.session_path,
                {
                    'active': str(active) if active else None,
                    'case_root': str(case_root) if case_root else None,
                    'active_queue_id': self.active_queue_id,
                    **session_meta,
                },
            )
        except OSError:
            pass

    def batch_status(self) -> dict:
        batch_db = self.batch_db
        rows = batch.list_jobs(batch_db, details=False)
        items = []
        for row in rows:
            qc = row['result'].get('verification', {})
            item = {
                k: row[k]
                for k in (
                    'id',
                    'source_path',
                    'source_name',
                    'pages',
                    'state',
                    'error',
                    'duplicate_of',
                    'revision',
                    'updated',
                )
            }
            item.update(
                qc_status=qc.get('status'),
                warnings=qc.get('finding_count', 0) + qc.get('unreadable_count', 0),
                seconds=row['result'].get('machine_seconds'),
                download=bool(row['result'].get('output')),
                issues=qc.get('issues', []),
                unreadable_pages=qc.get('unreadable_pages', []),
                can_open=(Path(row['job_dir']) / 'review' / 'review.json').is_file(),
                error_detail=row['result'].get('error_detail'),
                reviewed_pages=row['result'].get('reviewed_pages', 0),
            )
            items.append(item)
        status_path = batch_db.parent / 'coordinator_status.json'
        status = {}
        for _ in range(20):
            try:
                status = json.loads(status_path.read_text(encoding='utf8'))
                break
            except FileNotFoundError:
                break
            except (OSError, ValueError):
                time.sleep(0.05)  # Windows refuses a read while the coordinator swaps the file in
        try:
            status['running'] = bool(
                status.get('pid')
                and time.time() - status.get('heartbeat', 0) < 30
                and system.process_alive(status['pid'])
            )
        except Exception:
            status['running'] = bool(status.get('running', False))
        status['paused'] = batch._queue_snapshot(batch_db)[1]
        return dict(jobs=items, coordinator=status)

    def read_review(self, job) -> dict:
        work = job / 'working_private.pdf'
        stat = work.stat()
        fingerprint = (stat.st_size, stat.st_mtime_ns)
        if hasattr(store, 'ensure_job') and self.validated_jobs.get(job) != fingerprint:
            d = store.ensure_job(job)
            self.validated_jobs[job] = fingerprint
            return d
        d = json.loads((job / 'review.json').read_text(encoding='utf-8'))
        if d.get('policy') != hmu.POLICY:
            raise ValueError('Redaction policy changed; prepare a new job from the original PDF')
        if 'job_id' not in d:
            d.update(schema_version=2, job_id=secrets.token_hex(16), revision=0)
            save_json(job / 'review.json', d)
        return d

    def find_reusable_open_path(self, target: Path):
        root, case_root, active, read_review = self.root, self.case_root, self.active, self.read_review
        resolved_target = target.resolve()
        if resolved_target.is_dir():
            pdfs = sorted(by_extension(resolved_target.glob('*'), '.pdf'), key=windows_order)
            if not pdfs:
                return None
            candidates = sorted(
                root.glob('*/case/case_manifest.json'), key=lambda p: p.stat().st_mtime_ns, reverse=True
            )
            if case_root and (case_root / 'case_manifest.json') in candidates:
                candidates.remove(case_root / 'case_manifest.json')
                candidates.insert(0, case_root / 'case_manifest.json')
            for mp in candidates:
                try:
                    cand_case = mp.parent.resolve()
                    manifest = json.loads(mp.read_text(encoding='utf-8'))
                    if Path(manifest.get('source_path', '')).resolve() != resolved_target:
                        continue
                    files_list = manifest.get('files', [])
                    if not files_list or len(files_list) > len(pdfs):
                        continue
                    expected_names = [p.name for p in pdfs[: len(files_list)]]
                    if [f.get('source_name') for f in files_list] != expected_names:
                        continue
                    valid = True
                    for item, pdf_file in zip(files_list, pdfs[: len(files_list)]):
                        sub_job = (cand_case / item['sub_job']).resolve()
                        if not sub_job.is_relative_to(cand_case):
                            valid = False
                            break
                        sub_rev = read_review(sub_job)
                        if sub_rev.get('source_sha256') != store.sha(pdf_file):
                            valid = False
                            break
                    if not valid:
                        continue
                    is_complete = bool(manifest.get('complete', True)) and len(files_list) == len(pdfs)
                    if case_root == cand_case and active and active.is_relative_to(cand_case):
                        chosen = active
                    else:
                        active_rel = manifest.get('active_sub_job') or files_list[0]['sub_job']
                        chosen = (cand_case / active_rel).resolve()
                        if not chosen.is_relative_to(cand_case) or not (chosen / 'review.json').exists():
                            chosen = (cand_case / files_list[0]['sub_job']).resolve()
                    return cand_case, chosen, is_complete
                except Exception:
                    continue
            return None
        candidates = sorted(root.glob('*/review/review.json'), key=lambda p: p.stat().st_mtime_ns, reverse=True)
        for rp in candidates:
            try:
                cand_job = rp.parent.resolve()
                d = read_review(cand_job)
                if d.get('source_path') and Path(d['source_path']).resolve() == resolved_target:
                    if d.get('source_sha256') == store.sha(resolved_target):
                        return None, cand_job, True
            except Exception:
                continue
        return None

    def state(self) -> dict:
        case_root, progress = self.case_root, self.progress
        d = self.read_review(self.active) if self.active else None
        files = []
        if case_root:
            manifest = json.loads((case_root / 'case_manifest.json').read_text(encoding='utf-8'))
            for item in manifest['files']:
                job = (case_root / item['sub_job']).resolve()
                if not job.is_relative_to(case_root):
                    raise ValueError('Invalid sub-job path')
                sub = self.read_review(job)
                files.append(
                    {
                        'index': item['index'],
                        'name': item['source_name'],
                        'job_id': sub['job_id'],
                        'reviewed': sum(bool(p['reviewed']) for p in sub['pages']),
                        'pages': len(sub['pages']),
                    }
                )
        return {
            'review': d,
            'files': files,
            'batch_case': bool(case_root),
            'queue_id': self.active_queue_id,
            'workspace': get_workspace_config(self.root),
            'session': dict(self.session_meta),
            'active_task': dict(progress) if progress['status'] == 'running' else None,
            'platform': system.PLATFORM,
        }

    def check_identity(self, req: dict) -> dict:
        active, active_queue_id = self.active, self.active_queue_id
        if not active:
            raise Conflict('Không có công việc đang mở')
        d = self.read_review(active)
        if active_queue_id:
            row = batch.get_job(self.batch_db, active_queue_id)
            if row['state'] not in {'NEEDS_REVIEW', 'READY', 'FAILED'} or Path(row['job_dir']) / 'review' != active:
                raise Conflict('File đang được xử lý lại; hãy mở lại từ hàng đợi khi hoàn tất')
        if (
            type(req.get('revision')) is not int
            or req.get('job_id') != d['job_id']
            or req.get('revision') != d['revision']
        ):
            raise Conflict('Công việc hoặc phiên duyệt đã thay đổi. Hãy tải lại trạng thái trước khi lưu.')
        return d

    def set_progress(self, msg):
        with self.lock:
            self.progress['progress'] = msg

    @contextmanager
    def unlocked(self):
        """Give the lock back while a slow step (folder dialog, synchronous task) runs, then take it again."""
        self.lock.release()
        try:
            yield
        finally:
            self.lock.acquire()

    def run_task(self, async_mode: bool, work, stage='EXPORT', source_file=None, job_id=None) -> Reply:
        lock, progress = self.lock, self.progress
        task_id = secrets.token_hex(16)
        progress.update(status='running', task_id=task_id, progress='', result=None, error=None, error_detail=None)

        def execute():
            try:
                result = work()
                with lock:
                    progress.update(status='done', result=result, progress='')
                return result
            except Exception as exc:
                err = record_error_event(self.root, exc, stage=stage, source_file=source_file, job_id=job_id)
                with lock:
                    progress.update(status='error', error=err['message'], error_detail=err, progress='')
                if not async_mode:
                    raise
            finally:
                # An open or export leaves decoded fonts and images in the process-wide MuPDF store; a server that
                # runs for days must give them back. PyMuPDF 1.26.6 cannot cap the store (store_maxsize is a stub).
                # Housekeeping: a failing shrink must neither replace the task's own error nor fail a finished task.
                with lock, suppress(Exception):
                    fitz.TOOLS.store_shrink(100)

        if async_mode:
            threading.Thread(target=execute, daemon=True).start()
            return Reply(202, {'async': True, 'task_id': task_id})
        # The running-task guard blocks mutations; workers must be able to report progress.
        with self.unlocked():
            result = execute()
        return Reply(200, result)
