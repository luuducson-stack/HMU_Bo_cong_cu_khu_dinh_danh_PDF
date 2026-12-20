import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz

from benchmarks.benchmark_workflow import build_pdf
from hmu.detect import pipeline
from hmu.pdf import text
from perf.counters import count_calls

DICT_FLAGS = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
ROOT = Path(__file__).resolve().parents[2]
# Was 19. Left: raw text and image check of the OCR pass (2), char_map (1), words/dict of the rules (1), image info (1),
# watermark.py (1, a page-mutating module that is never cached) and the audit's redaction (1). Each of the three
# passes over the document fetches its own page objects, so they cannot share. The count is exact, not timed.
MAX_TEXTPAGE_BUILDS_PER_PAGE = 7


class TextCacheTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def source(self, kind, pages, rotation=0):
        path = self.tmp / f'{kind}_{pages}_{rotation}.pdf'
        build_pdf(path, pages, kind)
        if rotation:
            with fitz.open(path) as doc:
                for page in doc:
                    page.set_rotation(rotation)
                doc.save(path.with_name(f'r{path.name}'))
            path = path.with_name(f'r{path.name}')
        return path

    def test_textpage_builds_per_page(self):
        for kind in ('native', 'vector'):
            with self.subTest(kind=kind):
                source = self.source(kind, 10)
                with count_calls('fitz.Page.get_textpage', by_page=True) as builds:
                    pipeline.prepare(source, self.tmp / f'job_{kind}')
                self.assertEqual(sorted(builds), list(range(10)))
                self.assertLessEqual(max(builds.values()), MAX_TEXTPAGE_BUILDS_PER_PAGE, dict(builds))

    def test_one_build_serves_words_and_dict(self):
        with fitz.open(self.source('native', 2)) as doc:
            page = doc[0]
            with count_calls('fitz.Page.get_textpage', by_page=True) as builds:
                words, tree = text.page_words(page), text.page_dict(page)
                self.assertIs(text.page_words(page), words)
                self.assertIs(text.page_dict(page), tree)
                text.page_image_info(page)
                text.page_image_info(page)
            self.assertEqual(builds[0], 2, 'one text page for words and dict, one for the image list')

    def test_cache_matches_direct(self):
        sources = {
            'native': self.source('native', 2),
            'vector': self.source('vector', 2),
            'watermark (rotated text)': self.source('watermark', 2),
            'mixed (images)': self.source('mixed', 2),
            'native rotated 90': self.source('native', 2, 90),
            'watermark rotated 270': self.source('watermark', 2, 270),
        }
        for name, source in sources.items():
            with self.subTest(kind=name), fitz.open(source) as doc:
                for page in doc:
                    self.assertEqual(text.page_words(page), page.get_text('words'))
                    self.assertEqual(text.page_dict(page), page.get_text('dict', flags=DICT_FLAGS))
                    self.assertEqual(text.page_image_info(page), page.get_image_info())
                    # Asked again, in the other order, the answers stay the same.
                    self.assertEqual(text.page_dict(page), page.get_text('dict', flags=DICT_FLAGS))
                    self.assertEqual(text.page_words(page), page.get_text('words'))

    def test_cache_not_shared_across_documents(self):
        docs = []
        for label in ('AAAA', 'BBBB'):
            doc = fitz.open()
            doc.new_page().insert_text((40, 60), f'Ho ten: {label}')
            self.addCleanup(doc.close)
            docs.append(doc)
        first, second = docs[0][0], docs[1][0]
        self.assertEqual(first.number, second.number)
        self.assertIn('AAAA', ' '.join(w[4] for w in text.page_words(first)))
        self.assertNotIn('AAAA', ' '.join(w[4] for w in text.page_words(second)))
        self.assertIn('BBBB', ' '.join(w[4] for w in text.page_words(second)))
        # The cache is per page object: a page fetched again is a new object that is looked up afresh.
        self.assertIsNot(docs[0][0], first)
        self.assertEqual(text.page_words(docs[0][0]), text.page_words(first))

    def test_cache_not_used_by_page_mutators(self):
        for name in ('watermark.py', 'redact.py', 'export.py'):
            with self.subTest(file=name):
                source = (ROOT / 'hmu' / 'pdf' / name).read_text(encoding='utf-8')
                for banned in ('page_words', 'page_dict', 'page_image_info'):
                    self.assertNotIn(banned, source)

    def test_prepare_same_with_and_without_cache(self):
        # The watermark proof edits and restores content streams on the very page object the rules read.
        source = self.source('watermark', 2)

        def proposals(job):
            data = pipeline.prepare(source, self.tmp / job)
            return [
                [(q['kind'], q.get('rule'), q['rects'], q['selected'], q.get('stream_xrefs')) for q in page['proposals']]
                for page in data['pages']
            ]

        cached = proposals('cached')
        with patch.object(text, '_memo', lambda page, key, build: build()):
            direct = proposals('direct')
        self.assertTrue(any(kind == 'WATERMARK_TEXT' for page in cached for kind, *_ in page))
        self.assertEqual(cached, direct)


if __name__ == '__main__':
    unittest.main()
