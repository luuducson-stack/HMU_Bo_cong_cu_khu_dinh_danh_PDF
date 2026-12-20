"""The colour-ink scan and the PNGs handed to OCR give what they gave before, without per-pixel Python.

`_ink_reference` is scan_color_ink_proposals as it was before Task 7, copied verbatim (only `proposal` is qualified).
Every identity test compares the production function with it on identical input, list for list, by repr.
The OCR tests read the PNG files the front end hands to the backend and compare their decoded pixels with what
MuPDF's own writer (`pix.save`) produced before.
"""

import random
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz
from test_scan_pages import page_with_image

from benchmarks.benchmark_workflow import build_pdf
from hmu import ocr
from hmu.detect import page_rules
from perf.counters import count_calls


def _ink_reference(page) -> list:
    """Stamps and pen signatures on a flat scan: blobs of saturated colour, where printed forms are black."""
    dpi, cell = 40, 4  # a cell is 4 px = 7.2 pt
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False)  # display coordinates
    width, height, s = pix.width, pix.height, pix.samples
    cols, rows = -(-width // cell), -(-height // cell)
    counts = [0] * (cols * rows)
    for k, px in enumerate(zip(s[0::3], s[1::3], s[2::3])):
        if max(px) - min(px) >= 70:
            y, x = divmod(k, width)
            counts[y // cell * cols + x // cell] += 1
    marked = {i for i, n in enumerate(counts) if n >= 2}
    scale, out, seen = 72 / dpi, [], set()
    for start in sorted(marked):
        if start in seen:
            continue
        stack, cells = [start], []
        seen.add(start)
        while stack:
            i = stack.pop()
            cells.append(i)
            r, c = divmod(i, cols)
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    j = (r + dr) * cols + c + dc
                    if 0 <= r + dr < rows and 0 <= c + dc < cols and j in marked and j not in seen:
                        seen.add(j)
                        stack.append(j)
        ys, xs = zip(*(divmod(i, cols) for i in cells))
        box = (
            fitz.Rect(
                min(xs) * cell * scale - 3,
                min(ys) * cell * scale - 3,
                (max(xs) + 1) * cell * scale + 3,
                (max(ys) + 1) * cell * scale + 3,
            )
            & page.rect
        )
        # Specks are noise; a colour picture both sides >= 200pt is clinical (the /deid image criterion).
        if min(box.width, box.height) < 10 or min(box.width, box.height) >= 200:
            continue
        out.append(
            page_rules.proposal(
                'SIGNATURE_IMAGE',
                [box],
                'Dấu/chữ ký màu trên trang scan',
                'deid_scan_color_ink',
                'Quy tắc trang scan: mực màu (dấu đỏ, chữ ký bút xanh)',
            )
        )
    return out


# ---- synthetic pages -----------------------------------------------------------------------------------------------


class FakePage:
    """Just what scan_color_ink_proposals asks of a page: its rect, and a 40 dpi RGB render (here a given pixmap)."""

    def __init__(self, width, height, samples):
        self.pixmap = fitz.Pixmap(fitz.csRGB, width, height, bytes(samples), False)
        self.rect = fitz.Rect(0, 0, width * 72 / 40, height * 72 / 40)

    def get_pixmap(self, **kwargs):
        return self.pixmap


def _canvas(width, height, color=(255, 255, 255)):
    return bytearray(bytes(color) * (width * height))


def _paint(buf, width, height, x0, y0, x1, y1, color):
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(width, x1), min(height, y1)
    for y in range(y0, y1):
        buf[(y * width + x0) * 3 : (y * width + x1) * 3] = bytes(color) * (x1 - x0)


def _fake(width, height, specks=(), color=(255, 0, 0), background=(255, 255, 255)):
    """A white page with 1-pixel specks of `color` at the given (x, y)."""
    buf = _canvas(width, height, background)
    for x, y in specks:
        buf[(y * width + x) * 3 : (y * width + x) * 3 + 3] = bytes(color)
    return FakePage(width, height, buf)


def _photo_pdf(path, pages=1, tint=None):
    """Pages like build_pdf's 'largephoto' (same layout and colours) with the photo made from bytes: build_pdf paints
    it with Pixmap.set_rect, which is a per-pixel Python loop worth about 30 s a page. `tint` (r, g, b) paints a few
    saturated blocks into the photo, so the colour-ink scan finds something."""
    width, height = 2400, 3200
    rows = []
    for row in range(0, height, 64):
        line = b''.join(
            bytes((shade, shade, (shade + 17) % 240)) * min(64, width - col)
            for col in range(0, width, 64)
            for shade in [(row // 64 * 19 + col // 64 * 31) % 220]
        )
        rows.append(line * min(64, height - row))
    buf = bytearray(b''.join(rows))
    if tint:
        for x0, y0, x1, y1 in ((300, 400, 420, 520), (1500, 1200, 1900, 1350), (80, 2900, 2300, 2960)):
            _paint(buf, width, height, x0, y0, x1, y1, tint)
    photo = fitz.Pixmap(fitz.csRGB, width, height, bytes(buf), False)
    png = photo.tobytes('png')
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page(width=1200, height=1600)
        page.insert_text((40, 60), 'Ho ten: NGUYEN VAN AN', fontsize=13)
        page.insert_text((40, 120), 'Clinical C34 / Glucose 5.2 / Creatinin 95', fontsize=12)
        for i in range(8):
            page.insert_text((40, 160 + i * 23), f'Clinical observation {i}: stable result 123', fontsize=10)
        page.insert_image(fitz.Rect(50, 300, 1150, 1500), stream=png)
    doc.save(path)
    doc.close()


def _stamp_page(doc, width=600, height=400, rotation=0):
    """White page with a red stamp ring and a blue pen stroke (antialiased edges give every in-between colour)."""
    page = doc.new_page(width=width, height=height)
    page.draw_circle((width * 0.25, height * 0.3), min(width, height) * 0.1, color=(0.8, 0.1, 0.1), width=6)
    page.draw_polyline(
        [
            (width * 0.5, height * 0.75),
            (width * 0.57, height * 0.62),
            (width * 0.63, height * 0.78),
            (width * 0.72, height * 0.6),
        ],
        color=(0.1, 0.2, 0.8),
        width=3,
    )
    page.insert_text((20, 30), 'Phieu chuyen co so kham benh', fontsize=10)
    page.set_rotation(rotation)
    return page


def _random_page(rng):
    """A synthetic 40 dpi render: sizes that are rarely multiples of 4, colour that sits around the threshold."""
    width = rng.choice((1, 2, 3, 4, 5, 7, 8, 9, 13, 16, 31, 33, rng.randrange(1, 120)))
    height = rng.choice((1, 2, 3, 4, 5, 6, 8, 11, 12, 29, 30, rng.randrange(1, 120)))
    kind = rng.choice(('specks', 'near', 'blobs', 'noise', 'paper'))
    buf = _canvas(width, height, rng.choice(((255, 255, 255), (230, 225, 215), (120, 130, 125))))
    if kind == 'noise':
        buf = bytearray(rng.randbytes(width * height * 3))
    elif kind == 'near':  # every pixel's largest and smallest channel differ by 68..72, in a random order
        for i in range(width * height):
            spread = rng.choice((68, 69, 70, 71, 72))
            low = rng.randrange(0, 256 - spread)
            channels = [low, low + spread, rng.randrange(low, low + spread + 1)]
            rng.shuffle(channels)
            buf[i * 3 : i * 3 + 3] = bytes(channels)
    elif kind == 'specks':
        density = rng.choice((0.002, 0.01, 0.05, 0.15))
        for i in range(width * height):
            if rng.random() < density:
                spread = rng.choice((69, 70, 71, 90, 200))
                low = rng.randrange(0, 256 - spread)
                channels = [low, low + spread, rng.randrange(low, low + spread + 1)]
                rng.shuffle(channels)
                buf[i * 3 : i * 3 + 3] = bytes(channels)
    elif kind == 'blobs':
        for _ in range(rng.randrange(1, 5)):
            x0, y0 = rng.randrange(0, width), rng.randrange(0, height)
            color = rng.choice(((200, 30, 40), (20, 40, 190), (30, 160, 40)))
            _paint(buf, width, height, x0, y0, x0 + rng.randrange(1, 30), y0 + rng.randrange(1, 30), color)
    return FakePage(width, height, buf)


def _pages_and_names(doc):
    return [(f'p{page.number + 1}', page) for page in doc]


class ColorInkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)  # registered first, so it runs after the documents are closed
        cls.tmp = Path(cls._tmp.name)
        cls.cases = []  # (name, page)

        def keep(name, doc):
            cls.addClassCleanup(doc.close)
            cls.cases.extend((f'{name} {label}', page) for label, page in _pages_and_names(doc))

        for kind, count in (('scan', 2), ('mixed', 2)):
            build_pdf(cls.tmp / f'{kind}.pdf', count, kind)
            keep(kind, fitz.open(cls.tmp / f'{kind}.pdf'))
        _photo_pdf(cls.tmp / 'photo.pdf', 2)
        keep('photo', fitz.open(cls.tmp / 'photo.pdf'))
        _photo_pdf(cls.tmp / 'tinted.pdf', 1, tint=(210, 40, 50))
        keep('photo with colour blocks', fitz.open(cls.tmp / 'tinted.pdf'))
        _photo_pdf(cls.tmp / 'tinted2.pdf', 1, tint=(20, 60, 200))
        keep('photo with blue blocks', fitz.open(cls.tmp / 'tinted2.pdf'))

        # Stamp and pen stroke on white, at sizes whose 40 dpi render is not a multiple of 4 in either direction, and
        # turned: the function renders in display coordinates.
        doc = fitz.open()
        for width, height, rotation in (
            (600, 400, 0),
            (600, 400, 90),
            (600, 400, 180),
            (600, 400, 270),
            (595, 842, 0),
            (595, 842, 90),
            (420, 297, 270),
            (333, 251, 0),
            (333, 251, 180),
            (137, 211, 90),
        ):
            _stamp_page(doc, width, height, rotation)
        keep('stamp', doc)

        # one pixel wide or tall, and tiny: MuPDF makes these
        doc = fitz.open()
        for width, height in ((1, 300), (300, 1), (1, 1), (2, 2), (3, 400), (100, 7), (14.4, 14.4), (7.4, 90)):
            page = doc.new_page(width=width, height=height)
            page.draw_rect(page.rect, color=(0.9, 0.1, 0.1), fill=(0.9, 0.1, 0.1))
        keep('thin', doc)

        # the existing scan fixture of test_scan_pages: flat and grey scans with a coloured or black blob
        red, blue, black = (200, 40, 40), (40, 60, 200), (20, 20, 20)
        for gray, rgb in ((255, red), (255, black), (230, blue), (90, None), (170, red)):
            doc, page = page_with_image(gray, rgb=rgb)
            cls.addClassCleanup(doc.close)
            cls.cases.append((f'page_with_image {gray} {rgb}', page))
        doc, page = page_with_image(255, size=(331, 477), rgb=(200, 40, 40))
        cls.addClassCleanup(doc.close)
        cls.cases.append(('page_with_image odd size', page))

    def check(self, name, page):
        expected = _ink_reference(page)
        self.assertEqual(repr(page_rules.scan_color_ink_proposals(page)), repr(expected), name)
        return expected

    def test_color_ink_identical(self):
        found = {name: self.check(name, page) for name, page in self.cases}
        self.assertGreaterEqual(len(found), 30)
        # the comparison is not vacuous: the stamp, pen and colour-block pages give boxes, black print and photos none
        self.assertGreaterEqual(sum(len(v) for v in found.values()), 25)
        self.assertGreaterEqual(sum(1 for v in found.values() if v), 14)
        self.assertGreaterEqual(sum(1 for v in found.values() if not v), 12)
        self.assertEqual(len(found['page_with_image 255 (200, 40, 40)']), 1)
        self.assertEqual(found['page_with_image 255 (20, 20, 20)'], [])
        self.assertTrue(any(len(v) >= 2 for v in found.values()))  # a stamp and a pen stroke on one page

    def test_random_pixmaps_identical(self):
        rng = random.Random(20261219)
        pages = [_random_page(rng) for _ in range(300)]
        pages += [_fake(331, 468, [(x, y) for x in range(40, 120, 3) for y in range(60, 100, 5)])]  # an A4 render
        nonempty = 0
        for number, page in enumerate(pages):
            expected = _ink_reference(page)
            self.assertEqual(repr(page_rules.scan_color_ink_proposals(page)), repr(expected), f'random page {number}')
            nonempty += bool(expected)
        self.assertGreaterEqual(nonempty, 60)

    def test_spread_of_70_counts_and_69_does_not(self):
        # two pixels in one cell mark it; the cell is big enough (13.2 pt) to be a proposal on a 30x30 px page
        for spread, found in ((69, 0), (70, 1), (71, 1)):
            for low in (0, 1, 100, 255 - spread):
                for order in ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0)):
                    channels = [low, low + spread, low + spread // 2]  # smallest, largest, one between
                    color = tuple(channels[i] for i in order)
                    page = _fake(30, 30, [(10, 10), (11, 10)], color=color)
                    with self.subTest(spread=spread, low=low, order=order):
                        self.assertEqual(len(page_rules.scan_color_ink_proposals(page)), found)
                        self.check('threshold', page)

    def test_two_pixels_make_a_cell_and_the_cell_is_four_pixels(self):
        cases = [
            ([(10, 10)], 0),  # one pixel is a speck
            ([(10, 10), (11, 10)], 1),  # two in a row
            ([(8, 8), (11, 11)], 1),  # the corners of one cell: 8..11
            ([(11, 10), (12, 10)], 0),  # neighbours across the cell border: one pixel in each
            ([(10, 11), (10, 12)], 0),  # the same across the row border
            ([(8, 12), (11, 15)], 1),  # opposite corners of the next cell down: 12..15
            ([(8, 11), (8, 12)], 0),  # stacked cells, one pixel each
            ([(11, 11), (12, 12)], 0),  # diagonal cells, one pixel each
            ([(8, 8), (8, 9), (8, 10)], 1),
        ]
        for specks, found in cases:
            with self.subTest(specks=specks):
                self.assertEqual(len(page_rules.scan_color_ink_proposals(_fake(30, 30, specks))), found)
                self.check('cells', _fake(30, 30, specks))

    def test_edge_cells_are_partial_and_count(self):
        # 31 x 27 px: the last cell column has 3 pixels, the last cell row 3. A blob that ends in them gives a box
        # that runs to the page edge; the blob that stops short of it does not.
        for width, height in ((31, 27), (30, 26), (33, 25), (29, 28)):
            for x1, y1 in ((width, height), (width - 3, height - 3), (width - 1, height), (width, height - 1)):
                buf = _canvas(width, height)
                _paint(buf, width, height, 8, 8, x1, y1, (210, 30, 30))
                with self.subTest(size=(width, height), blob_to=(x1, y1)):
                    self.check('edge blob', FakePage(width, height, buf))
        # a one-pixel-wide stripe on the last column, 8 rows: partial cells of width 1 hold 4 coloured pixels each
        width, height = 33, 40
        buf = _canvas(width, height)
        _paint(buf, width, height, 32, 0, 33, 40, (210, 30, 30))
        _paint(buf, width, height, 20, 38, 33, 40, (30, 30, 210))  # and the bottom rows
        page = FakePage(width, height, buf)
        expected = self.check('stripe', page)
        self.assertTrue(expected)
        # a stripe on the first column must not mark the last cells of the rows above it (no wrap from row to row)
        buf = _canvas(width, height)
        _paint(buf, width, height, 0, 0, 1, 40, (210, 30, 30))
        expected = self.check('left stripe', FakePage(width, height, buf))
        self.assertEqual([r['rects'][0][2] < 20 for r in expected], [True] * len(expected))

    def test_blobs_the_size_of_the_page(self):
        self.check('all red', _fake(60, 60, [(x, y) for x in range(60) for y in range(60)]))
        self.check('wide', _fake(200, 60, [(x, y) for x in range(200) for y in range(30)]))

    def test_color_ink_fast(self):
        # A 2-page 'largephoto' (1200 x 1600 pt, a 2400 x 3200 photo): the 40 dpi render is the same cost for both
        # functions, the rest is the loop over 593,000 pixels and what replaced it.
        path = self.tmp / 'speed.pdf'
        _photo_pdf(path, 2)
        with fitz.open(path) as doc:
            pages = list(doc)
            for page in pages:
                self.assertEqual(
                    repr(page_rules.scan_color_ink_proposals(page)), repr(_ink_reference(page)), 'same result first'
                )

            def run(function):
                start = time.perf_counter()
                for page in pages:
                    function(page)
                return time.perf_counter() - start

            # alternate the two, keep the best of each: the ratio is what counts, not the seconds
            new, reference = [], []
            for _ in range(3):
                new.append(run(page_rules.scan_color_ink_proposals))
                reference.append(run(_ink_reference))
        new, reference = min(new), min(reference)
        ratio = new / reference
        print(f'scan_color_ink_proposals: new {new:.3f}s, reference {reference:.3f}s, ratio {ratio:.3f} (2 pages)')
        self.assertLessEqual(ratio, 0.5, f'new {new:.3f}s reference {reference:.3f}s')


# ---- the PNGs handed to OCR ----------------------------------------------------------------------------------------


class _Backend:
    """Stands in for the OCR backend: keeps the PNG of every tile it is handed (its work dir goes with the call)."""

    def __init__(self):
        self.files = {}

    def __call__(self, items, work_dir, index, timeout, on_page_done):
        for item in items:
            self.files[item['key']] = Path(item['path']).read_bytes()
            on_page_done(item['page'])
        return {item['key']: [] for item in items}


def _decoded(png):
    pix = fitz.Pixmap(png)
    return pix.width, pix.height, pix.n, pix.alpha, bytes(pix.samples)


def _decoded_save(pix, path):
    """What the old code handed over: the file MuPDF's own writer made from this pixmap."""
    pix.save(path)
    return _decoded(Path(path).read_bytes())


def _photo_pixmap(width, height, n=3):
    """Blocky photo-like pixels from bytes (n = 3: RGB, 4: RGB with alpha), a little noise so no two tiles are equal."""
    rng = random.Random(width * 31 + height + n)
    blocks = bytes(rng.randrange(256) for _ in range(((width + 31) // 32) * n * 8))
    rows = []
    for row in range(0, height, 32):
        line = b''.join(blocks[(c // 32) * n : (c // 32) * n + n] * min(32, width - c) for c in range(0, width, 32))
        rows.append(line * min(32, height - row))
    samples = bytearray(b''.join(rows))
    samples[::97] = rng.randbytes(len(samples[::97]))
    if n == 4:
        samples[3::4] = bytes([255]) * (width * height)
        return fitz.Pixmap(fitz.csRGB, width, height, bytes(samples), True)
    return fitz.Pixmap(fitz.csRGB, width, height, bytes(samples), False)


def _document(path, width, height, rotation=0, drawing=True):
    doc = fitz.open()
    page = doc.new_page(width=width, height=height)
    if drawing:
        page.insert_text((30, 50), 'Ho ten: NGUYEN VAN AN', fontsize=14)
        page.draw_circle((width / 2, height / 2), min(width, height) / 5, color=(0.8, 0.1, 0.1), fill=(0.9, 0.7, 0.2))
        line = [(20, height - 30), (width / 2, height / 3), (width - 20, height - 50)]
        page.draw_polyline(line, color=(0.1, 0.2, 0.8))
    page.set_rotation(rotation)
    doc.save(path)
    doc.close()


class OcrPngTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def handed_over(self, pdf, pre_rendered_dir=None):
        backend = _Backend()
        with patch('hmu.ocr.windows.run_batch', side_effect=backend):
            ocr.ocr_pdf_pages(pdf, [1], dpi=200, max_workers=1, pre_rendered_dir=pre_rendered_dir)
        return backend.files

    def reference_tiles(self, pix):
        """The old code's tiles of `pix`: the same bounds, a MuPDF copy, saved with MuPDF's writer."""
        out = {}
        for y in ocr._tile_origins(pix.height):
            for x in ocr._tile_origins(pix.width):
                bounds = fitz.IRect(x, y, min(x + 4096, pix.width), min(y + 4096, pix.height))
                tile = fitz.Pixmap(pix.colorspace, bounds, pix.alpha)
                tile.copy(pix, bounds)
                tile.set_origin(0, 0)
                out[f'1_{x}_{y}'] = _decoded_save(tile, self.tmp / f'ref_{x}_{y}.png')
        return out

    def test_ocr_png_pixels_identical(self):
        # a normal page render, and a rotated page (OCR renders it upright: pages with a rotation are never prerendered)
        for rotation in (0, 90, 270):
            pdf = self.tmp / f'page{rotation}.pdf'
            _document(pdf, 612, 792, rotation)
            with fitz.open(pdf) as doc:
                doc[0].set_rotation(0)
                expected = _decoded_save(doc[0].get_pixmap(dpi=200, alpha=False), self.tmp / 'ref.png')
            with self.subTest(page='render', rotation=rotation):
                files = self.handed_over(pdf)
                self.assertEqual(list(files), ['1_0_0'])
                self.assertEqual(_decoded(files['1_0_0']), expected)
                self.assertEqual(expected[:3], (1700, 2200, 3))
        # the same page with a prerendered PNG is handed over as it is (no rewrite at all)
        pdf = self.tmp / 'page0.pdf'
        pre = self.tmp / 'pre'
        pre.mkdir()
        (pre / '1.png').write_bytes(_photo_pixmap(500, 700).tobytes('png'))
        self.assertEqual(self.handed_over(pdf, pre)['1_0_0'], (pre / '1.png').read_bytes())

        # a page wider than 4096 px at 200 dpi is cut into overlapping tiles
        pdf = self.tmp / 'wide.pdf'
        _document(pdf, 1500, 300)
        with fitz.open(pdf) as doc:
            reference = self.reference_tiles(doc[0].get_pixmap(dpi=200, alpha=False))
        files = self.handed_over(pdf)
        self.assertEqual(sorted(files), sorted(reference))
        self.assertGreaterEqual(len(files), 2)
        for key, expected in reference.items():
            with self.subTest(tile=key):
                self.assertEqual(_decoded(files[key]), expected)
        # tall: tiles down the page, from a prerendered RGB PNG
        pdf = self.tmp / 'tall.pdf'
        _document(pdf, 300, 1500, drawing=False)
        pre = self.tmp / 'pre_tall'
        pre.mkdir()
        _photo_pixmap(600, 4300).save(pre / '1.png')
        reference = self.reference_tiles(fitz.Pixmap(str(pre / '1.png')))
        files = self.handed_over(pdf, pre)
        self.assertEqual(sorted(files), sorted(reference))
        self.assertEqual(len(files), 2)
        for key, expected in reference.items():
            with self.subTest(tile=key):
                self.assertEqual(_decoded(files[key]), expected)

        # grey and alpha pixmaps are tiled and saved as before: the fast writer is RGB-only and would refuse them
        for label, pix in (
            ('gray', fitz.Pixmap(fitz.csGRAY, _photo_pixmap(4300, 300, 3))),
            ('alpha', _photo_pixmap(4300, 300, 4)),
        ):
            pdf = self.tmp / f'{label}.pdf'
            _document(pdf, 1500, 100, drawing=False)
            pre = self.tmp / f'pre_{label}'
            pre.mkdir()
            pix.save(pre / '1.png')
            loaded = fitz.Pixmap(str(pre / '1.png'))
            self.assertEqual((loaded.n, loaded.alpha), (1, 0) if label == 'gray' else (4, 1))
            reference = self.reference_tiles(loaded)
            files = self.handed_over(pdf, pre)
            self.assertEqual(sorted(files), sorted(reference))
            for key, expected in reference.items():
                with self.subTest(tile=key, pixmap=label):
                    self.assertEqual(_decoded(files[key]), expected)

    def test_only_opaque_rgb_goes_through_the_fast_writer(self):
        _document(self.tmp / 'page.pdf', 612, 792)
        with count_calls('hmu.pdf.render.save_preview') as calls:
            self.handed_over(self.tmp / 'page.pdf')
        self.assertEqual(calls['total'], 1)  # the page render

        _document(self.tmp / 'wide.pdf', 1500, 300)
        with count_calls('hmu.pdf.render.save_preview') as calls:
            files = self.handed_over(self.tmp / 'wide.pdf')
        self.assertEqual((len(files), calls['total']), (2, 3))  # the page render and each tile

        for label, pix in (
            ('gray', fitz.Pixmap(fitz.csGRAY, _photo_pixmap(4300, 300, 3))),
            ('alpha', _photo_pixmap(4300, 300, 4)),
            ('rgb', _photo_pixmap(4300, 300, 3)),
        ):
            _document(self.tmp / f'{label}.pdf', 1500, 100, drawing=False)
            pre = self.tmp / f'pre_{label}'
            pre.mkdir()
            pix.save(pre / '1.png')
            with count_calls('hmu.pdf.render.save_preview') as calls:
                files = self.handed_over(self.tmp / f'{label}.pdf', pre)
            with self.subTest(pixmap=label):
                self.assertEqual(len(files), 2)
                self.assertEqual(calls['total'], 2 if label == 'rgb' else 0)

    def test_ocr_png_fast(self):
        # A prerendered page 4300 px wide is cut into two 4096 px tiles that are written again; the rest of the call
        # (open, decode, copy, a backend that does nothing) is the same whichever writer saves them.
        pdf = self.tmp / 'wide.pdf'
        _document(pdf, 1548, 400, drawing=False)
        pre = self.tmp / 'pre'
        pre.mkdir()
        _photo_pixmap(4300, 1100).save(pre / '1.png')

        def run():
            start = time.perf_counter()
            files = self.handed_over(pdf, pre)
            self.assertEqual(len(files), 2)
            return time.perf_counter() - start

        def old_writer(pix, path):
            pix.save(path)

        new, reference = [], []
        for _ in range(3):
            new.append(run())
            with patch('hmu.pdf.render.save_preview', old_writer):
                reference.append(run())
        new, reference = min(new), min(reference)
        ratio = new / reference
        print(f'OCR tile PNGs: new {new:.3f}s, MuPDF writer {reference:.3f}s, ratio {ratio:.3f} (2 tiles of 4096x1100)')
        self.assertLessEqual(ratio, 0.6, f'new {new:.3f}s MuPDF writer {reference:.3f}s')


if __name__ == '__main__':
    unittest.main()
