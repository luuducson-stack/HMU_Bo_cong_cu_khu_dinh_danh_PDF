"""clip_text_masks_to_grid scans pixels with whole-slice bytes operations and must give the very rectangles the
per-pixel Python loops gave.

`_clip_reference` is the function as it was before Task 5, copied verbatim. Every test compares the production function
with it on identical input, list for list.
"""

import random
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path

import fitz

from benchmarks.benchmark_workflow import build_pdf
from hmu.detect import signatures


def _clip_reference(page, rects, *, _pix=None):
    """OCR word boxes may include a table edge; a long continuous stroke bounds the cell."""
    pix = _pix or page.get_pixmap(dpi=150, colorspace=fitz.csGRAY, alpha=False)
    scale = 150 / 72
    samples = pix.samples
    stride = pix.stride
    result = []
    for values in rects:
        r = fitz.Rect(values)
        y0 = max(0, int((r.y0 - 30) * scale))
        y1 = min(pix.height, int((r.y1 + 30) * scale))
        lines = []
        main0 = max(y0, int(r.y0 * scale))
        main1 = min(y1, int(r.y1 * scale) + 1)
        strip = samples[
            y0 * stride : y1 * stride : 7
        ]  # a grey scan or photo is darker than white paper: a stroke must beat this strip's paper
        ink = min(190, (sorted(strip)[len(strip) // 2] if strip else 255) - 40)
        for x in range(max(0, int((r.x0 - 2) * scale)), min(pix.width, int((r.x1 + 2) * scale))):
            dark = lambda a, b: b > a and sum(samples[y * stride + x] < ink for y in range(a, b)) > 0.85 * (b - a)  # noqa: B023
            if dark(main0, main1) and (
                (main0 - y0 >= 30 and dark(y0, main0)) or (y1 - main1 >= 30 and dark(main1, y1))
            ):
                lines.append(x)
        parts = [r]
        for x in lines:
            a, b = (x - 1) / scale, (x + 2) / scale
            next_parts = []
            for part in parts:
                if b <= part.x0 or a >= part.x1:
                    next_parts.append(part)
                    continue
                if a > part.x0:
                    next_parts.append(fitz.Rect(part.x0, part.y0, a, part.y1))
                if b < part.x1:
                    next_parts.append(fitz.Rect(b, part.y0, part.x1, part.y1))
            parts = next_parts
        x0 = max(0, int((r.x0 - 30) * scale))
        x1 = min(pix.width, int((r.x1 + 30) * scale))
        for y in range(max(0, int((r.y0 - 2) * scale)), min(pix.height, int((r.y1 + 2) * scale))):
            run = longest = 0
            for x in range(x0, x1):
                run = run + 1 if samples[y * stride + x] < ink else 0
                longest = max(longest, run)
            if longest < 20 * scale:
                continue
            main0 = max(0, int(r.x0 * scale))
            main1 = min(pix.width, int(r.x1 * scale) + 1)
            if sum(samples[y * stride + x] < ink for x in range(main0, main1)) < 0.85 * (main1 - main0):
                continue
            a, b = (y - 1) / scale, (y + 2) / scale
            next_parts = []
            for part in parts:
                if b <= part.y0 or a >= part.y1:
                    next_parts.append(part)
                    continue
                if a > part.y0:
                    next_parts.append(fitz.Rect(part.x0, part.y0, part.x1, a))
                if b < part.y1:
                    next_parts.append(fitz.Rect(part.x0, b, part.x1, part.y1))
            parts = next_parts
        result.extend([round(v, 3) for v in part] for part in parts if not part.is_empty)
    return result


# ---- synthetic pages -----------------------------------------------------------------------------------------------


def _gray_pixmap(width, height, background, noise, seed, strokes=()):
    """Grey page: `background` +- `noise` on every pixel, then solid strokes (x0, y0, x1, y1, value) in pixels."""
    rng = random.Random(seed)
    span = 2 * noise + 1
    table = bytes(min(255, max(0, background - noise + b % span)) for b in range(256))
    buf = bytearray(rng.randbytes(width * height).translate(table))
    for x0, y0, x1, y1, value in strokes:
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(width, x1), min(height, y1)
        for y in range(y0, y1):
            buf[y * width + x0 : y * width + x1] = bytes([value]) * (x1 - x0)
    return fitz.Pixmap(fitz.csGRAY, width, height, bytes(buf), False)


def _photo_pdf(path):
    """One page like build_pdf's 'largephoto' (same layout and colours) with the photo made from bytes: build_pdf
    paints it with Pixmap.set_rect, which is a per-pixel Python loop worth about 30 s."""
    width, height = 2400, 3200
    rows = []
    for row in range(0, height, 64):
        line = b''.join(
            bytes((shade, shade, (shade + 17) % 240)) * min(64, width - col)
            for col in range(0, width, 64)
            for shade in [(row // 64 * 19 + col // 64 * 31) % 220]
        )
        rows.append(line * min(64, height - row))
    photo = fitz.Pixmap(fitz.csRGB, width, height, b''.join(rows), False)
    doc = fitz.open()
    page = doc.new_page(width=1200, height=1600)
    page.insert_text((40, 60), 'Ho ten: NGUYEN VAN AN', fontsize=13)
    page.insert_text((40, 120), 'Clinical C34 / Glucose 5.2 / Creatinin 95', fontsize=12)
    for i in range(8):
        page.insert_text((40, 160 + i * 23), f'Clinical observation {i}: stable result 123', fontsize=10)
    page.insert_image(fitz.Rect(50, 300, 1150, 1500), stream=photo.tobytes('png'))
    doc.save(path)
    doc.close()


def _table_strokes(width, height, cell_w=130, cell_h=43, value=0, thick=2):
    """A table of vertical and horizontal strokes over a pixmap."""
    strokes = [(x, 20, x + thick, height - 20, value) for x in range(40, width - 20, cell_w)]
    strokes += [(30, y, width - 30, y + thick, value) for y in range(30, height - 20, cell_h)]
    return strokes


def _table_page_rects(left=30, top=30, cell_w=130, cell_h=43, cols=4, rows=5):
    """Name-like boxes inside table cells that spill over the right border, and others that sit on a lower border."""
    spill = [
        [left + 6 + c * cell_w, top + 10 + r * cell_h, left + 6 + c * cell_w + cell_w + 20, top + 25 + r * cell_h]
        for c in range(cols)
        for r in range(rows)
    ]
    on_border = [
        [left + 10 + c * cell_w, top + (r + 1) * cell_h - 6, left + 10 + c * cell_w + 80, top + (r + 1) * cell_h + 8]
        for c in range(cols)
        for r in range(rows)
    ]
    inside = [[left + 8 + c * cell_w, top + 12 + r * cell_h, left + 8 + c * cell_w + 90, top + 26 + r * cell_h] for c in range(cols) for r in range(rows)]
    return spill + on_border + inside


def _edge_rects(width, height):
    """Rectangles at and across the page edge, empty ones, inverted ones and ones the strip cannot cover (points)."""
    w, h = width, height
    return [
        [0, 0, 10, 10],
        [-5, -5, 20, 20],
        [w - 10, h - 10, w, h],
        [w - 10, h - 10, w + 40, h + 40],
        [w + 5, 10, w + 60, 30],  # fully right of the page
        [-80, 10, -20, 30],  # fully left of the page
        [-80, 0, -40, 10],  # fully left and at the top: the slices of the first row must stay empty
        [-30, 0, -10, 10],
        [-12, 0, -1, 12],
        [-3, 0, -0.6, 8],
        [10, -90, 80, -40],  # fully above: its y1 + 30 is negative
        [10, -40, 80, -31],
        [10, h + 20, 80, h + 40],  # fully below: empty strip
        [10, h + 400, 80, h + 440],
        [1, 1, 1.5, 30],
        [1.9, 5, 60, 18],
        [1.99, 0, 1.995, 40],
        [30, 50, 30, 50],  # empty
        [30, 50, 31, 50],  # no height
        [60, 40, 20, 20],  # inverted
        [20, 20, 20, 20.2],
        [10, 3, 90, 14],  # top rows: the strip above is clipped at 0
        [10, h - 12, 90, h - 2],
    ] + (  # a band across the page and a column down it, and on a small page all of it: the reference is slow on these
        [[0, h / 2 - 6, w, h / 2 + 6], [w / 2 - 3, 0, w / 2 + 3, h]] if w * h < 300_000 else []
    ) + ([[0, 0, w, h]] if w * h < 100_000 else [])


def _random_rects(rng, count, width, height):
    out = []
    for _ in range(count):
        x0 = rng.uniform(-25, width + 10)
        y0 = rng.uniform(-35, height + 10)
        w = rng.choice((0, 3, 20, 60, 140, rng.uniform(1, 220)))
        h = rng.choice((0, 2, 8, 12, 14, 30, rng.uniform(1, 40)))
        rect = [x0, y0, x0 + w, y0 + h]
        if rng.random() < 0.3:
            rect = [round(v, rng.choice((0, 1, 3))) for v in rect]
        out.append(rect)
    return out


class GridClipEquivalenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)  # registered first, so it runs after the documents are closed
        cls.tmp = Path(cls._tmp.name)
        cls.cases = []  # (name, page or None, gray pixmap, page width pt, page height pt, own rects)

        # Native pages: tables drawn by fitz, with strokes of several widths and greys (0.85 is paper-like, no ink).
        doc = fitz.open()
        cls.addClassCleanup(doc.close)
        table_rects = []  # new_page orphans the Page objects made before it: read the pages back once all exist
        for line_width, gray in ((1.0, 0.0), (0.5, 0.0), (2.0, 0.3), (1.0, 0.65), (1.0, 0.85), (3.0, 0.0)):
            page = doc.new_page(width=600, height=400)
            for c in range(5):
                page.draw_line((30 + c * 130, 30), (30 + c * 130, 331), color=(gray,) * 3, width=line_width)
            for r in range(8):
                page.draw_line((30, 30 + r * 43), (550, 30 + r * 43), color=(gray,) * 3, width=line_width)
            for r in range(7):
                for c in range(4):
                    page.insert_text((36 + c * 130, 52 + r * 43), 'NGUYEN VAN AN Clinical', fontsize=11)
            table_rects.append((f'native table {line_width}/{gray}', _table_page_rects()))
        # a page with short strokes only (no 20 pt run) and a text-only page
        page = doc.new_page(width=600, height=400)
        for i in range(60):
            page.draw_line((30 + i * 8, 100), (32 + i * 8, 103), color=(0, 0, 0))
        page.insert_text((40, 60), 'Ho ten: NGUYEN VAN AN', fontsize=13)
        table_rects.append(('native dashes', [[40, 48, 160, 64], [30, 90, 520, 110]]))
        for (name, rects), page in zip(table_rects, doc):
            cls.add_page(name, page, rects)

        for kind, count in (('scan', 2), ('mixed', 2), ('largephoto', 1)):
            path = cls.tmp / f'{kind}.pdf'
            if kind == 'largephoto':
                _photo_pdf(path)
            else:
                build_pdf(path, count, kind)
            doc2 = fitz.open(path)
            cls.addClassCleanup(doc2.close)
            for number, page in enumerate(doc2):
                rects = [[40, 48, 150, 64], [40, 108, 250, 126], [40, 150, 300, 170], [40, 200, 330, 215]]
                if kind == 'largephoto':
                    rects += [[100, 300, 400, 330], [60, 700, 900, 760], [40, 1500, 200, 1520]]
                cls.add_page(f'{kind} {number + 1}', page, rects)

        # Handmade pixmaps: papers of different grey (ink = median - 40, clamped at 190), noisy or flat, with tables.
        for background, noise in ((255, 0), (255, 6), (235, 12), (200, 15), (150, 20), (120, 25), (60, 10), (20, 5), (0, 0)):
            strokes = _table_strokes(620, 440, value=max(0, background - 150))
            pix = _gray_pixmap(620, 440, background, noise, seed=background * 7 + noise, strokes=strokes)
            cls.cases.append((f'grey {background}+-{noise}', None, pix, 620 * 72 / 150, 440 * 72 / 150, _table_page_rects(20, 15, 62, 21, 4, 6)))
        # a pixmap of one row and one of one column, and a tiny one
        for w, h in ((300, 1), (1, 300), (7, 5)):
            cls.cases.append((f'thin {w}x{h}', None, _gray_pixmap(w, h, 240, 5, seed=w + h), w * 72 / 150, h * 72 / 150, []))

    @classmethod
    def add_page(cls, name, page, rects):
        pix = page.get_pixmap(dpi=150, colorspace=fitz.csGRAY, alpha=False)
        cls.cases.append((name, page, pix, page.rect.width, page.rect.height, rects))

    def check(self, name, page, pix, rects, forms=(list,)):
        """The reference once per rectangle (the old function loops over rectangles independently), then the new
        function on each rectangle alone and on all of them at once. Returns the reference result per rectangle."""
        singles = [_clip_reference(page, [rect], _pix=pix) for rect in rects]
        expected = [part for single in singles for part in single]
        for form in forms:
            shaped = [form(rect) for rect in rects]
            self.assertEqual(repr(signatures.clip_text_masks_to_grid(page, shaped, _pix=pix)), repr(expected), name)
            for rect, single in zip(shaped, singles):
                self.assertEqual(
                    repr(signatures.clip_text_masks_to_grid(page, [rect], _pix=pix)), repr(single), f'{name} {rect}'
                )
        return singles

    def test_own_rectangles_on_every_page(self):
        cuts, compared = Counter(), 0
        for name, page, pix, width, height, rects in self.cases:
            with self.subTest(page=name):
                for rect, parts in zip(rects, self.check(name, page, pix, rects)):
                    r = [round(v, 3) for v in fitz.Rect(rect)]
                    changed_x = not parts or any(p[0] != r[0] or p[2] != r[2] for p in parts)
                    changed_y = not parts or any(p[1] != r[1] or p[3] != r[3] for p in parts)
                    cuts['x'] += changed_x
                    cuts['y'] += changed_y
                    cuts['neither'] += not (changed_x or changed_y)
                compared += len(rects)
        self.assertGreaterEqual(len(self.cases), 20)
        self.assertGreater(compared, 800)
        # the comparison is not vacuous: strokes really cut rectangles across and along, and many are left alone
        self.assertGreater(cuts['x'], 40, cuts)
        self.assertGreater(cuts['y'], 40, cuts)
        self.assertGreater(cuts['neither'], 200, cuts)

    def test_edge_rectangles_on_every_page(self):
        for name, page, pix, width, height, _ in self.cases:
            with self.subTest(page=name):
                rects = _edge_rects(width, height)
                self.check(name, page, pix, rects, forms=(list, tuple, fitz.Rect))  # what callers hand over

    def test_random_rectangles_with_fixed_seed(self):
        rng = random.Random(7)
        total = 0
        for name, page, pix, width, height, _ in self.cases:
            if width < 100:
                continue
            with self.subTest(page=name):
                rects = _random_rects(rng, 40 if width > 1000 else 60, width, height)
                self.check(name, page, pix, rects)
                total += len(rects)
        self.assertGreaterEqual(total, 600)

    def test_page_is_rendered_when_no_pixmap_is_given(self):
        compared = 0
        for name, page, pix, width, height, rects in self.cases:
            if page is None or width > 1000:
                continue
            with self.subTest(page=name):
                self.assertEqual(
                    repr(signatures.clip_text_masks_to_grid(page, rects[:30])), repr(_clip_reference(page, rects[:30]))
                )
                compared += 1
        self.assertGreaterEqual(compared, 8)

    def test_exactly_85_percent_is_not_a_stroke_but_more_is(self):
        # Rows 150..189 are the rectangle's own rows (40 of them); 85% of 40 is 34 and the test is a strict "more than".
        for dark_rows, cut in ((34, False), (35, True)):
            strokes = [(300, 87, 303, 150 + dark_rows, 0)]  # a vertical stroke, dark above the rectangle as well
            pix = _gray_pixmap(620, 440, 250, 0, seed=1, strokes=strokes)
            rect = [[72, 72, 220, 90.8]]  # main rows 150..189, columns 150..458
            expected = _clip_reference(None, rect, _pix=pix)
            self.assertEqual(signatures.clip_text_masks_to_grid(None, rect, _pix=pix), expected)
            self.assertEqual(len(expected) > 1, cut, expected)
        # The same across a row: 34 dark pixels of the 40 in the rectangle's own columns 150..189, a longer run on the left
        for dark_columns, cut in ((34, True), (33, False)):
            strokes = [(100, 200, 150 + dark_columns, 203, 0)]
            pix = _gray_pixmap(620, 440, 250, 0, seed=1, strokes=strokes)
            rect = [[72, 90, 90.8, 100]]  # own columns 150..189
            expected = _clip_reference(None, rect, _pix=pix)
            self.assertEqual(signatures.clip_text_masks_to_grid(None, rect, _pix=pix), expected)
            self.assertEqual(expected != [[round(v, 3) for v in rect[0]]], cut, expected)

    def test_a_pixel_at_the_ink_level_is_paper(self):
        # Flat paper 200 gives ink 160, paper 255 gives the clamp 190: "under" means strictly under.
        for paper, ink in ((200, 160), (255, 190)):
            for stroke, cut in ((ink - 1, True), (ink, False), (ink + 1, False)):
                pix = _gray_pixmap(620, 440, paper, 0, seed=1, strokes=[(300, 20, 303, 400, stroke)])
                rect = [[100, 72, 220, 90]]
                expected = _clip_reference(None, rect, _pix=pix)
                self.assertEqual(signatures.clip_text_masks_to_grid(None, rect, _pix=pix), expected)
                self.assertEqual(len(expected) > 1, cut, (paper, stroke, expected))

    def test_median_byte_is_the_sorted_middle(self):
        rng = random.Random(11)
        strips = [b'\x00', b'\xff', b'\x00\xff', b'\x00\x01\xff', bytes(range(256)), bytes(range(255, -1, -1))]
        strips += [bytes([v]) * n for v in (0, 1, 127, 128, 254, 255) for n in (1, 2, 3, 10, 1001)]
        for _ in range(1500):
            n = rng.choice((1, 2, 3, 4, 5, 8, 9, 50, 51, 400, 2001))
            low, high = sorted((rng.randrange(256), rng.randrange(256)))
            mostly = rng.choice((None, 255, 0, low))
            strips.append(bytes(mostly if mostly is not None and rng.random() < 0.8 else rng.randint(low, high) for _ in range(n)))
        for strip in strips:
            self.assertEqual(signatures._median_byte(strip), sorted(strip)[len(strip) // 2], strip[:20])

    def test_no_rectangles(self):
        _, page, pix, _, _, _ = self.cases[0]
        self.assertEqual(signatures.clip_text_masks_to_grid(page, [], _pix=pix), [])
        self.assertEqual(_clip_reference(page, [], _pix=pix), [])

    def test_unusable_numbers_fail_alike(self):
        _, page, pix, _, _, _ = self.cases[0]
        for bad in (
            [float('nan'), 0, 10, 10],
            [0, float('nan'), 10, 10],
            [0, 0, float('nan'), 10],
            [0, 0, float('inf'), 10],
            [0, 0, 10, float('inf')],
            [-float('inf'), 0, 10, 10],
        ):
            with self.subTest(rect=bad):
                outcomes = []
                for function in (signatures.clip_text_masks_to_grid, _clip_reference):
                    try:
                        outcomes.append(repr(function(page, [[10, 20, 80, 34], bad], _pix=pix)))
                    except (ValueError, OverflowError) as error:
                        outcomes.append(type(error).__name__)
                self.assertEqual(outcomes[0], outcomes[1])


class GridClipSpeedTests(unittest.TestCase):
    def test_clip_text_masks_to_grid_fast(self):
        # A4 at 150 dpi, scan-like: noisy grey paper, a table, a few hundred dark blobs that stand for text.
        rng = random.Random(3)
        blobs = [
            (x, y, x + rng.randrange(8, 60), y + rng.randrange(6, 14), rng.randrange(0, 90))
            for x, y in ((rng.randrange(40, 1150), rng.randrange(40, 1700)) for _ in range(400))
        ]
        pix = _gray_pixmap(1240, 1754, 228, 14, seed=5, strokes=_table_strokes(1240, 1754, 200, 90, 40) + blobs)
        rects = []
        for _ in range(200):
            x0, y0 = rng.uniform(20, 500), rng.uniform(20, 800)
            rects.append([x0, y0, x0 + rng.uniform(40, 160), y0 + rng.uniform(10, 16)])
        self.assertEqual(
            repr(signatures.clip_text_masks_to_grid(None, rects, _pix=pix)), repr(_clip_reference(None, rects, _pix=pix))
        )

        def run(function):
            start = time.perf_counter()
            function(None, rects, _pix=pix)
            return time.perf_counter() - start

        # alternate the two, keep the best of each: the ratio is what counts, not the seconds
        new, reference = [], []
        for _ in range(3):
            new.append(run(signatures.clip_text_masks_to_grid))
            reference.append(run(_clip_reference))
        new, reference = min(new), min(reference)
        ratio = new / reference
        print(f'clip_text_masks_to_grid: new {new:.3f}s, reference {reference:.3f}s, ratio {ratio:.3f} (200 rects)')
        self.assertLessEqual(ratio, 0.5, f'new {new:.3f}s reference {reference:.3f}s')


if __name__ == '__main__':
    unittest.main()
