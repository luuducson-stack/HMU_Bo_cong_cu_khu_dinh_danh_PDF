import http.client
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

import fitz

import app
from hmu import batch
from hmu.batch import worker as batch_worker
from hmu.jobs import store
from fakes import patch_prepare_ocr
from hmu.delivery import init_desktop_workspace
from test_batch_manage import simulate_python_310
from test_queue_qc_improvements import Fixture, make_pdf

SECRET_FINDINGS = [
    dict(
        id='f1',
        page=1,
        kind='PATIENT_NAME',
        text='SECRET NAME',
        rects=[[30, 40, 200, 55]],
        reason='visible_output_candidate',
    )
]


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
        store.save_json(path, qc)

    def entry(self, ident):
        return next(f for f in batch.workspace_issues(self.db, self.data_root)['files'] if f['id'] == ident)


class WorkspaceIssuesTests(WorkspaceFixture):
    def test_blocked_first_no_text_running_counted(self):
        info = batch.workspace_issues(self.db, self.data_root)
        self.assertEqual(info['files'][0]['id'], self.ids['b'])
        self.assertEqual(
            info['files'][0]['issues'], [dict(id='f1', page=1, kind='PATIENT_NAME', reason='visible_output_candidate')]
        )
        self.assertEqual(
            (info['counts']['BLOCKED'], info['counts']['RUNNING'], info['counts']['READY_TO_APPROVE']), (1, 1, 1)
        )
        self.assertNotIn('SECRET', json.dumps(info, ensure_ascii=False))

    def test_digest_changes_when_a_warning_is_resolved(self):
        before = batch.workspace_issues(self.db, self.data_root)['digest']
        rev = store.approve_all_pages(self.review_dir(self.ids['b']))['revision']
        batch.resolve_finding(
            self.db, self.ids['b'], expected_revision=rev, finding_id='f1', reason='Đã xem vùng', reviewer='BS A'
        )
        self.assertNotEqual(batch.workspace_issues(self.db, self.data_root)['digest'], before)
        self.assertEqual(self.entry(self.ids['b'])['category'], 'APPROVED')

    def test_digest_changes_when_the_exported_pdf_is_replaced(self):
        before = batch.workspace_issues(self.db, self.data_root)
        category = self.entry(self.ids['a'])['category']
        pdf = Path(batch.get_job(self.db, self.ids['a'])['result']['output'])
        pdf.write_bytes(pdf.read_bytes() + b'\n% re-exported')
        path = self.review_dir(self.ids['a']) / 'output_verification_private.json'
        qc = json.loads(path.read_text(encoding='utf8'))
        qc['pdf_sha256'] = batch._sha(pdf)
        store.save_json(path, qc)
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
        self.assertEqual(
            batch.workspace_issues(self.db, self.data_root)['patterns'],
            [dict(kind='PATIENT_NAME', reason='visible_output_candidate', files=2)],
        )

    def test_rows_outside_data_root_are_ignored(self):
        batch.enqueue(self.db, [make_pdf(self.root / 'other' / 'x.pdf')])
        self.assertEqual(len(batch.workspace_issues(self.db, self.data_root)['files']), 3)

    def test_unreadable_job_and_incomplete_qc_are_not_exportable(self):
        (self.review_dir(self.ids['a']) / 'output_verification_private.json').unlink()
        self.block(self.ids['b'], findings=[], structural_ok=False)
        for ident in (self.ids['a'], self.ids['b']):
            self.assertEqual(self.entry(ident)['category'], 'NOT_EXPORTABLE')
            self.assertTrue(self.entry(ident)['reason'])

    def test_rotated_page_with_text_needs_no_eye_and_crop_shows_the_box(self):
        batch.cancel_job(self.db, self.ids['c'])  # claim_next is FIFO
        source = make_pdf(self.folder / 'r.pdf', 'Phieu xoay')
        with fitz.open(source) as doc:
            doc[0].set_rotation(90)
            doc.saveIncr()
        ident = self.add_processed(source)
        self.block(ident, findings=[])
        # dot18: the /deid rules read rotated text layers, so such a page is no scan.
        self.assertEqual((self.entry(ident)['category'], self.entry(ident)['scan_pages']), ('READY_TO_APPROVE', []))
        self.block(ident)
        pix = fitz.Pixmap(batch.issue_crop_png(self.db, ident, 'f1'))
        red = [
            (x, y)
            for y in range(pix.height)
            for x in range(pix.width)
            if pix.pixel(x, y)[0] > 200 and pix.pixel(x, y)[1] < 100
        ]
        self.assertTrue(red)
        # The 170x15 pt box stays wide in display coordinates; an underotated draw would stand upright.
        self.assertGreater(
            max(x for x, _ in red) - min(x for x, _ in red), 4 * (max(y for _, y in red) - min(y for _, y in red))
        )

    def add_scan(self, name, image=None, text=''):
        """A processed one-page file (500x300 pt) with no warnings."""
        batch.cancel_job(self.db, self.ids['c'])  # claim_next is FIFO
        source = self.folder / f'{name}.pdf'
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 50, 30), False)
        pix.clear_with(230)
        with fitz.open() as doc:
            page = doc.new_page(width=500, height=300)
            if image:
                page.insert_image(fitz.Rect(image), pixmap=pix, keep_proportion=False)
            else:
                page.draw_line((30, 30), (200, 30))
            if text:
                page.insert_text((30, 50), text)
            doc.save(source)
        with patch_prepare_ocr(return_value={1: ('', [])}):
            ident = self.add_processed(source)
        self.block(ident, findings=[])
        return ident

    def forget_scan_rules(self, ident):
        """As if prepared before the scan rules (dot18): the page has no scan_mode; QC still matches the review."""
        from hmu.qc import content_digest

        review = store.ensure_job(self.review_dir(ident))
        for page in review['pages']:
            page.pop('scan_mode', None)
        store.save_json(self.review_dir(ident) / 'review.json', review)
        self.block(ident, findings=[], content_sha256=content_digest(review))

    def test_page_without_native_text_needs_eye_unless_the_scan_rules_ran(self):
        ident = self.add_scan('s')
        self.assertEqual((self.entry(ident)['category'], self.entry(ident)['scan_pages']), ('READY_TO_APPROVE', []))
        self.forget_scan_rules(ident)
        self.assertEqual((self.entry(ident)['category'], self.entry(ident)['scan_pages']), ('NEEDS_EYE', [1]))

    def test_scan_with_a_thin_text_layer_needs_eye_unless_the_scan_rules_ran(self):
        ident = self.add_scan('s', image=(0, 0, 375, 225), text='Trang 1')  # exactly 75% x 75%
        self.forget_scan_rules(ident)
        self.assertEqual((self.entry(ident)['category'], self.entry(ident)['scan_pages']), ('NEEDS_EYE', [1]))

    def test_image_narrower_than_a_scan_needs_no_eye(self):
        entry = self.entry(self.add_scan('s', image=(0, 0, 500, 200), text='Trang 1'))  # full width, 67% high
        self.assertEqual((entry['category'], entry['scan_pages']), ('READY_TO_APPROVE', []))

    def test_issue_crop_is_png_and_leaves_the_working_pdf_alone(self):
        work = self.review_dir(self.ids['b']) / 'working_private.pdf'
        before = work.read_bytes()
        self.assertTrue(batch.issue_crop_png(self.db, self.ids['b'], 'f1').startswith(b'\x89PNG'))
        self.assertEqual(work.read_bytes(), before)

    def test_issue_crop_without_region_is_refused(self):
        self.block(self.ids['b'], findings=[{**SECRET_FINDINGS[0], 'rects': []}])
        with self.assertRaisesRegex(ValueError, 'không có vùng'):
            batch.issue_crop_png(self.db, self.ids['b'], 'f1')


class ReviewedPagesAfterReexportTests(WorkspaceFixture):
    def test_hand_reviewed_pages_survive_a_re_export(self):
        """Scan pages reviewed by hand, then "Xuất PDF thử": the queue must not fall back to "chờ duyệt" (0 pages)."""
        ident = self.ids['a']
        batch.cancel_job(self.db, self.ids['c'])  # claim_next is FIFO
        review = store.approve_all_pages(self.review_dir(ident))
        batch.reprocess_job(self.db, ident, expected_revision=review['revision'])
        batch.finish_worker(self.db, ident, self.process(batch.claim_next(self.db)))
        row = batch.get_job(self.db, ident)
        self.assertEqual((row['state'], row['result']['reviewed_pages']), ('NEEDS_REVIEW', len(review['pages'])))

    def test_unreviewed_pages_still_count_zero_after_export(self):
        row = batch.get_job(self.db, self.ids['a'])
        self.assertEqual(row['result']['reviewed_pages'], 0)


class ApproveWorkspaceTests(WorkspaceFixture):
    def ready(self):
        batch.finish_worker(self.db, self.ids['c'], self.process(batch.claim_next(self.db)))
        return batch.workspace_issues(self.db, self.data_root)

    def approve(self, info, **kw):
        args = dict(reviewer='BS A', consent=True, digest=info['digest'], report_dir=self.data_root.parent)
        args.update(kw)
        return batch.approve_workspace(self.db, self.data_root, **args)

    def labels(self):
        res = batch.release_folder(self.db, [str(self.data_root)], self.root / 'out')
        self.assertEqual(res['pending'], [])
        manifest = json.loads((Path(res['exported'][0]['output']).parent / 'manifest.json').read_text(encoding='utf8'))
        return {Path(m['file']).name: m['qc_status'] for m in manifest['files']}

    def test_consent_and_reviewer_are_required(self):
        info = self.ready()
        for kw in (dict(consent=False), dict(consent='yes'), dict(reviewer=' '), dict(reviewer=None)):
            with self.assertRaisesRegex(ValueError, 'Phải tích đồng ý'):
                self.approve(info, **kw)

    def test_running_files_block_approval(self):
        info = batch.workspace_issues(self.db, self.data_root)
        with self.assertRaisesRegex(ValueError, 'Còn 1 file đang xử lý'):
            self.approve(info)

    def test_nothing_to_approve_is_refused(self):
        self.ready()
        with batch._db(self.db) as con:
            con.execute("UPDATE jobs SET state='FAILED'")
        with self.assertRaisesRegex(ValueError, 'Không có file nào để duyệt'):
            self.approve(batch.workspace_issues(self.db, self.data_root))

    def test_approval_accepts_warnings_releases_and_labels_honestly(self):
        info = self.ready()
        out = self.approve(info)
        self.assertEqual(out['approved'], 3)
        self.assertEqual([(f['id'], f['accepted']) for f in out['accepted_files']], [(self.ids['b'], 1)])
        report = Path(out['report']).read_text(encoding='utf8')
        self.assertTrue(report.startswith('# Danh sách cảnh báo đã đồng ý\n'))
        self.assertIn('BS A', report)
        self.assertIn('tr.1 PATIENT_NAME', report)
        self.assertNotIn('SECRET', report)
        self.assertIn(info['digest'], report)
        self.assertEqual(batch.get_job(self.db, self.ids['b'])['result']['approval']['accepted'], 1)
        res = batch.release_folder(self.db, [str(self.data_root)], self.root / 'out')
        self.assertEqual(len(res['exported']), 3)
        folder = Path(res['exported'][0]['output']).parent
        manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf8'))
        status = {Path(m['file']).name: m['qc_status'] for m in manifest['files']}
        self.assertEqual(
            status, {'a.pdf': 'WORKSPACE_APPROVED', 'b.pdf': 'ACCEPTED_WARNINGS', 'c.pdf': 'WORKSPACE_APPROVED'}
        )
        qc = json.loads((folder / 'qc.json').read_text(encoding='utf8'))['files']
        self.assertEqual(
            {(q['status'], q['approved_by']) for q in qc},
            {('WORKSPACE_APPROVED', 'BS A'), ('ACCEPTED_WARNINGS', 'BS A')},
        )
        self.assertEqual({(q['human_reviewed_pages'], q['approved_pages']) for q in qc}, {(0, 1)})
        self.assertNotIn('SECRET', json.dumps(out, ensure_ascii=False))

    def test_unseen_scan_pages_are_never_bulk_approved(self):
        """dot16: handwriting and photos passed a workspace approval unmasked; a person must see those pages."""
        batch.cancel_job(self.db, self.ids['c'])  # claim_next is FIFO
        source = self.folder / 's.pdf'
        with fitz.open() as doc:
            doc.new_page(width=500, height=300).draw_line((30, 30), (200, 30))
            doc.save(source)
        with patch_prepare_ocr(return_value={1: ('', [])}):
            ident = self.add_processed(source)
        self.block(ident, findings=[])
        WorkspaceIssuesTests.forget_scan_rules(self, ident)
        out = self.approve(batch.workspace_issues(self.db, self.data_root))
        self.assertIn((ident, batch.SCAN_PAGES_REASON), [(s['id'], s['reason']) for s in out['skipped']])
        self.assertIn(batch.SCAN_PAGES_REASON, Path(out['report']).read_text(encoding='utf8'))
        self.assertFalse((self.review_dir(ident).parent / 'workspace_approval_private.json').exists())
        # Once the page is approved in the review screen the file leaves the scan group.
        store.approve_all_pages(self.review_dir(ident))
        self.assertEqual(self.entry(ident)['scan_pages'], [])

    def test_only_unseen_scan_files_left_is_refused_with_the_reason(self):
        self.ready()
        with batch._db(self.db) as con:
            con.execute("UPDATE jobs SET state='FAILED'")
        with patch('hmu.batch.workspace._workspace_snapshot', wraps=batch._workspace_snapshot) as snap:
            info = batch.workspace_issues(self.db, self.data_root)
            files = [dict(f, category='NEEDS_EYE', scan_pages=[1]) for f in info['files']]
            snap.side_effect = lambda *a: (dict(info, files=files), {f['id']: None for f in files})
            with self.assertRaisesRegex(ValueError, 'trang scan'):
                self.approve(info)

    def test_consent_record_never_contains_file_paths(self):
        self.ready()
        (self.review_dir(self.ids['a']) / 'output_verification_private.json').unlink()  # reason quotes the path
        info = batch.workspace_issues(self.db, self.data_root)
        error = FileNotFoundError(2, 'No such file or directory', str(self.root / 'bi_mat' / 'review.json'))
        real = batch._approve_file

        def approve_one(db, entry, *args):
            if entry['id'] == self.ids['b']:
                raise error
            if entry['id'] == self.ids['c']:
                raise ValueError('Cảnh báo đã thay đổi trong lúc duyệt; xem lại danh sách')
            return real(db, entry, *args)

        with patch('hmu.batch.workspace._approve_file', approve_one):
            out = self.approve(info)
        record = Path(out['report']).read_text(encoding='utf8')
        for leak in ('output_verification_private', 'bi_mat', 'Errno', self.root.name):
            self.assertNotIn(leak, record)
        refused = record.split('## Không duyệt')[1]
        self.assertEqual(refused.count('Lỗi khi duyệt file; xem thông báo trong công cụ'), 2)
        self.assertIn('Cảnh báo đã thay đổi trong lúc duyệt; xem lại danh sách', refused)

    def test_second_approval_with_old_digest_is_refused(self):
        info = self.ready()
        self.approve(info)
        with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
            self.approve(info)

    def test_second_approval_does_not_forget_accepted_warnings(self):
        self.approve(self.ready())
        info = batch.workspace_issues(self.db, self.data_root)
        self.assertEqual(info['counts']['APPROVED'], 3)  # approved files wait for export, not for a second approval
        with self.assertRaisesRegex(ValueError, 'Không có file nào để duyệt'):
            self.approve(info)
        self.assertEqual(self.labels()['b.pdf'], 'ACCEPTED_WARNINGS')

    def test_note_only_revision_bump_keeps_the_bulk_label(self):
        self.approve(self.ready())
        path = self.review_dir(self.ids['b']) / 'review.json'
        review = json.loads(path.read_text(encoding='utf8'))
        review['revision'] += 1
        review['pages'][0]['note'] = 'ghi chu'
        store.save_json(path, review)
        self.assertEqual(self.labels()['b.pdf'], 'ACCEPTED_WARNINGS')

    def release_one(self, ident):
        revision = json.loads((self.review_dir(ident) / 'review.json').read_text(encoding='utf8'))['revision']
        released = batch.release_job(self.db, ident, expected_revision=revision, destination=self.root / 'one')
        folder = Path(released['directory'])
        return tuple(json.loads((folder / name).read_text(encoding='utf8')) for name in ('manifest.json', 'qc.json'))

    def test_marker_for_other_content_never_gives_the_human_label(self):
        self.approve(self.ready())
        path = self.review_dir(self.ids['a']).parent / 'workspace_approval_private.json'
        store.save_json(path, {**json.loads(path.read_text(encoding='utf8')), 'content_sha256': 'other'})
        self.assertEqual(self.labels()['a.pdf'], 'BULK_THEN_EDITED')

    def test_release_without_a_marker_is_still_human_reviewed(self):
        store.approve_all_pages(self.review_dir(self.ids['a']))
        manifest, qc = self.release_one(self.ids['a'])
        self.assertEqual(
            (manifest['qc_status'], qc['status'], qc['human_reviewed_pages']), ('HUMAN_REVIEWED', 'HUMAN_REVIEWED', 1)
        )
        self.assertNotIn('approved_pages', qc)

    def test_content_edit_after_bulk_approval_is_labelled_edited(self):
        batch.cancel_job(self.db, self.ids['c'])  # claim_next is FIFO
        source = make_pdf(self.folder / 'm.pdf', 'Phieu nhieu trang')
        with fitz.open(source) as doc:
            doc.new_page(width=500, height=300).insert_text((30, 50), 'Trang hai')
            doc.saveIncr()
        ocr = {pn: ('Clinical C34 / Glucose 5.2', []) for pn in (1, 2)}

        def run():
            with patch('hmu.qc.ocr_pdf_pages', return_value=ocr):
                batch.finish_worker(
                    self.db, ident, batch_worker.process_job(batch.claim_next(self.db), ocr_workers=1, render_workers=1)
                )

        ident = batch.enqueue(self.db, [source])[0]
        run()
        self.approve(batch.workspace_issues(self.db, self.data_root))
        review = json.loads((self.review_dir(ident) / 'review.json').read_text(encoding='utf8'))
        review['revision'] += 1
        review['pages'][1]['manual_rects'] = [[5, 5, 15, 15]]
        store.save_json(self.review_dir(ident) / 'review.json', review)
        batch.reprocess_job(self.db, ident, expected_revision=review['revision'])
        run()
        manifest, qc = self.release_one(ident)
        self.assertEqual(
            (manifest['qc_status'], qc['status'], qc['human_reviewed_pages']),
            ('BULK_THEN_EDITED', 'BULK_THEN_EDITED', 0),
        )
        self.assertNotIn('approved_by', qc)

    def untouched(self, ident):
        job = self.review_dir(ident)
        review = json.loads((job / 'review.json').read_text(encoding='utf8'))
        self.assertFalse(any(p['reviewed'] for p in review['pages']))
        self.assertFalse((job.parent / 'decisions_private.json').exists())
        self.assertFalse((job.parent / 'workspace_approval_private.json').exists())

    def failing_commit(self, *idents):
        real = batch.set_stage_result

        def commit(db, ident, **kwargs):
            if ident in idents:
                raise sqlite3.OperationalError('database is locked')
            return real(db, ident, **kwargs)

        return patch('hmu.batch.workspace.set_stage_result', commit)

    def test_database_error_rolls_the_file_back_and_continues(self):
        info = self.ready()
        with self.failing_commit(self.ids['a'], self.ids['b']):
            out = self.approve(info)
        self.assertEqual(out['approved'], 1)
        self.assertEqual({s['id'] for s in out['skipped']}, {self.ids['a'], self.ids['b']})
        for name in ('a', 'b'):
            self.untouched(self.ids[name])
        self.assertEqual(self.entry(self.ids['b'])['category'], 'BLOCKED')

    def test_failed_second_approval_keeps_the_previous_marker(self):
        self.approve(self.ready())
        marker = self.review_dir(self.ids['b']).parent / 'workspace_approval_private.json'
        before = marker.read_bytes()
        info = batch.workspace_issues(self.db, self.data_root)
        with self.failing_commit(self.ids['b']), self.assertRaisesRegex(ValueError, 'Không có file nào để duyệt'):
            self.approve(info)
        self.assertEqual(json.loads(marker.read_bytes()), json.loads(before))
        self.assertEqual(self.labels()['b.pdf'], 'ACCEPTED_WARNINGS')

    def test_unwritable_record_folder_accepts_nothing(self):
        info = self.ready()
        real = Path.write_text

        def deny(path, *args, **kwargs):
            if path.name.startswith('DANH_SACH'):
                raise PermissionError('denied')
            return real(path, *args, **kwargs)

        with patch.object(Path, 'write_text', deny), self.assertRaises(PermissionError):
            self.approve(info)
        for ident in self.ids.values():
            self.untouched(ident)

    def test_record_lists_the_plan_first_and_outcomes_even_if_interrupted(self):
        info = self.ready()
        real, seen = batch._approve_file, []

        def approve_one(*args):
            seen.append(next(self.data_root.parent.glob('DANH_SACH*.md')).read_text(encoding='utf8'))
            if len(seen) == 2:
                raise TypeError('unexpected')
            return real(*args)

        with patch('hmu.batch.workspace._approve_file', approve_one), self.assertRaises(TypeError):
            self.approve(info)
        for text in ('BS A', info['digest'], 'a.pdf', 'b.pdf', 'c.pdf', 'tr.1 PATIENT_NAME', 'dự kiến'):
            self.assertIn(text, seen[0])
        final = next(self.data_root.parent.glob('DANH_SACH*.md')).read_text(encoding='utf8')
        accepted, refused = final.split('## Không duyệt')
        self.assertIn('b.pdf', accepted)
        self.assertNotIn('a.pdf', accepted)
        self.assertIn('a.pdf', refused)
        self.assertIn('c.pdf', refused)
        self.assertNotIn('dự kiến', final)
        self.assertNotIn('SECRET', seen[0] + final)

    def changed_after_snapshot(self, change):
        info = self.ready()
        real = batch._workspace_snapshot

        def snapshot(*args):
            result = real(*args)
            change()
            return result

        with patch('hmu.batch.workspace._workspace_snapshot', snapshot):
            out = self.approve(info)
        self.assertEqual(out['approved'], 2)
        self.assertEqual(out['accepted_files'], [])
        self.assertEqual(
            out['skipped'],
            [
                dict(
                    id=self.ids['b'],
                    source_name='b.pdf',
                    reason='Cảnh báo đã thay đổi trong lúc duyệt; xem lại danh sách',
                )
            ],
        )
        job_dir = self.review_dir(self.ids['b']).parent
        self.assertFalse((job_dir / 'decisions_private.json').exists())
        self.assertFalse((job_dir / 'workspace_approval_private.json').exists())

    def test_new_warning_after_snapshot_skips_the_file(self):
        self.changed_after_snapshot(
            lambda: self.block(self.ids['b'], findings=SECRET_FINDINGS + [{**SECRET_FINDINGS[0], 'id': 'f2'}])
        )
        self.assertEqual([i['id'] for i in self.entry(self.ids['b'])['issues']], ['f1', 'f2'])

    def test_replaced_pdf_after_snapshot_skips_the_file(self):
        def replace():
            pdf = Path(batch.get_job(self.db, self.ids['b'])['result']['output'])
            pdf.write_bytes(pdf.read_bytes() + b'\n% re-exported')
            self.block(self.ids['b'], pdf_sha256=batch._sha(pdf))

        self.changed_after_snapshot(replace)

    def test_failed_file_is_skipped_and_named(self):
        info = self.ready()
        with batch._db(self.db) as con:
            con.execute("UPDATE jobs SET state='FAILED' WHERE id=?", (self.ids['a'],))
        out = self.approve(batch.workspace_issues(self.db, self.data_root))
        self.assertEqual([s['id'] for s in out['skipped']], [self.ids['a']])
        self.assertIn('## Không duyệt', Path(out['report']).read_text(encoding='utf8'))


class ReleaseRobustnessTests(WorkspaceFixture):
    """Export edge cases found by the 2026-12-09 functional test (synthetic PDFs only)."""

    approve = ApproveWorkspaceTests.approve

    def approved(self):
        while row := batch.claim_next(self.db):
            batch.finish_worker(self.db, row['id'], self.process(row))
        info = batch.workspace_issues(self.db, self.data_root)
        return self.approve(info)

    def dest(self):
        return Path(self.ws['data_deidentified'])

    def test_loose_pdf_in_data_root_goes_beside_the_patient_folders(self):
        from hmu.delivery import preclone_patient_folders

        loose = make_pdf(self.data_root / 'loose.pdf', 'Phieu le')
        pre = preclone_patient_folders([self.data_root], self.dest(), data_root=self.data_root)
        batch.enqueue(self.db, [loose], target_folders=pre['mappings'])
        self.approved()
        res = batch.release_folder(self.db, [str(self.data_root)], self.dest())
        self.assertEqual((len(res['exported']), res['pending']), (4, []))
        self.assertTrue((self.dest() / 'loose.pdf').is_file())
        self.assertTrue((self.dest() / '9900000001_NGUYEN_VAN_A' / 'a.pdf').is_file())
        files = json.loads((self.dest() / 'manifest.json').read_text(encoding='utf8'))['files']
        self.assertEqual([f['file'] for f in files], ['loose.pdf'])
        self.assertFalse(list(self.dest().glob('.pending_*')))

    def test_a_failing_group_keeps_earlier_groups_recorded(self):
        self.failing_group_release()

    def test_a_failing_group_is_cleaned_up_on_python_310_too(self):
        simulate_python_310(self)  # no Path.is_junction, old shutil.rmtree signature
        self.failing_group_release()

    def failing_group_release(self):
        self.approved()
        other = self.data_root / '9900000002_TRAN_THI_B'
        self.add_processed(make_pdf(other / 'x.pdf', 'Phieu x'))
        self.approve(batch.workspace_issues(self.db, self.data_root))
        out, real = self.root / 'out', shutil.copyfile

        def flaky(src, dst, *a, **k):
            if '.pending_' in str(dst) and Path(dst).name == 'x.pdf':  # second patient's file
                raise OSError(13, 'simulated lock')
            return real(src, dst, *a, **k)

        with patch('shutil.copyfile', flaky), self.assertRaises(OSError):
            batch.release_folder(self.db, [str(self.data_root)], out)
        self.assertTrue(batch.get_job(self.db, self.ids['a'])['result'].get('release'))
        self.assertEqual(sorted(p.name for p in out.iterdir()), ['9900000001_NGUYEN_VAN_A'])  # no .pending_ left

    def long_dest(self, file_len):
        """A destination so deep that <dest>/<patient folder>/a.pdf is exactly file_len characters."""
        base = self.root / 'out'
        pad = file_len - len(str(base / 'D' / '9900000001_NGUYEN_VAN_A' / 'a.pdf')) + 1
        return base / ('D' * pad)

    @unittest.skipUnless(os.name == 'nt', 'the path limit is a Windows rule')
    def test_path_that_fits_windows_is_not_rejected_for_the_temporary_folder_name(self):
        self.approved()
        dest = self.long_dest(245)  # real file path 245 < 259; the old temp folder name pushed it past the 250 check
        res = batch.release_folder(self.db, [str(self.data_root)], dest)
        self.assertEqual((len(res['exported']), res['pending']), (3, []))
        self.assertEqual(max(len(x['output']) for x in res['exported']), 245)

    @unittest.skipUnless(os.name == 'nt', 'the path limit is a Windows rule')
    def test_overlong_path_is_refused_before_creating_folders_and_says_how_much_to_cut(self):
        import re

        self.approved()
        dest = self.long_dest(270)
        with self.assertRaises(ValueError) as ctx:
            batch.release_folder(self.db, [str(self.data_root)], dest)
        message = str(ctx.exception)
        self.assertIn('quá dài', message)
        self.assertFalse((self.root / 'out').exists())  # nothing created, no raw WinError 206
        cut = int(re.search(r'ít nhất (\d+) ký tự', message).group(1))
        res = batch.release_folder(self.db, [str(self.data_root)], self.long_dest(270 - cut))
        self.assertEqual(len(res['exported']), 3)

    @unittest.skipUnless(os.name == 'nt', 'the path limit is a Windows rule')
    def test_one_overlong_patient_folder_stops_the_whole_export_before_any_file_is_released(self):
        self.approved()
        long_folder = self.data_root / ('9900000002_' + 'N' * 100)
        self.add_processed(make_pdf(long_folder / 'x.pdf', 'Phieu x'))
        self.approve(batch.workspace_issues(self.db, self.data_root))
        dest = self.root / 'out' / ('D' * 85)  # the first patient's folder fits, the second one's does not
        with self.assertRaises(ValueError) as ctx:
            batch.release_folder(self.db, [str(self.data_root)], dest)
        self.assertIn('quá dài', str(ctx.exception))
        self.assertFalse((self.root / 'out').exists(), 'nothing may be written for the patients that did fit')
        self.assertEqual({batch.get_job(self.db, i)['state'] for i in self.ids.values()}, {'NEEDS_REVIEW'})

    @unittest.skipUnless(os.name == 'nt', 'the path limit is a Windows rule')
    def test_collision_copy_name_that_overflows_is_refused_without_touching_the_first_export(self):
        self.approved()
        first = batch.release_folder(
            self.db, [str(self.data_root)], self.long_dest(251)
        )  # folder 245 characters: just fits
        folder = Path(first['directory'])
        before = sorted(p.name for p in folder.iterdir())
        with self.assertRaises(ValueError) as ctx:
            batch.release_folder(self.db, [str(self.data_root)], self.long_dest(251))  # "_Copy1" adds 6
        self.assertIn('ít nhất 6 ký tự', str(ctx.exception))
        self.assertEqual(sorted(p.name for p in folder.iterdir()), before)
        self.assertEqual([p.name for p in folder.parent.iterdir()], [folder.name])

    def test_releasing_the_same_file_twice_reuses_the_hand_over(self):
        self.approved()
        with batch._db(self.db) as con:
            con.execute(
                'UPDATE jobs SET target_folder=? WHERE id=?',
                (str(self.dest() / '9900000001_NGUYEN_VAN_A'), self.ids['a']),
            )
        rev = json.loads((self.review_dir(self.ids['a']) / 'review.json').read_text(encoding='utf8'))['revision']
        first = batch.release_job(self.db, self.ids['a'], expected_revision=rev, destination=self.root / 'delivered')
        again = batch.release_job(self.db, self.ids['a'], expected_revision=rev, destination=self.root / 'delivered')
        self.assertEqual(first, again)
        self.assertEqual([p.name for p in (self.root / 'delivered').iterdir()], ['9900000001_NGUYEN_VAN_A'])

    def test_sub_folders_inside_a_patient_folder_are_kept(self):
        from hmu.delivery import preclone_patient_folders

        nested = make_pdf(self.folder / 'Phieu' / 'a.pdf', 'Phieu long')
        pre = preclone_patient_folders([self.data_root], self.dest(), data_root=self.data_root)
        batch.enqueue(self.db, [nested], target_folders=pre['mappings'])
        with batch._db(self.db) as con:
            con.execute('UPDATE jobs SET target_folder=?', (str(self.dest() / '9900000001_NGUYEN_VAN_A'),))
        self.approved()
        batch.release_folder(self.db, [str(self.data_root)], self.dest())
        home = self.dest() / '9900000001_NGUYEN_VAN_A'
        self.assertTrue((home / 'Phieu' / 'a.pdf').is_file())
        self.assertTrue((home / 'a.pdf').is_file())


class WorkspaceHttpTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()  # TestCase.enterContext needs Python 3.11
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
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

    def post(self, path, body):
        token = json.loads(self.get('/state')[2])['token']
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        self.addCleanup(connection.close)
        connection.request('POST', path, json.dumps(body), {'X-HMU-Token': token})
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def test_approve_route_uses_the_workspace_folders(self):
        body = dict(reviewer='BS A', consent=True, digest='d')
        status, answer = self.post('/batch/approve_workspace', body)
        self.assertEqual(status, 400)
        self.assertIn('Chưa khởi tạo workspace', answer['error'])
        ws = init_desktop_workspace('WS', internal_root=self.root / 'jobs', desktop_base=self.root)
        with patch('hmu.batch.approve_workspace', return_value={'approved': 1}) as approve:
            self.assertEqual(self.post('/batch/approve_workspace', body), (200, {'approved': 1}))
        self.assertEqual(approve.call_args.args[1], Path(ws['data_root']))
        self.assertEqual(approve.call_args.kwargs, dict(body, report_dir=Path(ws['workspace_dir'])))

    def test_issues_and_crop_routes(self):
        init_desktop_workspace('WS', internal_root=self.root / 'jobs', desktop_base=self.root)
        status, _, body = self.get('/batch/workspace_issues')
        self.assertEqual((status, json.loads(body)['files']), (200, []))
        with patch('hmu.batch.issue_crop_png', return_value=b'\x89PNG') as crop:
            self.assertEqual(
                self.get('/batch/issue_crop?queue_id=q&finding_id=unreadable%3A1'), (200, 'image/png', b'\x89PNG')
            )
        self.assertEqual(crop.call_args.args[1:], ('q', 'unreadable:1'))
        status, ctype, body = self.get('/batch/issue_crop?queue_id=bad&finding_id=f1')
        self.assertEqual((status, ctype), (400, 'application/json'))


if __name__ == '__main__':
    unittest.main()
