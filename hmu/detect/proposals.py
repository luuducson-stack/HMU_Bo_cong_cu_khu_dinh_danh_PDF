"""Merge, extend and correct proposals: additional findings, clinical overlaps and QC feedback."""

import re
import unicodedata
from pathlib import Path

import fitz

from hmu.detect.recognizers import (
    _exact_flexible_pattern,
    _FIELD_BOUNDARY,
    _NAME_START,
    _person_name_context,
    _strip_accents,
    _valid,
    Finding,
    PERSON_NAME,
    SURNAMES,
    WATERMARK_RE,
)
from hmu.jobs.store import ensure_job, save_json, validate_review


def merge_and_subsume_proposals(proposals):
    """Subsume smaller proposal boxes completely inside larger ones on the same line to avoid clutter."""
    if len(proposals) <= 1:
        return proposals
    # Filter proposals whose all rects are strictly contained inside another proposal's rects
    kept = []

    # Sort proposals by total area descending so larger containers come first
    def _box_area(q):
        return sum((r[2] - r[0]) * (r[3] - r[1]) for r in q.get('rects', []))

    sorted_props = sorted(proposals, key=lambda q: (q.get('selected', False), _box_area(q)), reverse=True)

    for i, p_curr in enumerate(sorted_props):
        curr_rects = [fitz.Rect(r) for r in p_curr.get('rects', [])]
        if not curr_rects:
            continue
        subsumed = False
        for p_parent in kept:
            # Only subsume if both are selected or both unselected
            if p_curr.get('selected') != p_parent.get('selected'):
                continue
            if p_curr.get('kind') != p_parent.get('kind'):
                continue
            parent_rects = [fitz.Rect(r) for r in p_parent.get('rects', [])]
            # A logo/code box is erased as its own image, so only the same box is a duplicate, not a bigger one around it.
            if p_curr.get('kind') in {'CODE_IMAGE', 'HOSPITAL_LOGO'} and not all(
                any(max(abs(a - b) for a, b in zip(cr, pr)) < 0.5 for pr in parent_rects) for cr in curr_rects
            ):
                continue
            # Check if each rect of p_curr is within 2pt of some parent rect
            all_inside = True
            for cr in curr_rects:
                inside_any = any(
                    (cr.x0 >= pr.x0 - 3.0 and cr.x1 <= pr.x1 + 3.0 and cr.y0 >= pr.y0 - 3.0 and cr.y1 <= pr.y1 + 3.0)
                    for pr in parent_rects
                )
                if not inside_any:
                    all_inside = False
                    break
            if all_inside:
                subsumed = True
                break
        if not subsumed:
            kept.append(p_curr)

    # Re-sort back to stable visual order (page top-to-bottom, left-to-right)
    return sorted(kept, key=lambda q: (min(r[1] for r in q['rects']), min(r[0] for r in q['rects'])))


def _precompile_additional_seeds(seeds):
    """Precompile regex patterns for additional_findings once per document instead of per page."""
    exact_compiled = []
    folded_compiled = []
    phone_compiled = []

    for kind, values in (seeds or {}).items():
        if kind == 'YEAR_OF_BIRTH':
            continue  # A known year can also be a treatment year; require a birth label.
        for value in values:
            if not value or len(value) < 3:
                continue
            exact_compiled.append((kind, _exact_flexible_pattern(value)))

    for seed_kind in ('PATIENT_NAME', 'HEALTHCARE_STAFF_NAME', 'RELATIVE_NAME', 'PERSON_NAME', 'ADDRESS_VN'):
        for value in (seeds or {}).get(seed_kind, []):
            if len(value.split()) < 2:
                continue
            simple = _strip_accents(value.lower())
            folded_compiled.append(
                (seed_kind, _exact_flexible_pattern(simple), 0.93, 'workflow_known_accent_variant_review')
            )
            parts = simple.split()
            if seed_kind == 'PATIENT_NAME':
                compact_chars = re.sub(r'\s+', '', simple)
                if len(compact_chars) >= 5:
                    ocr_pat = re.compile(
                        r'(?<!\w)' + r'[ \t\-._]*'.join(re.escape(c) for c in compact_chars) + r'(?!\w)', re.I
                    )
                    folded_compiled.append(('PATIENT_NAME', ocr_pat, 0.94, 'workflow_ocr_fuzzy_patient_name'))
                if len(parts) >= 3:
                    short_pat = re.compile(
                        r'(?<!\w)' + re.escape(parts[0]) + r'[ \t]+' + re.escape(parts[-1]) + r'(?!\w)', re.I
                    )
                    folded_compiled.append(('PATIENT_NAME', short_pat, 0.92, 'workflow_ocr_short_patient_name'))

    for value in (seeds or {}).get('PHONE_NUMBER_VN', []):
        digits = re.sub(r'\D', '', value)
        if 9 <= len(digits) <= 12:
            phone_compiled.append(re.compile(r'(?<!\w)' + r'[ \t.-]*'.join(digits) + r'(?!\w)'))

    return exact_compiled, folded_compiled, phone_compiled


def additional_findings(text, seeds, _precompiled=None):
    from hmu.detect.recognizers import split_address_findings

    findings = []
    # Note: SOURCE_LINK_ID, PATIENT_ID, MEDICAL_RECORD_ID are preserved for post-inspection (hậu kiểm).
    patterns = [
        (
            'ACCESS_CREDENTIAL',
            r'(?im)(?:tài\s*khoản|mật\s*khẩu)\s*:[ \t\xa0]*(?:\n[ \t\xa0]*)?([A-Za-z0-9._@-]{3,64})(?!\w)',
        ),
        ('NATIONAL_ID', r'(?im)(?:số\s*CMTND/số\s*hộ\s*chiếu/Căn\s*cước|số\s*CMTND|Căn\s*cước)\s*:\s*(\d{9,12})(?!\d)'),
        (
            'CONTACT_PHONE',
            r'(?im)(?:số\s*ĐT|số\s*điện\s*thoại|điện\s*thoại(?:\s*số|\s*cá\s*nhân)?|di[eệ]n\s*(?:tho[aạ]i)?)\s*[:.\-]?\s*((?:0|\+84)(?:[ .-]?\d){8,10})',
        ),
        (
            'HEALTHCARE_STAFF_NAME',
            r'(?im)(?:k[yý]\s*s[oố]\s*b[oở]i|ng[uư][oờ]i\s*k[iíyý]|tôi\s*tên\s*là)\s*:\s*([^\n,;:]+)',
        ),
        ('EMAIL', r'(?i)(?<![\w.-])([\w.+-]+@[\w.-]+\.[A-Za-z]{2,})(?!\w)'),
        (
            'ADDRESS_VN',
            r'(?im)(?:x[aã]\s*,?\s*ph[uư][oờ]ng|th[oô]n\s*,?\s*ph[oố6]|s[oố]\s*nh[aà]|đ[uư][oờ]ng\s*ph[oố]|t[iỉ]nh\s*[.,]?\s*(?:th[aà]nh\s*)?ph[oố]|diachi|đ[iị]a\s*ch[iỉ])\s*[:.\-]*[ \t\xa0]*([^\n:]{3,100})',
        ),
    ]
    for kind, pattern in patterns:
        for m in re.finditer(pattern, text):
            a, b = m.span(1)
            v = text[a:b].rstrip()
            b = a + len(v)
            if kind == 'ACCESS_CREDENTIAL' and not any(c.isdigit() for c in v):
                continue
            if kind == 'HEALTHCARE_STAFF_NAME':
                stripped = _NAME_START.sub('', v)
                a += len(v) - len(stripped)
                v = stripped.strip()
                b = a + len(v)
                if not re.fullmatch(PERSON_NAME, v) or not _valid('HEALTHCARE_STAFF_NAME', v):
                    continue
            if kind == 'ADDRESS_VN':
                # Stop before "Tuổi:" or "Giới tính:" if on same line
                boundary = _FIELD_BOUNDARY.search(text, a)
                split_v = text[a : min(b, boundary.start())].rstrip() if boundary else v
                v = split_v
                b = a + len(v)
                if not _valid('ADDRESS_VN', v):
                    continue
            if v:
                findings.append(Finding(kind, a, b, 0.95, v, 'workflow_label_or_contact'))

    for m in re.finditer(r'(?m)^[ \t\xa0]*([^\n]+?)[ \t\xa0]*$', text):
        raw = m.group(1)
        if WATERMARK_RE.match(raw):
            continue
        v = raw.strip()
        parts = v.split()
        if (
            2 <= len(parts) <= 7
            and _strip_accents(parts[0].lower()) in SURNAMES
            and all(t[0].isupper() for t in parts)
            and v
            not in {
                'Hà Nội',
                'Hồ Chí Minh',
                'Cao HA',
                'Việt Nam',
                'Viet Nam',
                'Thanh Hóa',
                'Thanh Hoa',
                'Quảng Trị',
                'Ninh Bình',
            }
            and re.fullmatch(PERSON_NAME, v)
            and _valid('HEALTHCARE_STAFF_NAME', v)
        ):
            a = m.start(1) + len(raw) - len(raw.lstrip())
            findings.append(
                Finding(
                    'PERSON_NAME',
                    a,
                    a + len(v),
                    0.75,
                    v,
                    'workflow_unlabelled_name_review:CONTEXT_REQUIRED_REVIEW',
                    'CONTEXT_REQUIRED',
                )
            )

    if not seeds and not _precompiled:
        return split_address_findings(text, findings)

    exact_compiled, folded_compiled, phone_compiled = _precompiled or _precompile_additional_seeds(seeds)

    for kind, rx in exact_compiled:
        for m in rx.finditer(text):
            findings.append(Finding(kind, m.start(), m.end(), 0.96, m.group(), 'workflow_document_known_review'))

    if folded_compiled and text:
        folded = []
        indices = []
        for i, ch in enumerate(text):
            chars = _strip_accents(ch.lower())
            for c in chars:
                folded.append(c)
                indices.append(i)
        flat = ''.join(folded)

        for seed_kind, rx, score, rule_name in folded_compiled:
            for m in rx.finditer(flat):
                a, b = indices[m.start()], indices[m.end() - 1] + 1
                while b < len(text) and unicodedata.combining(text[b]):
                    b += 1
                findings.append(Finding(seed_kind, a, b, score, text[a:b], rule_name))

    for rx in phone_compiled:
        for m in rx.finditer(text):
            findings.append(
                Finding('PHONE_NUMBER_VN', m.start(), m.end(), 0.95, m.group(), 'workflow_known_phone_review')
            )
    for f in findings:
        if (
            f.entity_type in {'PATIENT_NAME', 'RELATIVE_NAME', 'HEALTHCARE_STAFF_NAME', 'PERSON_NAME'}
            and f.rule
            in {
                'workflow_document_known_review',
                'workflow_known_accent_variant_review',
                'workflow_ocr_fuzzy_patient_name',
                'workflow_ocr_short_patient_name',
            }
            and not _person_name_context(text, f.start, f.text)
        ):
            f.score = 0.75
            f.review_status = 'CONTEXT_REQUIRED'
            f.rule += ':CONTEXT_REQUIRED_REVIEW'
    return split_address_findings(text, findings)


def deselect_clinical_overlaps(job):
    """Batch draft valve: deselect selected proposals that touch protected clinical text instead of aborting the file.

    The deselected proposal stays in review.json, so output QC reports it as an unselected source candidate and a
    human decides. Manual rectangles are never touched: those are human choices and still fail the export.
    """
    job = Path(job)
    data = ensure_job(job)
    found = []
    with fitz.open(job / 'working_private.pdf') as doc:
        for pn, (p, review) in enumerate(zip(doc, data['pages']), 1):
            protected = [fitz.Rect(r) * p.derotation_matrix for r in review.get('protected_rects', [])]
            for q in review['proposals']:
                if (
                    q['selected']
                    and q['kind'] != 'WATERMARK_TEXT'
                    and (
                        q.get('clinical_overlap')
                        or any(fitz.Rect(r).intersects(pr) for r in q['rects'] for pr in protected)
                    )
                ):
                    q['selected'] = False
                    q['rule'] = q.get('rule', '') + ':auto_deselected_clinical_overlap'
                    found.append(dict(page=pn, id=q['id'], kind=q['kind']))
        if found:
            data['revision'] += 1
            validate_review(data, doc)
            save_json(job / 'review.json', data)
    return found


def apply_qc_feedback(job, findings):
    """Close the QC loop: output OCR still reads an identifier certain enough to mask (a labelled field, a known value
    or folder-name pair, or a strict-format number), so mask exactly that region too.

    Callers pass only high-confidence findings. Regions touching protected clinical text, rotated pages and findings
    already applied are skipped. Adding selected proposals bumps the revision; the caller re-exports and re-verifies.
    """
    job = Path(job)
    data = ensure_job(job)
    added = []
    with fitz.open(job / 'working_private.pdf') as doc:
        for f in findings:
            page = doc[f['page'] - 1]
            review = data['pages'][f['page'] - 1]
            rects = [[round(v, 3) for v in r] for r in f['rects']]
            rule = 'qc_feedback:' + f['rule']
            protected = [fitz.Rect(r) * page.derotation_matrix for r in review.get('protected_rects', [])]
            if (
                not rects
                or page.rotation
                or any(fitz.Rect(r).intersects(pr) for r in rects for pr in protected)
                or any(
                    q.get('rule', '').startswith('qc_feedback:') and q['rects'] == rects for q in review['proposals']
                )
            ):
                continue
            review['proposals'].append(
                dict(
                    id=f"p{f['page']}-qcfb{len(review['proposals'])}",
                    kind=f['kind'],
                    text=f.get('text', ''),
                    rule=rule,
                    review_status='PENDING_REVIEW',
                    score=0.99,
                    rects=rects,
                    selected=True,
                    clinical_overlap=False,
                    provenance='OCR lại PDF xuất vẫn thấy thông tin định danh (trường có nhãn, mã hoặc tên đã biết của người bệnh, '
                    'hoặc số đúng định dạng); đã che bổ sung và kiểm lại',
                )
            )
            added.append(dict(page=f['page'], kind=f['kind'], rule=f['rule']))
        if added:
            data['revision'] += 1
            validate_review(data, doc)
            save_json(job / 'review.json', data)
    return added
