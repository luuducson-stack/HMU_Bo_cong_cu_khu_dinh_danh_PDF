import unittest, tempfile, json, threading, http.client
from pathlib import Path
from unittest.mock import patch
import fitz
import app
from hmu import batch
from hmu import case_approval

URL = '/case/approval_summary?job_id='


class CaseApprovalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.server = app.create_server(self.root / 'jobs', None, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.token = self.req('GET', '/state')[1]['token']

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def req(self, method, path, body=None, headers=None):
        h = {'X-HMU-Token': getattr(self, 'token', '')}
        h.update(headers or {})
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        c = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=30)
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        raw = r.read()
        code = r.status
        ctype = r.getheader('Content-Type', '')
        c.close()
        return code, json.loads(raw) if 'json' in ctype else raw

    def pdf(self):
        d = fitz.open()
        p = d.new_page(width=500, height=300)
        p.insert_text((30, 50), 'Ho ten: Nguyen Van An')
        b = d.tobytes()
        d.close()
        return b

    def ident(self, d):
        return {'job_id': d['job_id'], 'revision': d['revision']}

    def open_local_case(self):
        case = self.root / 'local_case'
        case.mkdir()
        for i in range(2):
            (case / f'private_name_{i}.pdf').write_bytes(self.pdf())
        code, state = self.req('POST', '/open_path', {'path': str(case), 'study_id': 'LOCAL'})
        self.assertEqual(code, 200, state)
        return case, state

    def summary(self, state):
        code, s = self.req('GET', URL + state['review']['job_id'])
        self.assertEqual(code, 200, s)
        return s

    def approve(self, state, summary, **over):
        body = {**self.ident(state['review']), 'reviewer': 'BS A', 'consent': True, 'digest': summary['digest'], **over}
        return self.req('POST', '/case/approve', body)

    def test_summary_lists_ready_files_without_proposal_text(self):
        _, state = self.open_local_case()
        s = self.summary(state)
        self.assertEqual(s['counts'], {'READY_TO_APPROVE': 2, 'NEEDS_EYE': 0, 'APPROVED': 0})
        self.assertEqual(len(s['digest']), 64)
        self.assertEqual(len(s['files']), 2)
        self.assertEqual([f['category'] for f in s['files']], ['READY_TO_APPROVE'] * 2)
        self.assertTrue(all(f['unreviewed'] == f['pages'] == 1 and f['scan_pages'] == [] for f in s['files']))
        self.assertNotIn('Nguyen Van An', json.dumps(s))
        self.assertNotIn('proposals', json.dumps(s))
        self.assertEqual(self.summary(state)['digest'], s['digest'])

    def test_missing_consent_or_short_reviewer_is_refused_and_approves_nothing(self):
        _, state = self.open_local_case()
        s = self.summary(state)
        for over in (
            {'consent': False},
            {'consent': 'yes'},
            {'reviewer': 'A'},
            {'reviewer': '   '},
            {'reviewer': None},
        ):
            code, r = self.approve(state, s, **over)
            self.assertEqual(code, 400, (over, r))
            self.assertIn('đồng ý', r['error'])
        self.assertEqual(self.summary(state)['counts']['READY_TO_APPROVE'], 2)

    def test_wrong_digest_is_refused(self):
        _, state = self.open_local_case()
        s = self.summary(state)
        code, r = self.approve(state, s, digest='0' * 64)
        self.assertEqual(code, 400, r)
        self.assertIn('đã thay đổi', r['error'])
        self.assertEqual(self.summary(state)['counts']['READY_TO_APPROVE'], 2)

    def test_approve_whole_case_then_export_both_files(self):
        _, state = self.open_local_case()
        s = self.summary(state)
        rev = state['review']['revision']
        code, r = self.approve(state, s)
        self.assertEqual(code, 200, r)
        self.assertEqual((r['approved'], r['already'], r['skipped'], r['scan_skipped']), (2, 0, [], []))
        self.assertGreater(r['review']['revision'], rev)
        self.assertTrue(all(f['reviewed'] == f['pages'] for f in r['files']))
        after = self.summary(r)
        self.assertEqual(after['counts'], {'READY_TO_APPROVE': 0, 'NEEDS_EYE': 0, 'APPROVED': 2})
        # the new state is accepted by the next save: no 409
        code, res = self.req(
            'POST', '/export_folder', {**self.ident(r['review']), 'destination': str(self.root / 'out')}
        )
        self.assertEqual(code, 200, res)
        self.assertEqual(res['count'], 2)
        self.assertEqual(res['pending'], [])
        self.assertEqual(len(list(Path(res['directory']).glob('*.pdf'))), 2)
        # nothing left: a second approval has nothing to do
        code, r2 = self.approve(r, after)
        self.assertEqual(code, 400, r2)
        self.assertIn('Không có file nào', r2['error'])

    def test_scan_file_is_skipped_and_scan_only_case_is_refused(self):
        _, state = self.open_local_case()
        names = [f['name'] for f in state['files']]
        seen = []  # a first summary call records the job order

        def record(job, review):
            seen.append(Path(job))
            return []

        with patch.object(case_approval, '_scan_pages', side_effect=record):
            self.summary(state)
        self.assertEqual(len(seen), 2)

        def only_second(job, review):
            return [1] if Path(job) == seen[1] else []

        with patch.object(case_approval, '_scan_pages', side_effect=only_second):
            s = self.summary(state)
            self.assertEqual(s['counts'], {'READY_TO_APPROVE': 1, 'NEEDS_EYE': 1, 'APPROVED': 0})
            self.assertEqual([f['scan_pages'] for f in s['files']], [[], [1]])
            code, r = self.approve(state, s)
            self.assertEqual(code, 200, r)
            self.assertEqual(r['approved'], 1)
            self.assertEqual([x['source_name'] for x in r['scan_skipped']], [names[1]])
            self.assertEqual(r['scan_skipped'][0]['reason'], batch.SCAN_PAGES_REASON)
            self.assertEqual([f['reviewed'] for f in r['files']], [1, 0])
            again = self.summary(r)
            self.assertEqual(again['counts'], {'READY_TO_APPROVE': 0, 'NEEDS_EYE': 1, 'APPROVED': 1})
            code, r2 = self.approve(r, again)
            self.assertEqual(code, 400, r2)
            self.assertEqual(r2['error'], batch.SCAN_PAGES_REASON)

    def test_unreadable_file_goes_to_skipped_not_aborted(self):
        _, state = self.open_local_case()
        s = self.summary(state)
        real = case_approval.store.approve_all_pages
        calls = []

        def flaky(job):
            calls.append(job)
            if len(calls) == 1:
                raise ValueError('hỏng')
            return real(job)

        with patch.object(case_approval.store, 'approve_all_pages', side_effect=flaky):
            code, r = self.approve(state, s)
        self.assertEqual(code, 200, r)
        self.assertEqual(r['approved'], 1)
        self.assertEqual(len(r['skipped']), 1)
        self.assertEqual(set(r['skipped'][0]), {'index', 'source_name', 'reason'})

    def test_single_pdf_and_queue_file_are_refused(self):
        code, r = self.req('POST', '/upload', self.pdf(), {'X-Original-Filename': 'one.pdf'})
        self.assertEqual(code, 200, r)
        d = r['review']
        code, r = self.req('GET', URL + d['job_id'])
        self.assertEqual(code, 400, r)
        code, r = self.req(
            'POST', '/case/approve', {**self.ident(d), 'reviewer': 'BS A', 'consent': True, 'digest': 'x'}
        )
        self.assertEqual(code, 400, r)
        from hmu.batch import worker as batch_worker

        source = self.root / 'q.pdf'
        with fitz.open() as doc:
            doc.new_page(width=300, height=250).insert_text((20, 50), 'Clinical stable')
            doc.save(source)
        db = self.root / 'jobs' / 'batch' / 'queue.sqlite3'
        ident = batch.enqueue(db, [source])[0]
        row = batch.claim_next(db)
        with patch('hmu.qc.ocr_pdf_pages', return_value={1: ('Clinical stable', [])}):
            result = batch_worker.process_job(row, ocr_workers=1, render_workers=1)
        batch.set_stage_result(db, ident, expected_state='PREPARING', result=result)
        code, state = self.req('POST', '/batch/open_job', {'queue_id': ident})
        self.assertEqual(code, 200, state)
        d = state['review']
        code, r = self.req('GET', URL + d['job_id'])
        self.assertEqual(code, 400, r)
        self.assertIn('hàng đợi', r['error'])
        code, r = self.req(
            'POST', '/case/approve', {**self.ident(d), 'reviewer': 'BS A', 'consent': True, 'digest': 'x'}
        )
        self.assertEqual(code, 400, r)
        self.assertIn('hàng đợi', r['error'])

    def test_sub_job_escaping_the_case_is_refused(self):
        case, state = self.open_local_case()
        manifests = list((self.root / 'jobs').rglob('case_manifest.json'))
        self.assertEqual(len(manifests), 1)
        m = json.loads(manifests[0].read_text(encoding='utf-8'))
        m['files'][1]['sub_job'] = '../x'
        manifests[0].write_text(json.dumps(m), encoding='utf-8')
        code, r = self.req('GET', URL + state['review']['job_id'])
        self.assertEqual(code, 400, r)
        self.assertIn('không hợp lệ', r['error'])
        m['files'][1]['sub_job'] = '.'
        manifests[0].write_text(json.dumps(m), encoding='utf-8')
        code, r = self.req('GET', URL + state['review']['job_id'])
        self.assertEqual(code, 400, r)
        with self.assertRaises(ValueError):
            case_approval.approve_case(manifests[0].parent, reviewer='BS A', consent=True, digest='x')


if __name__ == '__main__':
    unittest.main()
