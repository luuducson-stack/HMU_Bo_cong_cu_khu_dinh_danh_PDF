"""Page text with per-character geometry: native PyMuPDF text, OCR merge and offset-to-rectangle lookup."""

import re
from bisect import bisect_left

import fitz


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


def span_rects(chars, a, b):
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
