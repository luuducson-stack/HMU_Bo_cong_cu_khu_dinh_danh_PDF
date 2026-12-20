"""Page text with per-character geometry: native PyMuPDF text, OCR merge and offset-to-rectangle lookup."""

import re
import struct
import weakref
from bisect import bisect_left

import fitz

# What each page OBJECT has already extracted. Keyed by the object, never by page number: doc[i] twice is two objects
# (a miss, still correct) and two documents never share an entry. Only for read-only detection: a page whose streams
# are edited (watermark.py, redact.py, export.py) must be read directly, or it would get the text from before the edit.
# The one exception is the page prepare reads after its watermark proof: the proof puts back every stream it empties
# (in a finally), and only for that reason does a cached read from before the proof still describe the page.
_PAGE_MEMO = weakref.WeakKeyDictionary()
# get_text('words'), get_text('dict', no images) and get_text('text') all use these flags, so one TextPage serves them.
_TEXT_FLAGS = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES


def _memo(page, key, build):
    entries = _PAGE_MEMO.setdefault(page, {})
    if key not in entries:
        entries[key] = build()
    return entries[key]


def _textpage(page):
    return _memo(page, 'textpage', lambda: page.get_textpage(flags=_TEXT_FLAGS))


def page_words(page):
    """page.get_text('words'), extracted once per page object. Callers must not change the result.

    A page-like view (page_rules.PageView) is not a fitz.Page and answers for itself.
    """
    if not isinstance(page, fitz.Page):
        return page.get_text('words')
    return _memo(page, 'words', lambda: page.get_text('words', textpage=_textpage(page)))


def page_dict(page):
    """page.get_text('dict', flags=TEXTFLAGS_DICT without images), extracted once per page object. Read-only.

    prepare reads it to find the rotated watermark text of a page before proving that page.
    """
    return _memo(page, 'dict', lambda: page.get_text('dict', flags=_TEXT_FLAGS, textpage=_textpage(page)))


def page_image_info(page):
    """page.get_image_info(), extracted once per page object (it builds a TextPage each call). Read-only."""
    if not isinstance(page, fitz.Page):
        return page.get_image_info()
    return _memo(page, 'image_info', page.get_image_info)


def char_map(page):
    text = ''
    chars = []
    line_id = 0
    rotation_matrix = page.rotation_matrix if page.rotation else None
    textpage = page.get_textpage(flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
    for block in textpage.extractRAWDICT()['blocks']:
        for line in block.get('lines', []):
            for span in line['spans']:
                for c in span['chars']:
                    chars.append(
                        (
                            len(text),
                            line_id,
                            tuple(fitz.Rect(c['bbox']) * rotation_matrix) if rotation_matrix is not None else c['bbox'],
                            c['c'],
                        )
                    )
                    text += c['c']
            text += '\n'
            line_id += 1
    if text != textpage.extractText(sort=False):
        raise ValueError('Text-to-geometry mismatch; page needs alternate extraction')
    return text, chars


# MuPDF keeps the corners of a rectangle as float32.
_FLOAT32 = struct.Struct('4f')
# Past this size (or NaN, inf) the Rect code below decides: fitz has its own infinite-rectangle rules and overflows.
_LIMIT = 1e9


def _union(a, b):
    """`fitz.Rect(a) | fitz.Rect(b)` on (x0, y0, x1, y1) tuples of finite numbers below _LIMIT."""
    if b[0] >= b[2] or b[1] >= b[3]:  # an empty rectangle adds nothing to the union
        return a
    if a[0] >= a[2] or a[1] >= a[3]:  # and is replaced by the one that is added, as it is (still float64)
        return b
    # Only a real union goes through MuPDF, which rounds its result to float32. min and max commute with that rounding.
    return _FLOAT32.unpack(_FLOAT32.pack(min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])))


def span_rects(chars, a, b):
    by_line = {}
    lo = bisect_left(chars, a, key=lambda x: x[0])
    hi = bisect_left(chars, b, key=lambda x: x[0])
    for offset, line, bbox, c in chars[lo:hi]:
        if a <= offset < b and not c.isspace():
            x0, y0, x1, y1 = bbox
            if not (
                -_LIMIT < x0 < _LIMIT and -_LIMIT < y0 < _LIMIT and -_LIMIT < x1 < _LIMIT and -_LIMIT < y1 < _LIMIT
            ):
                return _span_rects_rect(chars, a, b)
            group = by_line.get(line)
            if group is None:
                by_line[line] = [(x0, y0, x1, y1)]
            elif x0 - group[-1][2] <= max(12, y1 - y0):
                group[-1] = _union(group[-1], (x0, y0, x1, y1))
            else:
                group.append((x0, y0, x1, y1))
    return [[round(float(v), 3) for v in r] for group in by_line.values() for r in group]


def _span_rects_rect(chars, a, b):
    """span_rects on fitz.Rect, for the boxes the float code leaves out."""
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


def combine_page_maps(native_map, ocr_map):
    nt, nc = native_map
    ot, oc = ocr_map
    if not nt.strip():
        return ot, oc
    native_words = []
    for m in re.finditer(r'\S+', nt):
        rs = span_rects(nc, m.start(), m.end())
        if rs:
            native_words.append((m.group().casefold(), fitz.Rect(rs[0])))
    skip = set()
    for m in re.finditer(r'\S+', ot):
        rs = span_rects(oc, m.start(), m.end())
        if rs:
            r = fitz.Rect(rs[0])
            if any(
                w == m.group().casefold() and (r & nr).get_area() > 0.7 * min(r.get_area(), nr.get_area())
                for w, nr in native_words
            ):
                skip.update(range(m.start(), m.end()))
    text = nt + '\n'
    chars = list(nc)
    line_base = max((c[1] for c in nc), default=0) + 1
    for offset, line, bbox, ch in oc:
        if offset not in skip:
            chars.append((len(text), line + line_base, bbox, ch))
            text += ch
    return text, chars
