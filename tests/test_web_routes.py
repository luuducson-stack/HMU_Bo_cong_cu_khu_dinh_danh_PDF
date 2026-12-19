"""The web layer: one route table lists every endpoint, and the server serves the tool folder's page."""

import http.client
import tempfile
import threading
import unittest
from pathlib import Path

from hmu import REPO_ROOT
from hmu.web.routes import PREFIX_ROUTES, ROUTES
from hmu.web.server import create_server

GET = {'/', '/favicon.ico', '/ui/review.js', '/ui/review.css', '/batch/workspace_issues', '/batch/issue_crop',
       '/progress', '/errors/report', '/errors/report.json', '/state', '/workspace/state', '/workspace/open_explorer',
       '/batch/status', '/batch/qc', '/batch/pdf', '/batch/preview', '/update/status', '/case/approval_summary',
       '/audit', '/download'}  # fmt: skip
POST = {'/pick_folder', '/session/save', '/workspace/init', '/workspace/open_explorer', '/update/check',
        '/update/apply', '/update/rollback', '/upload', '/open_path', '/export', '/export_folder', '/select_file',
        '/save', '/save_page', '/approve_all', '/case/approve', '/batch/enqueue', '/batch/scan_root', '/batch/pause',
        '/batch/resume', '/batch/delete', '/batch/release_folder', '/batch/retry', '/batch/approve_workspace',
        '/batch/open_job', '/batch/cancel', '/batch/reprocess', '/batch/resolve_finding', '/batch/release'}  # fmt: skip


class RouteTableTests(unittest.TestCase):
    def test_routes_table_lists_exactly_the_current_endpoints(self):
        self.assertEqual(set(ROUTES), {('GET', p) for p in GET} | {('POST', p) for p in POST})
        self.assertEqual([(m, p) for m, p, _ in PREFIX_ROUTES], [('GET', '/page/')])

    def test_only_static_pages_and_workspace_reads_skip_the_lock(self):
        self.assertEqual(
            {k for k, r in ROUTES.items() if not r.locked},
            {
                ('GET', p)
                for p in (
                    '/',
                    '/favicon.ico',
                    '/ui/review.js',
                    '/ui/review.css',
                    '/batch/workspace_issues',
                    '/batch/issue_crop',
                )
            },
        )

    def test_job_routes_need_the_open_job(self):
        self.assertEqual(
            {p for (m, p), r in ROUTES.items() if r.needs_job} | {p for _, p, r in PREFIX_ROUTES if r.needs_job},
            {'/case/approval_summary', '/audit', '/page/', '/download'},
        )


class ToolFolderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.server = create_server(Path(tmp.name) / 'jobs')
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def test_page_and_updates_use_the_tool_folder(self):
        self.assertEqual(self.server.repo_dir, REPO_ROOT)
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=30)
        try:
            conn.request('GET', '/')
            response = conn.getresponse()
            body = response.read()
        finally:
            conn.close()
        self.assertEqual(response.status, 200)
        self.assertEqual(body, (REPO_ROOT / 'review.html').read_bytes())


if __name__ == '__main__':
    unittest.main()
