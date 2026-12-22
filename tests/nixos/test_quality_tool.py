"""benchmarks/nixos_quality.py: the pixel test, the Windows/Linux comparison and its exit code."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz

from benchmarks import nixos_quality


def label(i, kind='PATIENT_NAME', masked=True, action='must_redact', testable=True):
    return {
        'id': f'f-p1-{kind}-{i}', 'page': 1, 'kind': kind, 'action': action, 'text': f'text {i}', 'rects': [[10, 10, 50, 20]],
        'coverage': 1.0 if masked else 0.4, 'testable': testable, 'masked': masked,
    }  # fmt: skip


def recording(labels, seconds=10.0, findings=0, digest='d1'):
    return {
        'labels_sha256': digest,
        'files': {
            'f.pdf': {
                'pages': 1,
                'seconds': {'total': seconds},
                'qc_findings': findings,
                'proposals': [],
                'labels': labels,
            }
        },
    }


class CoverageTests(unittest.TestCase):
    def page(self, fill_rects, ink=(0, 0, 0)):
        doc = fitz.open()
        self.addCleanup(doc.close)
        page = doc.new_page(width=200, height=100)
        page.draw_rect(fitz.Rect(10, 10, 90, 30), color=None, fill=ink)  # "ink"
        for rect in fill_rects:
            page.draw_rect(fitz.Rect(rect), color=None, fill=(1, 1, 1))
        return page

    def test_ink_is_not_covered_and_a_white_fill_over_it_is(self):
        rect = [10, 10, 90, 30]
        self.assertAlmostEqual(nixos_quality.coverage(self.page([]), rect), 0.0, places=2)
        self.assertAlmostEqual(nixos_quality.coverage(self.page([[5, 5, 95, 35]]), rect), 1.0, places=2)

    def test_half_covered_counts_half(self):
        self.assertAlmostEqual(nixos_quality.coverage(self.page([[0, 0, 50, 100]]), [10, 10, 90, 30]), 0.5, delta=0.03)

    def test_paper_that_is_not_pure_white_is_not_fill(self):
        self.assertLess(nixos_quality.coverage(self.page([], ink=(0.9, 0.9, 0.9)), [10, 10, 90, 30]), 0.01)

    def test_a_rect_thinner_than_a_pixel_still_measures(self):
        self.assertAlmostEqual(nixos_quality.coverage(self.page([[5, 5, 95, 35]]), [10, 10, 10.2, 30]), 1.0, places=2)


class CompareTests(unittest.TestCase):
    def run_compare(self, win, here):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name, rec in (('win.json', win), ('here.json', here)):
                path = Path(tmp) / name
                path.write_text(json.dumps(rec), encoding='utf8')
                paths.append(path)
            lines = []
            code = nixos_quality.compare(*paths, write=lines.append)
        return code, '\n'.join(lines)

    def test_identical_recordings_are_ok(self):
        rec = recording([label(1), label(2, 'PHONE_NUMBER_VN', masked=False)])
        code, out = self.run_compare(rec, copy.deepcopy(rec))
        self.assertEqual(code, 0, out)
        self.assertIn('SCAN QUALITY OK', out)
        self.assertNotIn('FAIL', out)

    def test_a_label_masked_on_windows_and_visible_here_fails(self):
        win = recording([label(1), label(2, 'PHONE_NUMBER_VN')])
        here = recording([label(1), label(2, 'PHONE_NUMBER_VN', masked=False)])
        code, out = self.run_compare(win, here)
        self.assertEqual(code, 1, out)
        self.assertNotIn('SCAN QUALITY OK', out)
        self.assertIn('SCAN QUALITY FAIL: 1 labels', out)
        self.assertIn('f-p1-PHONE_NUMBER_VN-2', out)
        row = next(l for l in out.splitlines() if l.startswith('PHONE_NUMBER_VN'))
        self.assertEqual(row.split()[1:], ['1', '1', '0', '1', '0'])  # labels, Windows, here, leaked here only, both

    def test_masking_more_than_windows_is_accepted(self):
        win = recording([label(1, masked=False)])
        here = recording([label(1, masked=True)])
        code, out = self.run_compare(win, here)
        self.assertEqual(code, 0, out)
        self.assertIn('SCAN QUALITY OK', out)

    def test_a_label_visible_on_both_sides_is_information_not_a_failure(self):
        win = recording([label(1, masked=False)])
        code, out = self.run_compare(win, copy.deepcopy(win))
        self.assertEqual(code, 0, out)
        self.assertIn('visible on BOTH sides', out)
        self.assertIn('f-p1-PATIENT_NAME-1', out)

    def test_untestable_labels_are_left_out(self):
        win = recording([label(1, testable=False)])
        here = recording([label(1, masked=False, testable=False)])
        code, out = self.run_compare(win, here)
        self.assertEqual(code, 0, out)
        self.assertIn('1 labels are untestable', out)

    def test_a_different_corpus_cannot_be_compared(self):
        code, out = self.run_compare(recording([label(1)]), recording([label(1)], digest='other'))
        self.assertEqual(code, 1)
        self.assertIn('CORPUS DIFFERS', out)
        self.assertNotIn('SCAN QUALITY OK', out)

    def test_preserved_values_qc_warnings_and_time_ratio_are_reported(self):
        win = recording([label(1, 'LAB_GLUCOSE', action='must_preserve', masked=False)], seconds=10, findings=2)
        here = recording([label(1, 'LAB_GLUCOSE', action='must_preserve', masked=True)], seconds=40, findings=5)
        code, out = self.run_compare(win, here)
        self.assertEqual(code, 0, out)  # information only: neither a masked clinical value nor slowness fails the run
        row = next(l for l in out.splitlines() if l.startswith('LAB_GLUCOSE'))
        self.assertEqual(row.split()[1:], ['1', '0', '1'])
        self.assertIn('QC warnings: Windows 2, here 5', out)
        self.assertIn('ratio 4.00', out)
        self.assertIn('SLOWER THAN 3x', out)


class RecordTests(unittest.TestCase):
    """record on a one-file corpus with an OCR that reads nothing: every scan page falls back to a full-page mask."""

    def test_record_writes_every_field_compare_needs(self):
        blind = patch(
            'hmu.detect.pipeline.ocr_pdf_pages', side_effect=lambda pdf, pages, *a, **kw: {n: ('', []) for n in pages}
        )
        with (
            tempfile.TemporaryDirectory() as tmp,
            blind,
            patch(
                'hmu.jobs.store.ocr_pdf_pages', side_effect=lambda pdf, pages, *a, **kw: {n: ('', []) for n in pages}
            ),
            patch('hmu.qc.ocr_pdf_pages', side_effect=lambda pdf, pages, *a, **kw: {n: ('', []) for n in pages}),
            patch('hmu.detect.pipeline.ocr_settings_fingerprint', return_value='fp'),
            patch('hmu.jobs.store.ocr_settings_fingerprint', return_value='fp'),
            patch('hmu.qc.ocr_settings_fingerprint', return_value='fp'),
        ):
            out = Path(tmp) / 'q.json'
            nixos_quality.record(out, only=['bn_hanhchinh_a'])
            rec = json.loads(out.read_text(encoding='utf8'))
            self.assertEqual(list(rec['files']), ['bn_hanhchinh_a.pdf'])
            f = rec['files']['bn_hanhchinh_a.pdf']
            for key in ('pages', 'seconds', 'qc_status', 'qc_findings', 'proposals', 'labels'):
                self.assertIn(key, f)
            self.assertEqual(set(f['seconds']), {'prepare', 'export', 'verify', 'total'})
            self.assertEqual(len(f['labels']), 8 * 9)
            self.assertTrue(all(p['kind'] == 'SCAN_PAGE' and p['selected'] for p in f['proposals']))
            # a blank page hides everything, including the clinical values (which is why preserved values are reported)
            self.assertTrue(all(l['masked'] for l in f['labels']), [l for l in f['labels'] if not l['masked']][:2])
            self.assertRegex(rec['labels_sha256'], r'^[0-9a-f]{64}$')
            lines = []
            self.assertEqual(nixos_quality.compare(out, out, write=lines.append), 0)
            self.assertIn('SCAN QUALITY OK', '\n'.join(lines))


if __name__ == '__main__':
    unittest.main()
