"""Error routes: the session's error report (/errors/report and /errors/report.json)."""

from hmu.errors import get_error_report


def report(app, request):
    return get_error_report(app.root)
