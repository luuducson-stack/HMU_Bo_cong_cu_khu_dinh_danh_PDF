import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import fitz

import app
import batch
import engine
from delivery import init_desktop_workspace
from test_queue_qc_improvements import Fixture, make_pdf

SECRET_FINDINGS = [dict(id='f1', page=1, kind='PATIENT_NAME', text='SECRET NAME', rects=[[30, 40, 200, 55]], reason='visible_output_candidate')]


class WorkspaceFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.ws = init_desktop_workspace('WS', internal_root=self.db.parent.parent, desktop_base=self.root)
        self.data_root = Path(self.ws['data_root'])
        self.folder = self.data_root / '9900000001_NGUYEN_VAN_A'
        self.ids = {}
        for name in ('a', 'b'):
            self.ids[name] = self.add_processed(make_pdf(self.folder / f'{name}.pdf', f'Phieu so {name}'))
        self.ids['c'] = batch.enqueue(self.db, [make_pdf(self.folder / 'c.pdf', 'Phieu so c')])[0]
        self.block(self.ids['b'])

    def add_processed(self, source):
        ident, row = self.enqueue_and_claim(source)
        batch.finish_worker(self.db, ident, self.process(row))
        return ident

    def review_dir(self, ident):
        return Path(batch.get_job(self.db, ident)['job_dir']) / 'review'

    def block(self, ident, findings=SECRET_FINDINGS, **extra):
        path = self.review_dir(ident) / 'output_verification_private.json'
        qc = json.loads(path.read_text(encoding='utf8'))
        qc.update(findings=findings, unreadable_pages=[], status='NEEDS_REVIEW', **extra)
        engine.save_json(path, qc)

    def entry(self, ident):
        return next(f for f in batch.workspace_issues(self.db, self.data_root)['files'] if f['id'] == ident)


class WorkspaceIssuesTests(WorkspaceFixture):
    def test_blocked_first_no_text_running_counted(self):
        info = batch.workspace_issues(self.db, self.data_root)
        self.assertEqual(info['files'][0]['id'], self.ids['b'])
        self.assertEqual(info['files'][0]['issues'], [dict(id='f1', page=1, kind='PATIENT_NAME', reason='visible_output_candidate')])
        self.assertEqual((info['counts']['BLOCKED'], info['counts']['RUNNING'], info['counts']['READY_TO_APPROVE']), (1, 1, 1))
        self.assertNotIn('SECRET', json.dumps(info, ensure_ascii=False))

    def test_digest_changes_when_a_warning_is_resolved(self):
        before = batch.workspace_issues(self.db, self.data_root)['digest']
        rev = engine.approve_all_pages(self.review_dir(self.ids['b']))['revision']
        batch.resolve_finding(self.db, self.ids['b'], expected_revision=rev, finding_id='f1', reason='Đã xem vùng', reviewer='BS A')
        self.assertNotEqual(batch.workspace_issues(self.db, self.data_root)['digest'], before)
        self.assertEqual(self.entry(self.ids['b'])['category'], 'READY_TO_APPROVE')

    def test_digest_changes_when_the_exported_pdf_is_replaced(self):
        before = batch.workspace_issues(self.db, self.data_root)
        category = self.entry(self.ids['a'])['category']
        pdf = Path(batch.get_job(self.db, self.ids['a'])['result']['output'])
        pdf.write_bytes(pdf.read_bytes() + b'\n% re-exported')
        path = self.review_dir(self.ids['a']) / 'output_verification_private.json'
        qc = json.loads(path.read_text(encoding='utf8'))
        qc['pdf_sha256'] = batch._sha(pdf)
        engine.save_json(path, qc)
        self.assertEqual(self.entry(self.ids['a'])['category'], category)
        self.assertNotEqual(batch.workspace_issues(self.db, self.data_root)['digest'], before['digest'])

    def test_pymupdf_is_only_opened_under_the_lock(self):
        held, real = [], fitz.open

        def spy(*args, **kwargs):
            held.append(batch._FITZ_LOCK.locked())
            return real(*args, **kwargs)

        with patch('fitz.open', spy):
            batch.workspace_issues(self.db, self.data_root)
            batch.issue_crop_png(self.db, self.ids['b'], 'f1')
        self.assertTrue(held)
        self.assertTrue(all(held))

    def test_issue_crop_without_review_output_is_refused(self):
        (self.review_dir(self.ids['a']) / 'output_verification_private.json').unlink()
        for ident in (self.ids['c'], self.ids['a']):  # still queued; QC report gone
            with self.assertRaisesRegex(ValueError, 'File này chưa có bản xử lý để xem vùng'):
                batch.issue_crop_png(self.db, ident, 'f1')

    def test_patterns_group_same_kind_and_reason(self):
        self.block(self.ids['a'])
        self.assertEqual(batch.workspace_issues(self.db, self.data_root)['patterns'], [dict(kind='PATIENT_NAME', reason='visible_output_candidate', files=2)])

    def test_rows_outside_data_root_are_ignored(self):
        batch.enqueue(self.db, [make_pdf(self.root / 'other' / 'x.pdf')])
        self.assertEqual(len(batch.workspace_issues(self.db, self.data_root)['files']), 3)

    def test_unreadable_job_and_incomplete_qc_are_not_exportable(self):
        (self.review_dir(self.ids['a']) / 'output_verification_private.json').unlink()
        self.block(self.ids['b'], findings=[], structural_ok=False)
        for ident in (self.ids['a'], self.ids['b']):
            self.assertEqual(self.entry(ident)['category'], 'NOT_EXPORTABLE')
            self.assertTrue(self.entry(ident)['reason'])

    def test_rotated_page_needs_eye_and_crop_shows_the_box(self):
        batch.cancel_job(self.db, self.ids['c'])  # claim_next is FIFO
        source = make_pdf(self.folder / 'r.pdf', 'Phieu xoay')
        with fitz.open(source) as doc:
            doc[0].set_rotation(90)
            doc.saveIncr()
        ident = self.add_processed(source)
        self.block(ident, findings=[])
        self.assertEqual((self.entry(ident)['category'], self.entry(ident)['scan_pages']), ('NEEDS_EYE', [1]))
        self.block(ident)
        pix = fitz.Pixmap(batch.issue_crop_png(self.db, ident, 'f1'))
        red = [(x, y) for y in range(pix.height) for x in range(pix.width)
               if pix.pixel(x, y)[0] > 200 and pix.pixel(x, y)[1] < 100]
        self.assertTrue(red)
        # The 170x15 pt box stays wide in display coordinates; an underotated draw would stand upright.
        self.assertGreater(max(x for x, _ in red) - min(x for x, _ in red), 4 * (max(y for _, y in red) - min(y for _, y in red)))

    def test_issue_crop_is_png_and_leaves_the_working_pdf_alone(self):
        work = self.review_dir(self.ids['b']) / 'working_private.pdf'
        before = work.read_bytes()
        self.assertTrue(batch.issue_crop_png(self.db, self.ids['b'], 'f1').startswith(b'\x89PNG'))
        self.assertEqual(work.read_bytes(), before)

    def test_issue_crop_without_region_is_refused(self):
        self.block(self.ids['b'], findings=[{**SECRET_FINDINGS[0], 'rects': []}])
        with self.assertRaisesRegex(ValueError, 'không có vùng'):
            batch.issue_crop_png(self.db, self.ids['b'], 'f1')


class WorkspaceHttpTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        server = app.create_server(self.root / 'jobs', None, 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def get(self, path):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        self.addCleanup(connection.close)
        connection.request('GET', path)
        response = connection.getresponse()
        return response.status, response.getheader('Content-Type'), response.read()

    def test_endpoints_without_workspace_return_400(self):
        status, _, body = self.get('/batch/workspace_issues')
        self.assertEqual(status, 400)
        self.assertIn('Chưa khởi tạo workspace', json.loads(body)['error'])

    def test_issues_and_crop_routes(self):
        init_desktop_workspace('WS', internal_root=self.root / 'jobs', desktop_base=self.root)
        status, _, body = self.get('/batch/workspace_issues')
        self.assertEqual((status, json.loads(body)['files']), (200, []))
        with patch('batch.issue_crop_png', return_value=b'\x89PNG') as crop:
            self.assertEqual(self.get('/batch/issue_crop?queue_id=q&finding_id=unreadable%3A1'), (200, 'image/png', b'\x89PNG'))
        self.assertEqual(crop.call_args.args[1:], ('q', 'unreadable:1'))
        status, ctype, body = self.get('/batch/issue_crop?queue_id=bad&finding_id=f1')
        self.assertEqual((status, ctype), (400, 'application/json'))


if __name__ == '__main__':
    unittest.main()
