"""Verify the visible exported PDF; a machine PASS never approves a human review."""

import hashlib
import copy
import json
from pathlib import Path
import re
import tempfile
import time
import unicodedata

import fitz
from hmu.detect import page_rules
from hmu.detect import names as name_rules, proposals, signatures
from hmu.jobs import store
from hmu.pdf import render, text as pdf_text
from hmu.detect import recognizers
from hmu import fingerprint as code_fingerprint
from hmu.ocr import ocr_pdf_pages, ocr_settings_fingerprint

PII_TYPES = {
    'PATIENT_NAME',
    'PATIENT_NAME_REVIEW',
    'RELATIVE_NAME',
    'HEALTHCARE_STAFF_NAME',
    'PERSON_NAME',
    'PERSON_NAME_UNCLASSIFIED',
    'DATE_OF_BIRTH',
    'YEAR_OF_BIRTH',
    'ADDRESS_VN',
    'PHONE_NUMBER_VN',
    'CONTACT_PHONE',
    'NATIONAL_ID',
    'HEALTH_INSURANCE_ID',
    'EMAIL',
    'ACCESS_CREDENTIAL',
}
DEID_KINDS = {'HOSPITAL_HEADER', 'HOSPITAL_LOGO', 'PATIENT_ID', 'MEDICAL_RECORD_ID', 'CODE_IMAGE'}
# Export removes only the image under these boxes, so text there can stay readable: they prove no masking by themselves.
IMAGE_FRAME_KINDS = {'CODE_IMAGE', 'HOSPITAL_LOGO'}


def verifier_fingerprint():
    parts = [code_fingerprint.code_hashes(code_fingerprint.VERIFIER), ocr_settings_fingerprint()]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def _review_digest(review):
    return hashlib.sha256(json.dumps(review, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def content_digest(review):
    content = copy.deepcopy(review)
    content.pop('revision', None)
    for page in content['pages']:
        page.pop('reviewed', None)
        page.pop('note', None)
    return _review_digest(content)


def _seeds(review):
    seeds = {}
    patterns = {
        'DATE_OF_BIRTH': recognizers.DATE,
        'YEAR_OF_BIRTH': recognizers.YEAR,
        'PHONE_NUMBER_VN': recognizers.PHONE,
    }
    for page in review['pages']:
        for q in page['proposals']:
            kind = q['kind']
            value = q.get('text', '')
            # One word of the folder name, masked where it stood in a pair; searched alone it hits clinical words.
            if q.get('rule') == 'qc_feedback:qc_folder_name_pair':
                continue
            if q['selected'] and kind in PII_TYPES and recognizers._valid(kind, value):
                if kind in patterns and not re.fullmatch(patterns[kind], value):
                    continue
                seeds.setdefault(kind, set()).add(value)
    return {k: sorted(v) for k, v in seeds.items()}


def _covered(rect, masks):
    remaining = [tuple(rect)]
    for mask in masks:
        parts = []
        for r in remaining:
            a, b, c, d = max(r[0], mask[0]), max(r[1], mask[1]), min(r[2], mask[2]), min(r[3], mask[3])
            if a >= c or b >= d:
                parts.append(r)
                continue
            parts.extend(
                x
                for x in ((r[0], r[1], r[2], b), (r[0], d, r[2], r[3]), (r[0], b, a, d), (c, b, r[2], d))
                if x[0] < x[2] and x[1] < x[3]
            )
        remaining = parts
    return not remaining


def _masks(page, skip=frozenset()):
    return [
        r for q in page['proposals'] if q['selected'] and q['kind'] not in {'WATERMARK_TEXT', *skip} for r in q['rects']
    ] + page['manual_rects']


def _blocks_when_unselected(q):
    return q['kind'] in PII_TYPES | DEID_KINDS | {'BARCODE_CANDIDATE'} or q.get('rule', '').startswith('deid_')


def _visible(page, kind, text, rects, rule):
    return dict(
        page=page,
        kind=kind,
        text=text,
        rects=rects,
        score=1,
        rule=rule,
        reason='visible_output_candidate',
        review_status='PENDING_REVIEW',
    )


def leaked_value_findings(review, maps):
    """ID values masked somewhere in this file that the output OCR still reads, on any page."""
    # shortcut: a card number printed in spaced groups fails VAL and is not searched; add it if real files show that.
    values = {
        q['text']: q['kind']
        for page in review['pages']
        for q in page['proposals']
        if q['selected']
        and q['kind'] in {'PATIENT_ID', 'MEDICAL_RECORD_ID', 'HEALTH_INSURANCE_ID'}
        and page_rules.VAL.match(q.get('text', ''))
    }
    return [
        _visible(pn, kind, value, pdf_text.span_rects(chars, *m.span()), 'qc_leaked_value')
        for pn, (text, chars) in sorted(maps.items())
        for value, kind in sorted(values.items())
        # [^\W_] is any letter or digit: the value must not be part of a longer number or word.
        for m in re.finditer(rf'(?<![^\W_]){re.escape(value)}(?![^\W_])', text, re.IGNORECASE)
    ]


def _neighbours(first, second):
    """True if `second` follows `first` on the same line, or wraps to the line just below."""
    if not first or not second:
        return False
    a, b = fitz.Rect(first[0]), fitz.Rect(second[0])
    height = a.height
    if min(a.y1, b.y1) - max(a.y0, b.y0) > min(height, b.height) / 2:
        return -height <= b.x0 - a.x1 <= 3 * height
    # A wrapped word never starts right of the first one's end: that is another column.
    return height / 2 < b.y0 - a.y0 <= 2 * height and b.x0 <= a.x1


def folder_name_findings(pn, text, chars, names):
    """Neighbouring capitalised words in the patient folder name's own order.

    These are masked without a human, and folded clinical phrases collide with name words, so one word alone,
    lowercase words or another order never count.
    """
    fold = lambda value: recognizers._strip_accents(value).lower()
    pairs = {
        pair
        for name in names
        for tokens in [fold(name).split()]
        for pair in zip(tokens, tokens[1:])
        if min(map(len, pair)) >= 2
    }
    core = lambda value: re.sub(r'^[\W_]+|[\W_]+$', '', value)
    # A label glued to a word ('ten:Mai') is not part of it; outer punctuation goes first so 'Mai:' keeps the word.
    words = [(m, core(core(unicodedata.normalize('NFC', m[0])).rsplit(':', 1)[-1])) for m in re.finditer(r'\S+', text)]
    hits = {}
    for i, ((m, a), (n, b)) in enumerate(zip(words, words[1:])):
        if a[:1].isupper() and b[:1].isupper() and (fold(a), fold(b)) in pairs:
            first, second = pdf_text.span_rects(chars, *m.span()), pdf_text.span_rects(chars, *n.span())
            if _neighbours(first, second):
                hits.update({i: first, i + 1: second})
    return [
        _visible(pn, 'PATIENT_NAME', words[i][1], rects, 'qc_folder_name_pair') for i, rects in sorted(hits.items())
    ]


def _has_ink(pix, rects, threshold):
    samples = pix.samples_mv
    stride = pix.stride
    n = pix.n
    bounds = fitz.IRect(pix.irect)
    for r in rects:
        box = (fitz.Rect(r) * fitz.Matrix(200 / 72, 200 / 72)).irect
        if box.is_empty or not bounds.contains(box):
            return True
        if any(
            min(samples[y * stride + box.x0 * n : y * stride + box.x1 * n], default=255) < threshold
            for y in range(box.y0, box.y1)
        ):
            return True
    return False


def verify_output(
    job: Path, pdf: Path, *, expected_revision: int, ocr_workers: int, render_workers: int = 1, progress_cb=None
) -> dict:
    job = Path(job)
    pdf = Path(pdf)
    start = time.perf_counter()
    review = store.ensure_job(job)
    if type(expected_revision) is not int or review['revision'] != expected_revision:
        raise ValueError('Review revision changed before verification')
    digest = store.sha(pdf)
    fingerprint = verifier_fingerprint()
    review_hash = _review_digest(review)
    cache = job / 'output_verification_private.json'
    identity = dict(
        pdf_sha256=digest,
        job_id=review['job_id'],
        revision=expected_revision,
        policy=review['policy'],
        verifier_fingerprint=fingerprint,
        review_sha256=review_hash,
        content_sha256=content_digest(review),
    )
    if cache.exists():
        old = json.loads(cache.read_text(encoding='utf8'))
        if all(old.get(k) == v for k, v in identity.items()):
            return old
        if all(old.get(k) == v for k, v in identity.items() if k not in {'revision', 'review_sha256'}):
            current = json.loads((job / 'review.json').read_text(encoding='utf8'))
            if _review_digest(current) != review_hash or store.sha(pdf) != digest:
                raise ValueError('PDF or review changed')
            rebound = {**old, **identity, 'reused_ocr': True}
            store.save_json(cache, rebound)
            return rebound
    expected = len(review['pages'])
    findings = []
    unreadable = []
    nonblank = set()
    erased_source = set()
    with fitz.open(pdf) as doc:
        structural = len(doc) == expected and doc.embfile_count() == 0
        for pn, page in enumerate(doc, 1):
            structural = (
                structural
                and not page.get_text().strip()
                and not list(page.annots() or [])
                and not list(page.widgets() or [])
            )
            if pn <= expected:
                ref = review['pages'][pn - 1]
                structural = (
                    structural
                    and abs(page.rect.width - ref['width']) < 0.02
                    and abs(page.rect.height - ref['height']) < 0.02
                )
        pages = list(range(1, len(doc) + 1))
    maps = {}
    if structural:
        with tempfile.TemporaryDirectory(prefix='verify_', dir=job) as temporary:
            render._render_scan_pages(pdf, pages, 200, temporary, max_workers=render_workers)
            maps = ocr_pdf_pages(
                pdf,
                pages,
                dpi=200,
                pre_rendered_dir=Path(temporary),
                max_workers=ocr_workers,
                progress_cb=(lambda done, total: progress_cb(f'Kiểm PDF {done}/{total} trang'))
                if progress_cb
                else None,
            )
            for ref in review['pages']:
                cells = [
                    q for q in ref['proposals'] if q['selected'] and q.get('rule') == 'explicit_identity_column_cell'
                ]
                masks = _masks(ref, IMAGE_FRAME_KINDS)
                painted = _masks(ref)
                near = []
                for q in ref['proposals']:
                    if not _blocks_when_unselected(q) or q['selected'] or not q['rects']:
                        continue
                    if all(_covered(r, masks) for r in q['rects']):
                        continue
                    # OCR boxes can overshoot a selected field by a fraction of a point; pixels must prove the whole box blank.
                    # Image frames count here only because the pixel proof below decides.
                    if all(
                        r[2] - r[0] > 1
                        and r[3] - r[1] > 1
                        and _covered([r[0] + 0.5, r[1] + 0.5, r[2] - 0.5, r[3] - 0.5], painted)
                        for r in q['rects']
                    ):
                        near.append(q)
                if not cells and not near:
                    continue
                pix = fitz.Pixmap(str(Path(temporary) / f"{ref['page']}.png"))
                for q in near:
                    if not _has_ink(pix, q['rects'], 250):
                        erased_source.add((ref['page'], q['id']))
                for q in cells:
                    if _has_ink(pix, q['rects'], 220):
                        findings.append(
                            dict(
                                page=ref['page'],
                                kind='SIGNATURE_REGION',
                                text='Ô định danh còn nét trên PDF xuất',
                                rects=q['rects'],
                                score=1,
                                rule=q['rule'],
                                reason='identity_cell_not_blank',
                                review_status='PENDING_REVIEW',
                            )
                        )
        # Only OCR-empty pages need a blankness proof; do not rasterize every page twice.
        column_findings = {}
        with fitz.open(pdf) as doc:
            for pn in pages:
                if pn in maps and not maps[pn][0].strip():
                    pixels = doc[pn - 1].get_pixmap(dpi=200, colorspace=fitz.csRGB, alpha=False).samples
                    if pixels.count(255) != len(pixels):
                        nonblank.add(pn)
                if pn in maps and maps[pn][0].strip():
                    column_findings[pn] = signatures.signature_column_proposals(
                        *maps[pn], doc[pn - 1].rect, page=doc[pn - 1]
                    )
        unreadable = [pn for pn in pages if pn not in maps or (not maps[pn][0].strip() and pn in nonblank)]
        seeds = _seeds(review)
        texts = [maps.get(pn, ('', []))[0] for pn in pages]
        validator = lambda index, f: name_rules.name_geometry_valid(f, maps.get(index + 1, ('', []))[1])
        found, _ = recognizers.analyze_hmu_document(texts, external_seeds=seeds, _finding_validator=validator)
        for pn, fs in enumerate(found, 1):
            text, chars = maps.get(pn, ('', []))
            ref = review['pages'][pn - 1]
            for q in column_findings.get(pn, []):
                findings.append(
                    dict(
                        page=pn,
                        kind=q['kind'],
                        text=q['text'],
                        rects=q['rects'],
                        score=q['score'],
                        rule=q['rule'],
                        reason='visible_output_candidate',
                        review_status='PENDING_REVIEW',
                    )
                )
            extra = proposals.additional_findings(text, seeds)
            recognizers._check_name_geometry(extra, lambda f: name_rules.name_geometry_valid(f, chars))
            for f in fs + extra:
                if f.entity_type not in PII_TYPES:
                    continue
                findings.append(
                    dict(
                        page=pn,
                        kind=f.entity_type,
                        text=f.text,
                        rects=pdf_text.span_rects(chars, f.start, f.end),
                        score=f.score,
                        rule=f.rule,
                        reason='visible_output_candidate',
                        review_status=f.review_status,
                    )
                )
        findings += leaked_value_findings(review, maps)
        names = review.get('case_seeds', {}).get('PATIENT_NAME', [])
        for pn, (text, chars) in sorted(maps.items()):
            findings += folder_name_findings(pn, text, chars, names)
        for page in review['pages']:
            masks = _masks(page, IMAGE_FRAME_KINDS)
            for q in page['proposals']:
                if (
                    _blocks_when_unselected(q)
                    and not q['selected']
                    and (page['page'], q['id']) not in erased_source
                    and not all(_covered(r, masks) for r in q['rects'])
                ):
                    findings.append(
                        dict(
                            page=page['page'],
                            kind=q['kind'],
                            text=q.get('text', ''),
                            rects=q['rects'],
                            score=q.get('score'),
                            rule=q.get('rule', ''),
                            reason='unselected_source_candidate',
                            proposal_id=q['id'],
                        )
                    )
    unique = {}
    for finding in findings:
        key = hashlib.sha256(
            json.dumps(
                {k: finding.get(k) for k in ('page', 'kind', 'text', 'rects', 'reason')},
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()[:20]
        unique[key] = {'id': key, **finding}
    result = {
        **identity,
        'pages_expected': expected,
        'pages_checked': len(set(maps) & set(pages)),
        'findings': list(unique.values()),
        'unreadable_pages': unreadable,
        'structural_ok': bool(structural),
        'status': 'FAIL'
        if not structural
        else ('NEEDS_REVIEW' if unique or unreadable or set(maps) != set(pages) else 'PASS'),
        'seconds': time.perf_counter() - start,
        'scope': 'Visible PDF OCR plus source candidates; not exhaustive independent PII ground truth',
    }
    current = json.loads((job / 'review.json').read_text(encoding='utf8'))
    if _review_digest(current) != review_hash or store.sha(pdf) != digest:
        raise ValueError('PDF or review revision changed during verification')
    store.save_json(cache, result)
    return result
