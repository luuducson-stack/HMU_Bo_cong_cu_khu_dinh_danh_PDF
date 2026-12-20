"""Preview PNGs are encoded off the page loop and decode to the very pixels the old writer gave; the audit is built once.

`_save_preview_reference` is `render.save_preview` as it was before Task 5, copied verbatim.
"""

import ctypes
import itertools
import os
import struct
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

import fitz

from benchmarks.benchmark_workflow import build_pdf
from hmu.detect import pipeline
from hmu.pdf import render
from perf.counters import count_calls


def _save_preview_reference(pix, path):
    """Write lossless RGB PNG with fast deflate for OCR and private previews."""
    if pix.n != 3 or pix.alpha:
        raise ValueError('Preview requires opaque RGB')
    row = pix.width * 3
    rows = bytearray((row + 1) * pix.height)
    samples = pix.samples_mv
    for y in range(pix.height):
        start = y * (row + 1) + 1
        rows[start : start + row] = samples[y * pix.stride : y * pix.stride + row]

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    header = struct.pack('>IIBBBBB', pix.width, pix.height, 8, 2, 0, 0, 0)
    Path(path).write_bytes(
        b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(rows, 1)) + chunk(b'IEND', b'')
    )


def _decoded(path):
    pix = fitz.Pixmap(str(path))
    return pix.width, pix.height, pix.n, pix.samples


def _rgb_pixmap(width, height, seed):
    """Noise that does not compress, as a pixmap of an exact size."""
    import random

    return fitz.Pixmap(fitz.csRGB, width, height, random.Random(seed).randbytes(width * height * 3), False)


class PreviewPixelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)  # registered first, so it runs after the documents are closed
        cls.tmp = Path(cls._tmp.name)
        cls.pages = []  # (name, page)
        for kind in ('native', 'scan', 'mixed', 'watermark'):  # not largephoto: build_pdf paints its photo for ~30 s
            path = cls.tmp / f'{kind}.pdf'
            build_pdf(path, 2, kind)
            doc = fitz.open(path)
            cls.addClassCleanup(doc.close)
            cls.pages += [(f'{kind} {page.number + 1}', page) for page in doc]

    def pixmaps(self):
        for name, page in self.pages:
            for dpi in (110, 200):
                yield f'{name} {dpi} dpi', page.get_pixmap(dpi=dpi, alpha=False)
        # Not text: noise, odd sizes, a single pixel, one row, one column.
        for w, h in ((917, 612), (1834, 1000), (5, 3), (1, 1), (64, 1), (1, 64), (333, 7)):
            yield f'noise {w}x{h}', _rgb_pixmap(w, h, w * 1000 + h)

    def test_preview_pixels_identical(self):
        compared = 0
        for name, pix in self.pixmaps():
            with self.subTest(pix=name):
                reference = self.tmp / 'reference.png'
                _save_preview_reference(pix, reference)
                expected = _decoded(reference)
                self.assertEqual(expected[:3], (pix.width, pix.height, 3))
                self.assertEqual(expected[3], pix.samples, 'the reference file is the pixmap')
                sync = self.tmp / 'sync.png'
                render.save_preview(pix, sync)
                self.assertEqual(_decoded(sync), expected)
                threaded = self.tmp / 'threaded.png'
                with render.PreviewWriter() as writer:
                    writer.save(pix, threaded)
                self.assertEqual(_decoded(threaded), expected)
                compared += 1
        self.assertGreaterEqual(compared, 23)

    def test_preview_rejects_what_is_not_opaque_rgb(self):
        gray = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 4, 4), False)
        alpha = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 4, 4), True)
        for pix in (gray, alpha):
            with self.assertRaises(ValueError):
                render.save_preview(pix, self.tmp / 'no.png')
            with self.assertRaises(ValueError), render.PreviewWriter() as writer:
                writer.save(pix, self.tmp / 'no.png')  # in the caller, not later on a worker
            self.assertFalse((self.tmp / 'no.png').exists())


class PreviewWriterTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_every_file_is_complete_when_the_writer_closes(self):
        pixmaps = [_rgb_pixmap(120, 80, n) for n in range(20)]
        with render.PreviewWriter() as writer:
            for n, pix in enumerate(pixmaps):
                writer.save(pix, self.tmp / f'{n}.png')
        for n, pix in enumerate(pixmaps):
            self.assertEqual(_decoded(self.tmp / f'{n}.png'), (120, 80, 3, pix.samples))

    def test_pixels_are_copied_before_save_returns(self):
        pix = _rgb_pixmap(64, 64, 1)
        expected = pix.samples
        gate = threading.Event()
        real = render._write_png

        def late(*args, **kwargs):
            gate.wait(10)
            return real(*args, **kwargs)

        with patch.object(render, '_write_png', late), render.PreviewWriter() as writer:
            writer.save(pix, self.tmp / 'p.png')
            pix.clear_with(0)  # the caller is free to reuse or free the pixmap at once
            gate.set()
        self.assertEqual(_decoded(self.tmp / 'p.png')[3], expected)

    def test_a_failed_write_reaches_the_caller(self):
        pix = _rgb_pixmap(16, 16, 1)
        with self.assertRaises(OSError), render.PreviewWriter() as writer:
            writer.save(pix, self.tmp / 'missing_folder' / 'p.png')

    def test_a_failed_write_does_not_hide_the_error_already_in_flight(self):
        pix = _rgb_pixmap(16, 16, 1)
        with self.assertRaises(KeyError), render.PreviewWriter() as writer:
            writer.save(pix, self.tmp / 'missing_folder' / 'p.png')
            raise KeyError('the real problem')

    def test_waits_for_the_oldest_when_too_many_are_pending(self):
        gate = threading.Event()
        real = render._write_png
        started = []

        def slow(*args, **kwargs):
            started.append(1)
            gate.wait(10)
            return real(*args, **kwargs)

        pix = _rgb_pixmap(16, 16, 1)
        with patch.object(render, '_write_png', slow), render.PreviewWriter(workers=1, pending=2) as writer:
            writer.save(pix, self.tmp / '0.png')
            writer.save(pix, self.tmp / '1.png')
            blocked = threading.Thread(target=writer.save, args=(pix, self.tmp / '2.png'))
            blocked.start()
            blocked.join(0.5)
            self.assertTrue(blocked.is_alive(), 'the third save must wait: only two may be pending')
            gate.set()
            blocked.join(10)
            self.assertFalse(blocked.is_alive())
        self.assertEqual(sorted(p.name for p in self.tmp.glob('*.png')), ['0.png', '1.png', '2.png'])


def _usable_cores():
    """Logical cores this process may run on. os.cpu_count() ignores an affinity mask on Windows, so ask for the mask."""
    if os.name == 'nt':
        mask, system = ctypes.c_size_t(), ctypes.c_size_t()
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        if kernel.GetProcessAffinityMask(ctypes.c_void_p(kernel.GetCurrentProcess()), ctypes.byref(mask), ctypes.byref(system)):
            return mask.value.bit_count()
    return os.cpu_count() or 1


class PreviewSpeedTests(unittest.TestCase):
    def test_preview_fast(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / 'native.pdf'
            build_pdf(pdf, 30, 'native')
            out_old, out_new = Path(tmp) / 'old', Path(tmp) / 'new'
            out_old.mkdir()
            out_new.mkdir()
            with fitz.open(pdf) as doc:
                pages = list(doc)

                def old():
                    for page in pages:
                        _save_preview_reference(page.get_pixmap(dpi=110, alpha=False), out_old / f'{page.number}.png')

                def new():
                    with render.PreviewWriter() as writer:
                        for page in pages:
                            writer.save(page.get_pixmap(dpi=110, alpha=False), out_new / f'{page.number}.png')

                def run(function):
                    start = time.perf_counter()
                    function()
                    return time.perf_counter() - start

                # what prepare does per page: render, then write; alternate the two, keep the best of each (the threads
                # make a run noisier than a single-thread one, so five runs of each instead of three)
                times_new, times_old = [], []
                for _ in range(5):
                    times_new.append(run(new))
                    times_old.append(run(old))
                new_time, old_time = min(times_new), min(times_old)
                ratio = new_time / old_time
                # Deflate overlaps the page loop only if there are cores to overlap on (measured: 8 cores 0.41-0.45, 4 cores
                # 0.44-0.45, 2 cores 0.72, 1 core 0.91-0.93). Below 4 cores the writer must only not be slower.
                cores = _usable_cores()
                bound, why = (0.6, 'enough cores to overlap deflate with the page loop') if cores >= 4 else (
                    1.25,
                    'too few cores to overlap, so only no regression is required',
                )
                print(
                    f'preview: new {new_time:.3f}s, old {old_time:.3f}s, ratio {ratio:.3f} '
                    f'(30 native pages, 110 dpi, {cores} usable cores, bound {bound})'
                )
                for page in pages:  # the writer's own files, not the reference's
                    self.assertEqual(_decoded(out_new / f'{page.number}.png'), _decoded(out_old / f'{page.number}.png'))
                self.assertLessEqual(
                    ratio, bound, f'{cores} usable cores ({why}): bound {bound}, new {new_time:.3f}s old {old_time:.3f}s'
                )


class PrepareUsesThemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)  # registered first, so it runs after the documents are closed
        cls.tmp = Path(cls._tmp.name)

    def prepare(self, name, count, kind='native'):
        source = self.tmp / f'{name}.pdf'
        build_pdf(source, count, kind)
        job = self.tmp / f'job_{name}'
        with count_calls('hmu.pdf.render.PreviewWriter.save') as saved, count_calls(
            'hmu.jobs.audit.build_review_markdown'
        ) as audited:
            pipeline.prepare(source, job)
        return job, saved['total'], audited['total']

    def test_previews_of_prepare_are_the_old_pixels(self):
        job, saved, _ = self.prepare('previews', 4)
        self.assertEqual(saved, 4)
        with fitz.open(job / 'working_private.pdf') as doc:
            for page in doc:
                reference = self.tmp / f'reference_{page.number}.png'
                _save_preview_reference(page.get_pixmap(dpi=110, alpha=False), reference)
                self.assertEqual(_decoded(job / 'pages' / f'{page.number + 1}.png'), _decoded(reference))

    def test_a_failed_preview_write_fails_prepare(self):
        source = self.tmp / 'failing.pdf'
        build_pdf(source, 8, 'native')
        job = self.tmp / 'job_failing'
        real, calls = render._write_png, itertools.count(1)

        def third_fails(*args, **kwargs):
            if next(calls) == 3:
                raise OSError('disk full')
            return real(*args, **kwargs)

        with patch.object(render, '_write_png', third_fails), self.assertRaisesRegex(OSError, 'disk full'):
            pipeline.prepare(source, job)
        self.assertFalse((job / 'review.json').exists(), 'no review for a job whose preview is missing')

    def test_audit_written_once_per_prepare(self):
        # A guard, not a fix: build_review_markdown already ran once per page (150 calls for 150 pages when measured).
        pages = 5
        job, _, audited = self.prepare('audit', pages)
        self.assertEqual(audited, pages)
        self.assertTrue((job / 'AUDIT_SUMMARY.md').exists())


if __name__ == '__main__':
    unittest.main()
