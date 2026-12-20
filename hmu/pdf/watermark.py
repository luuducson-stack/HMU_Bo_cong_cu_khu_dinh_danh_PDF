"""Find and remove isolated watermark streams and locate rotated watermark text."""

import fitz
from pypdf.generic import ContentStream, DecodedStreamObject

from hmu.detect.recognizers import WATERMARK_RE

# get_text('dict') without images and get_text() extract with these flags, so one TextPage serves both.
_FLAGS = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
# The operators of a stream that is only text paint, scoped in q ... Q.
_TEXT_PAINT_OPERATORS = {
    b'q',
    b'Q',
    b'cm',
    b'BT',
    b'ET',
    b'Tm',
    b'Tf',
    b'TL',
    b'Td',
    b'TD',
    b'Tj',
    b'TJ',
    b"'",
    b'"',
    b'Tc',
    b'Tw',
    b'Tz',
    b'Ts',
    b'Tr',
    b'rg',
    b'RG',
    b'g',
    b'G',
    b'k',
    b'K',
    b'gs',
}
# Without one of these a stream paints no glyph, so emptying it cannot change anything the proof compares.
_TEXT_SHOWING = (b'Tj', b'TJ', b"'", b'"')


def remove_isolated_watermarks(doc):
    """Preparation never destroys content before review."""
    return []


def _non_watermark_state(page, tree=None):
    """What the page shows besides watermarks; `tree` is page.get_text('dict', flags=_FLAGS) if already extracted."""
    lines = []
    if tree is None:
        tree = page.get_text('dict', flags=_FLAGS)
    for block in tree['blocks']:
        for line in block.get('lines', []):
            if WATERMARK_RE.fullmatch(''.join(x['text'] for x in line['spans']).strip()):
                continue
            lines.append([(x['text'], x['bbox'], x['font'], x['size'], x['color']) for x in line['spans']])
    # Removing a text paint shifts sequence/block indices without changing appearance.
    drawings = [{k: v for k, v in item.items() if k != 'seqno'} for item in page.get_drawings()]
    images = [{k: v for k, v in item.items() if k != 'number'} for item in page.get_image_info()]
    return lines, drawings, images


def _watermark_proof(page):
    """Prove isolated text removal; compare semantic appearance, not sequence indices.

    The page is read through MuPDF directly, never through the cache of hmu.pdf.text: its streams are emptied one at a
    time here (each is put back before the next, and all are back when this returns). Each step extracts the page once.
    """
    result = {}
    doc = page.parent
    textpage = page.get_textpage(flags=_FLAGS)
    tree = page.get_text('dict', flags=_FLAGS, textpage=textpage)
    marks_before = rotated_watermark_rects(page, tree)
    if not marks_before:
        return result
    before = _non_watermark_state(page, tree)
    text_before = page.get_text(textpage=textpage)
    for xref in page.get_contents():
        raw = doc.xref_stream(xref)
        # A decoded text-paint stream must contain a BT operator and show text.
        if not raw or b'BT' not in raw or not any(op in raw for op in _TEXT_SHOWING):
            continue
        stream = DecodedStreamObject()
        stream.set_data(raw)
        try:
            operations = ContentStream(stream, None).operations
            if any(op not in _TEXT_PAINT_OPERATORS for _, op in operations):
                continue
            if not operations or operations[0][1] != b'q' or operations[-1][1] != b'Q':
                continue
            balance = 0
            unscoped = False
            for _, op in operations:
                if op == b'q':
                    balance += 1
                elif op == b'Q':
                    balance -= 1
                elif balance == 0:
                    unscoped = True
                if balance < 0:
                    unscoped = True
                    break
            if balance or unscoped:
                continue
            doc.update_stream(xref, b'')
            textpage = page.get_textpage(flags=_FLAGS)
            tree = page.get_text('dict', flags=_FLAGS, textpage=textpage)
            marks_after = rotated_watermark_rects(page, tree)
            removed = [r for t, r in marks_before if (t, r) not in marks_after]
            if not removed:
                continue
            if text_before != page.get_text(textpage=textpage) and before == _non_watermark_state(page, tree):
                result[xref] = removed
        finally:
            doc.update_stream(xref, raw)
    return result


def _watermark_xrefs(proof, target_rect=None):
    return [
        xref
        for xref, rects in proof.items()
        if target_rect is None or any(max(abs(a - b) for a, b in zip(r, target_rect)) < 0.5 for r in rects)
    ]


def watermark_streams(page, target_rect=None):
    return _watermark_xrefs(_watermark_proof(page), target_rect)


def rotated_watermark_rects(page, tree=None):
    """Detect rotated watermark spans (e.g. Hồ Thị Minh Châu_20260803161916) directly from page dict.

    `tree` is page.get_text('dict', flags=_FLAGS) if the caller has it already.
    """
    out = []
    if tree is None:
        tree = page.get_text('dict', flags=_FLAGS)
    for b in tree['blocks']:
        for line in b.get('lines', []):
            if abs(line['dir'][1]) > 0.1:
                txt = ''.join(s['text'] for s in line['spans']).strip()
                if WATERMARK_RE.fullmatch(txt):
                    out.append((txt, [round(v, 3) for v in (fitz.Rect(line['bbox']) * page.rotation_matrix)]))
    return out
