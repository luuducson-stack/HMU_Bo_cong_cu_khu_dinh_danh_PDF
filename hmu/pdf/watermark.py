"""Find and remove isolated watermark streams and locate rotated watermark text."""

import fitz
from pypdf.generic import ContentStream, DecodedStreamObject

from hmu.detect.recognizers import WATERMARK_RE


def remove_isolated_watermarks(doc):
    """Preparation never destroys content before review."""
    return []


def _non_watermark_state(page):
    lines = []
    for block in page.get_text('dict', flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
        for line in block.get('lines', []):
            if WATERMARK_RE.fullmatch(''.join(x['text'] for x in line['spans']).strip()):
                continue
            lines.append([(x['text'], x['bbox'], x['font'], x['size'], x['color']) for x in line['spans']])
    # Removing a text paint shifts sequence/block indices without changing appearance.
    drawings = [{k: v for k, v in item.items() if k != 'seqno'} for item in page.get_drawings()]
    images = [{k: v for k, v in item.items() if k != 'number'} for item in page.get_image_info()]
    return lines, drawings, images


def _watermark_proof(page):
    """Prove isolated text removal; compare semantic appearance, not sequence indices."""
    result = {}
    doc = page.parent
    marks_before = rotated_watermark_rects(page)
    if not marks_before:
        return result
    before = _non_watermark_state(page)
    text_before = page.get_text()
    for xref in page.get_contents():
        raw = doc.xref_stream(xref)
        # A decoded text-paint stream must contain a BT operator.
        if not raw or b'BT' not in raw:
            continue
        stream = DecodedStreamObject()
        stream.set_data(raw)
        try:
            operations = ContentStream(stream, None).operations
            allowed = {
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
            if any(op not in allowed for _, op in operations):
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
            marks_after = rotated_watermark_rects(page)
            removed = [r for t, r in marks_before if (t, r) not in marks_after]
            if not removed:
                continue
            if text_before != page.get_text() and before == _non_watermark_state(page):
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


def rotated_watermark_rects(page):
    """Detect rotated watermark spans (e.g. Hồ Thị Minh Châu_20260803161916) directly from page dict."""
    out = []
    for b in page.get_text('dict', flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
        for line in b.get('lines', []):
            if abs(line['dir'][1]) > 0.1:
                txt = ''.join(s['text'] for s in line['spans']).strip()
                if WATERMARK_RE.fullmatch(txt):
                    out.append((txt, [round(v, 3) for v in (fitz.Rect(line['bbox']) * page.rotation_matrix)]))
    return out
