"""Workspace mode only takes and exports what Data_Deidentified does not hold yet (synthetic PDFs only)."""

import hashlib
import http.client
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unicodedata
import unittest
from unittest.mock import patch

import app
from hmu import batch
from hmu.batch import worker as batch_worker
from hmu import delivery
from hmu.jobs import store
from hmu.delivery import deid_key, index_deidentified, init_desktop_workspace, plan_root_sources
from test_queue_qc_improvements import Fixture, make_pdf


def touch(path, data=b'%PDF-1.4 fake'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_junction(link, target):
    result = subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], capture_output=True)
    if result.returncode != 0:
        raise unittest.SkipTest('cannot create a junction here')


class DeidIndexTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.dd = self.root / 'Data_Deidentified'

    def test_key_ignores_unicode_form_case_and_separator(self):
        nfc = 'BN01_Nguyễn Văn Ân/Phiếu/A.PDF'
        nfd = unicodedata.normalize('NFD', nfc).replace('/', '\\').lower()
        self.assertNotEqual(nfc, nfd)
        self.assertEqual(deid_key(nfc), deid_key(nfd))
        self.assertNotEqual(deid_key('Nguyen'), deid_key('Nguyễn'))

    def test_missing_destination_gives_empty_sets(self):
        self.assertEqual(index_deidentified(self.dd), {'folders': set(), 'files': set()})

    def test_counts_nested_pdfs_and_skips_json_and_pending_folders(self):
        touch(self.dd / 'BN_01' / 'a.pdf')
        touch(self.dd / 'BN_01' / 'Phiếu' / 'b.PDF')
        touch(self.dd / 'BN_01' / 'manifest.json', b'{}')
        touch(self.dd / 'BN_02' / 'qc.json', b'{}')
        touch(self.dd / 'BN_01_Copy1' / 'a.pdf')
        touch(self.dd / '.pending_x' / 'c.pdf')
        touch(self.dd / 'loose.pdf')
        idx = index_deidentified(self.dd)
        self.assertEqual(
            idx['files'], {deid_key(k) for k in ('BN_01/a.pdf', 'BN_01/Phiếu/b.PDF', 'BN_01_Copy1/a.pdf', 'loose.pdf')}
        )
        self.assertEqual(idx['folders'], {deid_key(k) for k in ('BN_01', 'BN_01/Phiếu', 'BN_02', 'BN_01_Copy1')})

    @unittest.skipUnless(os.name == 'nt', 'junctions are a Windows feature')
    def test_junction_is_not_followed(self):
        outside = touch(self.root / 'outside' / 'secret.pdf').parent
        self.dd.mkdir()
        make_junction(self.dd / 'Jn', outside)
        idx = index_deidentified(self.dd)
        self.assertEqual(idx['files'], set())
        self.assertNotIn('jn', idx['folders'])


class PlanRootSourcesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.data_root = self.root / 'Data_Root'
        self.dd = self.root / 'Data_Deidentified'
        self.data_root.mkdir()
        self.dd.mkdir()

    def src(self, rel):
        return touch(self.data_root / rel)

    def plan(self):
        return plan_root_sources(self.data_root, self.dd, batch.discover_sources(self.data_root))

    def by_name(self, plan):
        return {f['name']: f for f in plan['folders']}

    def test_five_statuses_and_counts(self):
        self.src('NEW_1/a.pdf')
        self.src('EMPTY_1/a.pdf')
        (self.dd / 'EMPTY_1').mkdir()
        self.src('EMPTY_2/a.pdf')
        touch(self.dd / 'EMPTY_2' / 'manifest.json', b'{}')
        self.src('PART/a.pdf')
        self.src('PART/b.pdf')
        touch(self.dd / 'PART' / 'a.pdf')
        self.src('DONE/a.pdf')
        touch(self.dd / 'DONE' / 'a.pdf')
        (self.data_root / 'NO_PDF').mkdir()
        touch(self.data_root / 'NO_PDF' / 'ghi_chu.txt', b'x')
        plan = self.plan()
        status = {f['name']: f['status'] for f in plan['folders']}
        self.assertEqual(
            status,
            {
                'DONE': 'DONE',
                'EMPTY_1': 'EMPTY_TARGET',
                'EMPTY_2': 'EMPTY_TARGET',
                'NEW_1': 'NEW',
                'NO_PDF': 'NO_PDF',
                'PART': 'PARTIAL',
            },
        )
        self.assertEqual([f['name'] for f in plan['folders']], sorted(status))
        part = self.by_name(plan)['PART']
        self.assertEqual((part['total'], part['existing'], part['missing']), (2, 1, 1))
        self.assertEqual(
            plan['counts'],
            dict(NEW=1, EMPTY_TARGET=2, PARTIAL=1, DONE=1, NO_PDF=1, new_files=4, existing_files=2, total_files=6),
        )
        self.assertEqual(
            sorted(p.relative_to(self.data_root).as_posix() for p in plan['new_sources']),
            ['EMPTY_1/a.pdf', 'EMPTY_2/a.pdf', 'NEW_1/a.pdf', 'PART/b.pdf'],
        )
        self.assertEqual(plan['data_root'], str(self.data_root))
        self.assertEqual(plan['data_deidentified'], str(self.dd))

    def test_nfd_and_lowercase_destination_count_as_existing(self):
        self.src('BN01_Nguyễn Văn An/a.pdf')
        self.src('BN02_Trần Thị Bình/a.pdf')
        touch(self.dd / unicodedata.normalize('NFD', 'BN01_Nguyễn Văn An') / 'a.pdf')
        touch(self.dd / 'bn02_trần thị bình' / 'A.PDF')
        plan = self.plan()
        self.assertEqual(plan['counts']['DONE'], 2)
        self.assertEqual(plan['new_sources'], [])

    def test_a_different_spelling_is_a_different_patient(self):
        self.src('BN01_Nguyễn/a.pdf')
        touch(self.dd / 'BN01_Nguyen' / 'a.pdf')
        plan = self.plan()
        self.assertEqual(plan['folders'][0]['status'], 'NEW')

    def test_copy_folder_never_stands_in_for_the_original(self):
        self.src('BN/a.pdf')
        touch(self.dd / 'BN_Copy1' / 'a.pdf')
        self.assertEqual(self.plan()['folders'][0]['status'], 'NEW')

    def test_sub_folder_files_are_keyed_by_their_full_relative_path(self):
        self.src('BN/Phieu/a.pdf')
        self.src('BN/a.pdf')
        touch(self.dd / 'BN' / 'Phieu' / 'a.pdf')
        folder = self.plan()['folders'][0]
        self.assertEqual(
            (folder['status'], folder['total'], folder['existing'], folder['missing']), ('PARTIAL', 2, 1, 1)
        )

    def test_destination_folder_with_other_pdfs_is_partial_not_new(self):
        self.src('BN/a.pdf')
        touch(self.dd / 'BN' / 'khac.pdf')
        folder = self.plan()['folders'][0]
        self.assertEqual((folder['status'], folder['existing'], folder['missing']), ('PARTIAL', 0, 1))

    def test_loose_pdf_in_data_root_goes_to_the_root_of_the_destination(self):
        self.src('le.pdf')
        folder = self.plan()['folders'][0]
        self.assertEqual((folder['name'], folder['status']), ('', 'NEW'))
        touch(self.dd / 'le.pdf')
        self.assertEqual(self.plan()['folders'][0]['status'], 'DONE')

    def test_sources_outside_data_root_are_ignored(self):
        outside = touch(self.root / 'outside' / 'x.pdf')
        plan = plan_root_sources(self.data_root, self.dd, [outside])
        self.assertEqual((plan['folders'], plan['new_sources'], plan['counts']['total_files']), ([], [], 0))

    def test_empty_data_root(self):
        plan = self.plan()
        self.assertEqual((plan['folders'], plan['counts']['total_files'], plan['counts']['new_files']), ([], 0, 0))

    def test_hidden_and_junction_folders_are_not_listed_as_without_pdf(self):
        (self.data_root / '.git').mkdir()
        (self.data_root / 'Thu muc rong').mkdir()
        if os.name == 'nt':
            outside = self.root / 'outside'
            outside.mkdir()
            make_junction(self.data_root / 'Jn', outside)
        self.assertEqual([(f['name'], f['status']) for f in self.plan()['folders']], [('Thu muc rong', 'NO_PDF')])


class ReleaseFixture(Fixture):
    """Data_Root with BN_01/{a,b}.pdf and BN_02/a.pdf, every file processed and fully reviewed."""

    def setUp(self):
        super().setUp()
        self.data_root = self.root / 'Data_Root'
        self.dd = self.root / 'Data_Deidentified'
        self.ids = {}
        for folder, name in (('BN_01', 'a.pdf'), ('BN_01', 'b.pdf'), ('BN_02', 'a.pdf')):
            self.ids[f'{folder}/{name}'] = self.add(folder, name)

    def add(self, folder, name, text=None):
        source = make_pdf(self.data_root / folder / name, text or f'Phieu {folder} {name}')
        pre = delivery.preclone_patient_folders([source], self.dd, data_root=self.data_root)
        ident = batch.enqueue(self.db, [source], target_folders=pre['mappings'])[0]
        row = batch.claim_next(self.db)
        batch.finish_worker(self.db, ident, self.process(row))
        store.approve_all_pages(Path(row['job_dir']) / 'review')
        return ident

    def release(self, **kw):
        return batch.release_folder(self.db, [str(self.data_root)], self.dd, **kw)

    def manifest(self, folder):
        return json.loads((self.dd / folder / 'manifest.json').read_text(encoding='utf8'))['files']

    def qc(self, folder):
        return json.loads((self.dd / folder / 'qc.json').read_text(encoding='utf8'))['files']

    def copies(self):
        return sorted(p.name for p in self.dd.iterdir() if '_Copy' in p.name)


class ReleaseSkipExistingTests(ReleaseFixture):
    def test_first_release_into_the_cloned_empty_folders_exports_everything(self):
        res = self.release(skip_existing=True)
        self.assertEqual((len(res['exported']), res['pending'], res['already']), (3, [], []))
        self.assertEqual(sorted(f['file'] for f in self.manifest('BN_01')), ['a.pdf', 'b.pdf'])
        self.assertEqual(len(self.qc('BN_01')), 2)
        self.assertEqual(self.copies(), [])

    def test_second_release_exports_nothing_and_makes_no_copy(self):
        self.release(skip_existing=True)
        res = self.release(skip_existing=True)
        self.assertEqual((res['exported'], res['pending'], res['directory'], res['comparisons']), ([], [], None, []))
        self.assertEqual(len(res['already']), 3)
        self.assertEqual({a['id'] for a in res['already']}, set(self.ids.values()))
        self.assertTrue(all(a['stale'] is False for a in res['already']))
        self.assertEqual(
            Path(next(a for a in res['already'] if a['id'] == self.ids['BN_02/a.pdf'])['target']),
            self.dd / 'BN_02' / 'a.pdf',
        )
        # The UI lists "BN_02/a.pdf", not just "a.pdf": the same file name exists in every patient folder.
        self.assertEqual(
            sorted(a['rel'] for a in res['already']), sorted(['BN_01/a.pdf', 'BN_01/b.pdf', 'BN_02/a.pdf'])
        )
        self.assertEqual(self.copies(), [])

    def test_a_deleted_file_is_written_back_beside_its_untouched_neighbour(self):
        self.release(skip_existing=True)
        kept = sha(self.dd / 'BN_01' / 'a.pdf')
        (self.dd / 'BN_01' / 'b.pdf').unlink()
        res = self.release(skip_existing=True)
        self.assertEqual([e['id'] for e in res['exported']], [self.ids['BN_01/b.pdf']])
        self.assertEqual(len(res['already']), 2)
        self.assertEqual(self.copies(), [])
        self.assertEqual(sha(self.dd / 'BN_01' / 'a.pdf'), kept)
        manifest = {f['file']: f for f in self.manifest('BN_01')}
        self.assertEqual(sorted(manifest), ['a.pdf', 'b.pdf'])
        self.assertEqual(manifest['a.pdf']['output_hash'], kept)
        self.assertEqual(manifest['b.pdf']['output_hash'], sha(self.dd / 'BN_01' / 'b.pdf'))
        self.assertEqual(len(self.qc('BN_01')), 2, 'the stale qc entry of the rewritten file is replaced, not doubled')
        self.assertFalse(list(self.dd.glob('.pending_*')))

    def test_a_folder_holding_only_a_manifest_is_filled_again(self):
        self.release(skip_existing=True)
        (self.dd / 'BN_02' / 'a.pdf').unlink()
        res = self.release(skip_existing=True)
        self.assertEqual([e['id'] for e in res['exported']], [self.ids['BN_02/a.pdf']])
        self.assertEqual(self.copies(), [])
        self.assertEqual([f['file'] for f in self.manifest('BN_02')], ['a.pdf'])
        self.assertEqual(self.manifest('BN_02')[0]['output_hash'], sha(self.dd / 'BN_02' / 'a.pdf'))

    def test_a_completely_empty_folder_is_filled_without_merging(self):
        self.release(skip_existing=True)
        for child in (self.dd / 'BN_02').iterdir():
            child.unlink()
        res = self.release(skip_existing=True)
        self.assertEqual(len(res['exported']), 1)
        self.assertTrue((self.dd / 'BN_02' / 'a.pdf').is_file())
        self.assertEqual(self.copies(), [])

    def test_a_row_edited_after_export_is_reported_as_stale_and_not_exported(self):
        self.release(skip_existing=True)
        with batch._db(self.db) as con:
            con.execute("UPDATE jobs SET state='NEEDS_REVIEW' WHERE id=?", (self.ids['BN_01/a.pdf'],))
        res = self.release(skip_existing=True)
        self.assertEqual(res['exported'], [])
        self.assertEqual(
            sorted((a['id'], a['stale']) for a in res['already']),
            sorted((i, i == self.ids['BN_01/a.pdf']) for i in self.ids.values()),
        )
        self.assertEqual({a['id']: a['state'] for a in res['already']}[self.ids['BN_01/a.pdf']], 'NEEDS_REVIEW')

    def test_a_folder_in_another_unicode_form_gets_no_twin_and_keeps_its_sub_folders(self):
        nfc = 'BN_03_Nguyễn'
        nfd = unicodedata.normalize('NFD', nfc)
        (self.dd / nfd).mkdir()
        self.add(nfc + '/Phieu', 'a.pdf')
        res = self.release(skip_existing=True)
        self.assertEqual(res['pending'], [])
        self.assertEqual([p.name for p in self.dd.iterdir() if p.name.startswith('BN_03')], [nfd])
        self.assertTrue((self.dd / nfd / 'Phieu' / 'a.pdf').is_file())

    def test_without_skip_existing_the_old_copy_behaviour_is_kept(self):
        self.release()
        res = self.release()
        self.assertEqual((len(res['exported']), res['already']), (3, []))
        self.assertEqual(self.copies(), ['BN_01_Copy1', 'BN_02_Copy1'])
        self.assertTrue(len(res['comparisons']) >= 2)

    def test_destination_folder_in_another_spelling_still_counts_as_existing(self):
        self.release(skip_existing=True)
        (self.dd / 'BN_01').rename(self.dd / 'tmp')
        (self.dd / 'tmp').rename(self.dd / 'bn_01')
        res = self.release(skip_existing=True)
        self.assertEqual((res['exported'], len(res['already'])), ([], 3))

    def test_the_existing_folder_in_another_unicode_form_receives_the_missing_file(self):
        nfc = 'BN_03_Nguyễn'
        self.add(nfc, 'a.pdf')
        self.add(nfc, 'b.pdf')
        self.release(skip_existing=True)
        nfd = unicodedata.normalize('NFD', nfc)
        (self.dd / nfc).rename(self.dd / 'tmp')
        (self.dd / 'tmp').rename(self.dd / nfd)
        (self.dd / nfd / 'b.pdf').unlink()
        res = self.release(skip_existing=True)
        self.assertEqual(len(res['exported']), 1)
        self.assertEqual([p.name for p in self.dd.iterdir() if p.name.startswith('BN_03')], [nfd])
        self.assertTrue((self.dd / nfd / 'b.pdf').is_file())
        self.assertEqual(self.copies(), [])


class ReplacedSourceTests(ReleaseFixture):
    """The PDF of a queued row is replaced on disk: the old content is never written again."""

    def setUp(self):
        super().setUp()
        self.release(skip_existing=True)
        self.old = self.ids['BN_02/a.pdf']
        self.out = self.dd / 'BN_02' / 'a.pdf'

    def replace(self):
        make_pdf(self.data_root / 'BN_02' / 'a.pdf', 'Phieu BAN MOI')

    def listed(self):
        return {f['id']: f for f in batch.workspace_issues(self.db, self.data_root)['files']}

    def test_the_old_content_is_not_written_back(self):
        self.replace()
        self.out.unlink()
        for kw in (dict(skip_existing=True), {}):
            res = self.release(**kw)
            self.assertNotIn(self.old, [e['id'] for e in res['exported']])
            pending = {p['id']: p for p in res['pending']}[self.old]
            self.assertIn('đã đổi nội dung', pending['reason'])
            self.assertEqual(pending['rel'], 'BN_02/a.pdf', 'the same file name exists in every patient folder')
        self.assertFalse(self.out.exists())

    def test_an_export_left_behind_by_a_replaced_source_is_flagged(self):
        self.replace()
        res = self.release(skip_existing=True)
        self.assertEqual(
            {a['id']: (a['stale'], a['source_changed']) for a in res['already']},
            {i: (i == self.old, i == self.old) for i in self.ids.values()},
        )
        entry = self.listed()[self.old]
        self.assertEqual(entry['category'], 'NOT_EXPORTABLE')
        self.assertIn('đã đổi nội dung', entry['reason'])

    def test_the_new_version_replaces_the_old_row_without_an_id_folder(self):
        self.replace()
        new = self.add('BN_02', 'a.pdf', 'Phieu BAN MOI')
        self.assertNotEqual(new, self.old)
        res = self.release(skip_existing=True)
        self.assertEqual(
            [(a['id'], a['source_changed']) for a in res['already'] if a['rel'] == 'BN_02/a.pdf'],
            [(new, True)],
            'one entry for the file, and it says the destination holds the old content',
        )
        self.assertNotIn(self.old, self.listed(), 'the replaced row no longer waits in the workspace list')
        self.out.unlink()
        res = self.release(skip_existing=True)
        self.assertEqual(([e['id'] for e in res['exported']], res['pending']), ([new], []))
        self.assertEqual(
            [p.relative_to(self.dd).as_posix() for p in self.dd.rglob('a.pdf') if 'BN_02' in p.parts], ['BN_02/a.pdf']
        )
        self.assertEqual([f['case_id'] for f in self.manifest('BN_02')], ['CASE_' + new[:16]])

    def test_putting_the_first_content_back_makes_the_first_row_current_again(self):
        source = self.data_root / 'BN_02' / 'a.pdf'
        first = source.read_bytes()
        self.replace()
        new = self.add('BN_02', 'a.pdf', 'Phieu BAN MOI')
        source.write_bytes(first)
        self.out.unlink()
        res = self.release(skip_existing=True)
        self.assertEqual([e['id'] for e in res['exported']], [self.old])
        self.assertNotIn(new, self.listed())

    def test_a_source_that_is_gone_still_exports_the_queued_copy(self):
        (self.data_root / 'BN_02' / 'a.pdf').unlink()
        self.out.unlink()
        res = self.release(skip_existing=True)
        self.assertEqual([e['id'] for e in res['exported']], [self.old])


class SkipExistingHttpTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.jobs = self.root / 'jobs'
        server = app.create_server(self.jobs, None, 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_port
        self.db = self.jobs / 'batch' / 'queue.sqlite3'
        self.token = json.loads(self.get('/state')[2])['token']

    def get(self, path):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=60)
        self.addCleanup(connection.close)
        connection.request('GET', path)
        response = connection.getresponse()
        return response.status, response.getheader('Content-Type'), response.read()

    def post(self, path, body):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=60)
        self.addCleanup(connection.close)
        connection.request('POST', path, json.dumps(body), {'X-HMU-Token': self.token})
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def workspace(self):
        ws = init_desktop_workspace('WS', internal_root=self.jobs, desktop_base=self.root)
        self.data_root, self.dd = Path(ws['data_root']), Path(ws['data_deidentified'])
        return ws

    def process_all(self):
        while row := batch.claim_next(self.db):
            with patch('hmu.qc.ocr_pdf_pages', return_value={1: ('Clinical C34 / Glucose 5.2', [])}):
                res = batch_worker.process_job(row, ocr_workers=1, render_workers=1)
            batch.finish_worker(self.db, row['id'], res)
            store.approve_all_pages(Path(row['job_dir']) / 'review')

    def test_scan_root_without_workspace_is_refused(self):
        status, answer = self.post('/batch/scan_root', {})
        self.assertEqual(status, 400)
        self.assertIn('Chưa khởi tạo Workspace', answer['error'])
        status, answer = self.post('/batch/enqueue', {'paths': ['x'], 'skip_existing': True})
        self.assertEqual(status, 400)
        self.assertIn('Chưa khởi tạo Workspace', answer['error'])

    def test_scan_root_reports_counts_and_never_leaks_the_source_list(self):
        self.workspace()
        make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        make_pdf(self.data_root / 'BN_02' / 'a.pdf', 'Phieu 2')
        touch(self.dd / 'BN_02' / 'a.pdf')
        status, plan = self.post('/batch/scan_root', {})
        self.assertEqual(status, 200)
        self.assertNotIn('new_sources', plan)
        self.assertEqual(
            (plan['counts']['NEW'], plan['counts']['DONE'], plan['counts']['new_files'], plan['counts']['total_files']),
            (1, 1, 1, 2),
        )
        self.assertEqual(plan['queued'], 0)
        self.assertEqual(plan['data_root'], str(self.data_root))
        self.assertEqual(batch.list_jobs(self.db), [], 'a preview adds nothing to the queue')
        self.assertFalse((self.dd / 'BN_01').exists(), 'a preview clones no folder')

    def test_scan_root_creates_a_missing_data_deidentified(self):
        self.workspace()
        self.dd.rmdir()
        make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        status, plan = self.post('/batch/scan_root', {})
        self.assertEqual((status, plan['counts']['NEW']), (200, 1))
        self.assertTrue(self.dd.is_dir())

    def test_enqueue_skip_existing_takes_only_the_missing_files_and_ignores_client_paths(self):
        self.workspace()
        make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        make_pdf(self.data_root / 'BN_01' / 'b.pdf', 'Phieu 2')
        make_pdf(self.data_root / 'BN_02' / 'a.pdf', 'Phieu 3')
        make_pdf(self.data_root / 'BN_03' / 'a.pdf', 'Phieu 4')
        touch(self.dd / 'BN_01' / 'a.pdf')
        touch(self.dd / 'BN_02' / 'a.pdf')
        status, res = self.post('/batch/enqueue', {'paths': [str(self.root / 'elsewhere')], 'skip_existing': True})
        self.assertEqual(status, 200)
        self.assertEqual(len(res['ids']), 2)
        jobs = batch.list_jobs(self.db)
        self.assertEqual(
            [Path(j['source_path']) for j in jobs],
            [self.data_root / 'BN_01' / 'b.pdf', self.data_root / 'BN_03' / 'a.pdf'],
        )
        self.assertEqual(res['scan']['counts']['new_files'], 2)
        self.assertEqual(res['scan']['counts']['DONE'], 1)
        self.assertNotIn('new_sources', res['scan'])
        self.assertEqual(res['cloned_folders'], [str(self.dd / 'BN_03')], 'only the folder created now is reported')
        self.assertEqual([Path(j['target_folder']) for j in jobs], [self.dd / 'BN_01', self.dd / 'BN_03'])

    def test_enqueue_with_nothing_new_is_a_normal_empty_answer(self):
        self.workspace()
        make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        touch(self.dd / 'BN_01' / 'a.pdf')
        status, res = self.post('/batch/enqueue', {'paths': ['x'], 'skip_existing': True})
        self.assertEqual((status, res['ids'], res['cloned_folders']), (200, [], []))
        self.assertEqual(res['scan']['counts']['new_files'], 0)

    def test_enqueue_twice_does_not_duplicate_and_counts_what_was_already_queued(self):
        self.workspace()
        make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        first = self.post('/batch/enqueue', {'paths': ['x'], 'skip_existing': True})[1]
        self.assertEqual(first['scan']['queued'], 0)
        second = self.post('/batch/enqueue', {'paths': ['x'], 'skip_existing': True})[1]
        self.assertEqual(second['ids'], first['ids'])
        self.assertEqual(second['scan']['queued'], 1)
        self.assertEqual(len(batch.list_jobs(self.db)), 1)
        self.assertEqual(self.post('/batch/scan_root', {})[1]['queued'], 1)

    def test_scan_tells_how_many_queued_files_are_already_approved_and_only_need_exporting(self):
        self.workspace()
        make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        self.post('/batch/enqueue', {'paths': ['x'], 'skip_existing': True})
        waiting = self.post('/batch/scan_root', {})[1]
        self.assertEqual((waiting['queued'], waiting['queued_ready']), (1, 0))
        self.process_all()
        self.post('/batch/release_folder', {'paths': [str(self.data_root)], 'destination': str(self.dd)})
        (self.dd / 'BN_01' / 'a.pdf').unlink()
        ready = self.post('/batch/scan_root', {})[1]
        self.assertEqual((ready['queued'], ready['queued_ready']), (1, 1))

    def test_scan_offers_a_replaced_source_again_and_names_the_outdated_export(self):
        self.workspace()
        source = make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        self.post('/batch/enqueue', {'paths': ['x'], 'skip_existing': True})
        self.process_all()
        _, res = self.post('/batch/release_folder', {'paths': [str(self.data_root)], 'destination': str(self.dd)})
        self.assertEqual(len(res['exported']), 1)
        _, plan = self.post('/batch/scan_root', {})
        self.assertEqual(plan['changed'], [])
        make_pdf(source, 'Phieu BAN MOI')
        _, plan = self.post('/batch/scan_root', {})
        self.assertEqual(plan['changed'], ['BN_01/a.pdf'])
        (self.dd / 'BN_01' / 'a.pdf').unlink()
        _, plan = self.post('/batch/scan_root', {})
        self.assertEqual(
            (plan['changed'], plan['counts']['new_files'], plan['queued'], plan['queued_ready']), ([], 1, 0, 0)
        )
        _, res = self.post('/batch/enqueue', {'paths': ['x'], 'skip_existing': True})
        self.assertEqual(len(batch.list_jobs(self.db)), 2)
        self.assertEqual(batch.get_job(self.db, res['ids'][0])['state'], 'QUEUED')

    def test_manual_enqueue_reports_only_new_folders_and_makes_none_without_a_pdf(self):
        self.workspace()
        make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        (self.data_root / 'BN_02').mkdir()
        (self.data_root / 'BN_02' / 'ghi_chu.txt').write_text('khong co pdf', encoding='utf8')
        status, res = self.post('/batch/enqueue', {'paths': [str(self.data_root)]})
        self.assertEqual((status, res['cloned_folders']), (200, [str(self.dd / 'BN_01')]))
        self.assertFalse((self.dd / 'BN_02').exists())
        self.assertEqual(self.post('/batch/enqueue', {'paths': [str(self.data_root)]})[1]['cloned_folders'], [])

    def counts(self, res):
        return tuple(res[k] for k in ('added', 'already_queued', 'already_exported'))

    def test_plain_enqueue_skips_files_already_in_data_deidentified_and_reports_counts(self):
        self.workspace()
        make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        make_pdf(self.data_root / 'BN_02' / 'a.pdf', 'Phieu 2')
        touch(self.dd / 'BN_01' / 'a.pdf')
        status, res = self.post('/batch/enqueue', {'paths': [str(self.data_root)]})
        self.assertEqual((status, len(res['ids']), self.counts(res), 'scan' in res), (200, 1, (1, 0, 1), False))
        self.assertEqual(
            [Path(j['source_path']) for j in batch.list_jobs(self.db)], [self.data_root / 'BN_02' / 'a.pdf']
        )

    def test_plain_enqueue_twice_adds_no_second_row_and_counts_queued(self):
        self.workspace()
        make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        first = self.post('/batch/enqueue', {'paths': [str(self.data_root)]})[1]
        second = self.post('/batch/enqueue', {'paths': [str(self.data_root)]})[1]
        self.assertEqual((self.counts(first), self.counts(second)), ((1, 0, 0), (0, 1, 0)))
        self.assertEqual(second['ids'], first['ids'])
        self.assertEqual(len(batch.list_jobs(self.db)), 1)

    def test_plain_enqueue_takes_a_replaced_source_again_even_when_exported(self):
        self.workspace()
        source = make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        self.post('/batch/enqueue', {'paths': [str(self.data_root)]})
        self.process_all()
        self.post('/batch/release_folder', {'paths': [str(self.data_root)], 'destination': str(self.dd)})
        self.assertTrue((self.dd / 'BN_01' / 'a.pdf').is_file())
        again = self.post('/batch/enqueue', {'paths': [str(self.data_root)]})[1]
        self.assertEqual((self.counts(again), len(batch.list_jobs(self.db))), ((0, 0, 1), 1))
        make_pdf(source, 'Phieu BAN MOI')
        changed = self.post('/batch/enqueue', {'paths': [str(self.data_root)]})[1]
        self.assertEqual(self.counts(changed), (1, 0, 0))
        jobs = batch.list_jobs(self.db)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(batch.get_job(self.db, changed['ids'][0])['state'], 'QUEUED')
        # exported again from the new content: the old row is only history, the file counts as exported
        (self.dd / 'BN_01' / 'a.pdf').unlink()
        self.process_all()
        self.post('/batch/release_folder', {'paths': [str(self.data_root)], 'destination': str(self.dd)})
        self.assertEqual(self.counts(self.post('/batch/enqueue', {'paths': [str(self.data_root)]})[1]), (0, 0, 1))

    def test_plain_enqueue_to_another_destination_does_not_skip_exported_files(self):
        self.workspace()
        make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        touch(self.dd / 'BN_01' / 'a.pdf')
        res = self.post('/batch/enqueue', {'paths': [str(self.data_root)], 'destination': str(self.root / 'other')})[1]
        self.assertEqual(self.counts(res), (1, 0, 0))

    def test_plain_enqueue_lists_a_folder_and_its_parent_once(self):
        self.workspace()
        make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        res = self.post('/batch/enqueue', {'paths': [str(self.data_root), str(self.data_root / 'BN_01')]})[1]
        self.assertEqual((self.counts(res), len(batch.list_jobs(self.db))), ((1, 0, 0), 1))

    def test_release_to_the_workspace_destination_skips_and_to_any_other_folder_copies(self):
        self.workspace()
        make_pdf(self.data_root / 'BN_01' / 'a.pdf', 'Phieu 1')
        self.post('/batch/enqueue', {'paths': [str(self.data_root)]})
        self.process_all()
        first = self.post('/batch/release_folder', {'paths': [str(self.data_root)], 'destination': str(self.dd)})[1]
        self.assertEqual((len(first['exported']), first['already']), (1, []))
        # same folder spelled differently: quotes, trailing blanks, and (Windows paths ignore case) upper case
        spelled = '  "' + (str(self.dd).upper() if os.name == 'nt' else str(self.dd)) + '"  '
        again = self.post('/batch/release_folder', {'paths': [str(self.data_root)], 'destination': spelled})
        self.assertEqual(again[0], 200, again)
        self.assertEqual((again[1]['exported'], len(again[1]['already']), again[1]['comparisons']), ([], 1, []))
        self.assertEqual([p.name for p in self.dd.iterdir()], ['BN_01'])
        other = self.root / 'other'
        self.post('/batch/release_folder', {'paths': [str(self.data_root)], 'destination': str(other)})
        twice = self.post('/batch/release_folder', {'paths': [str(self.data_root)], 'destination': str(other)})[1]
        self.assertEqual((len(twice['exported']), twice['already']), (1, []))
        self.assertTrue((other / 'BN_01_Copy1' / 'a.pdf').is_file())


if __name__ == '__main__':
    unittest.main()
