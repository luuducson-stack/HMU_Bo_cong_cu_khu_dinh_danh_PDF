"""Job folder storage: hashes, review.json read/validate/save, and the checks that refuse unsafe reviews."""

import hashlib
import json
import math
import secrets
from pathlib import Path

import fitz

from hmu import POLICY
from hmu.detect.recognizers import protected_hits
from hmu.ocr import ocr_pdf_pages, ocr_settings_fingerprint
from hmu.pdf.text import char_map, combine_page_maps, span_rects


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as src:
        for block in iter(lambda: src.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def save_json(path, data):
    path = Path(path)
    temp = path.with_suffix('.tmp')
    # Whitespace only: the C encoder (no indent) is ~4x faster, and review.json is rewritten on every page save.
    compact = path.parent.name == 'analysis_private' or path.name == 'review.json'
    temp.write_text(
        json.dumps(data, ensure_ascii=False, indent=None if compact else 2, separators=(',', ':') if compact else None),
        encoding='utf-8',
    )
    import time

    for attempt in range(51):
        try:
            temp.replace(path)
            break
        except PermissionError as exc:
            if getattr(exc, 'winerror', None) not in {5, 32, 33} or attempt == 50:
                raise
            time.sleep(0.02)


class ReviewError(ValueError):
    """A refusal that knows where it happened; `where` (page, kind, rect, code, pages, file) is shown to the user in Vietnamese."""

    def __init__(self, message, **where):
        super().__init__(message)
        self.where = where


def validate_redaction_regions(rects, protected_rects, pn, labels=None, page=None):
    for i, r in enumerate(rects):
        for pr in protected_rects:
            if fitz.Rect(r).intersects(fitz.Rect(pr)):
                code = ' '.join(page.get_textbox(fitz.Rect(pr)).split())[:24] if page is not None else ''
                raise ReviewError(
                    f'Clinical overlap on page {pn}; correct the selected region',
                    page=pn,
                    kind=labels[i] if labels else None,
                    rect=[round(v) for v in r],
                    code=code,
                )


# Parsed analysis files `ensure_job` may keep for the caller while the text of the kept files stays under this size.
ANALYSIS_KEEP_BYTES = 8 << 20


def ensure_job(job, analyses=None):
    """Load and check review.json. If `analyses` is a dict it receives {page: parsed analysis} of the pages read, as
    long as they total under ANALYSIS_KEEP_BYTES, so a caller that needs them next does not parse them again."""
    job = Path(job)
    kept = 0
    data = json.loads((job / 'review.json').read_text(encoding='utf8'))
    changed = False
    if data.get('policy') != POLICY:
        raise ValueError('Redaction policy changed; prepare a new job from the original PDF')
    if data.get('watermarks_removed'):
        data['status'] = 'SOURCE_RECHECK_REQUIRED'
    if 'job_id' not in data:
        data.update(schema_version=2, job_id=secrets.token_hex(16), revision=0)
        changed = True
    with fitz.open(job / 'working_private.pdf') as doc:
        if sha(job / 'working_private.pdf') != data['working_sha256']:
            raise ValueError('Working PDF changed; refuse export')
        for pn, page in enumerate(doc, 1):
            ap = job / 'analysis_private' / f'{pn}.json'
            if not ap.exists():
                text, chars = char_map(page)
                native_length = len(text)
                ocr_used = not text.strip() or bool(page.get_image_info())
                if ocr_used:
                    ot, oc = ocr_pdf_pages(job / 'working_private.pdf', [pn])[pn]
                    if page.rotation:
                        rotation_matrix = page.rotation_matrix
                        oc = [(a, line, tuple(fitz.Rect(bb) * rotation_matrix), ch) for a, line, bb, ch in oc]
                    text, chars = combine_page_maps((text, chars), (ot, oc))
                protected = [
                    r for kind, a, b, _ in protected_hits(text) if kind == 'ICD10' for r in span_rects(chars, a, b)
                ]
                ap.parent.mkdir(exist_ok=True)
                save_json(
                    ap,
                    dict(
                        text=text,
                        chars=chars,
                        native_length=native_length,
                        ocr_settings_fingerprint=ocr_settings_fingerprint() if ocr_used else None,
                        protected_rects=protected,
                        source_fingerprint=data['working_sha256'],
                    ),
                )
                data['pages'][pn - 1]['reviewed'] = False
                changed = True
            raw = ap.read_text(encoding='utf8')
            analysis = json.loads(raw)
            if analyses is not None and kept + len(raw) <= ANALYSIS_KEEP_BYTES:
                kept += len(raw)
                analyses[pn] = analysis
            if (
                analysis.get('ocr_settings_fingerprint')
                and analysis['ocr_settings_fingerprint'] != ocr_settings_fingerprint()
            ):
                raise ValueError('OCR settings changed; prepare again')
            if analysis['source_fingerprint'] != data['working_sha256']:
                raise ValueError('Analysis fingerprint changed; prepare again')
            data['pages'][pn - 1]['protected_rects'] = analysis['protected_rects']
    if changed:
        save_json(job / 'review.json', data)
    return data


read_review = ensure_job


def validate_review(data, doc):
    if len(data['pages']) != len(doc):
        raise ValueError('Review/PDF page count differs')
    for pn, (review, p) in enumerate(zip(data['pages'], doc), 1):
        if review['page'] != pn:
            raise ValueError('Page order mismatch')
        if hashlib.sha256(p.get_text('text', sort=False).encode()).hexdigest() != review['text_sha256']:
            raise ValueError('Page text changed since preparation')
        for r in [r for q in review['proposals'] if q['selected'] for r in q['rects']] + review['manual_rects']:
            if len(r) != 4 or not all(isinstance(v, (float, int)) and math.isfinite(v) for v in r):
                raise ValueError('Invalid rectangle')
            rect = fitz.Rect(r)
            if rect.is_empty or rect.is_infinite or not p.rect.contains(rect):
                raise ValueError('Rectangle outside page')


def approve_all_pages(job, analyses=None):
    """Mark all pages in a job directory as reviewed=True and persist review.json (`analyses`: see ensure_job)."""
    job = Path(job)
    current = ensure_job(job, analyses)
    current['revision'] += 1
    for page_item in current['pages']:
        page_item['reviewed'] = True
    with fitz.open(job / 'working_private.pdf') as doc:
        validate_review(current, doc)
    save_json(job / 'review.json', current)
    return current
