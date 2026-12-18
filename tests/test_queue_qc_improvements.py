"""Regression tests for the 2026-11-09 queue load test (166 real PDFs, 3 patient folders).

Findings fixed here: batch mode lost the patient-folder seeds, draft export crashed on clinical overlap,
blocked files did not say which field/page blocked them, and non-git installs spammed the error report.
"""

import copy
import json
from pathlib import Path
import tempfile
import threading
import http.client
import unittest
from unittest.mock import patch

import fitz

import app
from hmu import batch
from hmu.batch import worker as batch_worker
from hmu.detect import names, pipeline, proposals
from hmu.jobs import store
from hmu.pdf import export as pdf_export, text as pdf_text


def protect(job, page_number, rect):
    """Mark a rect as protected clinical text the way prepare does: in the page analysis cache ensure_job reloads."""
    cache = Path(job) / 'analysis_private' / f'{page_number}.json'
    analysis = json.loads(cache.read_text(encoding='utf8'))
    analysis['protected_rects'] = [list(rect)]
    store.save_json(cache, analysis)


def make_pdf(path, text='Ho ten: Nguyen Van An'):
    path.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open() as doc:
        page = doc.new_page(width=500, height=300)
        page.insert_text((30, 50), text)
        page.insert_text((30, 120), 'Clinical C34 / Glucose 5.2')
        doc.save(path)
    return path


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / 'queue' / 'queue.sqlite3'

    def enqueue_and_claim(self, source):
        ident = batch.enqueue(self.db, [source])[0]
        return ident, batch.claim_next(self.db)

    def process(self, row, ocr_text='Clinical C34 / Glucose 5.2'):
        with patch('hmu.qc.ocr_pdf_pages', return_value={1: (ocr_text, [])}):
            return batch_worker.process_job(row, ocr_workers=1, render_workers=1)


class PatientFolderSeedTests(Fixture):
    def test_worker_seeds_prepare_with_its_own_patient_folder_name(self):
        source = make_pdf(self.root / 'Data_Root' / '9900000002_TRẦN_THỊ_MẪU' / 'a.pdf')
        _, row = self.enqueue_and_claim(source)
        seen = {}
        real = pipeline.prepare

        def spy(*args, **kwargs):
            seen.update(kwargs)
            return real(*args, **kwargs)

        with patch('hmu.detect.pipeline.prepare', spy):
            self.process(row)
        self.assertIn('TRẦN THỊ MẪU', (seen.get('external_seeds') or {}).get('PATIENT_NAME', []))

    def test_folder_without_a_person_name_adds_no_patient_seed(self):
        source = make_pdf(self.root / 'input' / 'a.pdf')
        _, row = self.enqueue_and_claim(source)
        seen = {}
        real = pipeline.prepare

        def spy(*args, **kwargs):
            seen.update(kwargs)
            return real(*args, **kwargs)

        with patch('hmu.detect.pipeline.prepare', spy):
            self.process(row)
        self.assertFalse((seen.get('external_seeds') or {}).get('PATIENT_NAME'))


class FolderNameConfirmationTests(Fixture):
    def prepare(self, text, seeds):
        source = make_pdf(self.root / 'src.pdf', text)
        return pipeline.prepare(source, self.root / 'job', case_xml_index=[], external_seeds=seeds)

    def patient_proposals(self, data):
        return [q for q in data['pages'][0]['proposals'] if q['kind'] == 'PATIENT_NAME']

    def test_full_name_from_patient_folder_is_masked_even_without_a_label(self):
        data = self.prepare('Thu tien TRAN THI LUYEN 150000', {'PATIENT_NAME': ['TRAN THI LUYEN']})
        found = self.patient_proposals(data)
        self.assertTrue(found, 'the seeded name must be detected')
        self.assertTrue(all(q['selected'] for q in found), [(q['rule'], q['selected']) for q in found])
        self.assertTrue(all('confirmed_folder_name' in q['rule'] for q in found))

    def test_two_word_folder_name_still_needs_context(self):
        data = self.prepare('Thu tien LE HOA 150000', {'PATIENT_NAME': ['LE HOA']})
        self.assertFalse(any(q['selected'] for q in self.patient_proposals(data)))

    def test_other_patients_name_is_not_confirmed_by_this_folder(self):
        data = self.prepare('Thu tien NGUYEN VAN BINH 150000', {'PATIENT_NAME': ['TRAN THI LUYEN']})
        self.assertFalse(any('confirmed_folder_name' in q['rule'] for q in self.patient_proposals(data)))


def words_line(words, y0=100, height=10, start=50, space=3):
    """chars + word boxes for words laid out on one line: ([(offset,line,bbox,ch)], [Rect per word])."""
    chars, boxes, x, offset = [], [], start, 0
    for word in words:
        x0 = x
        for ch in word:
            chars.append((offset, 1, (x, y0, x + 5, y0 + height), ch))
            x += 5
            offset += 1
        boxes.append(fitz.Rect(x0, y0, x, y0 + height))
        x += space
    return chars, boxes


class AddressCompletionTests(unittest.TestCase):
    """Real pages: words of the address line sit far from the matched span in the page text, so they stay unmasked."""

    def test_holes_between_masked_pieces_of_one_address_line_are_filled(self):
        chars, w = words_line(['Dia', 'chi:', 'Xa', 'Nam', 'Thanh', 'Hoa', 'Viet'])
        out = names.complete_address_rects([list(w[2] | w[3]), list(w[5] | w[6])], chars)
        self.assertEqual(len(out), 1)
        self.assertTrue(fitz.Rect(out[0]).contains(w[4]), 'the skipped word must be covered')
        self.assertFalse(fitz.Rect(out[0]).intersects(w[1]), 'the label must stay readable')

    def test_viet_nam_is_completed_when_nam_is_missing(self):
        chars, w = words_line(['Xa', 'Phu', 'Viet', 'Nam', 'Khoa'])
        out = names.complete_address_rects([list(w[0] | w[2])], chars)
        self.assertTrue(fitz.Rect(out[0]).contains(w[3]))
        self.assertFalse(fitz.Rect(out[0]).intersects(w[4]), 'the next field label must not be swallowed')

    def test_a_far_away_piece_or_another_line_is_left_alone(self):
        chars, w = words_line(['Xa', 'Phu', 'a', 'b', 'c', 'd', 'e', 'Hoa'])
        pieces = [list(w[0] | w[1]), list(w[7])]
        self.assertEqual(len(names.complete_address_rects(pieces, chars)), 2)
        other = [list(fitz.Rect(50, 300, 70, 310))]
        self.assertEqual(names.complete_address_rects(other, chars), other)

    def test_nam_after_a_word_other_than_viet_is_not_added(self):
        chars, w = words_line(['Xa', 'Phu', 'Nam'])
        out = names.complete_address_rects([list(w[0] | w[1])], chars)
        self.assertFalse(fitz.Rect(out[0]).intersects(w[2]))


class QcFeedbackTests(Fixture):
    """Output OCR still reads a labelled identifier the source analysis missed: mask it, export again, verify once more."""

    def finding(self, **kw):
        return dict(
            page=1,
            kind='ADDRESS_VN',
            text='Xa Phu Ha Noi',
            rects=[[40, 200, 120, 215]],
            rule='v20_strict_field',
            reason='visible_output_candidate',
            **kw,
        )

    def job(self):
        job = self.root / 'job'
        pipeline.prepare(make_pdf(self.root / 'src.pdf', 'Dia chi: Xa Phu'), job, case_xml_index=[])
        return job

    def test_apply_qc_feedback_masks_the_finding_rect_and_keeps_export_valid(self):
        job = self.job()
        before = store.ensure_job(job)['revision']
        added = proposals.apply_qc_feedback(job, [self.finding()])
        self.assertEqual([(a['page'], a['kind']) for a in added], [(1, 'ADDRESS_VN')])
        review = store.ensure_job(job)
        proposal = [q for q in review['pages'][0]['proposals'] if q['rule'] == 'qc_feedback:v20_strict_field']
        self.assertEqual(len(proposal), 1)
        self.assertTrue(proposal[0]['selected'])
        self.assertEqual(proposal[0]['rects'], [[40, 200, 120, 215]])
        self.assertEqual(review['revision'], before + 1)
        pdf_export.export(job, draft=True)

    def test_feedback_never_masks_protected_clinical_text(self):
        job = self.job()
        protect(job, 1, [60, 205, 80, 212])
        self.assertEqual(proposals.apply_qc_feedback(job, [self.finding()]), [])

    def test_the_same_finding_is_not_added_twice(self):
        job = self.job()
        proposals.apply_qc_feedback(job, [self.finding()])
        self.assertEqual(proposals.apply_qc_feedback(job, [self.finding()]), [])

    def test_worker_applies_feedback_once_for_labelled_candidates_only(self):
        # The source page has no readable address (as on real pages); only the OCR of the exported PDF reads one.
        source = make_pdf(self.root / 'input' / 'a.pdf', 'Phieu kham')
        _, row = self.enqueue_and_claim(source)
        with fitz.open(make_pdf(self.root / 'ocr_view.pdf', 'Dia chi: Xa Phu, Ha Noi')) as doc:
            native = pdf_text.char_map(doc[0])
        with patch('hmu.qc.ocr_pdf_pages', return_value={1: native}):
            result = batch_worker.process_job(row, ocr_workers=1, render_workers=1)
        self.assertTrue(
            result['qc_feedback'], 'a labelled address still readable on the output must trigger one fix-up pass'
        )
        self.assertTrue(all(i['rule'] == 'v20_strict_field' for i in result['qc_feedback']))
        self.assertEqual(result['state'], 'NEEDS_REVIEW')

    def test_worker_stops_after_two_passes_and_when_nothing_new_is_found(self):
        source = make_pdf(self.root / 'input' / 'a.pdf', 'Phieu kham')
        _, row = self.enqueue_and_claim(source)
        views = []
        for name, y in (('first', 50), ('second', 90)):
            pdf = self.root / f'{name}.pdf'
            with fitz.open() as doc:
                doc.new_page(width=500, height=300).insert_text((30, y), 'Dia chi: Xa Phu, Ha Noi')
                doc.save(pdf)
            with fitz.open(pdf) as doc:
                views.append({1: pdf_text.char_map(doc[0])})
        with patch('hmu.qc.ocr_pdf_pages', side_effect=[views[0], views[1], views[1], views[1]]) as ocr:
            result = batch_worker.process_job(row, ocr_workers=1, render_workers=1)
        self.assertEqual(len(result['qc_feedback']), 2, 'a value that shows up again elsewhere needs a second pass')
        self.assertEqual(ocr.call_count, 3, 'verify, fix-up verify, second fix-up verify: never a third pass')

    def test_unlabelled_candidates_are_left_for_a_human(self):
        self.assertEqual(
            batch_worker.feedback_candidates(
                [
                    dict(
                        page=1,
                        kind='PERSON_NAME_UNCLASSIFIED',
                        rule='v20_unlabelled_person_review:CONTEXT_REQUIRED_REVIEW',
                        reason='visible_output_candidate',
                        rects=[[1, 1, 5, 5]],
                    ),
                    dict(
                        page=1,
                        kind='PATIENT_NAME',
                        rule='v20_strict_field:GEOMETRY_REQUIRED_REVIEW',
                        reason='visible_output_candidate',
                        rects=[[1, 1, 5, 5]],
                    ),
                    dict(
                        page=1,
                        kind='ADDRESS_VN',
                        rule='v20_strict_field',
                        reason='unselected_source_candidate',
                        rects=[[1, 1, 5, 5]],
                    ),
                    dict(
                        page=1, kind='ADDRESS_VN', rule='v20_strict_field', reason='visible_output_candidate', rects=[]
                    ),
                ]
            ),
            [],
        )


class ClinicalOverlapTests(Fixture):
    def prepared_job(self):
        job = self.root / 'job'
        data = pipeline.prepare(make_pdf(self.root / 'src.pdf'), job, case_xml_index=[])
        chosen = next(q for q in data['pages'][0]['proposals'] if q['selected'] and q['rects'])
        protect(job, 1, chosen['rects'][0])
        return job, chosen

    def test_deselect_clinical_overlaps_lets_draft_export_proceed(self):
        job, chosen = self.prepared_job()
        with self.assertRaisesRegex(ValueError, 'Clinical overlap'):
            pdf_export.export(job, draft=True)
        deselected = proposals.deselect_clinical_overlaps(job)
        self.assertEqual([(d['page'], d['id']) for d in deselected], [(1, chosen['id'])])
        review = store.ensure_job(job)
        self.assertFalse(next(q for q in review['pages'][0]['proposals'] if q['id'] == chosen['id'])['selected'])
        pdf_export.export(job, draft=True)

    def test_manual_rect_over_clinical_text_is_still_refused(self):
        job, chosen = self.prepared_job()
        review = store.ensure_job(job)
        for q in review['pages'][0]['proposals']:
            q['selected'] = False
        review['pages'][0]['manual_rects'] = [list(chosen['rects'][0])]
        store.save_json(job / 'review.json', review)
        self.assertEqual(proposals.deselect_clinical_overlaps(job), [])
        with self.assertRaisesRegex(ValueError, 'Clinical overlap'):
            pdf_export.export(job, draft=True)

    def test_worker_turns_overlap_into_reviewable_findings_instead_of_failure(self):
        source = make_pdf(self.root / 'input' / 'a.pdf')
        _, row = self.enqueue_and_claim(source)
        real = pipeline.prepare

        def prepare_with_overlap(*args, **kwargs):
            data = real(*args, **kwargs)
            job = Path(args[1])
            chosen = next(q for q in data['pages'][0]['proposals'] if q['selected'] and q['rects'])
            protect(job, 1, chosen['rects'][0])
            return data

        with patch('hmu.detect.pipeline.prepare', prepare_with_overlap):
            result = self.process(row, ocr_text='Ho ten: Nguyen Van An Clinical C34')
        self.assertEqual(result['state'], 'NEEDS_REVIEW')
        self.assertEqual(len(result['auto_deselected']), 1)
        self.assertEqual(result['auto_deselected'][0]['page'], 1)
        self.assertTrue(any(f['reason'] == 'unselected_source_candidate' for f in result['verification']['findings']))


class BlockedFileDetailTests(Fixture):
    def blocked_job(self):
        source = make_pdf(self.root / 'input' / 'a.pdf')
        ident, row = self.enqueue_and_claim(source)
        result = self.process(row)
        batch.finish_worker(self.db, ident, result)
        job = Path(row['job_dir']) / 'review'
        store.approve_all_pages(job)
        qc_path = job / 'output_verification_private.json'
        qc = json.loads(qc_path.read_text(encoding='utf8'))
        qc['findings'] = [
            dict(
                id='f1',
                page=1,
                kind='PATIENT_NAME',
                text='SECRET PATIENT NAME',
                rects=[],
                reason='visible_output_candidate',
            ),
            dict(
                id='f2',
                page=1,
                kind='ADDRESS_VN',
                text='SECRET ADDRESS',
                rects=[],
                reason='unselected_source_candidate',
            ),
        ]
        qc['unreadable_pages'] = []
        qc['status'] = 'NEEDS_REVIEW'
        store.save_json(qc_path, qc)
        return ident, source, job

    def test_polling_summary_lists_page_kind_reason_but_never_text(self):
        ident, _, _ = self.blocked_job()
        with batch._db(self.db) as con:
            con.execute(
                'UPDATE jobs SET result_json=json_set(result_json,?,json(?)) WHERE id=?',
                (
                    '$.verification.findings',
                    json.dumps(
                        [
                            dict(
                                id='f1',
                                page=1,
                                kind='PATIENT_NAME',
                                text='SECRET PATIENT NAME',
                                rects=[],
                                reason='visible_output_candidate',
                            ),
                            dict(
                                id='f2',
                                page=3,
                                kind='ADDRESS_VN',
                                text='SECRET ADDRESS',
                                rects=[],
                                reason='unselected_source_candidate',
                            ),
                        ]
                    ),
                    ident,
                ),
            )
        summary = batch.list_jobs(self.db, details=False)[0]
        self.assertEqual(
            summary['result']['verification']['issues'],
            [
                dict(page=1, kind='PATIENT_NAME', reason='visible_output_candidate'),
                dict(page=3, kind='ADDRESS_VN', reason='unselected_source_candidate'),
            ],
        )
        self.assertNotIn('SECRET', json.dumps(summary))

    def test_blocked_release_names_page_and_field_of_every_unresolved_warning(self):
        ident, source, _ = self.blocked_job()
        out = batch.release_folder(self.db, [str(source.parent)], self.root / 'delivery')
        self.assertEqual(out['exported'], [])
        pending = out['pending'][0]
        self.assertEqual(pending['id'], ident)
        self.assertEqual(
            pending['issues'],
            [
                dict(page=1, kind='PATIENT_NAME', reason='visible_output_candidate'),
                dict(page=1, kind='ADDRESS_VN', reason='unselected_source_candidate'),
            ],
        )
        self.assertNotIn('SECRET', json.dumps(out))

    def test_resolved_warnings_are_not_listed_as_blocking(self):
        ident, source, job = self.blocked_job()
        review = store.ensure_job(job)
        batch.resolve_finding(
            self.db,
            ident,
            expected_revision=review['revision'],
            finding_id='f1',
            reason='Verified clinical text',
            reviewer='tester',
        )
        out = batch.release_folder(self.db, [str(source.parent)], self.root / 'delivery')
        self.assertEqual([i['kind'] for i in out['pending'][0]['issues']], ['ADDRESS_VN'])


class CoordinatorNoiseTests(Fixture):
    def test_second_coordinator_exits_quietly_when_one_is_already_running(self):
        batch._ensure_schema(self.db)
        with batch.queue_lock(self.db):
            self.assertEqual(
                batch.run_if_idle(self.db, jobs=1, ocr_workers=1, render_workers=1), {'already_running': True}
            )


if __name__ == '__main__':
    unittest.main()
