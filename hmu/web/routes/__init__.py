"""Every HTTP endpoint, in one table: (method, path) -> handler, whether it runs under the app lock, whether it needs the open job.

A handler is `handler(app: AppState, request: Request) -> Reply | dict` (a dict is a 200 JSON reply).
"""

from dataclasses import dataclass
from typing import Callable

from hmu.web.http import Reply, Request
from hmu.web.routes import batch, case, errors, review, update, workspace
from hmu.web.state import AppState


@dataclass(frozen=True)
class Route:
    handler: Callable[[AppState, Request], Reply | dict]
    locked: bool = True  # False: served without waiting for the lock (static files, slow read-only workspace scans)
    needs_job: bool = False  # GET only: 404 without an open job, 409 when ?job_id= is not the open job


ROUTES: dict[tuple[str, str], Route] = {
    ('GET', '/'): Route(review.index, locked=False),
    ('GET', '/favicon.ico'): Route(review.favicon, locked=False),
    ('GET', '/ui/review.js'): Route(review.asset, locked=False),
    ('GET', '/ui/review.css'): Route(review.asset, locked=False),
    ('GET', '/batch/workspace_issues'): Route(batch.workspace_issues, locked=False),
    ('GET', '/batch/issue_crop'): Route(batch.issue_crop, locked=False),
    ('GET', '/progress'): Route(review.progress),
    ('GET', '/errors/report'): Route(errors.report),
    ('GET', '/errors/report.json'): Route(errors.report),
    ('GET', '/state'): Route(review.state),
    ('GET', '/workspace/state'): Route(workspace.state),
    ('GET', '/workspace/open_explorer'): Route(workspace.open_explorer_get),
    ('GET', '/batch/status'): Route(batch.status),
    ('GET', '/batch/qc'): Route(batch.output),
    ('GET', '/batch/pdf'): Route(batch.output),
    ('GET', '/batch/preview'): Route(batch.output),
    ('GET', '/update/status'): Route(update.status),
    ('GET', '/case/approval_summary'): Route(case.approval_summary, needs_job=True),
    ('GET', '/audit'): Route(review.audit, needs_job=True),
    ('GET', '/download'): Route(review.download, needs_job=True),
    ('POST', '/pick_folder'): Route(workspace.pick_folder),
    ('POST', '/session/save'): Route(review.session_save),
    ('POST', '/workspace/init'): Route(workspace.init),
    ('POST', '/workspace/open_explorer'): Route(workspace.open_explorer_post),
    ('POST', '/batch/enqueue'): Route(batch.enqueue),
    ('POST', '/batch/scan_root'): Route(batch.scan_root),
    ('POST', '/batch/pause'): Route(batch.pause),
    ('POST', '/batch/resume'): Route(batch.resume),
    ('POST', '/batch/delete'): Route(batch.delete),
    ('POST', '/batch/release_folder'): Route(batch.release_folder),
    ('POST', '/batch/retry'): Route(batch.retry),
    ('POST', '/batch/approve_workspace'): Route(batch.approve_workspace),
    ('POST', '/batch/open_job'): Route(batch.open_job),
    ('POST', '/batch/cancel'): Route(batch.cancel),
    ('POST', '/batch/reprocess'): Route(batch.reprocess),
    ('POST', '/batch/resolve_finding'): Route(batch.resolve_finding),
    ('POST', '/batch/release'): Route(batch.release),
    ('POST', '/update/check'): Route(update.check),
    ('POST', '/update/apply'): Route(update.apply_or_rollback),
    ('POST', '/update/rollback'): Route(update.apply_or_rollback),
    ('POST', '/upload'): Route(review.open_source),
    ('POST', '/open_path'): Route(review.open_source),
    ('POST', '/select_file'): Route(review.select_file),
    ('POST', '/save'): Route(review.save),
    ('POST', '/save_page'): Route(review.save),
    ('POST', '/approve_all'): Route(review.approve_all),
    ('POST', '/case/approve'): Route(case.approve),
    ('POST', '/export_folder'): Route(review.export_folder),
    ('POST', '/export'): Route(review.export_job),
}
PREFIX_ROUTES: list[tuple[str, str, Route]] = [('GET', '/page/', Route(review.page, needs_job=True))]


def find(method: str, path: str) -> Route | None:
    route = ROUTES.get((method, path))
    if route is None:
        route = next((r for m, p, r in PREFIX_ROUTES if m == method and path.startswith(p)), None)
    return route
