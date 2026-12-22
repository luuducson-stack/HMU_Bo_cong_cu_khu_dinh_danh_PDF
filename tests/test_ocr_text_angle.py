"""Windows OCR reports word boxes in the deskewed frame (OcrResult.TextAngle); run_batch must map them back to the image."""

import os
import tempfile
import unittest
from pathlib import Path

import fitz

from benchmarks import scan_corpus
from hmu import ocr
from hmu.ocr import windows
from hmu.pdf.text import span_rects

WIDTH, HEIGHT = 1653, 2339  # A4 at 200 dpi
PT = 72 / 200


class UnrotateTests(unittest.TestCase):
    def test_zero_angle_returns_the_same_objects(self):
        words = [{'t': 'a', 'x': 10.5, 'y': 20.25, 'w': 30.0, 'h': 12.0}]
        self.assertIs(windows._unrotate(words, 0, WIDTH, HEIGHT), words)
        self.assertIs(windows._unrotate(words, 0.0, WIDTH, HEIGHT), words)

    def test_raw_corner_lands_on_the_ink_of_the_labelled_corpus(self):
        # bn_tomtat p1: TextAngle 1.30, raw box of '0928' at (96.8, 238.7) pt, true ink at (101.3, 234.4) pt.
        word = {'t': '0928', 'x': 96.8 / PT, 'y': 238.7 / PT, 'w': 30 / PT, 'h': 9 / PT}
        (out,) = windows._unrotate([word], 1.3, WIDTH, HEIGHT)
        self.assertAlmostEqual(out['x'] * PT, 101.3, delta=1)
        self.assertAlmostEqual(out['y'] * PT, 234.4, delta=1)
        self.assertEqual(out['t'], '0928')

    def test_box_is_never_smaller_than_the_input(self):
        words = [
            {'t': 'x', 'x': x, 'y': y, 'w': w, 'h': h}
            for x, y in ((50, 60), (800, 1100), (1500, 2200))
            for w, h in ((20, 30), (150, 40), (400, 35))
        ]
        for angle in (1.3, -1.3, 0.2, 4.0):
            for word, out in zip(words, windows._unrotate(words, angle, WIDTH, HEIGHT)):
                self.assertGreaterEqual(out['w'], word['w'])
                self.assertGreaterEqual(out['h'], word['h'])

    def test_words_on_one_deskewed_line_get_increasing_y_for_a_positive_angle(self):
        words = [{'t': str(i), 'x': 200 + 300 * i, 'y': 500, 'w': 100, 'h': 30} for i in range(3)]
        ys = [w['y'] for w in windows._unrotate(words, 1.3, WIDTH, HEIGHT)]
        self.assertTrue(ys[0] < ys[1] < ys[2])
        ys = [w['y'] for w in windows._unrotate(words, -1.3, WIDTH, HEIGHT)]
        self.assertTrue(ys[0] > ys[1] > ys[2])


@unittest.skipUnless(os.name == 'nt', 'needs Windows OCR')
class RealTiltedScanTests(unittest.TestCase):
    def test_real_span_rect_of_a_word_far_from_the_centre_covers_its_ink(self):
        m, dpi, angle = scan_corpus.MARGIN, 200, 1.4
        with tempfile.TemporaryDirectory() as td, fitz.open() as scratch:
            native = scratch.new_page(width=scan_corpus.PAGE_W + 2 * m, height=scan_corpus.PAGE_H + 2 * m)
            box = fitz.Rect(40, 60, 560, 90) + (m, m, m, m)
            native.insert_htmlbox(
                box, '<p style="margin:0;font-size:12pt;line-height:1.2">SĐT 0928 876 608   BHYT HC8743995182717</p>'
            )
            word = next(w for w in native.get_text('words') if w[4] == '0928')
            ink = scan_corpus._ink_bbox(
                native.get_pixmap(dpi=scan_corpus.INK_DPI, colorspace=fitz.csGRAY, alpha=False), fitz.Rect(word[:4])
            )
            pix, move = scan_corpus._rasterise(native, dpi, angle)
            truth = fitz.Rect(scan_corpus._to_page(ink - (m, m, m, m), move))
            path = Path(td) / 'tilted.pdf'
            with fitz.open() as doc:
                page = doc.new_page(width=scan_corpus.PAGE_W, height=scan_corpus.PAGE_H)
                page.insert_image(page.rect, stream=pix.tobytes('png'))
                doc.save(path)
            text, chars = ocr.ocr_pdf_pages(path, [1], max_workers=1)[1]
        start = text.find('0928')
        self.assertGreaterEqual(start, 0, text)
        (rect,) = [fitz.Rect(r) for r in span_rects(chars, start, start + 4)]
        self.assertGreaterEqual((rect & truth).get_area(), 0.95 * truth.get_area(), (rect, truth))


if __name__ == '__main__':
    unittest.main()
