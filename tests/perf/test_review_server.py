"""Saving one review page reads and parses what it must once, writes review.json once, and stays fast."""

import http.client
import json
import os
import pathlib
import statistics
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from benchmarks.benchmark_workflow import build_pdf
from hmu.detect import pipeline
from hmu.web.http import Request
from hmu.web.routes import review
from hmu.web.server import create_server
from hmu.web.state import AppState, Conflict
from perf.counters import count_calls


def prepared_job(tmp, pages):
    source = Path(tmp) / f'src{pages}.pdf'
    build_pdf(source, pages, 'native')
    job = Path(tmp) / f'job{pages}'
    pipeline.prepare(source, job)
    return job


def page_body(data, n=1, **changes):
    page = data['pages'][n - 1]
    body = {
        'job_id': data['job_id'],
        'revision': data['revision'],
        'page': n,
        'reviewed': True,
        'manual_rects': [],
        'note': 'x',
        'selections': [{'id': q['id'], 'selected': q['selected']} for q in page['proposals']],
    }
    return {**body, **changes}


class SavePageCallCounts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.job = prepared_job(self.tmp, 3)
        self.app = AppState(self.tmp / 'root', self.job)
        self.data = self.app.read_review(self.job)  # validates the job once, as the first /state does

    def save(self, body, path='/save_page'):
        return review.save(self.app, Request('POST', path, {}, json.dumps(body).encode(), {}))

    def test_save_page_reads_review_once(self):
        reads, writes = [], []
        original_read, original_replace = pathlib.Path.read_text, pathlib.Path.replace

        def read_text(self, *args, **kwargs):
            reads.append(self.name)
            return original_read(self, *args, **kwargs)

        def replace(self, target):
            writes.append(Path(target).name)
            return original_replace(self, target)

        with (
            patch.object(pathlib.Path, 'read_text', read_text),
            patch.object(pathlib.Path, 'replace', replace),
            count_calls('json.loads') as loads,
        ):
            self.assertEqual(self.save(page_body(self.data))['revision'], self.data['revision'] + 1)
        self.assertEqual(reads.count('review.json'), 1)
        self.assertEqual(writes.count('review.json'), 1)
        # The posted body once, review.json once: nothing is parsed twice.
        self.assertEqual(loads['total'], 2)

    def test_refused_page_leaves_review_json_untouched(self):
        before = (self.job / 'review.json').read_bytes()
        bad = {1: page_body(self.data, note='ok'), 2: page_body(self.data, 2, manual_rects=[[0, 0, 5000, 5000]])}
        with self.assertRaises(ValueError):
            self.save(
                {'job_id': self.data['job_id'], 'revision': self.data['revision'], 'pages': list(bad.values())}, '/save'
            )
        self.assertEqual((self.job / 'review.json').read_bytes(), before)
        with self.assertRaises(ValueError):
            self.save(page_body(self.data, manual_rects=[[0, 0, 5000, 5000]]))
        self.assertEqual((self.job / 'review.json').read_bytes(), before)

    def test_stale_revision_is_refused_and_next_save_sees_the_latest_file(self):
        first = self.save(page_body(self.data, note='first'))
        with self.assertRaises(Conflict):
            self.save(page_body(self.data, note='stale'))  # still posts the old revision
        self.assertEqual(json.loads((self.job / 'review.json').read_text('utf-8'))['pages'][0]['note'], 'first')
        # Another process (the batch worker) rewrites review.json: the next request must see it.
        on_disk = json.loads((self.job / 'review.json').read_text('utf-8'))
        on_disk['pages'][1]['note'] = 'by worker'
        (self.job / 'review.json').write_text(json.dumps(on_disk), encoding='utf-8')
        self.save(page_body(on_disk, note='second', revision=first['revision']))
        final = json.loads((self.job / 'review.json').read_text('utf-8'))
        self.assertEqual([p['note'] for p in final['pages'][:2]], ['second', 'by worker'])


@unittest.skipUnless(os.environ.get('HMU_PERF_TIMING') == '1', 'timing bound: run alone with HMU_PERF_TIMING=1')
class SavePageLatency(unittest.TestCase):
    def median_save_ms(self, pages):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        job = prepared_job(tmp.name, pages)
        server = create_server(Path(tmp.name) / 'root', job)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def call(method, path, body=None):
            conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=30)
            conn.request(
                method, path, body=json.dumps(body) if body is not None else None, headers={'X-HMU-Token': token}
            )
            started = time.perf_counter()
            data = json.loads(conn.getresponse().read())
            conn.close()
            return (time.perf_counter() - started) * 1000, data

        token = ''
        token = call('GET', '/state')[1]['token']
        current = call('GET', '/state')[1]['review']
        times = []
        for i in range(21):
            ms, reply = call('POST', '/save_page', page_body(current, 1 + i % 3))
            current['revision'] = reply['revision']
            times.append(ms)
        return statistics.median(times[1:])

    def test_save_page_latency(self):
        ms150 = self.median_save_ms(150)
        self.assertLessEqual(ms150, 30, f'150 pages: {ms150:.1f} ms')
        ms600 = self.median_save_ms(600)
        self.assertLessEqual(ms600, 4 * ms150, f'600 pages {ms600:.1f} ms vs 150 pages {ms150:.1f} ms')


if __name__ == '__main__':
    unittest.main()
