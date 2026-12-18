"""Barcodes, vector QR codes and boxed date-of-birth, insurance and age fields."""

import re

import fitz

from hmu.detect.recognizers import _FIELD_BOUNDARY
from hmu.pdf.text import span_rects


def barcode_rects(page, drawings=None):
    rows = []
    for d in page.get_drawings() if drawings is None else drawings:
        if d.get('fill') is None:
            continue
        # Bars often share one path, whose own box is far too wide: judge each rect of it. Wide bars (Code 128) count too.
        for r in [fitz.Rect(it[1]) for it in d.get('items', ()) if it[0] == 're'] or [fitz.Rect(d['rect'])]:
            if r.height < 10 or r.width >= max(5, r.height / 4):
                continue
            # One row = bars of about one height on one band (not a bar chart's); rounding y would split float jitter (70.49 / 70.51).
            for row in rows:
                if min(r.y1, row[0].y1) - max(r.y0, row[0].y0) >= 0.7 * max(r.height, row[0].height):
                    row.append(r)
                    break
            else:
                rows.append([r])
    out = []
    for rs in rows:
        rs = sorted(rs, key=lambda r: r.x0)
        clusters = []
        for r in rs:
            if not clusters or r.x0 - clusters[-1][-1].x1 > 8:
                clusters.append([r])
            else:
                clusters[-1].append(r)
        for group in clusters:
            if len(group) >= 15:
                rect = fitz.Rect(group[0])
                for r in group[1:]:
                    rect |= r
                out.append([round(v, 3) for v in ((rect + (-1, -1, 1, 1)) * page.rotation_matrix)])
    return out


def vector_qr_rects(page, drawings=None):
    squares = []
    for drawing in page.get_drawings() if drawings is None else drawings:
        # Outlined glyphs can have square bounds; curved letter paths are not QR modules.
        if any(item[0] == 'c' for item in drawing.get('items', ())):
            continue
        fill = drawing.get('fill')
        if not fill or max(fill) >= 0.4:
            continue
        r = tuple(drawing['rect'])
        width = r[2] - r[0]
        height = r[3] - r[1]
        if 1 <= width <= 8 and 1 <= height <= 8 and abs(width - height) < 0.3:
            squares.append(r)
    groups = []
    while squares:
        cluster = [squares.pop()]
        bounds = cluster[0]
        changed = True
        while changed:
            changed = False
            remaining = []
            for r in squares:
                pad = max(r[2] - r[0], r[3] - r[1]) * 2.1
                if (
                    bounds[0] - pad < r[2]
                    and r[0] < bounds[2] + pad
                    and bounds[1] - pad < r[3]
                    and r[1] < bounds[3] + pad
                ):
                    cluster.append(r)
                    bounds = (min(bounds[0], r[0]), min(bounds[1], r[1]), max(bounds[2], r[2]), max(bounds[3], r[3]))
                    changed = True
                else:
                    remaining.append(r)
            squares = remaining
        if len(cluster) >= 80 and 0.75 < (bounds[2] - bounds[0]) / (bounds[3] - bounds[1]) < 1.35:
            groups.append([round(v, 3) for v in (fitz.Rect(bounds) * page.rotation_matrix)])
    return groups


def boxed_dob_and_bhyt_proposals(page, chars, text, start_idx=0):
    """Detect 8-box split DOB (1|5|1|0|1|9|5|8) and scanned DOB box strips while strictly protecting Age boxes."""
    proposals = []
    # Find Age column x0 on cover pages ("Tuổi" / "Tuôi" / "Tubi" / "Tuöi")
    age_x0 = min(page.rect.width * 0.85, 515.0)
    age_labels = []
    for m_age in re.finditer(r'(?i)\b(?:tu[oôơöổ]i|tubi|tudi)\b', text):
        rs = span_rects(chars, m_age.start(), m_age.end())
        age_labels.extend(rs)
        if rs and rs[0][0] > page.rect.width * 0.65 and rs[0][1] < 220:
            age_x0 = min(age_x0, rs[0][0] - 4.0)

    # Search for "2. Sinh ngày" / "2. Ngày sinh" / OCR "2.Sinh ngäy" in top administrative section
    for m_dob in re.finditer(r'(?i)(?:2\s*[.,_]?\s*)?(?:sinh\s*ng[aàäå]y|ng[aàäå]y\s*sinh|2\s+sinh)\s*[:.]?', text):
        rs = span_rects(chars, m_dob.start(), m_dob.end())
        if not rs:
            continue
        lbl = rs[0]
        if lbl[1] > 260:
            continue
        row_y0, row_y1 = lbl[1] - 4.0, lbl[3] + 5.0
        row_age_x0 = min(
            [age_x0] + [r[0] - 4.0 for r in age_labels if r[0] > lbl[2] and lbl[1] - 30 <= r[3] and r[1] <= row_y1]
        )
        # Collect any digit characters on the same horizontal row between label end and row_age_x0
        digit_rects = []
        digit_chars = []
        for offset, line_id, bbox, ch in chars:
            if ch.isdigit() and bbox[0] >= lbl[2] - 2.0 and bbox[2] <= row_age_x0 - 4.0:
                yc = 0.5 * (bbox[1] + bbox[3])
                if row_y0 <= yc <= row_y1:
                    digit_rects.append(fitz.Rect(bbox))
                    digit_chars.append(ch)
        if len(digit_rects) >= 4:
            union = digit_rects[0]
            for dr in digit_rects[1:]:
                union |= dr
            union.x1 = min(union.x1, row_age_x0 - 5.0)
            proposals.append(
                {
                    'id': f'p-dob-box-{start_idx + len(proposals)}',
                    'kind': 'DATE_OF_BIRTH',
                    'text': ''.join(digit_chars),
                    'rule': 'v20_boxed_dob_preserve_age',
                    'rects': [[round(v, 3) for v in union]],
                    'selected': True,
                    'clinical_overlap': False,
                }
            )
        elif lbl[2] + 25.0 < row_age_x0 - 10.0:
            # Scanned cover sheet where OCR saw "2. Sinh ngày" and "Tuổi" but skipped grid box digits
            box_rect = [
                round(lbl[2] + 3.0, 3),
                round(lbl[1] - 3.0, 3),
                round(row_age_x0 - 8.0, 3),
                round(lbl[3] + 4.0, 3),
            ]
            proposals.append(
                {
                    'id': f'p-dob-scanbox-{start_idx + len(proposals)}',
                    'kind': 'DATE_OF_BIRTH',
                    'text': 'Ô ngày tháng năm sinh (bảo vệ cột Tuổi)',
                    'rule': 'v20_scanned_dob_box_strip',
                    'rects': [box_rect],
                    'selected': True,
                    'clinical_overlap': False,
                }
            )

    # Also check "Số thẻ BHYT" on cover sheet (row y < 310) to cover split BHYT boxes on that row
    for m_bh in re.finditer(
        r'(?i)(?:\b202\d\s+(?:s[oố6]\s*)?th[eéẻ]\b(?:\s*BHYT)?|(?:s[oố6]\s*th[eéẻ]\s*|th[eéẻ]\s*)?BHYT(?![^\n]{0,15}gi[aáå]\s*(?:tr[iị]|d[eếé]n))(?!\s*ch[iìỉ]\s*tr))',
        text,
    ):  # 'BHYT chi trả' = fee table column title
        rs = span_rects(chars, max(m_bh.start(), m_bh.end() - 6), m_bh.end())
        if not rs:
            continue
        lbl = rs[-1]
        if 145 <= lbl[1] <= 310 and lbl[0] >= 250 and lbl[2] + 30 < page.rect.width - 35:
            stops = [
                r[0] - 1.0
                for m in _FIELD_BOUNDARY.finditer(text, m_bh.end())
                for r in span_rects(chars, m.end(), min(len(text), m.end() + 18))
                if r[0] > lbl[2] and r[1] < lbl[3] + 5 and r[3] > lbl[1] - 4
            ]
            end_x = min([page.rect.width - 36.0] + stops)
            if end_x <= lbl[2] + 3.0:
                continue
            bh_rect = [round(lbl[2] + 3.0, 3), round(lbl[1] - 4.0, 3), round(end_x, 3), round(lbl[3] + 5.0, 3)]
            proposals.append(
                {
                    'id': f'p-bhyt-box-{start_idx + len(proposals)}',
                    'kind': 'HEALTH_INSURANCE_ID',
                    'text': 'Ô số thẻ BHYT (5-6 ô)',
                    'rule': 'v20_boxed_bhyt_strip',
                    'rects': [bh_rect],
                    'selected': True,
                    'clinical_overlap': False,
                }
            )
    return proposals, age_x0


def boxed_age_proposals(page, chars, text):
    out = []
    for m in re.finditer(r'(?i)\b(?:tu[oôơöổ]i|tubi|tudi)\b', text):
        rs = span_rects(chars, m.start(), m.end())
        if not rs:
            continue
        label = fitz.Rect(rs[0])
        band = fitz.Rect(
            max(0, label.x0 - 6),
            label.y1 + 1,
            min(page.rect.width, label.x1 + 30),
            min(page.rect.height, label.y1 + 34),
        )
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=band, colorspace=fitz.csGRAY, alpha=False)
        w, h = pix.width, pix.height
        grid = pix.samples.translate(bytes(1 if i < 240 else 0 for i in range(256)))
        rows = [y for y in range(h) if sum(grid[y * w : (y + 1) * w]) > w * 0.5]
        if not rows:
            continue
        top = rows[0]
        bottom = next((y for y in rows if y - top >= 16), None)
        if bottom is None or top > 24:
            continue
        vertical = [
            x for x in range(w) if sum(grid[y * w + x] for y in range(top + 3, bottom - 2)) > (bottom - top - 5) * 0.85
        ]
        edges = []
        for x in vertical:
            if not edges or x - edges[-1][-1] > 2:
                edges.append([x])
            else:
                edges[-1].append(x)
        columns = [(g[0] + g[-1]) / 2 for g in edges]
        if not 2 <= len(columns) <= 4:
            continue
        for left, right in zip(columns, columns[1:]):
            if not 12 <= right - left <= 50:
                continue
            rect = [
                (left + 3) / 2 + band.x0,
                (top + 3) / 2 + band.y0,
                (right - 3) / 2 + band.x0,
                (bottom - 3) / 2 + band.y0,
            ]
            out.append(
                dict(
                    id=f'agebox{len(out)}',
                    kind='PATIENT_AGE',
                    text='Giá trị tuổi trong ô; OCR không đọc được',
                    rule='labelled_age_grid',
                    provenance='age_anchor_and_raster_grid',
                    rects=[rect],
                    selected=True,
                    clinical_overlap=False,
                )
            )
    return out
