"""Case routes: approval summary and one-step approval of the open case folder."""

from hmu import case_approval
from hmu.web.routes.review import checked_job, guard
from hmu.web.state import Conflict


def approval_summary(app, request):
    if app.active_queue_id or not app.case_root:
        raise ValueError('Chỉ dùng cho ca thư mục đang mở (không phải hàng đợi)')
    if app.progress['status'] == 'running':
        raise Conflict('Đang xử lý tác vụ; đợi hoàn tất trước khi duyệt cả ca')
    return case_approval.case_summary(app.case_root)


def approve(app, request):
    guard(app)
    checked_job(app, request)
    req = request.json()
    captured_case = app.case_root
    if app.active_queue_id:
        raise ValueError('File hàng đợi: dùng "Duyệt workspace" trong Hàng đợi')
    if not captured_case:
        raise ValueError('Chỉ dùng cho ca thư mục đang mở')
    result = case_approval.approve_case(
        captured_case,
        reviewer=req.get('reviewer'),
        consent=req.get('consent'),
        digest=req.get('digest'),
    )
    app.save_session()
    return {**result, **app.state()}
