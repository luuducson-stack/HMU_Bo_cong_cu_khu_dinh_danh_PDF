"""The long-running server must not keep MuPDF caches between open/export tasks."""

import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz

from benchmarks.benchmark_workflow import build_pdf
from hmu import system
from hmu.web.server import create_server


class ServerMemoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.server = create_server(self.tmp / 'jobs')
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.token = self.req('GET', '/state')[1]['token']

    def req(self, method, path, body=None, headers=None):
        headers = {'X-HMU-Token': getattr(self, 'token', ''), **(headers or {})}
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=300)
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def cycle(self, source, **extra):
        code, state = self.req('POST', '/open_path', {'path': str(source), 'study_id': 'SINGLE', **extra})
        self.assertEqual(code, 200, state)
        ident = {'job_id': state['review']['job_id'], 'revision': state['review']['revision']}
        code, state = self.req('POST', '/approve_all', ident)
        self.assertEqual(code, 200, state)
        ident = {'job_id': state['review']['job_id'], 'revision': state['review']['revision']}
        code, result = self.req('POST', '/export', {**ident, 'draft': True})
        self.assertEqual(code, 200, result)

    def test_run_task_shrinks_the_store_when_the_task_ends(self):
        app = self.server.app
        for async_mode, work, ok in (
            (False, lambda: {'ok': 1}, True),
            (False, lambda: 1 / 0, False),
            (True, lambda: {'ok': 1}, True),
            (True, lambda: 1 / 0, False),
        ):
            with self.subTest(async_mode=async_mode, ok=ok), patch.object(fitz.TOOLS, 'store_shrink') as shrink:
                app.lock.acquire()  # a route handler holds the lock when it calls run_task
                try:
                    if async_mode or ok:
                        app.run_task(async_mode, work)
                    else:
                        with self.assertRaises(ZeroDivisionError):
                            app.run_task(async_mode, work)
                finally:
                    app.lock.release()
                deadline = time.monotonic() + 10
                while app.progress['status'] == 'running' and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertEqual(app.progress['status'], 'done' if ok else 'error')
                deadline = time.monotonic() + 10
                while not shrink.called and time.monotonic() < deadline:
                    time.sleep(0.01)
                shrink.assert_called_with(100)

    def test_a_failing_shrink_does_not_change_the_task_outcome(self):
        app = self.server.app
        for ok, work in ((True, lambda: {'ok': 1}), (False, lambda: 1 / 0)):
            with self.subTest(ok=ok), patch.object(fitz.TOOLS, 'store_shrink', side_effect=RuntimeError('shrink')):
                app.lock.acquire()
                try:
                    if ok:
                        self.assertEqual(app.run_task(False, work).data, {'ok': 1})
                    else:
                        with self.assertRaises(ZeroDivisionError):  # the task's own error, not RuntimeError
                            app.run_task(False, work)
                finally:
                    app.lock.release()
                self.assertEqual(app.progress['status'], 'done' if ok else 'error')

    def test_open_and_export_shrink_the_store(self):
        source = self.tmp / 'native2.pdf'
        build_pdf(source, 2, 'native')
        with patch.object(fitz.TOOLS, 'store_shrink') as shrink:
            self.cycle(source)
        self.assertGreaterEqual(shrink.call_count, 2)  # one for the open, one for the export
        shrink.assert_called_with(100)

    @unittest.skipUnless(os.environ.get('HMU_PERF_TIMING') == '1', '20 open/approve/export cycles take about a minute')
    def test_rss_stable_over_cycles(self):
        source = self.tmp / 'native30.pdf'
        build_pdf(source, 30, 'native')
        rss = []
        for _ in range(20):
            self.cycle(source, force_reprepare=True)
            rss.append(system.tree_rss())
        self.assertLessEqual(rss[-1], rss[1] + 30 * 1024**2, [round(r / 1024**2) for r in rss])


if __name__ == '__main__':
    unittest.main()
