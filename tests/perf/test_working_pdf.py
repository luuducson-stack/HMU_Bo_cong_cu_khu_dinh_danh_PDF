import hashlib
import tempfile
import time
import unittest
from pathlib import Path

import fitz

from benchmarks.benchmark_workflow import build_pdf
from hmu.detect import pipeline


def page_hashes(path):
    with fitz.open(path) as doc:
        return [hashlib.sha256(p.get_pixmap(dpi=72, alpha=False).samples).hexdigest() for p in doc]


class WorkingPdfTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def source(self, kind, pages):
        path = self.tmp / f'{kind}_{pages}.pdf'
        build_pdf(path, pages, kind)
        return path

    def job(self, name):
        job = self.tmp / name
        job.mkdir()
        return job

    def test_save_not_dominated_by_garbage_collection(self):
        source = self.source('watermark', 6)
        with fitz.open(source) as doc:
            started = time.perf_counter()
            doc.save(self.tmp / 'plain.pdf', garbage=0, deflate=True)
            plain = time.perf_counter() - started
        started = time.perf_counter()
        pipeline._write_working_pdf(source, self.job('timed'))
        working = time.perf_counter() - started
        self.assertLessEqual(working / plain, 5, f'working {working:.3f}s vs plain save {plain:.3f}s')

    def test_working_pdf_size_bounded(self):
        for kind in ('native', 'vector', 'watermark', 'scan'):
            with self.subTest(kind=kind):
                source = self.source(kind, 4)
                work, _ = pipeline._write_working_pdf(source, self.job(kind))
                self.assertLessEqual(work.stat().st_size, 1.5 * source.stat().st_size)

    def test_working_pdf_of_a_packed_source_does_not_grow(self):
        # Sources already packed into object streams grow 1.5-2.4x if re-saved without them.
        source = self.source('vector', 20)
        packed = self.tmp / 'packed.pdf'
        with fitz.open(source) as doc:
            doc.save(packed, garbage=4, deflate=True, use_objstms=1)
        work, _ = pipeline._write_working_pdf(packed, self.job('packed'))
        self.assertLessEqual(work.stat().st_size, 1.5 * packed.stat().st_size)

    def test_working_pdf_renders_same(self):
        for kind in ('native', 'watermark', 'scan'):
            with self.subTest(kind=kind):
                source = self.source(kind, 2)
                work, _ = pipeline._write_working_pdf(source, self.job(kind))
                reference = self.tmp / f'{kind}_garbage4.pdf'
                with fitz.open(source) as doc:
                    doc.save(reference, garbage=4, deflate=True)
                self.assertEqual(page_hashes(work), page_hashes(reference))


if __name__ == '__main__':
    unittest.main()
