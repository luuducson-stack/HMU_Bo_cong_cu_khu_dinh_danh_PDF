"""Update routes: current version, check GitHub, apply or roll back a release, then restart (exit code 42)."""

import threading

from hmu import updater
from hmu.web.http import Reply
from hmu.web.state import Conflict


def status(app, request):
    return {'current': updater.current_version(app.root)}


def check(app, request):
    try:
        with app.unlocked():  # network call: do not stall other requests while GitHub is slow or offline
            check_res = updater.check_for_updates(app.root)
    except updater.UpdateError as exc:
        return Reply(400, {'error': str(exc)})
    return check_res


def apply_or_rollback(app, request):
    """/update/apply and /update/rollback."""
    coord = app.batch_status().get('coordinator', {})
    if app.progress['status'] == 'running' or coord.get('active', 0) > 0:
        raise Conflict(
            'Đang xử lý tài liệu hoặc hàng đợi. Vui lòng đợi hoàn tất hoặc tạm dừng trước khi đổi phiên bản.'
        )
    app.save_session()
    req = request.json()
    repo, root = app.repo_dir, app.root
    opts = dict(run_pip=bool(req.get('run_pip', True)), run_smoke_test=bool(req.get('run_smoke_test', True)))
    try:
        res = (
            updater.apply_update(repo, root, **opts)
            if request.path == '/update/apply'
            else updater.rollback(repo, root, **opts)
        )
    except updater.UpdateError as exc:
        return Reply(400, {'error': str(exc)})
    restart = bool(req.get('restart', True)) and res['status'] != 'noop'
    if restart:
        app.server.restart_requested = True
        threading.Timer(0.25, app.server.shutdown).start()
    return {'result': res, 'restarting': restart}
