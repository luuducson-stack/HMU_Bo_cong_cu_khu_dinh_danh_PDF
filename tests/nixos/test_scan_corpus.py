"""The synthetic scan corpus: deterministic, image-only, and its ground-truth rects sit on real ink."""

import hashlib
import json
import random
import re
import tempfile
import unittest
from pathlib import Path

import fitz

from benchmarks import scan_corpus
from benchmarks.nixos_quality import coverage
from hmu.detect.recognizers import analyze_hmu_document


class ScanCorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.dir = Path(cls.temp.name)
        cls.corpus = scan_corpus.build_corpus(cls.dir)
        cls.labels = [l for case in cls.corpus['cases'] for l in case['labels']]

    def kind(self, kind):
        return [l for l in self.labels if l['kind'] == kind]

    def test_four_to_six_files_of_about_forty_pages_without_a_text_layer(self):
        cases = self.corpus['cases']
        self.assertTrue(4 <= len(cases) <= 6)
        self.assertEqual(sum(len(c['pages']) for c in cases), 40)
        for case in cases:
            with fitz.open(self.dir / case['file']) as doc:
                self.assertEqual(len(doc), len(case['pages']))
                for page in doc:
                    self.assertEqual(page.get_text().strip(), '')
                    self.assertEqual(len(page.get_images()), 1)
                    self.assertEqual((page.rect.width, page.rect.height), (595, 842))

    def test_labels_file_matches_the_returned_labels_and_the_accuracy_format(self):
        on_disk = json.loads((self.dir / 'labels.json').read_text(encoding='utf8'))
        self.assertEqual(on_disk, json.loads(json.dumps(self.corpus)))
        for case in on_disk['cases']:
            self.assertEqual(case['source_sha256'], hashlib.sha256((self.dir / case['file']).read_bytes()).hexdigest())
            for label in case['labels']:
                self.assertIn(label['action'], ('must_redact', 'must_preserve'))
                self.assertTrue(1 <= label['page'] <= len(case['pages']))
                self.assertTrue(label['rects'] and all(len(r) == 4 for r in label['rects']))

    def test_every_field_kind_is_covered_many_times(self):
        for kind in scan_corpus.REDACT_KINDS:
            self.assertGreaterEqual(len(self.kind(kind)), 30, kind)
        for kind in scan_corpus.PRESERVE_KINDS:
            self.assertEqual(len(self.kind(kind)), 40, kind)
        redact = {l['action'] for l in self.labels if l['kind'] in scan_corpus.REDACT_KINDS}
        keep = {l['action'] for l in self.labels if l['kind'] in scan_corpus.PRESERVE_KINDS}
        self.assertEqual((redact, keep), ({'must_redact'}, {'must_preserve'}))

    def test_values_have_the_formats_of_the_brief(self):
        names = [l['text'] for l in self.kind('PATIENT_NAME')]
        self.assertTrue(any(re.search(r'[^\x00-\x7f]', n) and n != n.upper() for n in names), 'Vietnamese mixed case')
        self.assertTrue(any(re.search(r'[^\x00-\x7f]', n) and n == n.upper() for n in names), 'Vietnamese uppercase')
        self.assertTrue(any(re.fullmatch(r'[A-Z ]+', n) for n in names), 'uppercase without diacritics')
        phones = [l['text'] for l in self.kind('PHONE_NUMBER_VN')]
        self.assertTrue(all(re.fullmatch(r'09\d{2} \d{3} \d{3}|09\d{8}', p) for p in phones), phones)
        self.assertEqual({' ' in p for p in phones}, {True, False})
        self.assertTrue(all(re.fullmatch(r'[A-Z]{2}\d{13}', l['text']) for l in self.kind('HEALTH_INSURANCE_ID')))
        self.assertTrue(all(re.fullmatch(r'\d{2}/\d{2}/\d{4}', l['text']) for l in self.kind('DATE_OF_BIRTH')))
        for l in self.kind('ADDRESS_VN'):  # house number, street, ward, district, city
            self.assertRegex(l['text'], r'^(?:Số )?\d+ .+, phường .+, (?:quận |Quận ).+, .+$')
        self.assertTrue(all(re.fullmatch(r'Glucose \d\.\d', l['text']) for l in self.kind('LAB_GLUCOSE')))
        self.assertTrue(all(re.fullmatch(r'Creatinin \d+', l['text']) for l in self.kind('LAB_CREATININ')))
        self.assertEqual({l['text'] for l in self.kind('GENDER')}, {'Nam', 'Nữ'})

    def test_the_pages_vary_in_resolution_tilt_noise_and_look(self):
        pages = [p for c in self.corpus['cases'] for p in c['pages']]
        self.assertEqual({p['dpi'] for p in pages}, {200, 300})
        tilts = {abs(p['angle']) for p in pages}
        self.assertIn(0.0, tilts)
        self.assertTrue(any(0.5 <= t <= 1.5 for t in tilts))
        self.assertTrue(all(t <= 1.5 for t in tilts))
        self.assertEqual({p['noise'] for p in pages}, {True, False})
        looks = [p['look'] for p in pages]
        self.assertEqual((looks.count('lowcontrast'), looks.count('photo')), (1, 1))
        self.assertEqual({p['template'] for p in pages}, {'admin', 'lab', 'summary'})

    def test_every_label_rect_lies_on_the_page_and_on_ink(self):
        docs = {c['case_id']: fitz.open(self.dir / c['file']) for c in self.corpus['cases']}
        self.addCleanup(lambda: [d.close() for d in docs.values()])
        page_rect = fitz.Rect(0, 0, 595, 842)
        for case in self.corpus['cases']:
            for label in case['labels']:
                for rect in label['rects']:
                    r = fitz.Rect(rect)
                    self.assertTrue(not r.is_empty and page_rect.contains(r), (label['entity_id'], rect))
                    # the white share of a rect with ink in it stays well below 1; an offset rect would show paper only
                    white = coverage(docs[case['case_id']][label['page'] - 1], rect)
                    self.assertLess(white, 0.95, (label['entity_id'], rect, white))

    def test_the_layouts_use_the_labels_the_recognizers_key_on(self):
        rng = random.Random(1)
        for template in ('admin', 'lab', 'summary'):
            values = scan_corpus._values(rng, 'mixed', 0)
            cells = scan_corpus._layout(template, values, rng, 11.0)
            text = '\n'.join(c.text for c in cells)
            findings, _ = analyze_hmu_document([text])
            kinds = {f.entity_type for f in findings[0]}
            for kind in scan_corpus.REDACT_KINDS:
                self.assertIn(kind, kinds, (template, kind, text))
            for cell in cells:
                if cell.action == 'must_redact':
                    self.assertTrue(cell.label.endswith(':'), cell.label)


class ScanCorpusDeterminismTests(unittest.TestCase):
    def test_two_builds_give_identical_page_rasters_and_labels(self):
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            first = scan_corpus.build_corpus(one, only=['bn_xetnghiem'])  # 200 dpi, tilted, noisy
            second = scan_corpus.build_corpus(two, only=['bn_xetnghiem'])
            self.assertEqual(first, second)
            hashes = [p['raster_sha256'] for p in first['cases'][0]['pages']]
            self.assertEqual(len(set(hashes)), len(hashes), 'pages differ from each other')
            for name in ('bn_xetnghiem.pdf',):
                with fitz.open(Path(one) / name) as a, fitz.open(Path(two) / name) as b:
                    rendered = [
                        [hashlib.sha256(p.get_pixmap(dpi=72, alpha=False).samples).hexdigest() for p in doc]
                        for doc in (a, b)
                    ]
                self.assertEqual(rendered[0], rendered[1])
                self.assertEqual((Path(one) / name).read_bytes(), (Path(two) / name).read_bytes())


if __name__ == '__main__':
    unittest.main()
