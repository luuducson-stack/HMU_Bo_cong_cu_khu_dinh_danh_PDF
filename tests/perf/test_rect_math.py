"""Rectangle math on plain floats must give the very numbers fitz.Rect gave.

The `_reference` functions below are the code as it was before Task 4, copied verbatim (they still build fitz.Rect).
Every test compares the production function with its reference on identical input, element by element.
"""

import json
import math
import random
import re
import tempfile
import time
import unittest
from bisect import bisect_left
from pathlib import Path

import fakes
import fitz

from benchmarks.benchmark_workflow import build_pdf
from hmu.detect import pipeline
from hmu.detect.recognizers import Finding
from hmu.jobs import audit
from hmu.ocr import build_char_map_from_ocr_words
from hmu.pdf import text
from perf.counters import count_calls

INF = [fitz.FZ_MIN_INF_RECT, fitz.FZ_MIN_INF_RECT, fitz.FZ_MAX_INF_RECT, fitz.FZ_MAX_INF_RECT]


def _span_rects_reference(chars, a, b):
    by_line = {}
    lo = bisect_left(chars, a, key=lambda x: x[0])
    hi = bisect_left(chars, b, key=lambda x: x[0])
    for offset, line, bbox, c in chars[lo:hi]:
        if a <= offset < b and not c.isspace():
            r = fitz.Rect(bbox)
            if line in by_line and r.x0 - by_line[line][-1].x1 <= max(12, r.height):
                by_line[line][-1] |= r
            else:
                by_line.setdefault(line, []).append(r)
    return [[round(v, 3) for v in r] for group in by_line.values() for r in group]


def _combine_page_maps_reference(native_map, ocr_map):
    nt, nc = native_map
    ot, oc = ocr_map
    if not nt.strip():
        return ot, oc
    native_words = []
    for m in re.finditer(r'\S+', nt):
        rs = _span_rects_reference(nc, m.start(), m.end())
        if rs:
            native_words.append((m.group().casefold(), fitz.Rect(rs[0])))
    skip = set()
    for m in re.finditer(r'\S+', ot):
        rs = _span_rects_reference(oc, m.start(), m.end())
        if rs:
            r = fitz.Rect(rs[0])
            if any(
                w == m.group().casefold() and (r & nr).get_area() > 0.7 * min(r.get_area(), nr.get_area())
                for w, nr in native_words
            ):
                skip.update(range(m.start(), m.end()))
    text_ = nt + '\n'
    chars = list(nc)
    line_base = max((c[1] for c in nc), default=0) + 1
    for offset, line, bbox, ch in oc:
        if offset not in skip:
            chars.append((len(text_), line + line_base, bbox, ch))
            text_ += ch
    return text_, chars


def _build_review_markdown_reference(text_, chars, review, pixel_rects=None, native_length=None):
    fs = []

    def boxes(rects):
        return [r for r in map(fitz.Rect, rects) if not r.is_empty and not r.is_infinite]

    glyphs = [(offset, ch, rs[0]) for offset, _, bbox, ch in chars if (rs := boxes([bbox]))]

    def overlaps(a, rects):
        return any(a.x0 < b.x1 and b.x0 < a.x1 and a.y0 < b.y1 and b.y0 < a.y1 for b in rects)

    rects = list(review.get('manual_rects', [])) if pixel_rects is None else list(pixel_rects)
    for q in review['proposals']:
        if not q['selected']:
            continue
        if q['kind'] == 'WATERMARK_TEXT':
            fs.extend(Finding(q['kind'], a, b, 1, text_[a:b], 'review') for a, b in q.get('text_spans', []))
        elif pixel_rects is None and q['kind'] not in {
            'IMAGE_REVIEW',
            'SIGNATURE_IMAGE',
            'WIDGET_REVIEW',
            'ANNOTATION_REVIEW',
        }:
            rects.extend(q['rects'])
        elif q['kind'] in {'IMAGE_REVIEW', 'SIGNATURE_IMAGE'} and native_length is not None:
            image_boxes = boxes(q['rects'])
            for offset, ch, bbox in glyphs:
                if offset >= native_length and not ch.isspace() and overlaps(bbox, image_boxes):
                    fs.append(Finding(q['kind'], offset, offset + 1, 1, ch, 'review'))
    rects = boxes(rects)
    for offset, ch, bbox in glyphs:
        if not ch.isspace() and overlaps(bbox, rects):
            fs.append(Finding('REGION', offset, offset + 1, 1, ch, 'review'))
    for q in review['proposals']:
        if q['selected'] and q['kind'] not in {
            'WATERMARK_TEXT',
            'IMAGE_REVIEW',
            'SIGNATURE_IMAGE',
            'ANNOTATION_REVIEW',
            'WIDGET_REVIEW',
            'PATIENT_AGE',
        }:
            entity_boxes = boxes(q['rects'])
            for m in re.finditer(re.escape(q.get('text', '')), text_):
                if m.start() < m.end() and any(
                    overlaps(bbox, entity_boxes) for offset, _, bbox in glyphs if m.start() <= offset < m.end()
                ):
                    fs.append(Finding(q['kind'], m.start(), m.end(), 1, m.group(), 'review'))
    return audit._build_redacted_markdown(text_, fs)


def _same(testcase, new, reference, msg=None):
    """Equal element by element. repr tells 0.0 from 0 (JSON would too) and lets NaN equal NaN."""
    testcase.assertEqual(repr(new), repr(reference), msg)


def _outcome(function, *args):
    """What a call gives: its result, or that it overflowed."""
    try:
        return repr(function(*args))
    except OverflowError as error:  # MuPDF cannot hold 1e39 in a float
        return type(error).__name__


def _intervals(chars_text):
    """Every word, every line, the whole text and a few edge intervals of one page text."""
    spans = [m.span() for m in re.finditer(r'\S+', chars_text)]
    spans += [m.span() for m in re.finditer(r'[^\n]+', chars_text)]
    return spans + [(0, len(chars_text)), (0, 1), (len(chars_text) - 1, len(chars_text)), (5, 5), (7, 3)]


# ---- synthetic input for the awkward cases -------------------------------------------------------------------------


def _ocr_map():
    """OCR char map of a 200 dpi page (pixels scaled to points); its numbers are not float32 values."""
    words = [
        {'t': t, 'x': 100.3 + 71.77 * k + 0.0137 * k * k, 'y': y + 0.37 * k, 'w': 8.3 * len(t) + 0.019 * k, 'h': 30.7}
        for line, y in (
            ('Ho ten: NGUYEN VAN AN', 200.1),
            ('Clinical C34 Glucose 5.2', 262.9),
            ('Hospital Header', 40.2),
        )
        for k, t in enumerate(line.split())
    ]
    return build_char_map_from_ocr_words(words, 600, 400, 1667, 1111)


def _zero_width_lines():
    """Lines of three normal glyphs with a zero-width (empty) rectangle at the start, middle and end, and doubled."""
    layouts = ['Z', 'ZABC', 'AZBC', 'ABCZ', 'ZZAB', 'ABZZ', 'ZAZB', 'ZZZ']
    chars, offset = [], 0
    for line, layout in enumerate(layouts):
        x = 10.0123 + line
        for ch in layout:
            if ch == 'Z':  # U+200B is not whitespace, so span_rects keeps it; its box has no width
                chars.append((offset, line, (x, 5.0005, x, 15.0004), '\u200b'))
            else:
                chars.append((offset, line, (x, 5.0005, x + 6.12345, 15.0004), ch))
                x += 6.12345
            offset += 1
        chars.append((offset, line, (x, 5.0, x + 1, 15.0), '\n'))
        offset += 1
    return ''.join(c[3] for c in chars), chars


def _awkward_chars(rng, count, lines=4):
    """Chars of interleaved lines with float64 boxes that MuPDF's float32 would round, empty and inverted ones."""
    pens = [rng.uniform(0, 400) for _ in range(lines)]
    chars = []
    for offset in range(count):
        line = rng.randrange(lines)
        kind = rng.random()
        y0 = line * 20 + rng.choice((0.0005, 0.1, rng.uniform(0, 3)))
        height = rng.choice((10.0, 8.7654321, rng.uniform(6, 14), 0.0, -2.0)) if kind > 0.9 else rng.uniform(6, 14)
        width = rng.uniform(1, 9)
        if kind < 0.08:
            width = 0.0  # zero-width character
        elif kind < 0.12:
            width = -rng.uniform(0.1, 3)  # x0 > x1
        elif kind < 0.16:
            width = rng.choice((0.0004, 1e-7, 0.001))  # thinner than a float32 step at x ~ 300
        pens[line] += rng.choice((0, 0, 0, rng.uniform(0, 4), rng.uniform(12, 40), -rng.uniform(0, 8)))
        x0 = pens[line]
        if rng.random() < 0.15:
            x0 = rng.randrange(0, 500) + rng.choice((0.0005, 0.0015, 0.5005, 0.9995, 0.1234567))  # on a rounding edge
        box = (x0, y0, x0 + width, y0 + height)
        if rng.random() < 0.1:
            box = tuple(int(v) for v in box)  # OCR boxes can carry int coordinates
        chars.append((offset, line, box, rng.choice('abcdefgh0123 \u200b\n') if kind < 0.9 else 'x'))
        pens[line] = x0 + max(width, 0)
    return chars


class SpanRectsEquivalenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.maps = {}  # name -> list of (text, chars) page maps as the pipeline builds them
        cls.ocr_map = _ocr_map()

        for name, kind, pages, rotation in (
            ('native', 'native', 3, 0),
            ('vector', 'vector', 3, 0),
            ('watermark', 'watermark', 6, 0),
            ('native rotated 90', 'native', 2, 90),
            ('watermark rotated 270', 'watermark', 2, 270),
            ('mixed', 'mixed', 2, 0),
            ('mixed rotated 90', 'mixed', 2, 90),
            ('scan', 'scan', 2, 0),
        ):
            path = cls.tmp / f'{name.replace(" ", "_")}.pdf'
            build_pdf(path, pages, kind)
            if rotation:
                with fitz.open(path) as doc:
                    for page in doc:
                        page.set_rotation(rotation)
                    doc.save(path.with_name(f'r_{path.name}'))
                path = path.with_name(f'r_{path.name}')
            cls.maps[name] = cls.page_maps(path, kind)

    @classmethod
    def page_maps(cls, path, kind):
        """Per page (OCR map, native map), the OCR map turned by the page rotation as _analyze_document does; for a
        file without OCR both are the native map."""
        out = []
        with fitz.open(path) as doc:
            for p in doc:
                native = text.char_map(p) if p.get_text('text').strip() else ('', [])
                if kind in ('mixed', 'scan'):
                    ot, oc = cls.ocr_map
                    if p.rotation:
                        oc = [(a, line, tuple(fitz.Rect(bb) * p.rotation_matrix), ch) for a, line, bb, ch in oc]
                    out.append(((ot, oc), native))
                else:
                    out.append((native, native))
        return out

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def real_maps(self):
        for name, pages in self.maps.items():
            for number, (_, native) in enumerate(pages):
                if native[0].strip():
                    yield f'{name} page {number + 1}', native
            for number, (ocr, native) in enumerate(pages):
                if ocr is not native:
                    yield f'{name} page {number + 1} OCR', ocr
                    yield f'{name} page {number + 1} combined', _combine_page_maps_reference(native, ocr)

    def test_span_rects_identical(self):
        compared = 0
        everything = list(self.real_maps())
        self.assertGreaterEqual(len(everything), 20)
        for name, (page_text, chars) in everything:
            for a, b in _intervals(page_text):
                _same(self, text.span_rects(chars, a, b), _span_rects_reference(chars, a, b), f'{name} {a}:{b}')
                compared += 1
        rng = random.Random(7)
        for _ in range(5000):
            name, (page_text, chars) = rng.choice(everything)
            a = rng.randrange(0, len(page_text) + 1)
            b = min(len(page_text), a + rng.choice((1, 2, 5, 12, 40, 400)))
            _same(self, text.span_rects(chars, a, b), _span_rects_reference(chars, a, b), f'{name} {a}:{b}')
            compared += 1
        self.assertGreater(compared, 5500)

    def test_rotation_matrix_boxes(self):
        # The boxes of a rotated page went through Rect * rotation_matrix (float32); lines of them still compare equal.
        rotated = [m for name, m in self.real_maps() if 'rotated' in name and 'combined' not in name]
        self.assertTrue(rotated)
        for page_text, chars in rotated:
            for a, b in _intervals(page_text):
                _same(self, text.span_rects(chars, a, b), _span_rects_reference(chars, a, b))

    def test_combine_page_maps_identical(self):
        checked = 0
        for name, pages in self.maps.items():
            for number, (ocr, native) in enumerate(pages):
                if ocr is native:
                    continue
                _same(self, text.combine_page_maps(native, ocr), _combine_page_maps_reference(native, ocr), name)
                checked += 1
        self.assertGreaterEqual(checked, 6)
        # Same words in both maps (native copy shifted by a hair, OCR numbers) so the overlap test really runs.
        native = self.maps['native'][0][1]
        shifted = (native[0], [(o, line, tuple(v + 0.01 for v in bb), ch) for o, line, bb, ch in native[1]])
        merged = text.combine_page_maps(native, shifted)
        _same(self, merged, _combine_page_maps_reference(native, shifted))
        self.assertEqual(merged[0].split(), native[0].split(), 'every OCR word was seen as a duplicate of a native one')

    def test_zero_width_characters(self):
        page_text, chars = _zero_width_lines()
        for a, b in [(0, len(page_text))] + _intervals(page_text):
            _same(self, text.span_rects(chars, a, b), _span_rects_reference(chars, a, b), f'{a}:{b}')
        # the empty rectangle is dropped when it is not first, and replaced by the next one when it is
        self.assertEqual(text.span_rects(chars, 1, 5), _span_rects_reference(chars, 1, 5))

    def test_awkward_boxes(self):
        rng = random.Random(7)
        for case in range(40):
            chars = _awkward_chars(rng, 120)
            page_text = ''.join(c[3] for c in chars)
            for _ in range(60):
                a = rng.randrange(0, len(chars))
                b = rng.randrange(a, len(chars) + 1)
                _same(self, text.span_rects(chars, a, b), _span_rects_reference(chars, a, b), f'case {case} {a}:{b}')
            for a, b in _intervals(page_text):
                _same(self, text.span_rects(chars, a, b), _span_rects_reference(chars, a, b), f'case {case} {a}:{b}')

    def test_float32_rounding_of_a_union(self):
        # 103.0015 rounds to 103.001 in float64 but is 103.00150299 in float32, which rounds to 103.002: MuPDF rounds
        # the union of two boxes to float32, a box that is not joined stays as it was. Same for 101.1235 on the left.
        right = [(0, 0, (10.0, 5.0, 100.1235, 15.0), 'a'), (1, 0, (100.1235, 5.0, 103.0015, 15.0), 'b')]
        left = [(0, 0, (101.1235, 5.0, 110.0, 15.0), 'a'), (1, 0, (112.0, 5.0, 120.0, 15.0), 'b')]
        for chars in (right, left):
            _same(self, text.span_rects(chars, 0, 2), _span_rects_reference(chars, 0, 2))
        self.assertEqual(text.span_rects(right, 0, 2), [[10.0, 5.0, 103.002, 15.0]])
        self.assertEqual(text.span_rects(right, 1, 2), [[100.124, 5.0, 103.001, 15.0]])
        self.assertEqual(text.span_rects(left, 0, 2), [[101.123, 5.0, 120.0, 15.0]])
        self.assertEqual(text.span_rects(left, 0, 1), [[101.124, 5.0, 110.0, 15.0]])

    def test_rects_near_the_limit_or_beyond_float32_range_or_nan_or_infinite(self):
        nan, inf = math.nan, math.inf
        odd = [
            (nan, 0, 5, 5),
            (0, nan, 5, 5),
            (0, 0, inf, 5),
            (-inf, 0, 5, 5),
            (0, 0, 1e12, 5),
            (0, 0, 1e39, 5),
            tuple(INF),
            (1e9, 0, 1e9 + 5, 5),
            (-1e9 - 5, 0, -1e9, 5),
            (0, 0, 2147483520.0, 5),
        ]
        odd += [(0, 0, 123456789.123, 5), (-999999999.5, 0, 5, 5), (0, 0, 999999999.9, 5), (5e8 + 0.3, 0, 5e8 + 9, 5)]
        for bad in odd:
            for position in (0, 1, 2):
                chars = [(j, 0, (10.0 * j, 0.0, 10.0 * j + 6, 10.0), 'abc'[j]) for j in range(3)]
                chars[position] = (position, 0, bad, 'abc'[position])
                with self.subTest(box=bad, at=position):
                    # a box MuPDF cannot take (1e39) makes the old code raise: the new one must raise the same way
                    self.assertEqual(
                        _outcome(text.span_rects, chars, 0, 3), _outcome(_span_rects_reference, chars, 0, 3)
                    )

    def test_empty_and_whitespace_input(self):
        _same(self, text.span_rects([], 0, 10), _span_rects_reference([], 0, 10))
        chars = [(0, 0, (0, 0, 5, 5), ' '), (1, 0, (5, 0, 9, 5), '\n')]
        _same(self, text.span_rects(chars, 0, 2), [])
        _same(self, text.span_rects(chars, 0, 2), _span_rects_reference(chars, 0, 2))


class SpanRectsSpeedTests(unittest.TestCase):
    def native_page(self):
        doc = fitz.open()
        self.addCleanup(doc.close)
        page = doc.new_page(width=600, height=800)
        for row in range(48):
            page.insert_text(
                (20, 20 + row * 15), f'Clinical observation {row}: stable result 123 Glucose 5.2 mmol/L', fontsize=8
            )
        return page

    def words(self):
        page_text, chars = text.char_map(self.native_page())
        self.assertGreaterEqual(len(chars), 2000)
        spans = [m.span() for m in re.finditer(r'\S+', page_text)]
        return chars, [spans[i % len(spans)] for i in range(1000)]

    def test_span_rects_fast(self):
        chars, calls = self.words()

        def run(function):
            start = time.perf_counter()
            for a, b in calls:
                function(chars, a, b)
            return time.perf_counter() - start

        # alternate the two, keep the best of each: the ratio is what counts, not the seconds
        new, reference = [], []
        for _ in range(3):
            new.append(run(text.span_rects))
            reference.append(run(_span_rects_reference))
        new, reference = min(new), min(reference)
        ratio = new / reference
        print(
            f'span_rects: new {new:.3f}s, reference {reference:.3f}s, ratio {ratio:.3f} (1000 calls, {len(chars)} chars)'
        )
        self.assertLessEqual(ratio, 0.5, f'new {new:.3f}s reference {reference:.3f}s')

    def test_span_rects_builds_no_rect(self):
        chars, calls = self.words()
        with count_calls('fitz.Rect.__init__') as built:
            for a, b in calls[:200]:
                text.span_rects(chars, a, b)
        self.assertEqual(built['total'], 0)
        with count_calls('fitz.Rect.__init__') as built:
            for a, b in calls[:200]:
                _span_rects_reference(chars, a, b)
        self.assertGreater(built['total'], 200, 'the counter sees the reference build rectangles')


class AuditBoxesEquivalenceTests(unittest.TestCase):
    """build_review_markdown (its nested `boxes` filter and the overlap test) against the Rect-based original."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.pages = []  # (name, text, chars, page review, native_length)
        ocr_map = _ocr_map()
        for name, kind, count, rotation in (
            ('native', 'native', 3, 0),
            ('vector', 'vector', 2, 0),
            ('watermark', 'watermark', 6, 0),
            ('mixed', 'mixed', 2, 0),
            ('scan', 'scan', 2, 0),
            ('native rotated 90', 'native', 2, 90),
            ('mixed rotated 270', 'mixed', 2, 270),
        ):
            source = cls.tmp / f'{name.replace(" ", "_")}.pdf'
            build_pdf(source, count, kind)
            if rotation:
                with fitz.open(source) as doc:
                    for page in doc:
                        page.set_rotation(rotation)
                    doc.save(source.with_name(f'r_{source.name}'))
                source = source.with_name(f'r_{source.name}')
            job = cls.tmp / f'job_{name.replace(" ", "_")}'
            if kind in ('mixed', 'scan'):
                with fakes.patch_prepare_ocr(return_value={n: ocr_map for n in range(1, count + 1)}):
                    pipeline.prepare(source, job)
            else:
                pipeline.prepare(source, job)
            review = json.loads((job / 'review.json').read_text(encoding='utf8'))
            for page in review['pages']:
                analysis = json.loads((job / 'analysis_private' / f'{page["page"]}.json').read_text(encoding='utf8'))
                cls.pages.append(
                    (
                        f'{name} page {page["page"]}',
                        analysis['text'],
                        analysis['chars'],
                        page,
                        analysis['native_length'],
                    )
                )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def check(self, name, page_text, chars, review, pixel_rects, native_length):
        self.assertEqual(
            audit.build_review_markdown(page_text, chars, review, pixel_rects, native_length),
            _build_review_markdown_reference(page_text, chars, review, pixel_rects, native_length),
            name,
        )

    def test_audit_builds_no_rect(self):
        _, page_text, chars, review, native_length = self.pages[0]
        with count_calls('fitz.Rect.__init__') as built:
            audit.build_review_markdown(page_text, chars, review, [[1, 1, 50, 50]], native_length)
        self.assertEqual(built['total'], 0)
        with count_calls('fitz.Rect.__init__') as built:
            _build_review_markdown_reference(page_text, chars, review, [[1, 1, 50, 50]], native_length)
        self.assertGreater(built['total'], len(chars) // 2, 'the counter sees the reference build rectangles')

    def test_audit_markdown_identical_on_real_pages(self):
        redacted = 0
        for name, page_text, chars, review, native_length in self.pages:
            with self.subTest(page=name):
                everything = json.loads(json.dumps(review))
                for q in everything['proposals']:
                    q['selected'] = True
                rects = [r for q in everything['proposals'] for r in q['rects']]
                extra = [INF, [10, 10, 10, 30], [50, 40, 20, 10], [0, 0, 600, 400], [30, 70, 200, 90.5]]
                for variant, pixel_rects in (
                    ('proposal rects', None),
                    ('pixel rects', rects),
                    ('pixel rects + awkward', rects + extra),
                    ('no rects', []),
                ):
                    for r in (review, everything):
                        self.check(f'{name} {variant}', page_text, chars, r, pixel_rects, native_length)
                        self.check(f'{name} {variant} no native_length', page_text, chars, r, pixel_rects, None)
                redacted += '[ĐÃ XÓA' in audit.build_review_markdown(page_text, chars, everything, extra, native_length)
        self.assertGreaterEqual(len(self.pages), 18)
        self.assertGreater(redacted, 5, 'some pages must actually redact something or the test says little')

    def test_audit_markdown_identical_on_awkward_boxes(self):
        rng = random.Random(7)
        kinds = ('PATIENT_NAME', 'IMAGE_REVIEW', 'SIGNATURE_IMAGE', 'WATERMARK_TEXT', 'PHONE', 'WIDGET_REVIEW')
        hits = 0
        for case in range(300):
            chars = _awkward_chars(rng, 90, lines=3)
            if rng.random() < 0.3:
                chars += [(len(chars), 0, tuple(INF), 'Z'), (len(chars) + 1, 0, [1, 1, 1, 9], 'Y')]
            page_text = ''.join(c[3] for c in chars)

            def rect():
                x0, y0 = rng.uniform(0, 300), rng.uniform(0, 60)
                r = rng.choice(
                    (
                        [x0, y0, x0 + rng.uniform(1, 90), y0 + rng.uniform(1, 25)],
                        [x0, y0, x0, y0 + 10],
                        [x0, y0, x0 - 5, y0 + 9],
                        INF,
                        [int(x0), int(y0), int(x0) + 50, int(y0) + 14],
                    )
                )
                return [
                    round(v, rng.choice((0, 1, 3))) if isinstance(v, float) and rng.random() < 0.3 else v for v in r
                ]

            review = {
                'manual_rects': [rect() for _ in range(rng.randrange(0, 3))],
                'proposals': [
                    {
                        'kind': rng.choice(kinds),
                        'selected': rng.random() < 0.8,
                        'text': rng.choice(('a', 'ab', 'x', 'cd', '')),
                        'rects': [rect() for _ in range(rng.randrange(0, 4))],
                        'text_spans': [[0, 5], [10, 20]],
                    }
                    for _ in range(rng.randrange(1, 6))
                ],
            }
            pixel_rects = None if rng.random() < 0.5 else [rect() for _ in range(rng.randrange(0, 4))]
            native_length = rng.choice((None, 0, 20, 60))
            expected = _build_review_markdown_reference(page_text, chars, review, pixel_rects, native_length)
            hits += '[ĐÃ XÓA' in expected
            self.assertEqual(
                audit.build_review_markdown(page_text, chars, review, pixel_rects, native_length), expected, case
            )
        self.assertGreater(hits, 100)


if __name__ == '__main__':
    unittest.main()
