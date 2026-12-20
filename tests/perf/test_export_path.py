"""Export reads each job file once, never hashes a pixmap per page, and writes the same pages as before.

`_old_page_image` is the image step of hmu.pdf.export as it was before Task 8, copied verbatim; it is the reference for
the pages, the QC json, the audit and the size of the exported file.
"""

import copy
import hashlib
import json
import shutil
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

import fitz

from benchmarks.benchmark_workflow import build_pdf
from hmu.detect import pipeline
from hmu.jobs import audit, store
from hmu.jobs.store import save_json
from hmu.pdf import export as pdf_export
from hmu.pdf import redact, watermark
from perf.counters import count_calls

# json.loads of one export of a 10-page native file: 21 before Task 8 (review.json once, every analysis file twice:
# ensure_job and then the audit). The same file at 30 pages: 61.
PAGES = 10


def _old_page_image(final, page, pix, last):
    image_xref = page.insert_image(page.rect, pixmap=pix)
    # Compress once per image instead of retaining raw RGB for the whole document.
    if final.xref_get_key(image_xref, 'Filter')[0] == 'null':
        final.update_stream(image_xref, zlib.compress(pix.samples, 1), compress=False)
        final.xref_set_key(image_xref, 'Filter', '/FlateDecode')


def _pixels(path, dpi=100):
    with fitz.open(path) as doc:
        return [hashlib.sha256(p.get_pixmap(dpi=dpi, alpha=False).samples).hexdigest() for p in doc]


def _streams(path):
    """The decoded image of every page: what a viewer shows, whatever the file structure."""
    with fitz.open(path) as doc:
        return [hashlib.sha256(doc.xref_stream(p.get_images()[0][0])).hexdigest() for p in doc]


class ExportPathTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def prepared(self, kind, pages, name=None):
        name = name or f'{kind}_{pages}'
        source = self.tmp / f'{name}.pdf'
        build_pdf(source, pages, kind)
        job = self.tmp / f'job_{name}'
        pipeline.prepare(source, job, study_id='T8')
        return job

    def clone(self, job, name):
        target = self.tmp / name
        shutil.copytree(job, target)
        return target

    def export_old(self, job):
        with patch.object(pdf_export, '_page_image', _old_page_image):
            return pdf_export.export(job, approve_all=True)

    # -- reads -----------------------------------------------------------------------------------------------------

    def test_export_json_loads(self):
        job = self.prepared('native', PAGES)
        files = 1 + len(list((job / 'analysis_private').glob('*.json')))
        with count_calls('json.loads') as loads:
            pdf_export.export(job, approve_all=True)
        self.assertEqual(files, PAGES + 1)
        self.assertLessEqual(loads['total'], files)

    def test_export_without_approve_all_reads_once_too(self):
        job = self.prepared('native', 4)
        with count_calls('json.loads') as loads:
            pdf_export.export(job, draft=True)
        self.assertLessEqual(loads['total'], 5)

    def test_analyses_over_the_budget_are_read_again_and_the_audit_is_the_same(self):
        job = self.prepared('native', 4)
        one = self.clone(job, 'one')
        two = self.clone(job, 'two')
        with patch.object(store, 'ANALYSIS_KEEP_BYTES', 0), count_calls('json.loads') as loads:
            pdf_export.export(one, approve_all=True)
        self.assertEqual(loads['total'], 1 + 4 + 4)
        pdf_export.export(two, approve_all=True)
        self.assertEqual((one / 'AUDIT_SUMMARY.md').read_bytes(), (two / 'AUDIT_SUMMARY.md').read_bytes())

    def test_audit_with_and_without_the_analyses_is_the_same(self):
        job = self.prepared('native', 3)
        analyses = {}
        data = store.ensure_job(job, analyses)
        self.assertEqual(sorted(analyses), [1, 2, 3])
        applied = {}
        with fitz.open(job / 'working_private.pdf') as doc:
            for pn, (page, review) in enumerate(zip(doc, data['pages']), 1):
                rects = redact.apply_review_to_page(page, review, pn)[0]
                applied[pn] = [list(fitz.Rect(r) * page.rotation_matrix) for r in rects]
        applied['snapshot'] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        audit.generate_audit_markdown(job, data, applied_pages=applied)
        plain = (job / 'AUDIT_SUMMARY.md').read_bytes()
        audit.generate_audit_markdown(job, data, applied_pages=applied, analyses=analyses)
        self.assertEqual((job / 'AUDIT_SUMMARY.md').read_bytes(), plain)
        self.assertEqual(analyses, {})  # the audit lets go of a page once it has used it

    def test_export_audit_once(self):
        job = self.prepared('native', 3)
        with count_calls('hmu.pdf.export.generate_audit_markdown') as calls:
            pdf_export.export(job, approve_all=True)
        self.assertEqual(calls['total'], 1)

    def test_review_is_validated_once_after_approve_all(self):
        job = self.prepared('native', 3)
        with (
            count_calls('hmu.jobs.store.validate_review') as inner,
            count_calls('hmu.pdf.export.validate_review') as outer,
        ):
            pdf_export.export(job, approve_all=True)
        self.assertEqual(inner['total'] + outer['total'], 1)

    def test_without_approve_all_the_review_is_still_validated(self):
        job = self.prepared('native', 2)
        review = json.loads((job / 'review.json').read_text(encoding='utf8'))
        review['pages'][0]['text_sha256'] = '0' * 64
        save_json(job / 'review.json', review)
        for approve_all in (False, True):
            with self.subTest(approve_all=approve_all), self.assertRaisesRegex(ValueError, 'text changed'):
                pdf_export.export(job, draft=True, approve_all=approve_all)

    def test_a_case_validates_each_file_once(self):
        source = self.tmp / 'case'
        source.mkdir()
        for i in range(2):
            build_pdf(source / f'doc_{i}.pdf', 2, 'native')
        job = self.tmp / 'case_job'
        pipeline.prepare_case(source, job, study_id='T8')
        with (
            count_calls('hmu.jobs.store.validate_review') as inner,
            count_calls('hmu.pdf.export.validate_review') as outer,
        ):
            result = pdf_export.export_case(job, approve_all=True)
        self.assertEqual(result['count'], 2)
        self.assertEqual(inner['total'] + outer['total'], 4)  # 2 in approve_all_pages, 2 in the loop; none in the pair

    # -- the image step --------------------------------------------------------------------------------------------

    def test_export_no_md5_per_page(self):
        # insert_image(pixmap=...) always hashes with fz_md5_pixmap2 (about 25-55 ms a page); the image object is
        # written directly, so there is no hash at all.
        for kind in ('native', 'vector'):
            with self.subTest(kind=kind):
                job = self.prepared(kind, 5)
                with count_calls('pymupdf.mupdf.fz_md5_pixmap2') as md5:
                    pdf_export.export(job, approve_all=True)
                self.assertEqual(md5['total'], 0)

    def test_export_proves_each_watermark_page_once(self):
        job = self.prepared('watermark', 3)
        with count_calls('hmu.pdf.redact._watermark_proof') as proofs:
            pdf_export.export(job, approve_all=True)
        self.assertEqual(proofs['total'], 3)

    # -- same output -----------------------------------------------------------------------------------------------

    def same_as_before(self, job, case=False):
        old_job = self.clone(job, 'old_' + job.name)
        new_job = self.clone(job, 'new_' + job.name)
        if case:
            with patch.object(pdf_export, '_page_image', _old_page_image):
                old = pdf_export.export_case(old_job, approve_all=True)
            new = pdf_export.export_case(new_job, approve_all=True)
            pairs = list(zip(old['outputs'], new['outputs']))
            qcs = list(zip(old['qcs'], new['qcs']))
        else:
            old_out, old_qc = self.export_old(old_job)
            new_out, new_qc = pdf_export.export(new_job, approve_all=True)
            pairs, qcs = [(str(old_out), str(new_out))], [(old_qc, new_qc)]
        for old_pdf, new_pdf in pairs:
            self.assertEqual(_pixels(new_pdf), _pixels(old_pdf))
            self.assertEqual(_pixels(new_pdf, 200), _pixels(old_pdf, 200))
            self.assertEqual(_streams(new_pdf), _streams(old_pdf))
            self.assertLessEqual(Path(new_pdf).stat().st_size, 1.15 * Path(old_pdf).stat().st_size)
            with fitz.open(new_pdf) as result:
                self.assertFalse(any(p.get_text().strip() for p in result))
                self.assertEqual(result.embfile_count(), 0)
        for old_qc, new_qc in qcs:
            drop = lambda qc: {k: v for k, v in qc.items() if k != 'output_sha256'}
            self.assertEqual(drop(new_qc), drop(old_qc))
        self.assertEqual((new_job / 'AUDIT_SUMMARY.md').read_bytes(), (old_job / 'AUDIT_SUMMARY.md').read_bytes())
        return pairs

    def test_export_raster_identical(self):
        for kind, pages in (('native', 4), ('vector', 3), ('watermark', 2)):
            with self.subTest(kind=kind):
                pairs = self.same_as_before(self.prepared(kind, pages))
                if kind == 'watermark':
                    with fitz.open(pairs[0][1]) as result:  # the mark is not in the pixels of the new file either
                        self.assertEqual(len(result), pages)

    def test_export_case_raster_identical(self):
        source = self.tmp / 'case'
        source.mkdir()
        for i in range(3):
            build_pdf(source / f'doc_{i}.pdf', 2, 'native')
        job = self.tmp / 'case_job'
        pipeline.prepare_case(source, job, study_id='T8')
        self.same_as_before(job, case=True)

    def test_repeated_pages_are_one_image_and_the_file_is_not_larger(self):
        # pages: 1, 1 again (adjacent), 2, 1 again (not adjacent); the old md5 made two images of them
        source = self.tmp / 'abab.pdf'
        build_pdf(source, 2, 'nativeunique')
        with fitz.open(source) as doc:
            doc.fullcopy_page(0)
            doc.move_page(2, 1)
            doc.fullcopy_page(0)
            doc.save(self.tmp / 'abab2.pdf')
        job = self.tmp / 'job_abab'
        pipeline.prepare(self.tmp / 'abab2.pdf', job, study_id='T8')
        old_job = self.clone(job, 'old_abab')
        new_job = self.clone(job, 'new_abab')
        old_out, _ = self.export_old(old_job)
        new_out, _ = pdf_export.export(new_job, approve_all=True)
        self.assertEqual(_pixels(new_out), _pixels(old_out))
        with fitz.open(new_out) as new, fitz.open(old_out) as old:
            self.assertEqual(len({p.get_images()[0][0] for p in new}), len({p.get_images()[0][0] for p in old}))
        self.assertLessEqual(new_out.stat().st_size, 1.15 * old_out.stat().st_size)

    def test_a_stream_of_one_page_is_not_shared_with_a_different_page(self):
        job = self.prepared('nativeunique', 3)
        out, _ = pdf_export.export(job, approve_all=True)
        self.assertEqual(len(set(_pixels(out))), 3)
        with fitz.open(out) as result:
            self.assertEqual(len({p.get_images()[0][0] for p in result}), 3)

    # -- rider R-e -------------------------------------------------------------------------------------------------

    def test_a_given_proof_with_null_stream_xrefs_is_refused_like_the_old_path(self):
        path = self.tmp / 'wm.pdf'
        build_pdf(path, 1, 'watermark')
        with fitz.open(path) as doc:
            page = doc[0]
            marks = watermark.rotated_watermark_rects(page)
            proof = watermark._watermark_proof(page)
            review = {
                'proposals': [
                    {
                        'kind': 'WATERMARK_TEXT',
                        'selected': True,
                        'clinical_overlap': False,
                        'rects': [rect],
                        'stream_xrefs': None,
                    }
                    for _, rect in marks
                ],
                'manual_rects': [],
            }
            for given in ({}, {'watermark_proof': proof}):
                with self.subTest(given=bool(given)), self.assertRaisesRegex(ValueError, 'UNSAFE_WATERMARK_REMOVAL'):
                    redact.apply_review_to_page(page, copy.deepcopy(review), 1, **given)


if __name__ == '__main__':
    unittest.main()
