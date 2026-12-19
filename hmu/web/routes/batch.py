"""Queue routes (/batch/*): enqueue, scan Data_Root, pause/resume, open a queued file, its QC, PDF and previews."""

import os
from pathlib import Path

import fitz

from hmu import batch
from hmu.delivery import get_workspace_config, plan_root_sources, preclone_patient_folders
from hmu.web.http import Reply
from hmu.web.state import Conflict


def _root_scan(app):
    """Data_Root against Data_Deidentified, read from workspace_config only (never from paths the client sends)."""
    root, batch_db = app.root, app.batch_db
    ws = get_workspace_config(root) or {}
    data_root, dest_root = ws.get('data_root'), ws.get('data_deidentified')
    if not data_root or not dest_root or not Path(data_root).is_dir():
        raise ValueError('Chưa khởi tạo Workspace hoặc không thấy Data_Root')
    data_root, dest_root = Path(data_root), Path(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    plan = plan_root_sources(data_root, dest_root, batch.discover_sources(data_root))
    top = Path(plan['data_root'])
    rows = [r for r in batch.list_jobs(batch_db, details=False) if Path(r['source_path']).is_relative_to(top)]
    # A row whose source was replaced on disk does not count: the new content still has to be queued.
    outdated = batch.outdated_rows(rows)
    queued = {r['source_path']: r['state'] for r in rows if r['id'] not in outdated}
    # Replaced after export: the file name still matches Data_Deidentified, so only the queue can tell.
    settled = {str(s) for s in plan['new_sources']} | {p for p, state in queued.items() if state == 'READY'}
    plan['changed'] = sorted(
        {
            Path(r['source_path']).relative_to(top).as_posix()
            for r in rows
            if r['id'] in outdated and r['source_path'] not in settled
        }
    )
    plan['queued'] = sum(str(s) in queued for s in plan['new_sources'])
    # READY = already approved: those only need "Xuất các PDF đã duyệt", not another run.
    plan['queued_ready'] = sum(queued.get(str(s)) == 'READY' for s in plan['new_sources'])
    return data_root, dest_root, plan


def _public(plan):
    return {k: v for k, v in plan.items() if k != 'new_sources'}


def _is_workspace_dest(app, d):
    # Server decides: only the workspace's own Data_Deidentified counts as "already exported"; any other folder keeps "_CopyN".
    dd = (get_workspace_config(app.root) or {}).get('data_deidentified')
    d = str(d or '').strip().strip('"')
    return bool(dd and d and os.path.normcase(str(Path(d).resolve())) == os.path.normcase(str(Path(dd).resolve())))


def _queue_id(app, req):
    """queue_id of a single-file action; an unknown id fails here, before the action."""
    ident = req.get('queue_id')
    batch.get_job(app.batch_db, ident)
    return ident


def _start_if_idle(app):
    if not app.batch_status()['coordinator']['running']:
        batch.start_background(app.batch_db)


def workspace_issues(app, request):
    # Before the lock: read-only, and hashing every job must not freeze the UI.
    data_root = (get_workspace_config(app.root) or {}).get('data_root')
    if not data_root or not Path(data_root).is_dir():
        raise ValueError('Chưa khởi tạo workspace hoặc không thấy Data_Root')
    return batch.workspace_issues(app.batch_db, Path(data_root))


def issue_crop(app, request):
    return Reply(200, batch.issue_crop_png(app.batch_db, request.q('queue_id'), request.q('finding_id')), 'image/png')


def status(app, request):
    return app.batch_status()


def output(app, request):
    """/batch/qc, /batch/pdf and /batch/preview of a queued file's current export."""
    path, batch_db = request.path, app.batch_db
    row = batch.get_job(batch_db, request.q('queue_id'))
    with batch.review_lock(batch_db, row['id']):
        try:
            review, qc, pdf = batch.current_verification(row, int(request.q('revision', '-1')))
        except batch.StaleOutput as exc:
            if path != '/batch/qc':
                raise
            # Expected after a hand edit: say what to do, not an HTTP error.
            return dict(
                stale=True,
                issues=[],
                message=str(exc) + '. Bấm X (Xuất PDF thử) để xuất và kiểm lại.',
            )
        if path == '/batch/qc':
            issues, _, _ = batch.review_issues(row, qc)
            released = row['result'].get('release', {}) if row['state'] == 'READY' else {}
            filename = Path(released['output']).name if released.get('output') else pdf.name
            return dict(
                issues=issues,
                status=qc['status'],
                pages_checked=qc['pages_checked'],
                pages_expected=qc['pages_expected'],
                filename=filename,
            )
        if path == '/batch/pdf':
            return Reply(200, pdf.read_bytes(), 'application/pdf')
        pn = int(request.q('page', '0'))
        with fitz.open(pdf) as doc:
            if not 1 <= pn <= len(doc):
                raise ValueError('Invalid page')
            return Reply(200, doc[pn - 1].get_pixmap(dpi=120, alpha=False).tobytes('png'), 'image/png')


def enqueue(app, request):
    req, root, batch_db = request.json(), app.root, app.batch_db
    if req.get('skip_existing') is True:
        data_root, dest_root, plan = _root_scan(app)
        if not plan['new_sources']:
            return {'ids': [], 'cloned_folders': [], 'scan': _public(plan)}
        pc = preclone_patient_folders(plan['new_sources'], dest_root, data_root=data_root)
        # Only folders created now (not the destination root, not folders that already existed) are reported.
        return {
            'ids': batch.enqueue(batch_db, plan['new_sources'], target_folders=pc['mappings']),
            'cloned_folders': pc['created_folders'],
            'scan': _public(plan),
        }
    paths = req.get('paths')
    if not isinstance(paths, list) or not 1 <= len(paths) <= 2000 or any(not isinstance(p, str) for p in paths):
        raise ValueError('Nhập danh sách đường dẫn PDF hoặc thư mục')
    raw_input_paths = [Path(p.strip().strip('"')) for p in paths]
    sources = []
    for p in raw_input_paths:
        sources.extend(batch.discover_sources(p))
    sources = list(dict.fromkeys(sources))

    ws_cfg = get_workspace_config(root)
    dest_root = None
    data_root = None
    if req.get('destination'):
        dest_root = Path(str(req['destination']).strip().strip('"'))
    elif ws_cfg and ws_cfg.get('data_deidentified'):
        dest_root = Path(ws_cfg['data_deidentified'])
        if ws_cfg.get('data_root'):
            data_root = Path(ws_cfg['data_root'])

    cloned_folders = []
    target_folders = {}
    if dest_root:
        preclone_res = preclone_patient_folders(raw_input_paths, dest_root, data_root=data_root)
        cloned_folders = preclone_res.get('created_folders', [])
        target_folders = preclone_res.get('mappings', {})

    rows = batch.list_jobs(batch_db, details=False)
    known = {r['id'] for r in rows}
    already_exported = 0
    top = (ws_cfg or {}).get('data_root')
    if dest_root and top and _is_workspace_dest(app, dest_root):
        # Only files missing from the workspace's Data_Deidentified (or replaced since their export) are queued again.
        # shortcut: a source replaced after export whose queue row was deleted is skipped as exported; compare the export's qc.json source hash if users hit it.
        top = Path(top).resolve()
        inside = {str(s) for s in sources if s.is_relative_to(top)}
        fresh = {str(s) for s in plan_root_sources(top, dest_root, inside)['new_sources']}
        inside_rows = [r for r in rows if r['source_path'] in inside]
        outdated = batch.outdated_rows(inside_rows)
        changed = {r['source_path'] for r in inside_rows if outdated.get(r['id']) is False}
        keep = [s for s in sources if str(s) not in inside or str(s) in fresh or str(s) in changed]
        already_exported, sources = len(sources) - len(keep), keep
    ids = batch.enqueue(batch_db, sources, target_folders=target_folders)
    added = len(set(ids) - known)
    return {
        'ids': ids,
        'cloned_folders': cloned_folders,
        'added': added,
        'already_queued': len(set(ids)) - added,
        'already_exported': already_exported,
    }


def scan_root(app, request):
    request.json()  # a body that is not JSON is refused before the action, as for every /batch/ POST
    return _public(_root_scan(app)[2])


def pause(app, request):
    request.json()  # a body that is not JSON is refused before the action, as for every /batch/ POST
    batch.pause_queue(app.batch_db)
    return {'paused': True}


def resume(app, request):
    request.json()  # a body that is not JSON is refused before the action, as for every /batch/ POST
    batch.resume_queue(app.batch_db)
    _start_if_idle(app)
    return {'started': True}


def delete(app, request):
    req, batch_db = request.json(), app.batch_db
    result = batch.delete_jobs(batch_db, req.get('queue_ids'))
    affected = set(result['deleted']) | {
        r['id'] for r in batch.list_jobs(batch_db, details=False) if r['state'] == 'DELETING'
    }
    result['active_deleted'] = app.active_queue_id is not None and app.active_queue_id in affected
    if result['active_deleted']:
        app.active = None
        app.case_root = None
        app.active_queue_id = None
        app.validated_jobs.clear()
        app.save_session()
    return result


def release_folder(app, request):
    req = request.json()
    return batch.release_folder(
        app.batch_db,
        req.get('paths'),
        req.get('destination'),
        skip_existing=_is_workspace_dest(app, req.get('destination')),
    )


def retry(app, request):
    req, batch_db = request.json(), app.batch_db
    if req.get('queue_ids') is not None:
        res = batch.retry_jobs(batch_db, req.get('queue_ids'))
        retried = res['retried']
        skipped = res['skipped']
    else:
        ident = req.get('queue_id')
        batch.retry_job(batch_db, ident)
        retried = [ident]
        skipped = []
    if retried:
        batch.resume_queue(batch_db)
        _start_if_idle(app)
    return {'queued': bool(retried), 'retried': retried, 'skipped': skipped}


def approve_workspace(app, request):
    req = request.json()
    ws_cfg = get_workspace_config(app.root) or {}
    data_root = ws_cfg.get('data_root')
    if not data_root or not Path(data_root).is_dir():
        raise ValueError('Chưa khởi tạo workspace hoặc không thấy Data_Root')
    return batch.approve_workspace(
        app.batch_db,
        Path(data_root),
        reviewer=req.get('reviewer'),
        consent=req.get('consent'),
        digest=req.get('digest'),
        report_dir=Path(ws_cfg['workspace_dir']),
    )


def open_job(app, request):
    if app.progress['status'] == 'running':
        raise Conflict('Đợi thao tác hiện tại hoàn tất trước khi chuyển file')
    ident = _queue_id(app, request.json())
    with batch.review_lock(app.batch_db, ident) as row:
        app.active = Path(row['job_dir']) / 'review'
        app.case_root = None
        app.active_queue_id = ident
        app.validated_jobs.clear()
        app.save_session()
        return app.state()


def cancel(app, request):
    ident = _queue_id(app, request.json())
    batch.cancel_job(app.batch_db, ident)
    return {'cancelled': True}


def reprocess(app, request):
    req = request.json()
    ident = _queue_id(app, req)
    batch.reprocess_job(app.batch_db, ident, expected_revision=req.get('revision'))
    batch.resume_queue(app.batch_db)
    _start_if_idle(app)
    return {'queued': True}


def resolve_finding(app, request):
    req = request.json()
    ident = _queue_id(app, req)
    batch.resolve_finding(
        app.batch_db,
        ident,
        expected_revision=req.get('revision'),
        finding_id=req.get('finding_id'),
        reason=req.get('reason'),
        reviewer=req.get('reviewer'),
    )
    return {'resolved': True}


def release(app, request):
    req, batch_db = request.json(), app.batch_db
    ident = _queue_id(app, req)
    return batch.release_job(
        batch_db, ident, expected_revision=req.get('revision'), destination=batch_db.parent / 'delivered'
    )
