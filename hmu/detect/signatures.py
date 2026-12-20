"""Signature, staff-signature column and image proposals for native and scanned pages."""

import re
from functools import cache, partial

import fitz

from hmu.detect.names import name_geometry_valid
from hmu.detect.recognizers import (
    _build_folded_index,
    _NAME_START,
    _SIG_HEADING,
    _strip_accents,
    _valid,
    protected_hits,
    SURNAMES,
)
from hmu.pdf.text import page_image_info, span_rects


def signature_heading_confirms(finding, text, chars):
    if finding.entity_type not in {'HEALTHCARE_STAFF_NAME', 'PERSON_NAME_UNCLASSIFIED', 'PERSON_NAME'}:
        return False
    minimum = 2 if any(tag in finding.rule for tag in (':confirmed_case_short', ':confirmed_grid_short')) else 3
    known = any(tag in finding.rule for tag in (':confirmed_case_short', ':confirmed_case_full'))
    if (
        len(finding.text.split()) < minimum
        or (not known and not _valid('HEALTHCARE_STAFF_NAME', finding.text))
        or not name_geometry_valid(finding, chars)
    ):
        return False
    boxes = span_rects(chars, finding.start, finding.end)
    name = fitz.Rect(boxes[0])
    for box in boxes[1:]:
        name |= fitz.Rect(box)
    flat, indices = _build_folded_index(text)
    pattern = r'nguoi\s*du[yv]et\s*ket\s*qua|b[ai]c\s*(?:s[iyj]\s*)?chi\s*dinh|truong\s*khoa|giam\s*doc|thu\s*truong\s*(?:don\s*vi|co\s*quan)|b[ai]c\s*s[iyjs]?[\W_]*\s*(?:dieu|dibu)\s*tri|b[ai]c\s*(?:s[iyjs]?[\W_]*\s*)?chuyen\s*khoa|b[ai]c\s*s[iyj]\s*doc|b[ai]c\s*s[iyj]\s*kiem\s*tra|nguoi\s*thu\b|nguoi\s*lay\s*mau|nguoi\s*nhan\s*mau|nguoi\s*thuc\s*hien'
    for match in re.finditer(pattern, flat):
        rs = span_rects(chars, indices[match.start()], indices[match.end() - 1] + 1)
        if not rs:
            continue
        ordered = sorted((fitz.Rect(r) for r in rs), key=lambda r: r.x0)
        if max(r.y0 for r in ordered) - min(r.y0 for r in ordered) > max(r.height for r in ordered):
            continue
        if any(b.x0 - a.x1 > 3 * max(a.height, b.height) for a, b in zip(ordered, ordered[1:])):
            continue
        header = fitz.Rect(ordered[0])
        for r in ordered[1:]:
            header |= r
        if 0 <= name.y0 - header.y1 <= 90 and abs((name.x0 + name.x1 - header.x0 - header.x1) / 2) <= max(
            80, header.width
        ):
            return True
    return False


def footer_signature_fields(text, chars, page_rect, pn, *, image_rects=(), native_images=()):
    flat, indices = _build_folded_index(text)
    out = []
    roles = r'nguoi\s*lap\s*bang\s*ke|ke\s*to[aor]n\s*vien\s*phi|xac[^\n]{0,20}cua\s*nguoi(?:\s*benh)?'
    headers = [
        fitz.Rect(r)
        for m in re.finditer(roles, flat)
        for r in span_rects(chars, indices[m.start()], indices[m.end() - 1] + 1)
        if r[1] > page_rect.height * 0.4
    ]
    words = [(m.group(), r) for m in re.finditer(r'\S+', text) for r in span_rects(chars, m.start(), m.end())]
    for header in headers:
        center = (header.x0 + header.x1) / 2
        instructions = [
            fitz.Rect(r)
            for m in re.finditer(r'ghi\s*ro\s*h[eop]\s*ten', flat)
            for r in span_rects(chars, indices[m.start()], indices[m.end() - 1] + 1)
            if 0 <= r[1] - header.y1 < 25 and abs((r[0] + r[2]) / 2 - center) < 90
        ]
        if not instructions:
            continue
        top = max(r.y1 for r in instructions) + 4
        left = max(page_rect.x0, center - 105)
        right = min(page_rect.x1, center + 105)
        rows = []
        for value, r in sorted(words, key=lambda w: w[1][1]):
            if not (left <= r[0] and r[2] <= right and top + 5 <= r[1] <= top + 90):
                continue
            for row in rows:
                if abs((r[1] + r[3] - row[0][1][1] - row[0][1][3]) / 2) < 3:
                    row.append((value, r))
                    break
            else:
                rows.append([(value, r)])
        groups = []
        for row in rows:
            row.sort(key=lambda w: w[1][0])
            group = []
            for word in row:
                if group and word[1][0] - group[-1][1][2] > 3 * max(
                    word[1][3] - word[1][1], group[-1][1][3] - group[-1][1][1]
                ):
                    groups.append(group)
                    group = []
                group.append(word)
            if group:
                groups.append(group)
        for row in groups:
            if _strip_accents(row[0][0].lower()).rstrip(':') in {'chau', 'con'}:
                row = row[1:]
            if not 2 <= len(row) <= 6:
                continue
            value = ' '.join(w for w, _ in row)
            clean = re.sub(r'[•!*?]', '', value)
            if (
                any(ch.isdigit() for ch in value)
                or sum(w[0].isupper() for w, _ in row) < len(row) - 1
                or not _valid('PERSON_NAME', clean)
                or protected_hits(clean)
            ):
                continue
            name = fitz.Rect(row[0][1])
            for _, r in row[1:]:
                name |= fitz.Rect(r)
            name = (name + (-1, -1, 1, 1)) & page_rect
            if any(name.intersects(fitz.Rect(r)) for r in image_rects):
                continue
            out.append(
                dict(
                    id=f'p{pn}-footer{len(out)}',
                    kind='PERSON_NAME',
                    selected=True,
                    clinical_overlap=False,
                    text=value,
                    rects=[list(name)],
                    rule='explicit_footer_role_instruction_name',
                    provenance='bounded_signature_form_field',
                )
            )
            zone = fitz.Rect(left, top, right, name.y0 + 0.5)
            if (
                zone.height >= 10
                and not any(fitz.Rect(r).intersects(zone) for _, r in words)
                and not any(zone.intersects(fitz.Rect(r)) for r in image_rects)
            ):
                signatures = [
                    list(r)
                    for r in native_images
                    if left <= r[0]
                    and r[2] <= right
                    and top - 4 <= r[1] < name.y0
                    and r[3] <= name.y1 + 2
                    and r[3] - r[1] < 100
                ]
                out.append(
                    dict(
                        id=f'p{pn}-footer{len(out)}',
                        kind='SIGNATURE_IMAGE',
                        selected=True,
                        clinical_overlap=False,
                        text='Vùng ký trong trường họ tên cuối biểu mẫu',
                        rects=signatures or [list(zone)],
                        provenance='bounded_signature_form_field',
                    )
                )
            break
    return out


def scanned_signature_proposals(page, text, chars, proposals, pn, clinical_bands=()):
    flat, indices = _build_folded_index(text)
    headers = []
    pattern = (
        r'b[ai]c\s*(?:s[iyjs]?[\W_]*\s*)?(?:(?:dieu|dibu)\s*tri|lam\s*benh\s*[ai]n)|nguoi\s*(?:giao|nhan)\s*ho\s*s[oc]'
    )
    for m in re.finditer(pattern, flat):
        a, b = indices[m.start()], indices[m.end() - 1] + 1
        boxes = span_rects(chars, a, b)
        if not boxes:
            continue
        header = fitz.Rect(boxes[0])
        for r in boxes[1:]:
            header |= fitz.Rect(r)
        if header.y0 > page.rect.height * 0.55:
            headers.append((header, a, b, max((r[1] + r[3]) / 2 for r in boxes)))
    out = []
    for q in proposals:
        if not q['selected'] or q['kind'] not in {'HEALTHCARE_STAFF_NAME', 'PERSON_NAME', 'RELATIVE_NAME'}:
            continue
        for values in q['rects']:
            name = fitz.Rect(values)
            candidates = [
                h
                for h in headers
                if 20 <= name.y0 - h[0].y1 <= 160 and abs((h[0].x0 + h[0].x1 - name.x0 - name.x1) / 2) < 80
            ]
            if not candidates:
                continue
            header, ha, hb, last_line_mid = max(candidates, key=lambda h: h[0].y1)
            center = (name.x0 + name.x1) / 2
            clip = fitz.Rect(
                max(0, min(header.x0, center - 75)),
                header.y0,
                min(page.rect.x1, max(header.x1, center + 75)),
                min(page.rect.y1, header.y1 + 20),
            )
            pix = page.get_pixmap(dpi=200, clip=clip, colorspace=fitz.csGRAY, alpha=False)
            samples = pix.samples
            top = header.y1 + 6
            blank = 0
            gap_end = None
            for y in range(max(0, int(last_line_mid * 200 / 72) - pix.y), pix.height):
                blank = (
                    blank + 1 if sum(v < 220 for v in samples[y * pix.stride : y * pix.stride + pix.width]) < 3 else 0
                )
                if blank >= 3:
                    gap_end = y + 1
                    break
            # Preserve the label margin unless a sustained signature stroke starts inside it.
            run = None
            missing = 0
            for y in range(gap_end if gap_end is not None else pix.height, pix.height):
                if sum(v < 220 for v in samples[y * pix.stride : y * pix.stride + pix.width]) >= 3:
                    if run is None:
                        run = y
                    missing = 0
                    if y - run >= 7 * 200 / 72 and (pix.y + run) * 72 / 200 < top:
                        top = max((pix.y + gap_end) * 72 / 200, (pix.y + run) * 72 / 200 - 0.75)
                        break
                else:
                    missing += 1
                    if missing >= 3:
                        run = None
            zone = fitz.Rect(max(0, center - 75), top, min(page.rect.width, center + 75), name.y0 - 2)
            for label in re.finditer(r'(?im)[^\n]*(?:ghi|ng[aàåä]y)[^\n]*', text):
                for box in span_rects(chars, label.start(), label.end()):
                    if fitz.Rect(box).intersects(zone):
                        zone.y0 = max(zone.y0, box[3] + 2)
            if zone.height < 10 or any(zone.y0 < bottom and zone.y1 > top for top, bottom in clinical_bands):
                continue
            if any(
                fitz.Rect(r).intersects(zone)
                for word in re.finditer(r'\S+', text)
                if not ha <= word.start() < hb
                for r in span_rects(chars, word.start(), word.end())
            ):
                continue
            out.append(
                dict(
                    id=f'p{pn}-scanrole{len(out)}',
                    kind='SIGNATURE_IMAGE',
                    text='Vùng ký giữa chức danh và họ tên đã xác nhận',
                    rects=[[round(v, 3) for v in zone]],
                    selected=True,
                    clinical_overlap=False,
                    provenance='bounded_role_name_signature',
                )
            )
    return out


def signature_table_columns(text, chars, page_rect):
    folded = _strip_accents(text.lower())
    if not re.search(r'theo\s*doi', folded) or not re.search(r'cham\s*s[oa]c', folded):
        return []
    headers = list(re.finditer(r'(?i)\bk[yýsi5eéê]\s*t[eêéo]n\b', text))
    result = []
    for header in headers:
        boxes = span_rects(chars, header.start(), header.end())
        if len(boxes) != 1:
            continue
        box = fitz.Rect(boxes[0])
        if box.x0 < page_rect.width * 0.65:
            continue
        neighbours = [
            bb[2] for _, _, bb, ch in chars if ch.strip() and bb[2] < box.x0 - 4 and bb[1] < box.y1 and bb[3] > box.y0
        ]
        if not neighbours:
            continue
        left = (max(neighbours) + box.x0) / 2
        result.append((left, box.y1))
    return result


def signature_column_proposals(text, chars, page_rect, *, page=None, mask_cells=False):
    """Names inside the explicitly labelled signature column of a care table."""
    from hmu.detect.recognizers import _ocr_word_regex

    result = []
    columns = (
        [(left, page_rect.x1, top, page_rect.y1) for left, top in signature_table_columns(text, chars, page_rect)]
        if page is None
        else []
    )
    flat, indices = _build_folded_index(text)
    roles = r'\bk[yse]\s*t[eo]n\b'
    if re.search(r'ten\s*dich\s*truy[eo]n', flat):
        roles += r'|di[eob]u\s*du[o&0u•]*ng|b[ai]c\s*si\b'
    headers = [
        fitz.Rect(r)
        for m in re.finditer(roles, flat)
        for r in span_rects(chars, indices[m.start()], indices[m.end() - 1] + 1)
        if r[0] > page_rect.width * 0.6
    ]
    if page is not None and headers:
        pix = page.get_pixmap(dpi=150, colorspace=fitz.csGRAY, alpha=False)
        samples = pix.samples_mv
        stride = pix.stride
        s = 150 / 72
        physical = []
        for header in headers:
            y0 = max(0, int(header.y0 * s))
            y1 = min(pix.height, int((header.y1 + 35) * s))
            walls = []
            for x in range(int(page_rect.width * 0.55 * s), pix.width):
                if y1 - y0 > 30 and sum(samples[y * stride + x] < 190 for y in range(y0, y1)) > 0.8 * (y1 - y0):
                    if not walls or x - walls[-1][-1] > 2:
                        walls.append([x])
                    else:
                        walls[-1].append(x)
            edges = [sum(w) / len(w) / s for w in walls]
            center = (header.x0 + header.x1) / 2
            cell = next(
                ((a, b) for a, b in zip(edges, edges[1:]) if a < center < b and 30 < b - a < page_rect.width * 0.4),
                None,
            )
            if cell is None:
                continue
            left, right = cell
            x0 = int((left + 2) * s)
            x1 = int((right - 2) * s)
            bottoms = [
                y / s
                for y in range(int(header.y1 * s), min(pix.height, int((header.y1 + 35) * s)))
                if sum(samples[y * stride + x] < 190 for x in range(x0, x1)) > 0.8 * (x1 - x0)
            ]
            if not bottoms:
                continue
            start = int(min(bottoms) * s)
            end = start
            missing = 0
            for y in range(start, pix.height):
                both = all(
                    any(
                        samples[y * stride + x] < 190
                        for x in range(max(0, int(wall * s) - 2), min(pix.width, int(wall * s) + 3))
                    )
                    for wall in (left, right)
                )
                if both:
                    end = y
                    missing = 0
                else:
                    missing += 1
                if missing >= 8:
                    break
            physical.append((left + 0.2, right - 0.2, min(bottoms) + 2, end / s))
        if physical:
            columns = physical
    cell_segments = None
    for left, right, top, bottom in columns:
        blocked = []
        if page is not None:
            protected = [r for _, a, b, _ in protected_hits(text) for r in span_rects(chars, a, b)]
            if mask_cells:
                if cell_segments is None:
                    cell_segments = signature_cell_segments(page)
                # A row rule continues into a neighbouring column; identity ink cannot prove its own border.
                edges = sorted(
                    {
                        round(y, 1)
                        for kind, y, a, b in cell_segments
                        if kind == 'h'
                        and a <= left + 2
                        and b >= right - 2
                        and (a < left - 10 or b > right + 10)
                        and top - 3 <= y <= bottom + 2
                    }
                )
                edges = [y for i, y in enumerate(edges) if not i or y - edges[i - 1] > 2]
                for upper, lower in zip(edges, edges[1:]):
                    cell = fitz.Rect(left + 1.3, upper + 1.5, right - 1.3, lower - 1.5)
                    if cell.height < 5:
                        continue
                    overlap = any(cell.intersects(fitz.Rect(r)) for r in protected)
                    labelled = any(cell.intersects(header) for header in headers)
                    guarded = overlap or labelled
                    if guarded:
                        blocked.append(cell)
                    result.append(
                        dict(
                            kind='HEALTHCARE_STAFF_NAME' if guarded else 'SIGNATURE_REGION',
                            text='Ô định danh có nhãn/nội dung cần giữ: cần duyệt'
                            if guarded
                            else 'Ô họ tên/ký có khung và nhãn định danh',
                            rects=[list(cell)],
                            selected=not guarded,
                            clinical_overlap=guarded,
                            score=0.99,
                            rule=('identity_cell_clinical_review' if overlap else 'identity_cell_label_review')
                            if guarded
                            else 'explicit_identity_column_cell',
                            provenance='identity_header_and_closed_native_cell',
                        )
                    )
            for info in page_image_info(page):
                image = fitz.Rect(info['bbox']) * page.rotation_matrix
                if not (left <= image.x0 and image.x1 <= right and top < image.y0 and image.y1 < bottom):
                    continue
                if any(image.intersects(r) for r in blocked):
                    continue
                if any(image.intersects(fitz.Rect(r)) for r in protected):
                    continue
                if cell_segments is None:
                    cell_segments = signature_cell_segments(page)
                if not image_in_signature_cell(page, image, top - 2, _pix=pix, _segments=cell_segments):
                    continue
                result.append(
                    dict(
                        kind='SIGNATURE_IMAGE',
                        text='Ảnh ký trong cột định danh có khung bảng',
                        rects=[list(image)],
                        selected=True,
                        clinical_overlap=False,
                        score=0.99,
                        rule='explicit_identity_cell_signature_image',
                        provenance='identity_header_and_enclosing_cell',
                    )
                )
        lines = {}
        for c in chars:
            if c[2][0] >= left and c[2][2] <= right and c[2][1] > top + 2 and c[2][3] < bottom:
                lines.setdefault(c[1], []).append(c)
        rows = []
        for values in lines.values():
            values.sort()
            parts = []
            previous = None
            for off, _, _, ch in values:
                if previous is not None and off > previous + 1:
                    parts.append(' ')
                parts.append(ch)
                previous = off
            value = ''.join(parts).strip()
            if value:
                rows.append([value, values])
        rows.sort(key=lambda r: min(c[2][1] for c in r[1]))
        i = 0
        while i < len(rows):
            value, values = rows[i]
            i += 1
            value = _NAME_START.sub('', value).strip()
            tokens = value.split()
            if not tokens:
                continue
            first = _strip_accents(tokens[0].lower())
            if not any(re.fullmatch(_ocr_word_regex(s), first, re.I) for s in SURNAMES):
                continue
            if len(tokens) <= 2 and i < len(rows):
                extra, next_chars = rows[i]
                y1 = max(c[2][3] for c in values)
                height = max(c[2][3] - c[2][1] for c in values)
                if len(extra.split()) <= 2 and 0 <= min(c[2][1] for c in next_chars) - y1 <= 2 * height:
                    value += ' ' + extra
                    values += next_chars
                    i += 1
            if not 3 <= len(value.split()) <= 5 or not _valid('HEALTHCARE_STAFF_NAME', value):
                continue
            if sum(t[0].isupper() for t in value.split()) < len(value.split()) - 1:
                continue
            rects = span_rects(values, min(c[0] for c in values), max(c[0] for c in values) + 1)
            if any(fitz.Rect(r).intersects(cell) for r in rects for cell in blocked):
                continue
            result.append(
                dict(
                    kind='HEALTHCARE_STAFF_NAME',
                    text=value,
                    rects=rects,
                    selected=True,
                    clinical_overlap=False,
                    score=0.99,
                    rule='explicit_care_signature_column',
                    provenance='Tên trong cột ký tên của phiếu chăm sóc',
                )
            )
    return result


def expand_rects_with_pixel_ink(page, rects, max_expand_pt=75.0, max_x1=None, *, barriers=(), _display_list=None):
    """Scan pixel raster of page rightward from each rect to cover any word-drop ink (e.g. 'Lộc', 'Cường')."""
    if not rects:
        return []
    p_rect = page.rect
    limit_x1 = max_x1 if max_x1 is not None else (p_rect.width - 20.0)
    dpi = 150
    scale = dpi / 72.0
    expanded_rects = []

    for r in rects:
        fr = fitz.Rect(r)
        limit_x1 = min(
            [max_x1 if max_x1 is not None else p_rect.width - 20.0]
            + [bb[0] - 1.0 for bb in barriers if bb[0] >= fr.x1 and bb[1] < fr.y1 and bb[3] > fr.y0]
        )
        if fr.x1 >= limit_x1 - 2.0:
            expanded_rects.append([round(v, 3) for v in fr])
            continue
        # Probe a band immediately to the right of fr.x1
        probe_w = min(max_expand_pt, limit_x1 - fr.x1)
        if probe_w <= 3.0:
            expanded_rects.append([round(v, 3) for v in fr])
            continue
        probe_rect = fitz.Rect(fr.x1 - 1.0, max(0.0, fr.y0 - 2.0), fr.x1 + probe_w, min(p_rect.height, fr.y1 + 2.0))
        try:
            pix = (
                _display_list.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=probe_rect, alpha=False)
                if _display_list is not None
                else page.get_pixmap(dpi=dpi, clip=probe_rect, alpha=False)
            )
            pw, ph = pix.width, pix.height
            if pw <= 2 or ph <= 2:
                expanded_rects.append([round(v, 3) for v in fr])
                continue
            samples = pix.samples
            n = pix.n
            col_has_ink = []
            for col in range(pw):
                dark_pixels = 0
                for row in range(ph):
                    idx = (row * pw + col) * n
                    # Pixel luminance < 210 indicates non-white stroke/ink
                    lum = 0.299 * samples[idx] + 0.587 * samples[idx + 1] + 0.114 * samples[idx + 2]
                    if lum < 210:
                        dark_pixels += 1
                        break
                col_has_ink.append(dark_pixels >= 1)

            # Find trailing contiguous ink groups (allow gap up to ~14pt / 29px space between words)
            max_gap_px = int(14.0 * scale)
            last_ink_px = 0
            cur_gap = 0
            found_any = False
            for col_idx, has_ink in enumerate(col_has_ink):
                if has_ink:
                    last_ink_px = col_idx
                    cur_gap = 0
                    found_any = True
                else:
                    cur_gap += 1
                    if cur_gap > max_gap_px:
                        break

            if found_any and last_ink_px > int(3.0 * scale):
                add_pt = last_ink_px / scale + 3.0
                new_x1 = min(limit_x1, fr.x1 + add_pt)
                fr.x1 = max(fr.x1, new_x1)
        except Exception:
            pass
        expanded_rects.append([round(v, 3) for v in fr])
    return expanded_rects


@cache
def _below(limit):
    """bytes.translate table: 1 for a gray value under `limit` (0..256), 0 for the rest."""
    return b'\x01' * limit + bytes(256 - limit)


def _median_byte(strip):
    """sorted(strip)[len(strip) // 2] of a non-empty bytes, found by counting instead of sorting."""
    need = len(strip) // 2
    low, high = 1, 256  # the smallest t with more than `need` bytes under t is the median plus one
    while low < high:
        mid = (low + high) // 2
        if strip.translate(_below(mid)).count(1) > need:
            high = mid
        else:
            low = mid + 1
    return low - 1


def _dark_column(mask, stride, y0, x, a, b):
    """More than 85% of the pixels of column x in rows a..b-1 are ink (mask is the ink map of the rows from y0 on)."""
    return b > a and mask[(a - y0) * stride + x : (b - y0) * stride + x : stride].count(1) > 0.85 * (b - a)


def clip_text_masks_to_grid(page, rects, *, _pix=None):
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
        ink = min(190, (_median_byte(strip) if strip else 255) - 40)
        # 1 where a pixel is ink, for the rows y0..y1 (row y starts at (y - y0) * stride); the slices below count them
        mask = samples[y0 * stride : max(y0, y1) * stride].translate(_below(max(0, ink)))
        for x in range(max(0, int((r.x0 - 2) * scale)), min(pix.width, int((r.x1 + 2) * scale))):
            dark = partial(_dark_column, mask, stride, y0, x)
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
            row = (y - y0) * stride
            longest = max(map(len, mask[row + x0 : row + max(x0, x1)].split(b'\0')))  # longest run of ink
            if longest < 20 * scale:
                continue
            main0 = max(0, int(r.x0 * scale))
            main1 = min(pix.width, int(r.x1 * scale) + 1)
            if mask[row + main0 : row + max(main0, main1)].count(1) < 0.85 * (main1 - main0):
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


def signature_cell_segments(page):
    segments = []
    horizontal = {}
    matrix = page.rotation_matrix
    rotated = bool(page.rotation)
    for drawing in page.get_cdrawings():
        for item in drawing['items']:
            if item[0] == 'l':
                pairs = [(item[1], item[2])]
            elif item[0] == 're':
                r = fitz.Rect(item[1])
                pairs = [(r.tl, r.tr), (r.tr, r.br), (r.br, r.bl), (r.bl, r.tl)]
            else:
                continue
            for a, b in pairs:
                if rotated:
                    a = fitz.Point(a) * matrix
                    b = fitz.Point(b) * matrix
                if abs(a[0] - b[0]) < 0.02 and abs(a[1] - b[1]) > 20:
                    segments.append(('v', a[0], min(a[1], b[1]), max(a[1], b[1])))
                if abs(a[1] - b[1]) < 0.02 and abs(a[0] - b[0]) > 0.1:
                    horizontal.setdefault(round(a[1], 2), []).append((min(a[0], b[0]), max(a[0], b[0])))
    # Dotted table rules are many short vector segments, not a single long line.
    for y, parts in horizontal.items():
        left = right = None
        for a, b in sorted(parts):
            if right is not None and a > right + 2:
                if right - left > 20:
                    segments.append(('h', y, left, right))
                left = right = None
            left = a if left is None else left
            right = max(b, right if right is not None else b)
        if right is not None and right - left > 20:
            segments.append(('h', y, left, right))
    return segments


def image_in_signature_cell(page, image, header_bottom, *, _pix=None, _segments=None):
    segments = _segments if _segments is not None else signature_cell_segments(page)
    vertical = [s for s in segments if s[0] == 'v' and s[2] <= image.y0 and s[3] >= image.y1]
    horizontal = [s for s in segments if s[0] == 'h' and s[2] <= image.x0 and s[3] >= image.x1]
    if (
        any(s[1] <= image.x0 for s in vertical)
        and any(s[1] >= image.x1 for s in vertical)
        and any(header_bottom <= s[1] <= image.y0 for s in horizontal)
        and any(s[1] >= image.y1 for s in horizontal)
    ):
        return True
    pix = _pix or page.get_pixmap(dpi=150, colorspace=fitz.csGRAY, alpha=False)
    samples = pix.samples_mv
    stride = pix.stride
    s = 150 / 72
    top = max(0, int(header_bottom * s))
    bottom = min(pix.height, int(image.y1 * s) + 1)
    if bottom - top < 30:
        return False

    def vertical_border(a, b):
        return any(
            sum(samples[y * stride + x] < 190 for y in range(top, bottom)) > 0.85 * (bottom - top)
            for x in range(max(0, int(a * s)), min(pix.width, int(b * s) + 1))
        )

    x0 = max(0, int(image.x0 * s))
    x1 = min(pix.width, int(image.x1 * s) + 1)

    def horizontal_border(a, b):
        return any(
            sum(samples[y * stride + x] < 190 for x in range(x0, x1)) > 0.85 * (x1 - x0)
            for y in range(max(0, int(a * s)), min(pix.height, int(b * s) + 1))
        )

    return (
        vertical_border(image.x0 - 10, image.x0 - 1)
        and vertical_border(image.x1 + 1, image.x1 + 10)
        and horizontal_border(header_bottom, image.y0 - 1)
        and horizontal_border(image.y1 + 1, image.y1 + 40)
    )


def nurse_signature_regions(page, chars, text, pn):
    """Use a labelled table row; raster grid detection also covers scanned/outline text."""
    folded, indices = _build_folded_index(text)
    anchors = list(re.finditer(r'di[eob]u\s*du[o&0u•]*ng|nguoi\s*(?:lap\s*)?phieu', folded))
    if not anchors or not re.search(r'ghi\s*t[eé]n', folded):
        return []
    out = []
    for anchor in anchors:
        rs = span_rects(chars, indices[anchor.start()], indices[anchor.end() - 1] + 1)
        if not rs:
            continue
        label = fitz.Rect(rs[0])
        band = fitz.Rect(0, max(0, label.y0 - 45), page.rect.width, min(page.rect.height, label.y1 + 240))
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=band, colorspace=fitz.csGRAY, alpha=False)
        width, height = pix.width, pix.height
        ink = pix.samples.translate(bytes(1 if i < 180 else 0 for i in range(256)))
        grid = pix.samples.translate(bytes(1 if i < 240 else 0 for i in range(256)))
        horizontal = [y for y in range(height) if sum(grid[y * width : (y + 1) * width]) > width * 0.55]
        above = [y for y in horizontal if y / 2 + band.y0 < label.y0 - 1]
        below = [y for y in horizontal if y / 2 + band.y0 > label.y1 + 8]
        if not above or not below:
            continue
        top, bottom = max(above), min(below)
        if bottom - top < 30:
            continue
        vertical = [
            x
            for x in range(width)
            if sum(grid[y * width + x] for y in range(top + 3, bottom - 2)) > (bottom - top - 5) * 0.85
        ]
        edges = []
        for x in vertical:
            if not edges or x - edges[-1][-1] > 2:
                edges.append([x])
            else:
                edges[-1].append(x)
        columns = [(group[0] + group[-1]) / 2 for group in edges]
        label_cell = next(
            (
                (left / 2, right / 2)
                for left, right in zip(columns, columns[1:])
                if left / 2 <= (label.x0 + label.x1) / 2 <= right / 2
            ),
            None,
        )
        instructions = [
            r
            for instruction in re.finditer(r'ghi\s*ten', folded)
            for r in span_rects(chars, indices[instruction.start()], indices[instruction.end() - 1] + 1)
        ]
        if label_cell is None or not any(
            r[0] >= label_cell[0]
            and r[2] <= label_cell[1]
            and r[1] >= top / 2 + band.y0
            and r[3] <= bottom / 2 + band.y0
            for r in instructions
        ):
            continue
        for left, right in zip(columns, columns[1:]):
            if left / 2 < label.x1 or right - left < 14:
                continue
            x0, x1 = int(left + 4), int(right - 3)
            y0, y1 = top + 4, bottom - 3
            occupied = [(x, y) for y in range(y0, y1) for x in range(x0, x1) if ink[y * width + x]]
            if len(occupied) < 6:
                continue
            xs, ys = zip(*occupied)
            rect = [
                max(x0, min(xs) - 2) / 2,
                max(y0, min(ys) - 2) / 2 + band.y0,
                min(x1, max(xs) + 3) / 2,
                min(y1, max(ys) + 3) / 2 + band.y0,
            ]
            out.append(
                dict(
                    id=f'p{pn}-nurse{len(out)}',
                    kind='SIGNATURE_REGION',
                    text='Chữ ký/tên trong ô có nhãn; cần kiểm tra từng ô',
                    rule='nurse_signature_table_cell_ink',
                    provenance='label_and_raster_grid',
                    rects=[rect],
                    selected=True,
                    clinical_overlap=False,
                )
            )
    return out


def build_image_and_signature_proposals(page, chars, text, existing_proposals, pn):
    """Classify page images into Logo (auto-select=True), Clinical Image (keep), or Doctor Signature (auto-select=True)."""
    out = nurse_signature_regions(page, chars, text, pn)
    images = page_image_info(page)
    if not images:
        return out
    folded, offsets = _build_folded_index(text)
    clinical_bands = []
    for heading in re.finditer(r'(?m)^[ \t]*hinh\s*anh(?:[ \t]+[^\n:]{1,40})?[:：]?[ \t]*$', folded):
        labels = span_rects(chars, offsets[heading.start()], offsets[heading.end() - 1] + 1)
        if not labels:
            continue
        top = max(r[3] for r in labels)
        ends = [
            r[1]
            for end in re.finditer(r'ket\s*(?:qua|luan)|mo\s*ta', folded)
            for r in span_rects(chars, offsets[end.start()], offsets[end.end() - 1] + 1)
            if r[1] > top + 4
        ]
        if ends:
            clinical_bands.append((top, min(ends)))
    # Gather signature anchor rects (headings like TRƯỞNG KHOA, GIÁM ĐỐC, BÁC SĨ..., or staff names in lower half)
    sig_anchors = []
    leader_anchors = []
    bare_role = re.compile(
        r'(?i)\s*(?:bac\s*s[iy]|nguoi\s*(?:duyet(?:\s*ket\s*qua)?|ky|thuc\s*hien)|ky\s*so\s*boi|chu_ky_\w*)\s*[:：]?\s*'
    )
    for m in re.finditer(r'(?m)^[^\n]+$', text):
        label = m.group().strip().rstrip(':：').strip()
        if not (_SIG_HEADING.fullmatch(label) or bare_role.fullmatch(_strip_accents(label))):
            continue
        rs = span_rects(chars, m.start(), m.end())
        for r in rs:
            sig_anchors.append(fitz.Rect(r))
            if re.fullmatch(r'(?i)(?:t/?l\.?\s*)?truong\s*khoa|giam\s*doc(?:\s*benh\s*vien)?', _strip_accents(label)):
                leader_anchors.append(r)
    for q in existing_proposals:
        if (
            (
                q['kind'] == 'HEALTHCARE_STAFF_NAME'
                or (q['kind'] == 'RELATIVE_NAME' and all(r[1] > page.rect.height * 0.55 for r in q['rects']))
            )
            and q.get('selected')
            and q.get('review_status') != 'CONTEXT_REQUIRED'
        ):
            for r in q['rects']:
                sig_anchors.append(fitz.Rect(r))

    full_page_scan = False
    signature_columns = signature_table_columns(text, chars, page.rect)
    signature_grid = page.get_pixmap(dpi=150, colorspace=fitz.csGRAY, alpha=False) if signature_columns else None
    for b in images:
        if b['width'] > 20 and b['height'] > 15:
            ib = fitz.Rect(b['bbox']) * page.rotation_matrix
            # 1. Full-page scan image
            if ib.width > page.rect.width * 0.75 and ib.height > page.rect.height * 0.75:
                full_page_scan = True
                continue
            if (
                ib.width > 40
                and ib.height > 30
                and any(ib.y0 >= top - 2 and ib.y1 <= bottom + 2 for top, bottom in clinical_bands)
            ):
                out.append(
                    dict(
                        id=f'p{pn}-i{len(out)}',
                        kind='IMAGE_REVIEW',
                        text='Ảnh chuyên môn trong vùng Hình ảnh/Kết quả - giữ nguyên',
                        rects=[[round(v, 3) for v in ib]],
                        selected=False,
                        clinical_overlap=False,
                        provenance='clinical_heading_band',
                    )
                )
                continue
            # 2. Top-left Hospital Logo -> erase; a large wide image there is a picture and is kept
            confirmed_name_below = any(
                q['kind'] == 'HEALTHCARE_STAFF_NAME'
                and q.get('selected')
                and q.get('review_status') != 'CONTEXT_REQUIRED'
                and any(-2 <= r[1] - ib.y1 <= 20 and abs((r[0] + r[2] - ib.x0 - ib.x1) / 2) < 80 for r in q['rects'])
                for q in existing_proposals
            )
            if ib.x0 < 230 and ib.y0 < 130 and ib.width < 230 and ib.height < 120 and not confirmed_name_below:
                picture = min(ib.width, ib.height) >= 80 and ib.width > 160  # same cap as page_rules.header_proposals
                out.append(
                    {
                        'id': f'p{pn}-i{len(out)}',
                        'kind': 'IMAGE_REVIEW' if picture else 'HOSPITAL_LOGO',
                        'text': 'Logo/biểu trưng đầu trang - giữ nguyên'
                        if picture
                        else 'Logo đầu trang - tự động xóa (tiêu chí /deid)',
                        'rects': [[round(v, 3) for v in ib]],
                        'selected': not picture,
                        'clinical_overlap': False,
                    }
                )
                continue
            # 3. Large clinical / diagnostic image -> keep (selected=False)
            if ib.width > 290 and ib.height > 175:
                out.append(
                    {
                        'id': f'p{pn}-i{len(out)}',
                        'kind': 'IMAGE_REVIEW',
                        'text': 'Ảnh chuyên môn/chẩn đoán hình ảnh - giữ nguyên',
                        'rects': [[round(v, 3) for v in ib]],
                        'selected': False,
                        'clinical_overlap': False,
                    }
                )
                continue
            # 4. Check proximity to signature anchors or bottom signature zone
            near_sig = any(
                (ib.x0 - 80 <= a.x1 and ib.x1 + 80 >= a.x0 and -120 <= (ib.y0 - a.y1) <= 130)
                or (ib.x0 - 80 <= a.x1 and ib.x1 + 80 >= a.x0 and -130 <= (a.y0 - ib.y1) <= 40)
                for a in sig_anchors
            )
            is_sig = near_sig or any(
                ib.x0 >= left
                and ib.y0 > top + 2
                and ib.width < page.rect.width / 3
                and ib.height < page.rect.height / 4
                and image_in_signature_cell(page, ib, top, _pix=signature_grid)
                for left, top in signature_columns
            )
            out.append(
                {
                    'id': f'p{pn}-i{len(out)}',
                    'kind': 'SIGNATURE_IMAGE' if is_sig else 'IMAGE_REVIEW',
                    'text': 'Ảnh chữ ký/con dấu bác sĩ - tự động xóa'
                    if is_sig
                    else 'Ảnh: chọn nếu chữ ký/QR; bỏ chọn nếu ảnh chuyên môn',
                    'rects': [[round(v, 3) for v in ib]],
                    'selected': bool(is_sig),
                    'clinical_overlap': False,
                }
            )

    # 5. If full-page scan (e.g. 3.BVQT cover page 1), add signature zone between "Trưởng khoa" and doctor name
    if full_page_scan:
        out.extend(scanned_signature_proposals(page, text, chars, existing_proposals, pn, clinical_bands))
        tk_rects = leader_anchors
        staff_rects = [
            r
            for q in existing_proposals
            if q['kind'] in {'HEALTHCARE_STAFF_NAME', 'PERSON_NAME'}
            and q.get('selected')
            and q.get('review_status') != 'CONTEXT_REQUIRED'
            for r in q['rects']
            if r[1] > page.rect.height * 0.7
        ]
        for tk in tk_rects:
            if tk[1] > page.rect.height * 0.7:
                matching_staff = [
                    sr for sr in staff_rects if sr[1] > tk[3] and sr[1] - tk[3] < 130 and abs(sr[0] - tk[0]) < 160
                ]
                if matching_staff:
                    sr = matching_staff[0]
                    sig_zone = [
                        round(max(10.0, min(tk[0], sr[0]) - 20.0), 3),
                        round(tk[3] + 2.0, 3),
                        round(min(page.rect.width - 10.0, max(tk[2], sr[2]) + 25.0), 3),
                        round(sr[1] - 1.0, 3),
                    ]
                    if sig_zone[3] > sig_zone[1] + 8.0:
                        out.append(
                            {
                                'id': f'p{pn}-sigscan-{len(out)}',
                                'kind': 'SIGNATURE_IMAGE',
                                'text': 'Vùng chữ ký bác sĩ trên trang scan - tự động xóa',
                                'rects': [sig_zone],
                                'selected': True,
                                'clinical_overlap': False,
                            }
                        )
    return out
