"""Port of /deid skill scripts 8–12 as page-level proposals; run inside engine.prepare so QC verifies them."""
import re
import unicodedata
from pathlib import Path

import fitz

from hmu_recognizers import _strip_accents

HOSP = re.compile(r'(?i)b[ệe]nh\s*vi[ệe]n|hanoi medical|university hospital|n[ơo]i tri th[ứu]c|s[ởo] y t[ếe]|tr[ưu][ờo]ng đ[ạa]i h[ọo]c|^bm\.\d|m[ẫa]u th[ưu][ờo]ng|^khoa\s+(?!/)[^:]*$|vilas|accreditation')
# HOSP's literal đ misses unaccented "dai hoc", so lines without any diacritic use a folded copy instead.
_HOSP_FOLDED = re.compile(_strip_accents(HOSP.pattern))
# One of these right before the keyword means clinical narrative ("chuyen tu benh vien ..."), not a letterhead.
_NARRATIVE_LEAD = re.compile(r'\b(?:dieu tri tai|nhap vien tai|vao vien tai|ra vien tai|chuyen den|chuyen tu|den tu|chuyen vien tu|chuyen tuyen tu)[\W_]*$')

LABEL = re.compile(r'(?i)(m[ãa]\s*s[ốo]\s*m[ẫa]u|m[ãa]\s*k[ếe]t\s*n[ốo]i|s[ốo]\s*h[ồo]\s*s[ơo]\s*/\s*s[ốo]\s*ba|(m[ãa]|s[ốo])\s*(s[ốo]\s*)?(b[ệe]nh\s*ph[ẩa]m|h[ồo]\s*s[ơo]|hs|bp))\s*[:/]?$')
VAL = re.compile(r'^(?=.*\d)[A-Za-z0-9][A-Za-z0-9\-/.]{3,}$')
ID_LABEL = re.compile(r'(?i)m[ãa]\s*(nb|bn|ng[ưu][ờo]i\s*b[ệe]nh|b[ệe]nh\s*nh[âa]n|kh[áa]ch\s*h[àa]ng)\s*:?$')
ID_VAL = re.compile(r'^\d{6,}$')
# A d/m/yyyy date anywhere inside a value rules it out.
_DATE_INSIDE = re.compile(r'\d{1,2}([/.\-])\d{1,2}\1(?:19|20)\d{2}')
# The rest is matched against the whole value.
_DATE = r'\d{1,2}[/.\-]\d{1,2}(?:[/.\-](?:\d{4}|\d{2}))?|\d{1,2}[/.\-](?:19|20)\d{2}|\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2}'
_TIME = r'\d{1,2}[hg]\d{2}(?:(?:ph|p|m)(?:\d{2}s?)?)?'
_UNIT = r'(?:ui|iu|miu|mui|u|mcg|mg|ug|ng|pg|kg|g|ml|dl|ul|l|mmol|umol|nmol|pmol|mol|meq|mm|cm|copies|cells|cfu|tb|vnd|dong)'
_NOT_CODE = re.compile(
    rf'(?i)(?:{_DATE}|{_TIME})(?:-(?:{_DATE}|{_TIME}))*'
    r'|\d+(?:\.\d+)+'  # decimals and dot-grouped amounts
    r'|[\d./\-]*\d-\d[\d./\-]*'  # digit-hyphen-digit ranges with no letters
    rf'|\d+(?:[.\-]\d+)*(?:/?{_UNIT}){{1,3}}')  # a quantity with its unit; the cap bounds backtracking
_EDGE_PUNCT = ',.;:()'


def proposal(kind: str, rects: list, text: str, rule: str, provenance: str) -> dict:
    """A review proposal without `id`; the engine assigns it."""
    return dict(kind=kind, text=text, rule=rule, review_status='PENDING_REVIEW', score=.99,
                rects=[[round(v, 3) for v in r] for r in rects], selected=True, clinical_overlap=False,
                provenance=provenance)


def lines_of(page):
    """Yield each text line's get_text('words') tuples, left to right."""
    lines = {}
    for word in page.get_text('words'):
        lines.setdefault(word[5:7], []).append(word)
    for words in lines.values():
        yield sorted(words, key=lambda w: w[0])


def header_proposals(page) -> list:
    width, height = page.rect.width, page.rect.height
    out = []
    for words in lines_of(page):
        text = ' '.join(w[4] for w in words)
        nfc = unicodedata.normalize('NFC', text)
        folded = _strip_accents(nfc)
        box = [min(w[0] for w in words), min(w[1] for w in words), max(w[2] for w in words), max(w[3] for w in words)]
        # Not for accented lines: folding turns "máu thường" (a blood test) into "mẫu thường".
        match = (_HOSP_FOLDED if nfc == folded else HOSP).search(nfc)
        # Form codes and unit names also sit top-right; only lines over 8 words must start in the left half.
        if (box[1] < .14 * height and (len(words) <= 8 or box[0] < .5 * width) and match and not folded.lower().startswith('phieu')
                and not _NARRATIVE_LEAD.search(_strip_accents(nfc[:match.start()]).lower())):
            out.append(proposal('HOSPITAL_HEADER', [box], text, 'deid_hospital_header', 'Tiêu chí /deid: tên bệnh viện ở đầu trang'))
    for image in page.get_image_info():
        x0, y0, x1, y1 = image['bbox']
        w, h = x1 - x0, y1 - y0
        # With both sides >= 80, only images up to 160 wide are logos; wider ones are pictures.
        if y1 < .15 * height and h <= 120 and w < .5 * width and not (min(w, h) >= 80 and w > 160):
            out.append(proposal('HOSPITAL_LOGO', [image['bbox']], 'Logo đầu trang', 'deid_hospital_logo', 'Tiêu chí /deid: logo ở đầu trang'))
    return out


def code_image_proposals(page) -> list:
    width, height = page.rect.width, page.rect.height
    out = []
    for image in page.get_image_info():
        x0, y0, x1, y1 = image['bbox']
        w, h = x1 - x0, y1 - y0
        # Below the letterhead, a wide flat image may be a strip of the scan itself; masking it blanks content.
        barcode = w >= 2.5 * h and h <= 70 and w >= 25 and (w <= .6 * width or y1 < .15 * height)
        if not (w >= .9 * width and h >= .9 * height) and (barcode or (12 < w < 80 and 12 < h < 80)):
            out.append(proposal('CODE_IMAGE', [image['bbox']], 'Ảnh mã vạch/QR', 'deid_code_image', 'Tiêu chí /deid: ảnh cỡ mã vạch/QR'))
    return out


def _labelled_values(page, label, accept, fallback, reach=None) -> set:
    """Per label hit: the first acceptable word among the next `reach` words on its line (None: all of them),
    else among `fallback(words, start, end)`."""
    lines = list(lines_of(page))
    words = [word for line in lines for word in line]
    found = set()
    for line in lines:
        for i, end in enumerate(line):
            window = line[max(0, i - 3):i + 1]
            text = unicodedata.normalize('NFC', ' '.join(w[4] for w in window))
            match = label.search(text)
            if not match:
                continue
            start = window[text[:match.start()].count(' ')]
            # Detached colons, slashes and dot leaders do not count as words.
            following = [w for w in line[i + 1:] if any(c.isalnum() for c in w[4])][:reach]
            for word in following + fallback(words, start, end):
                value = word[4].strip(_EDGE_PUNCT)
                if accept(value):
                    found.add(value)
                    break
    return found


def _is_code(value: str) -> bool:
    # A false code is erased from every file in the patient folder, so doubtful shapes are rejected.
    return (bool(VAL.match(value)) and sum(c.isdigit() for c in value) >= 6
            and not _DATE_INSIDE.search(value) and not _NOT_CODE.fullmatch(value.rstrip('-/')))


def _code_fallback(words, start, end) -> list:
    near = [w for w in words if w[0] - end[2] <= 200]  # real values start within 200pt of the label's end
    # MuPDF can split one row into several lines of one block, so compare (block, line), not the block alone.
    right = [w for w in near if w[5:7] != end[5:7] and abs(w[1] - end[1]) < 4 and w[0] >= end[2]]
    below = [w for w in near if w[1] - end[1] >= 4 and w[1] - end[3] <= 25 and w[0] >= start[0] - 60]
    return sorted(right, key=lambda w: w[0]) + sorted(below, key=lambda w: (w[1], w[0]))


def _id_fallback(words, start, end) -> list:
    return sorted((w for w in words if abs(w[1] - end[1]) < 4 and 0 <= w[0] - end[2] <= 90), key=lambda w: w[0])


def code_values(page) -> set:
    """Record and specimen code values that follow a label; a '/'-joined one also counts part by part."""
    found = _labelled_values(page, LABEL, _is_code, _code_fallback)
    parts = {part.strip(_EDGE_PUNCT) for value in found for part in value.split('/')}
    return found | {part for part in parts if _is_code(part)}


def patient_id_values(page) -> set:
    return _labelled_values(page, ID_LABEL, ID_VAL.match, _id_fallback, reach=2)


def folder_values(folder: Path) -> dict:
    """Labelled values from the text layer of every PDF directly in `folder`."""
    codes, ids = set(), set()
    for path in folder.glob('*.pdf'):
        try:
            with fitz.open(path) as doc:
                if doc.needs_pass:
                    continue
                for page in doc:
                    codes |= code_values(page)
                    ids |= patient_id_values(page)
        except (OSError, RuntimeError, ValueError, fitz.mupdf.FzErrorBase):
            continue  # an unreadable file only contributes no values
    return {'MEDICAL_RECORD_ID': sorted(codes), 'PATIENT_ID': sorted(ids)}


def value_proposals(page, values: dict) -> list:
    """One proposal per known value (any case) in each word where no letter or digit touches it, labelled or not."""
    kinds = {value: kind for kind, found in values.items() for value in found}
    # [^\W_] is any letter or digit, accented ones included.
    patterns = {value: re.compile(rf'(?<![^\W_]){re.escape(value)}(?![^\W_])', re.IGNORECASE) for value in kinds}
    out = []
    for word in page.get_text('words'):
        box = fitz.Rect(word[:4])
        for value, pattern in patterns.items():
            if pattern.search(word[4]):
                hits = [r for r in page.search_for(value) if (r.tl + r.br) / 2 in box]
                out.append(proposal(kinds[value], hits or [box], value, 'deid_repeated_value',
                                    'Tiêu chí /deid: mã người bệnh/mã hồ sơ, kể cả chỗ lặp trong folder'))
    return out
