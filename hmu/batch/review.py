"""Per-file review actions: review lock, binding to the verified output, finding decisions, reprocess, cancel, retry and delete."""

from contextlib import contextmanager, ExitStack, suppress
import json
import os
from pathlib import Path
import re
import secrets
import time

from hmu import system
from hmu.batch.store import (
    QueueLimits,
    RUNNING,
    _check_job_path,
    _db,
    _record,
    _sha,
    get_job,
    queue_lock,
    set_stage_result,
)
from hmu.errors import vi_message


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
    from hmu.jobs import store
    from hmu.qc import content_digest, verifier_fingerprint

    job = Path(row['job_dir']) / 'review'
    review = store.ensure_job(job)
    if type(expected_revision) is not int or review['revision'] != expected_revision:
        raise ValueError('Review revision changed')
    output = (row.get('result') or {}).get('output')
    if not output:  # a FAILED row (e.g. processing version changed after an update) has no export to verify
        raise StaleOutput('File chưa có bản xuất đã kiểm (đang lỗi hoặc chưa xuất thử); bấm "Thử lại" hoặc "Xuất PDF thử"')
    qc = json.loads((job / 'output_verification_private.json').read_text(encoding='utf8'))
    pdf = Path(output).resolve()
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
    from hmu.jobs import store

    for finding_id in finding_ids:
        decisions[finding_id] = dict(reason=reason, reviewer=reviewer, revision=revision, at=time.time())
    store.save_json(Path(row['job_dir']) / 'decisions_private.json', dict(binding=binding, findings=decisions))


def _workspace_approval(row):
    path = Path(row['job_dir']) / 'workspace_approval_private.json'
    return json.loads(path.read_text(encoding='utf8')) if path.exists() else {}


def reprocess_job(db_path, job_id, *, expected_revision):
    from hmu.jobs import store

    with review_lock(db_path, job_id) as row:
        review = store.ensure_job(Path(row['job_dir']) / 'review')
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
    from hmu.batch.worker import processing_fingerprint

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
        if p.is_symlink() or system.is_junction(p):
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
            if p.is_symlink() or system.is_junction(p):
                raise ValueError('Dữ liệu làm việc chứa liên kết/junction; không xóa')
    return root


def _make_writable(folder):
    """Linux creates or removes nothing inside a folder without write permission (Windows: the ReadOnly flag)."""
    with suppress(OSError):
        os.chmod(folder, os.stat(folder).st_mode | 0o300)


def _clear_readonly(func, path, exc):
    # Windows refuses to remove ReadOnly-flagged files/folders (WinError 5); Linux refuses when the PARENT folder is not
    # writable. Links were rejected beforehand.
    if not isinstance(exc, PermissionError):
        raise exc
    os.chmod(path, 0o700)
    _make_writable(Path(path).parent)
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
                _make_writable(root)  # the lock file lives inside it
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
                    system.rmtree(root, _clear_readonly)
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
