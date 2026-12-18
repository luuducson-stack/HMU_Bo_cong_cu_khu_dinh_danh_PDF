"""Person-name, address and insurance-value geometry: which name rectangles to mask and which name rules are trusted."""

import re
import unicodedata

import fitz

from hmu.detect.recognizers import _FIELD_BOUNDARY, _HEADING, _strip_accents, _valid, protected_hits
from hmu.pdf.text import span_rects


def complete_address_rects(rects, chars):
    """Cover address words the matched span skipped, using geometry only.

    On real pages some words of the address line sit far from the span in the page text (merged native + OCR order), so
    the mask has holes ("Thanh", "Nam") and QC later reads them on the output. On one visual line: join pieces separated by
    at most 3 words (<= 6 line heights) and add "Nam" right after a masked "Viet". Other lines and labels are untouched.
    """
    if not rects:
        return rects
    glyphs = [(fitz.Rect(c[2]), c[3]) for c in chars if not c[3].isspace()]

    def line_words(box):
        """Words (x0, x1, text) sharing the visual line of `box`, left to right; a gap > 15% of the height splits words."""
        mid = (box.y0 + box.y1) / 2
        words = []
        for r, ch in sorted(((r, ch) for r, ch in glyphs if r.y0 < mid < r.y1), key=lambda g: g[0].x0):
            if words and r.x0 - words[-1][1] <= 0.15 * box.height:
                words[-1][1] = max(words[-1][1], r.x1)
                words[-1][2] += ch
            else:
                words.append([r.x0, r.x1, ch])
        return words

    by_line = []
    for box in sorted((fitz.Rect(r) for r in rects), key=lambda b: ((b.y0 + b.y1) / 2, b.x0)):
        for line in by_line:
            if line[0].y0 < (box.y0 + box.y1) / 2 < line[0].y1:
                line.append(box)
                break
        else:
            by_line.append([box])
    out = []
    for line in by_line:
        line.sort(key=lambda b: b.x0)
        words = line_words(line[0])
        merged = [fitz.Rect(line[0])]
        for box in line[1:]:
            between = [w for w in words if w[0] >= merged[-1].x1 - 0.5 and w[1] <= box.x0 + 0.5]
            if box.x0 <= merged[-1].x1 or (between and len(between) <= 3 and box.x0 - merged[-1].x1 <= 6 * box.height):
                merged[-1] |= box
            else:
                merged.append(fitz.Rect(box))
        for box in merged:
            inside = [w for w in words if w[0] >= box.x0 - 0.5 and w[1] <= box.x1 + 0.5]
            after = [w for w in words if w[0] >= box.x1 - 0.5]
            if (
                inside
                and after
                and after[0][0] - box.x1 <= 0.8 * box.height
                and _strip_accents(inside[-1][2].lower()) == 'viet'
                and _strip_accents(after[0][2].lower()) == 'nam'
            ):
                box = fitz.Rect(box.x0, box.y0, after[0][1], box.y1)
            out.append(box)
    return [[round(v, 3) for v in r] for r in out]


def name_geometry_valid(finding, chars):
    if _name_boxes_connected(finding, chars):
        return True
    # OCR glues the next cell's word ("Năm sinh" label or gender) onto the name; a real given name "Nam" is contiguous and never reaches here.
    tail = re.search(r'\s+(?:[Nn][aăäåâ]m|NAM|N[ữuü]|NỮ)$', finding.text)
    if not tail:
        return False
    text, end = finding.text, finding.end
    finding.text, finding.end = text[: tail.start()], end - (len(text) - tail.start())
    if _name_boxes_connected(finding, chars):
        return True
    finding.text, finding.end = text, end
    return False


def _name_boxes_connected(finding, chars):
    boxes = [fitz.Rect(r) for r in span_rects(chars, finding.start, finding.end)]
    if not boxes:
        return False
    connected = [boxes.pop()]
    labelled_patient = finding.entity_type == 'PATIENT_NAME' and finding.rule.startswith(
        ('v20_strict_field', 'v20_inline_patient')
    )
    titled_staff = finding.entity_type == 'HEALTHCARE_STAFF_NAME' and any(
        tag in finding.rule for tag in (':confirmed_case_short', ':confirmed_grid_short')
    )
    gap_factor = 3 if labelled_patient or titled_staff else 1.25
    while boxes:
        for i, r in enumerate(boxes):
            if any(
                max(max(r.x0 - s.x1, s.x0 - r.x1, 0), max(r.y0 - s.y1, s.y0 - r.y1, 0))
                <= (gap_factor if abs(r.y0 - s.y0) < min(r.height, s.height) / 2 else 1.25)
                * max(min(r.width, r.height), min(s.width, s.height))
                for s in connected
            ):
                connected.append(boxes.pop(i))
                break
        else:
            return False
    return True


def insurance_value_rects(text, chars, finding, page_rect):
    from hmu.detect.recognizers import INSURANCE_CARD_LABEL

    rects = span_rects(chars, finding.start, finding.end)
    prefix = text[max(0, finding.start - 100) : finding.start]
    label = re.search(INSURANCE_CARD_LABEL + r'[ \t]*[:：][ \t]*$', prefix, re.I)
    boxes = span_rects(chars, max(0, finding.start - 100) + label.start(), finding.start) if label else []
    if not boxes or not rects:
        finding.review_status = 'CONTEXT_REQUIRED'
        finding.score = 0.75
        finding.rule += ':FIELD_GEOMETRY_REQUIRED_REVIEW'
        return rects
    value = fitz.Rect(rects[0])
    for r in rects[1:]:
        value |= fitz.Rect(r)
    last = max((fitz.Rect(r) for r in boxes), key=lambda r: r.x1)
    bad_layout = last.x1 > value.x0 or abs(last.y0 - value.y0) > max(last.height, value.height)
    candidate = (
        fitz.Rect(min(value.x0, last.x1 + 3), min(value.y0, last.y0) - 1, value.x1 + 1, max(value.y1, last.y1) + 1)
        & page_rect
    )
    la = max(0, finding.start - 100) + label.start()
    if bad_layout or any(
        ch.strip() and candidate.intersects(fitz.Rect(bb)) for off, _, bb, ch in chars if not la <= off < finding.end
    ):
        finding.review_status = 'CONTEXT_REQUIRED'
        finding.score = 0.75
        finding.rule += ':FIELD_GEOMETRY_REQUIRED_REVIEW'
        return rects
    value = candidate
    return [[round(v, 3) for v in value]]


def staff_name_rects(text, chars, finding):
    from hmu.detect.recognizers import _TITLE

    start = finding.start
    prefix = text[max(0, start - 45) : start]
    title = re.search(r'(?<!\w)(?i:' + _TITLE + r')$', prefix)
    if title:
        start = max(0, finding.start - 45) + title.start()
    rects = span_rects(chars, start, finding.end)
    groups = []
    for r in sorted(rects, key=lambda r: (r[1] + r[3]) / 2):
        for group in groups:
            if any(min(r[3], s[3]) - max(r[1], s[1]) >= 0.5 * min(r[3] - r[1], s[3] - s[1]) for s in group):
                group.append(r)
                break
        else:
            groups.append([r])
    return [[r[0], min(s[1] for s in group), r[2], max(s[3] for s in group)] for group in groups for r in group]


_TAIL_KINDS = {'HEALTHCARE_STAFF_NAME', 'PERSON_NAME', 'PERSON_NAME_UNCLASSIFIED', 'PATIENT_NAME'}


def extend_wrapped_name_tails(proposals, text, chars):
    """A name that wraps in its cell or under its title ("Tong Thi Khanh" / "Hoa") goes on in the next line, which the text
    order of a table does not join: add the 1-2 short capitalised words right under a selected name, on its left edge or
    centre. Unselected name proposals inside an added tail are dropped (the name is whole now)."""
    words = [(m.group(), fitz.Rect(r)) for m in re.finditer(r'\S+', text) for r in span_rects(chars, *m.span())]
    tails = []
    for q in proposals:
        parts = str(q.get('text', '')).split()
        if not q.get('selected') or q['kind'] not in _TAIL_KINDS or len(parts) < 2 or not q['rects']:
            continue
        rects = [fitz.Rect(r) for r in q['rects']]
        first = min(rects, key=lambda r: r.y0)
        last = max(rects, key=lambda r: r.y0)
        h = last.height
        tol = max(4, 0.6 * h)
        below = [
            w
            for w in words
            if 0.5 * h < w[1].y0 - last.y0 <= 1.5 * h
            and (abs(w[1].x0 - first.x0) <= tol or abs((w[1].x0 + w[1].x1 - first.x0 - first.x1) / 2) <= tol)
        ]
        if not below:
            continue
        start = min(below, key=lambda w: (w[1].y0, w[1].x0))
        left = [w for w in words if abs(w[1].y0 - start[1].y0) < 0.5 * h and w[1].x1 <= start[1].x0 + 1]
        if left and max(left, key=lambda w: w[1].x1)[0].endswith(':'):
            continue  # the value of the next "label: value" row
        row = sorted(
            (w for w in words if abs(w[1].y0 - start[1].y0) < 0.5 * h and w[1].x0 >= start[1].x0), key=lambda w: w[1].x0
        )
        tail = [row[0]]
        for word in row[1:]:
            gap = word[1].x0 - tail[-1][1].x1
            if gap <= 0.6 * h and len(tail) < 2:
                tail.append(word)
            elif gap < 2 * h:
                tail = []
                break  # more words close by: a row of its own, not a wrapped tail
            else:
                break
        upper = q['text'].isupper()
        shape = r'[A-ZÀ-ỸĐ]{2,8}' if upper else r'[A-ZÀ-ỸĐ][a-zà-ỹđ]{1,7}'
        tokens = [unicodedata.normalize('NFC', w) for w, _ in tail]
        # The ranges also hold lowercase accented letters (ống, ăn): the case is checked on the word itself.
        if (
            not tail
            or len(parts) + len(tail) > 5
            or not all(
                re.fullmatch(shape, t)
                and (t.isupper() if upper else t[0].isupper() and t[1:].islower())
                and _strip_accents(t.lower()) not in {'nam', 'nu'}
                and not _HEADING.match(t)
                and not protected_hits(t)
                for t in tokens
            )
            or not _valid(q['kind'], ' '.join(parts + tokens))
        ):
            continue
        q['rects'] = q['rects'] + [[round(v, 3) for v in r] for _, r in tail]
        q['name_head'] = ' '.join(parts)
        q['text'] = ' '.join(parts + tokens)
        q['rule'] = q.get('rule', '') + ':wrapped_tail'
        tails += [r for _, r in tail]
    return [
        q
        for q in proposals
        if q.get('selected')
        or q['kind'] not in _TAIL_KINDS
        or not q['rects']
        or not all(
            any(t.x0 - 2 <= r[0] and r[2] <= t.x1 + 2 and t.y0 - 2 <= r[1] and r[3] <= t.y1 + 2 for t in tails)
            for r in q['rects']
        )
    ]


def trim_titled_name_to_column(finding, text, chars):
    from hmu.detect.recognizers import valid_titled_staff

    if (
        finding.entity_type != 'HEALTHCARE_STAFF_NAME'
        or not finding.rule.startswith('v20_title_name')
        or name_geometry_valid(finding, chars)
    ):
        return False
    boxes = span_rects(chars, finding.start, finding.end)
    if not boxes:
        return False
    first = fitz.Rect(boxes[0])
    for box in boxes[1:]:
        r = fitz.Rect(box)
        if 0 <= r.x0 - first.x1 <= 3 * first.height and min(r.y1, first.y1) - max(r.y0, first.y0) > 0.5 * min(
            r.height, first.height
        ):
            first |= r
    offsets = [
        off
        for off, _, bb, _ in chars
        if finding.start <= off < finding.end
        and bb[0] > first.x1 + 1.25 * first.height
        and min(bb[3], first.y1) - max(bb[1], first.y0) > 0.25 * min(bb[3] - bb[1], first.height)
    ]
    if not offsets:
        return False
    value = text[finding.start : min(offsets)].rstrip()
    if not 2 <= len(value.split()) <= 5 or not valid_titled_staff(value):
        return False
    finding.end = finding.start + len(value)
    finding.text = value
    finding.review_status = 'PENDING_REVIEW' if len(value.split()) >= 3 else 'CONTEXT_REQUIRED'
    finding.score = 0.99 if len(value.split()) >= 3 else 0.75
    finding.rule += ':column_prefix_trim'
    return True


def patient_name_value_rect(text, chars, page_rect):
    """Only an explicit name field with a same-line next label has safe value bounds."""
    anchor = re.search(r'(?i)\(\s*in\s*hoa\s*\)\s*[:：]', text)
    if not anchor:
        return None
    prefix = text[max(0, anchor.start() - 35) : anchor.start()]
    if not re.search(r'(?i)(?:h[oọq.]*|10)\s*t[eêéè]n\s*$', prefix):
        return None
    labels = span_rects(chars, anchor.start(), anchor.end())
    boundary = _FIELD_BOUNDARY.search(text, anchor.end())
    if not labels or not boundary:
        return None
    fields = span_rects(chars, boundary.start(), min(len(text), boundary.end() + 5))
    label = fitz.Rect(labels[-1])
    if not fields or abs(fields[0][1] - label.y0) >= 10:
        return None
    r = fitz.Rect(label.x1 + 2, max(0, label.y0 - 4), fields[0][0] - 1, min(page_rect.height, label.y1))
    values = [
        bb
        for off, _, bb, ch in chars
        if anchor.end() <= off < boundary.start()
        and ch.strip()
        and bb[0] >= r.x0
        and bb[2] <= r.x1
        and bb[1] < label.y1
        and bb[3] > label.y0
    ]
    if values and min(bb[0] for bb in values) - r.x0 <= 3 * max(bb[3] - bb[1] for bb in values):
        r.y1 = min(r.y1, max(bb[3] for bb in values))
    if r.is_empty or r.width > page_rect.width * 0.5 or not page_rect.contains(r):
        return None
    return [round(v, 3) for v in r]


def labelled_footer_name_rects(text, chars, rects, page_rect):
    result = [list(r) for r in rects]
    for m in re.finditer(r'(?i)\bh[oọq][ \t]*(?:v[aàäå][ \t]*)?t[eêéèiaâă]n[ \t]*[:：]?', text):
        labels = span_rects(chars, m.start(), m.end())
        if len(labels) != 1:
            continue
        label = fitz.Rect(labels[0])
        if label.y0 < page_rect.height * 0.55:
            continue
        for r in result:
            if 0 < r[0] - label.x1 < 100 and min(r[3], label.y1) - max(r[1], label.y0) > 0.5 * min(
                r[3] - r[1], label.height
            ):
                candidate = fitz.Rect(min(r[0], label.x1 + 3), r[1], r[2], min(page_rect.y1, r[3] + 4))
                if any(
                    ch.strip()
                    and candidate.intersects(fitz.Rect(bb))
                    and not any(fitz.Rect(old).intersects(fitz.Rect(bb)) for old in rects)
                    for off, _, bb, ch in chars
                    if not m.start() <= off < m.end()
                ):
                    continue
                r[0] = candidate.x0
                r[3] = candidate.y1
    return result


def pad_name_rects(rects, barriers, images=()):
    out = []
    for r in rects:
        if any((fitz.Rect(r) + (-2, -2, 2, 2)).intersects(fitz.Rect(image)) for image in images):
            out.append(list(r))
            continue
        a, b, c, d = r[0] - 0.75, r[1] - 3, r[2] + 0.75, r[3] + 3
        for x0, y0, x1, y1 in barriers:
            if x0 < r[2] and x1 > r[0] and y0 < r[3] and y1 > r[1]:
                continue
            if y0 < d and y1 > b:
                if x1 <= r[0]:
                    a = max(a, min(r[0], x1 + 0.4))
                if x0 >= r[2]:
                    c = min(c, max(r[2], x0 - 0.4))
            if x0 < c and x1 > a:
                if y1 <= r[1]:
                    b = max(b, min(r[1], y1 + 3))
                if y0 >= r[3]:
                    d = min(d, max(r[3], y0 - 3))
        out.append([round(v, 3) for v in (a, b, c, d)])
    return out


def name_in_single_table_cell(page, rects):
    if not rects:
        return False
    r = fitz.Rect(rects[0])
    for box in rects[1:]:
        r |= fitz.Rect(box)
    pix = page.get_pixmap(dpi=150, colorspace=fitz.csGRAY, alpha=False)
    samples = pix.samples_mv
    stride = pix.stride
    s = 150 / 72
    y0 = max(0, int((r.y0 - 30) * s))
    y1 = min(pix.height, int((r.y1 + 30) * s))
    walls = []
    for x in range(pix.width):
        if y1 - y0 >= 50 and sum(samples[y * stride + x] < 190 for y in range(y0, y1)) > 0.85 * (y1 - y0):
            walls.append(x / s)
    return bool(
        any(x < r.x0 for x in walls)
        and any(x > r.x1 for x in walls)
        and not any(r.x0 + 0.2 < x < r.x1 - 0.2 for x in walls)
    )


# Context-only name rules that Claude's own review of workspace 16 masked every time the tool left them unselected
# (2026-12-09, 487 files: 648/648, 43/43, 29/29, 20/20). Rules below 100% or with fewer cases stay for review.
VALIDATED_NAME_RULES = {
    'memorized_staff_mid_given',
    'memorized_staff_sur_given',
    'memorized_patient_ocr_full',
    'v20_title_name',
}


def validated_name_rule(f):
    """A context-only finding of a validated rule, minus the risky shapes: a box spanning cells/columns, and an
    unaccented middle+given pair ("Van Hai" is also the heart valve; "Văn Hải" is a name)."""
    rule = f.rule.split(':')[0]
    return (
        f.review_status == 'CONTEXT_REQUIRED'
        and rule in VALIDATED_NAME_RULES
        and 'GEOMETRY_REQUIRED_REVIEW' not in f.rule
        and (rule != 'memorized_staff_mid_given' or _strip_accents(f.text) != f.text)
    )


_NAME_KINDS = {'PATIENT_NAME', 'HEALTHCARE_STAFF_NAME', 'PERSON_NAME', 'PERSON_NAME_UNCLASSIFIED', 'RELATIVE_NAME'}


def select_confirmed_name_repeats(pages):
    """A name the engine selected somewhere in the document is selected wherever else it was only proposed
    (dot16: the same staff name left for review, then exported unmasked by a workspace approval)."""

    def key(text):
        return ' '.join(re.sub(r'[^a-z\s]', '', _strip_accents(str(text)).lower()).split())

    # name_head: the name before extend_wrapped_name_tails added a wrapped tail, as it reads where there is no tail.
    confirmed = {
        key(t)
        for page in pages
        for q in page['proposals']
        if q['kind'] in _NAME_KINDS and q['selected']
        for t in (q['text'], q.get('name_head'))
        if t and len(key(t).split()) >= 2
    }
    for page in pages:
        for q in page['proposals']:
            # Names are capitalised; "Hở van hai lá" (a clinical phrase) can fold like a doctor's name.
            if (
                q['kind'] in _NAME_KINDS
                and not q['selected']
                and not q.get('clinical_overlap')
                and key(q['text']) in confirmed
                and all(w[:1].isupper() for w in str(q['text']).split())
            ):
                q['selected'] = True
                q['rule'] = q.get('rule', '') + ':confirmed_in_document'
