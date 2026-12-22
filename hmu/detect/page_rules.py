"""Port of /deid skill scripts 8–12 as page-level proposals; run inside engine.prepare so QC verifies them."""

import functools
import math
import re
import unicodedata
from pathlib import Path

import fitz

from hmu.detect.recognizers import SURNAMES, _strip_accents
from hmu.pdf.files import by_extension
from hmu.pdf.text import page_image_info, page_words

HOSP = re.compile(
    r'(?i)b[ệe]nh\s*vi[ệe]n|hanoi medical|university hospital|n[ơo]i tri th[ứu]c|s[ởo] y t[ếe]|tr[ưu][ờo]ng đ[ạa]i h[ọo]c|^bm\.\d|m[ẫa]u th[ưu][ờo]ng|^khoa\s+(?!/)[^:]*$|vilas|accreditation'
)
# HOSP's literal đ misses unaccented "dai hoc", so lines without any diacritic use a folded copy instead.
_HOSP_FOLDED = re.compile(_strip_accents(HOSP.pattern))
_HOSP_OCR = re.compile(r'(?i)b[ce]nh\s*vi[ce]\W?n|\bso\s*y\s*te\b|truong\s*dai\s*hoc|hanoi medical|university hospital')
# One of these right before the keyword means clinical narrative ("chuyen tu benh vien ..."), not a letterhead.
_NARRATIVE_LEAD = re.compile(
    r'\b(?:dieu tri tai|nhap vien tai|vao vien tai|ra vien tai|chuyen den|chuyen tu|den tu|chuyen vien tu|chuyen tuyen tu'
    r'|kinh chuyen|kinh gui|chuyen|gioi thieu den)[\W_]*$'
)

LABEL = re.compile(
    r'(?i)(m[ãa]\s*s[ốo]\s*m[ẫa]u|m[ãa]\s*k[ếe]t\s*n[ốo]i|s[ốo]\s*h[ồo]\s*s[ơo]\s*/\s*s[ốo]\s*ba|(m[ãa]|s[ốo])\s*(s[ốo]\s*)?(b[ệe]nh\s*ph[ẩa]m|h[ồo]\s*s[ơo]|hs|bp))\s*[:/]?$'
)
VAL = re.compile(r'^(?=.*\d)[A-Za-z0-9][A-Za-z0-9\-/.]{3,}$')
ID_LABEL = re.compile(r'(?i)m[ãa]\s*(nb|bn|ng[ưu][ờo]i\s*b[ệe]nh|b[ệe]nh\s*nh[âa]n|kh[áa]ch\s*h[àa]ng)\s*:?$')
ID_VAL = re.compile(r'^\d{6,}$')
# A date or time inside a value. The digit boundaries stop the tail of a code number reading as a day.
_STAMP = re.compile(
    # d/m/yyyy and d/m/yy; a "yy" followed by a full year is really the month (`mm3/12/03/2026`).
    r'(?i)(?<!\d)(?:\d{1,2}([/.\-])\d{1,2}\1(?:(?:19|20)\d{2}|\d{2}(?!\1(?:19|20)\d{2}))'
    r'|(?:19|20)\d{2}([/.\-])\d{1,2}\2\d{1,2}'  # y-m-d
    r'|\d{1,2}[/.\-](?:19|20)\d{2}'  # m/yyyy
    r'|\d{1,2}[hg]\d{2}'  # 14h30
    r')(?!\d)'
)
_UNIT = (
    r'(?:ui|iu|miu|mui|u|mcg|mg|ug|ng|pg|kg|g|ml|dl|ul|fl|l|mmol|umol|nmol|pmol|mol|meq|mmhg'
    r'|(?:mm|cm|um)[23]?|m[23]|copies|cells|cfu|tb|vnd|dong)'
)
# A number or range with its unit; the cap bounds backtracking.
_QUANTITY = re.compile(rf'(?i)\d+(?:[.\-]\d+)*(?:/?{_UNIT}){{1,3}}')
# Other shapes that are never a code, matched against a whole value.
_DAY = r'\d{1,2}[/.\-]\d{1,2}(?:[/.\-](?:\d{4}|\d{2}))?'
_NOT_CODE = re.compile(
    rf'(?:{_DAY})(?:-(?:{_DAY}))*'  # what _STAMP misses: ranges without a year, mixed separators
    r'|\d+(?:\.\d+)+'  # decimals and dot-grouped amounts
    r'|[\d./\-]*\d-\d[\d./\-]*'
)  # digit-hyphen-digit ranges with no letters
_EDGE_PUNCT = ',.;:()'

BHYT_CARD = re.compile(r'^[A-Za-z]{2}\d{10,15}$')
BHYT_LABEL = re.compile(r'(?i)b\.?h\.?y\.?t\)?:?$')
BHYT_PART = re.compile(r'^(?:[A-Za-z]{2}\d*|\d+)$')
# 2-3 capitals: one letter is an organism name (E.Coli, H.Pylori). The excluded prefixes start places, exams,
# vessels, viruses, genetic and other clinical terms.
SHORT = re.compile(
    r'^\(?((?!(?:TP|TX|CT|MRI|XQ|SA|XN|ECG|EKG|TM|ĐM|HCV|HBV|HAV|HEV|HIV|DNA|RNA|HP)\.)'
    r'[A-ZĐ]{2,3}\.[A-ZÀ-ỸĐ][a-zà-ỹđ]+)\)?[.,;]?$'
)
_CLOCK = re.compile(r'\d:\d\d')
CAPTIONS = ('ghi ro ho ten', 'chu ky', 'ky ten', 'ky va ghi')
_INK = bytes(value < 250 for value in range(256))  # translate table: 1 for ink, 0 for paper


def proposal(kind: str, rects: list, text: str, rule: str, provenance: str) -> dict:
    """A review proposal without `id`; the engine assigns it."""
    return dict(
        kind=kind,
        text=text,
        rule=rule,
        review_status='PENDING_REVIEW',
        score=0.99,
        rects=[[round(v, 3) for v in r] for r in rects],
        selected=True,
        clinical_overlap=False,
        provenance=provenance,
    )


def lines_of(page):
    """Yield each text line's get_text('words') tuples, left to right."""
    lines = {}
    for word in page_words(page):
        lines.setdefault(word[5:7], []).append(word)
    for words in lines.values():
        yield sorted(words, key=lambda w: w[0])


def header_proposals(page) -> list:
    width, height = page.rect.width, page.rect.height
    out = header_proposals_text(page)
    for image in page_image_info(page):
        x0, y0, x1, y1 = image['bbox']
        w, h = x1 - x0, y1 - y0
        # With both sides >= 80, only images up to 160 wide are logos; wider ones are pictures.
        if y1 < 0.15 * height and h <= 120 and w < 0.5 * width and not (min(w, h) >= 80 and w > 160):
            out.append(
                proposal(
                    'HOSPITAL_LOGO',
                    [image['bbox']],
                    'Logo đầu trang',
                    'deid_hospital_logo',
                    'Tiêu chí /deid: logo ở đầu trang',
                )
            )
    return out


def header_proposals_text(page, ocr=False) -> list:
    width, height = page.rect.width, page.rect.height
    out = []
    for words in lines_of(page):
        text = ' '.join(w[4] for w in words)
        nfc = unicodedata.normalize('NFC', text)
        folded = _strip_accents(nfc)
        box = [min(w[0] for w in words), min(w[1] for w in words), max(w[2] for w in words), max(w[3] for w in words)]
        # Not for accented lines: folding turns "máu thường" (a blood test) into "mẫu thường".
        # OCR of photographs garbles accents and letters ("Sö Y TÉ", "BCNH VIC.N"): match those folded and loosely.
        match = _HOSP_OCR.search(folded) if ocr else (_HOSP_FOLDED if nfc == folded else HOSP).search(nfc)
        # Form codes and unit names also sit top-right; only lines over 8 words must start in the left half. The band
        # stops at 120pt: a body sentence lower on a tall page is not a letterhead. No word cap: OCR and some forms put
        # the hospital and the national motto on one line.
        if (
            box[1] < min(0.14 * height, 120)
            and (len(words) <= 8 or box[0] < 0.5 * width)
            and match
            and not folded.lower().startswith('phieu')
            and not _NARRATIVE_LEAD.search(_strip_accents(nfc[: match.start()]).lower())
        ):
            out.append(
                proposal(
                    'HOSPITAL_HEADER', [box], text, 'deid_hospital_header', 'Tiêu chí /deid: tên bệnh viện ở đầu trang'
                )
            )
    return out


def _qr_like(page, bbox) -> bool:
    """A black-and-white module grid: mostly dark and light pixels, about half of them dark, many flips along a row.
    Photos (colour), ramps (mid tones), text (little ink) and solid boxes (all dark) fail one of these. Real QRs
    (dot18/19, ~88pt, 37 found) have 0.82-0.87 dark + light: a logo and soft edges are mid tones."""
    pix = page.get_pixmap(dpi=100, clip=fitz.Rect(bbox), colorspace=fitz.csRGB, alpha=False)
    width, count, s = pix.width, pix.width * pix.height, pix.samples
    if not count:  # the image lies outside the page
        return False
    pixels = list(zip(s[0::3], s[1::3], s[2::3]))
    states = [1 if max(px) < 100 else 0 if min(px) > 180 else None for px in pixels]
    dark, light = states.count(1), states.count(0)
    if (
        dark + light < 0.75 * count
        or not 0.25 * count <= dark <= 0.70 * count
        or sum(max(px) - min(px) > 60 for px in pixels) > 0.10 * count
    ):
        return False
    rows = range(0, pix.height, 3)
    flips = 0
    for y in rows:
        row = [v for v in states[y * width : (y + 1) * width] if v is not None]
        flips += sum(a != b for a, b in zip(row, row[1:]))
    return flips >= 8 * len(rows)


def code_image_proposals(page) -> list:
    width, height = page.rect.width, page.rect.height
    out = []
    for image in page_image_info(page):
        x0, y0, x1, y1 = image['bbox']
        w, h = x1 - x0, y1 - y0
        # Below the letterhead, a wide flat image may be a strip of the scan itself; masking it blanks content.
        barcode = w >= 2.5 * h and h <= 70 and w >= 25 and (w <= 0.6 * width or y1 < 0.15 * height)
        small = min(w, h) < 80 and max(w, h) < 240 and w > 12 and h > 12  # QR codes, stamps, handwritten signatures
        # A bank, payment or invoice-lookup QR is shown big; only a near-square image that looks like a QR is checked.
        qr = (
            not (barcode or small)
            and 0.8 * h <= w <= 1.25 * h
            and min(w, h) >= 80
            and max(w, h) <= 320
            and _qr_like(page, image['bbox'])
        )
        if not (w >= 0.9 * width and h >= 0.9 * height) and (barcode or small or qr):
            out.append(
                proposal(
                    'CODE_IMAGE',
                    [image['bbox']],
                    'Ảnh mã QR' if qr else 'Ảnh mã vạch/QR',
                    'deid_qr_image' if qr else 'deid_code_image',
                    'Tiêu chí /deid: mã QR (thanh toán/ngân hàng/tra cứu) che dù lớn'
                    if qr
                    else 'Tiêu chí /deid: ảnh cỡ mã vạch/QR, chữ ký/con dấu',
                )
            )
    return out


def _labelled_values(page, label, values_in, fallback, reach=None) -> set:
    """Per label hit: `values_in` of the first word that yields any, trying the next `reach` words on its line
    (None: all of them), then `fallback(words, start, end)`."""
    lines = list(lines_of(page))
    words = [word for line in lines for word in line]
    found = set()
    for line in lines:
        for i, end in enumerate(line):
            window = line[max(0, i - 3) : i + 1]
            text = unicodedata.normalize('NFC', ' '.join(w[4] for w in window))
            match = label.search(text)
            if not match:
                continue
            start = window[text[: match.start()].count(' ')]
            # Detached colons, slashes and dot leaders do not count as words.
            following = [w for w in line[i + 1 :] if any(c.isalnum() for c in w[4])][:reach]
            for word in following + fallback(words, start, end):
                values = values_in(word[4].strip(_EDGE_PUNCT))
                if values:
                    found |= values
                    break
    return found


def _is_code(value: str) -> bool:
    # A false code is erased from every file in the patient folder, so doubtful shapes are rejected.
    bare = value.rstrip('-/')
    return (
        bool(VAL.match(value))
        and sum(c.isdigit() for c in value) >= 6
        and not _STAMP.search(value)
        and not _NOT_CODE.fullmatch(bare)
        and not _QUANTITY.fullmatch(bare)
    )


def _codes_in(value: str) -> set:
    """One word's codes: itself and its '/' parts. A word holding a date or time gives only the parts clear of it."""
    if _QUANTITY.fullmatch(_STAMP.sub('', value).strip('-/')):
        return set()  # a measurement, even next to a date: no part of it may count
    stamps = [match.span() for match in _STAMP.finditer(value)]
    if not stamps and not _is_code(value):
        return set()
    found = set() if stamps else {value}
    for part in re.finditer(r'[^/]+', value):
        text = part[0].strip(_EDGE_PUNCT)
        # The overlap test matters: `2026-15h`, cut from `12/03/2026-15h`, would pass _is_code on its own.
        if _is_code(text) and not any(a < part.end() and part.start() < b for a, b in stamps):
            found.add(text)
    return found


def _code_fallback(words, start, end) -> list:
    near = [w for w in words if w[0] - end[2] <= 200]  # real values start within 200pt of the label's end
    # MuPDF can split one row into several lines of one block, so compare (block, line), not the block alone.
    right = [w for w in near if w[5:7] != end[5:7] and abs(w[1] - end[1]) < 4 and w[0] >= end[2]]
    below = [w for w in near if w[1] - end[1] >= 4 and w[1] - end[3] <= 25 and w[0] >= start[0] - 60]
    return sorted(right, key=lambda w: w[0]) + sorted(below, key=lambda w: (w[1], w[0]))


def _id_fallback(words, start, end) -> list:
    return sorted((w for w in words if abs(w[1] - end[1]) < 4 and 0 <= w[0] - end[2] <= 90), key=lambda w: w[0])


def code_values(page) -> set:
    """Record and specimen code values that follow a label."""
    return _labelled_values(page, LABEL, _codes_in, _code_fallback)


def patient_id_values(page) -> set:
    return _labelled_values(
        page, ID_LABEL, lambda value: {value} if ID_VAL.match(value) else set(), _id_fallback, reach=2
    )


def folder_values(folder: Path, skipped: list | None = None) -> dict:
    """Labelled values from the text layer of every PDF directly in `folder`; unread files are added to `skipped`."""
    skipped = [] if skipped is None else skipped
    codes, ids = set(), set()
    for path in by_extension(folder.glob('*'), '.pdf'):
        try:
            with fitz.open(path) as doc:
                if doc.needs_pass:
                    skipped.append(path)
                    continue
                for page in doc:
                    if page.rotation:
                        page = PageView(page)
                    codes |= code_values(page)
                    ids |= patient_id_values(page)
        except (OSError, RuntimeError, ValueError, fitz.mupdf.FzErrorBase):
            skipped.append(path)  # an unreadable file only contributes no values
    return {'MEDICAL_RECORD_ID': sorted(codes), 'PATIENT_ID': sorted(ids)}


def value_proposals(page, values: dict) -> list:
    """One proposal per known value (any case) in each word where no letter or digit touches it, labelled or not."""
    kinds = {value: kind for kind, found in values.items() for value in found}
    # [^\W_] is any letter or digit, accented ones included.
    patterns = {value: re.compile(rf'(?<![^\W_]){re.escape(value)}(?![^\W_])', re.IGNORECASE) for value in kinds}
    out = []
    for word in page_words(page):
        box = fitz.Rect(word[:4])
        for value, pattern in patterns.items():
            if pattern.search(word[4]):
                hits = [r for r in page.search_for(value) if (r.tl + r.br) / 2 in box]
                out.append(
                    proposal(
                        kinds[value],
                        hits or [box],
                        value,
                        'deid_repeated_value',
                        'Tiêu chí /deid: mã người bệnh/mã hồ sơ, kể cả chỗ lặp trong folder',
                    )
                )
    return out


def bhyt_proposals(page) -> list:
    """Health insurance card numbers: one card-shaped word, or the parts that follow a BHYT label."""
    out = []
    for words in lines_of(page):
        values = [w[4].strip(_EDGE_PUNCT) for w in words]
        runs = []
        for i, word in enumerate(words):
            if not BHYT_LABEL.search(word[4]):
                continue
            start = i + 1
            while start < len(words) and not any(map(str.isalnum, words[start][4])):  # a detached colon
                start += 1
            end = start
            # Only the first part may start with letters, so a following short word ("Ho ten") ends the run.
            while end < len(words) and BHYT_PART.match(values[end]) and (end == start or values[end][0].isdigit()):
                end += 1
            # Fewer digits is a billing figure or a benefit level, not a card number.
            if sum(c.isdigit() for c in ''.join(values[start:end])) >= 8:
                runs.append(range(start, end))
        taken = {i for run in runs for i in run}
        runs += [range(i, i + 1) for i, value in enumerate(values) if i not in taken and BHYT_CARD.match(value)]
        out += [
            proposal(
                'HEALTH_INSURANCE_ID',
                [words[i][:4] for i in run],
                ' '.join(values[i] for i in run),
                'deid_bhyt',
                'Tiêu chí /deid: số thẻ BHYT',
            )
            for run in runs
        ]
    return out


def staff_short_proposals(page) -> list:
    """Abbreviated staff names ("NV.Thu") and the name after "Người in:"."""
    out = []
    for words in lines_of(page):
        folded = [_strip_accents(w[4]).lower() for w in words]
        for i, word in enumerate(words):
            short = SHORT.match(unicodedata.normalize('NFC', word[4]))
            if short:
                out.append(
                    proposal(
                        'HEALTHCARE_STAFF_NAME',
                        [word[:4]],
                        short[1],
                        'deid_staff_short',
                        'Tiêu chí /deid: tên nhân viên y tế viết tắt',
                    )
                )
            label = 1 if folded[i] == 'in:' else 2 if folded[i : i + 2] == ['in', ':'] else 0  # words in the label
            if not label or not i or not folded[i - 1].endswith('nguoi'):
                continue
            name = []
            for j in range(i + label, len(words)):
                # The print date or time may follow with or without "ngay"; it stays.
                if folded[j].startswith('ngay') or _STAMP.search(folded[j]) or _CLOCK.search(folded[j]):
                    break
                name.append(words[j])
                if folded[j].endswith(','):
                    break
            if name:
                out.append(
                    proposal(
                        'HEALTHCARE_STAFF_NAME',
                        [w[:4] for w in name],
                        ' '.join(w[4] for w in name).rstrip(','),
                        'deid_printed_by',
                        'Tiêu chí /deid: tên người in phiếu',
                    )
                )
    return out


def _folded(word: str) -> str:
    return _strip_accents(unicodedata.normalize('NFC', word)).lower()


def _name_run(words, upper_only=False) -> list:
    """Leading capitalised words of one name: no digits, no wide gap, at most six."""
    run = []
    for w in words[:6]:
        bare = unicodedata.normalize('NFC', w[4]).strip(_EDGE_PUNCT)
        if (
            not bare.replace('.', '').isalpha()
            or not (bare.isupper() if upper_only else bare[0].isupper())
            or run
            and w[0] - run[-1][2] > 20
        ):
            break
        run.append(w)
    return run


# Organisations that can stand where a beneficiary's name does.
_ORG = ('benh', 'cong', 'truong', 'trung', 'ngan', 'kho', 'so')
# Role labels whose value is a staff name (seen leaking in dot16), and titles written before a name.
_STAFF_LABEL = re.compile(r'\b(chu toa|thu ky|danh may|bac si phau thuat|(bs|bac si) chi dinh|tien hanh thu thuat) ?:$')
_STAFF_TITLES = {'CN.', 'ĐD.', 'KTV.', 'DS.'}
# Degrees written together before a name: "Ths.BS", "PGS.TS.BS". A dot is required: bare "BS" starts labels.
_GLUED_TITLE = re.compile(r'(?i)(?:pgs|gs|ts|ths|bs|bscki+|cki+|ds|cn)(?:\.(?:pgs|gs|ts|ths|bs|bscki+|cki+|ds|cn))+\.?')
# A Vietnamese mobile number anywhere in the text, plain or dotted; landlines and longer codes are left alone.
_MOBILE = re.compile(r'0[35789]\d{8}|0[35789]\d{2}[.\s]\d{3}[.\s]\d{3}')


def _mobile_run(word, rest):
    """The words of a mobile number starting here: "(0987654321)", "0912 345 678", "+84 912 345 678"."""
    for n in range(1, 5):
        run = [word] + rest[: n - 1]
        if len(run) < n:
            return []
        text = ''.join(w[4].strip('()[].,;:') for w in run)
        if _MOBILE.fullmatch(re.sub(r'^\+84', '0', text)):
            return run
    return []


def labelled_pii_proposals(page) -> list:
    """Values next to a fixed label that the engine's recognizers miss."""
    out = []

    def add(kind, words, rule):
        if words:
            out.append(
                proposal(
                    kind,
                    [w[:4] for w in words],
                    ' '.join(w[4] for w in words).strip(_EDGE_PUNCT),
                    rule,
                    'Tiêu chí /deid: giá trị sau nhãn',
                )
            )

    lines = list(lines_of(page))
    for words in lines:
        folded = [_folded(w[4]) for w in words]
        for i, word in enumerate(words):
            before = ' '.join(folded[max(0, i - 3) : i + 1])
            rest = words[i + 1 :]
            if re.search(r'\b(sdt( lien he)?|dien thoai lien he) ?:$', before):
                number = []
                for w in rest:
                    if not re.fullmatch(r'[+\d.\-]+', w[4]):
                        break
                    number.append(w)
                if sum(c.isdigit() for w in number for c in w[4]) >= 9:
                    add('PHONE_NUMBER_VN', number, 'deid_phone_label')
            if re.search(r'\bnam sinh ?:$', before) and rest and re.fullmatch(r'(19|20)\d\d[.,;]?', rest[0][4]):
                add('YEAR_OF_BIRTH', rest[:1], 'deid_birth_year')
            if unicodedata.normalize('NFC', word[4]) == 'KS.':
                add('HEALTHCARE_STAFF_NAME', _name_run(rest), 'deid_engineer_name')
            if re.search(r'\b(signed|printed) by ?:$', before):
                add('HEALTHCARE_STAFF_NAME', _name_run(rest), 'deid_signed_by')
            if re.search(r'\bthu huong ?:$', before):
                name = _name_run(rest, upper_only=True)
                if len(name) >= 2 and _folded(name[0][4]) not in _ORG:
                    add('PERSON_NAME', name, 'deid_beneficiary')
            signed_at = re.fullmatch(r'\d{1,2}/\d{1,2}/\d{4},', word[4]) and rest and _folded(rest[0][4]) in SURNAMES
            if (
                _STAFF_LABEL.search(before)
                or signed_at
                or unicodedata.normalize('NFC', word[4]) in _STAFF_TITLES
                or _GLUED_TITLE.fullmatch(unicodedata.normalize('NFC', word[4]))
            ):
                name = _name_run(rest)
                name = name[: next((k for k, w in enumerate(name) if w[4].startswith('(')), len(name))]
                if len(name) >= 2:
                    add('HEALTHCARE_STAFF_NAME', name, 'deid_staff_label')
            add('PHONE_NUMBER_VN', _mobile_run(word, rest), 'deid_mobile_number')
    # A typed name under a signature caption: caption_ink_proposals only covers ink, not text.
    for caption in [box for words in lines for box in _caption_boxes(words)]:
        for words in lines:
            name = _name_run(words)
            if (
                2 <= len(name) == len(words)
                and all(w[4][1:].islower() for w in name)
                and caption.y1 < words[0][1] < caption.y1 + 95
                and caption.x0 - 45 <= (words[0][0] + words[-1][2]) / 2 <= caption.x1 + 45
            ):
                add('HEALTHCARE_STAFF_NAME', name, 'deid_name_under_caption')
    return _unique(out)


def _caption_boxes(words) -> list:
    """Boxes of one line's signature captions; phrases that overlap, or follow within 10pt, make one caption."""
    # (folded, accented, word) per run of letters and digits: "(Ky,ghi" gives two tokens, a lone dash none.
    tokens = [
        (_strip_accents(part), part, w)
        for w in words
        for part in re.split(r'[\W_]+', unicodedata.normalize('NFC', w[4]).lower())
        if part
    ]
    spans = []
    for i in range(len(tokens)):
        for phrase in CAPTIONS:
            end = i + len(phrase.split())
            if ' '.join(token[0] for token in tokens[i:end]) != phrase:
                continue
            # "chu kỳ" is a cycle (menstrual, chemotherapy): what is under it is clinical content.
            if phrase == 'chu ky' and 'ỳ' in tokens[i + 1][1]:
                continue
            # Neighbouring phrases further apart than 10pt belong to separate signature columns.
            if spans and (i < spans[-1][1] or i == spans[-1][1] and tokens[i][2][0] - tokens[i - 1][2][2] <= 10):
                spans[-1][1] = max(spans[-1][1], end)
            else:
                spans.append([i, end])
    boxes = []
    for start, end in spans:
        x0, y0, x1, y1 = zip(*(token[2][:4] for token in tokens[start:end]))
        boxes.append(fitz.Rect(min(x0), min(y0), max(x1), max(y1)))
    return boxes


def _is_box(quad) -> bool:
    """True if axis-aligned. PyMuPDF reports four joined lines as a quad, whether a box or four pen strokes."""
    r = quad.rect
    return all(min(abs(c.x - r.x0), abs(c.x - r.x1)) < 1 and min(abs(c.y - r.y0), abs(c.y - r.y1)) < 1 for c in quad)


def _rule_zones(page) -> list:
    """Where ruled lines and frame edges are drawn; their pixels are not signature ink."""
    zones = []
    for drawing in page.get_drawings():
        # Only rectangles and long level or upright lines: zones from a path's own box would hide pen strokes.
        parts = []
        for item in drawing['items']:
            if item[0] == 're':
                parts.append(item[1])
            elif item[0] == 'qu' and _is_box(item[1]):
                parts.append(item[1].rect)
            elif item[0] == 'l':
                line = fitz.Rect(item[1], item[2]).normalize()
                if min(line.width, line.height) < 1 and max(line.width, line.height) >= 20:
                    parts.append(line)
        # The exception: a large path with curves is taken as a rounded frame, whose corners are none of the above.
        box = drawing['rect']
        if box.width >= 100 and box.height >= 40 and any(item[0] == 'c' for item in drawing['items']):
            parts.append(box)
        for x0, y0, x1, y1 in parts:
            if min(x1 - x0, y1 - y0) < 3:
                zones.append((x0 - 2, y0 - 2, x1 + 2, y1 + 2))
            else:  # only a 4pt band along each side: a signature may sit inside the frame
                zones += [
                    (x0 - 2, y0 - 2, x1 + 2, y0 + 2),
                    (x0 - 2, y1 - 2, x1 + 2, y1 + 2),
                    (x0 - 2, y0 - 2, x0 + 2, y1 + 2),
                    (x1 - 2, y0 - 2, x1 + 2, y1 + 2),
                ]
    return zones


def caption_ink_proposals(page) -> list:
    """Ink that is neither text nor ruling, in the area under each signature caption."""
    lines = list(lines_of(page))
    captions = [box for words in lines for box in _caption_boxes(words)]
    if not captions:
        return []
    excluded = _rule_zones(page) + [(w[0] - 2, w[1] - 1, w[2] + 2, w[3] + 1) for words in lines for w in words]
    # An image with both sides >= 200pt is a clinical picture or a scan background, which must not be cut.
    # shortcut: a signature that is part of such an image's own pixels is not found; revisit if scans need this rule.
    large, small = [], []
    for image in page_image_info(page):
        r = fitz.Rect(image['bbox'])
        (large if min(r.width, r.height) >= 200 else small).append(r)
    scale = 150 / 72
    out = []
    for caption in captions:
        area = fitz.Rect(caption.x0 - 45, caption.y1, caption.x1 + 45, caption.y1 + 95) & page.rect
        if area.is_empty:
            continue
        pix = page.get_pixmap(dpi=150, clip=area, colorspace=fitz.csGRAY, alpha=False)
        left, top, width, height, stride = pix.x, pix.y, pix.width, pix.height, pix.stride  # each read is a slow call
        samples = pix.samples
        paper = b'\xff' * len(samples)
        gray = bytearray(samples)
        # Prepare the buffer first, so the ink search itself runs on whole rows of bytes. In this order: blank the
        # large pictures, bring back what smaller images (a signature on a scan) cover, blank rules and text.
        for zones, source in ((large, paper), (small, samples), (excluded, paper)):
            for x0, y0, x1, y1 in zones:
                a, b = max(0, math.floor(x0 * scale) - left), min(width, math.ceil(x1 * scale) - left)
                if a < b:
                    for row in range(max(0, math.floor(y0 * scale) - top), min(height, math.ceil(y1 * scale) - top)):
                        span = slice(row * stride + a, row * stride + b)
                        gray[span] = source[span]
        ink = gray.translate(_INK)
        if ink.count(1) < 25:
            continue
        spans = []  # (row, first ink column, last ink column)
        for row in range(height):
            begin = row * stride
            first = ink.find(1, begin, begin + width)
            if first >= 0:
                spans.append((row, first - begin, ink.rfind(1, begin, begin + width) - begin))
        rows, firsts, lasts = zip(*spans)
        box = (
            fitz.Rect(
                (left + min(firsts) - 3) / scale,
                (top + rows[0] - 3) / scale,
                (left + max(lasts) + 4) / scale,
                (top + rows[-1] + 4) / scale,
            )
            & area
        )
        out.append(
            proposal(
                'SIGNATURE_IMAGE',
                [box],
                'Mực chữ ký dưới chú thích ký tên',
                'deid_caption_ink',
                'Tiêu chí /deid: mực chữ ký dưới chú thích',
            )
        )
    return out


class PageView:
    """A page in display coordinates, for rotated pages (`words` None) and for OCR words (`words` given)."""

    rotation = 0

    def __init__(self, page, words=None):
        matrix = page.rotation_matrix
        self._page, self._matrix, self.rect = page, matrix, page.rect
        self._words = (
            words if words is not None else [(*(fitz.Rect(w[:4]) * matrix), *w[4:]) for w in page_words(page)]
        )

    def get_text(self, _kind):
        return self._words

    def search_for(self, _value):
        return []  # value_proposals then boxes the whole word

    def get_image_info(self):
        return [
            {**image, 'bbox': tuple(fitz.Rect(image['bbox']) * self._matrix)} for image in page_image_info(self._page)
        ]

    def get_drawings(self):
        m = self._matrix

        def turn(item):
            if item[0] in ('re', 'qu'):
                return (item[0], item[1] * m, *item[2:])
            return (item[0], *(point * m for point in item[1:]))

        return [
            {**drawing, 'rect': drawing['rect'] * m, 'items': [turn(item) for item in drawing['items']]}
            for drawing in self._page.get_drawings()
        ]

    def get_pixmap(self, **kwargs):
        return self._page.get_pixmap(**kwargs)  # already takes display coordinates


def _words_of(chars) -> list:
    """get_text('words') tuples from the engine's (offset, line, bbox, char) tuples."""
    words, run, last = [], [], None

    def flush():
        if run:
            x0, y0, x1, y1 = zip(*(c[2] for c in run))
            words.append((min(x0), min(y0), max(x1), max(y1), ''.join(c[3] for c in run), 0, run[0][1], len(words)))
            run.clear()

    for char in chars:
        offset, line, _, text = char
        if text.isspace() or last != (offset - 1, line):
            flush()
        if not text.isspace():
            run.append(char)
            # OCR often drops the space after a label's colon ("sinh:1990").
            if text == ':' and len(run) > 1 and not run[-2][3].isdigit():
                flush()
        last = (offset, line)
    flush()
    return words


def _known(page, values) -> dict:
    known = {'MEDICAL_RECORD_ID': code_values(page), 'PATIENT_ID': patient_id_values(page)}
    for kind, more in (values or {}).items():
        known[kind] = known.get(kind, set()) | set(more)
    return {kind: sorted(more) for kind, more in known.items()}


def _text_proposals(page, values, names=None) -> list:
    return (
        value_proposals(page, _known(page, values))
        + bhyt_proposals(page)
        + staff_short_proposals(page)
        + labelled_pii_proposals(page)
        + folder_name_proposals(page, names)
    )


def folder_name_proposals(page, names) -> list:
    """Two or more capitalised words of the patient's folder name close together (OCR may drop one between),
    wherever they are: dot16 left the name visible where no label introduced it and on photographed pages."""
    # A two-word folder name ("LE HOA") is too common to mask without context; the engine handles it.
    tokens = {
        t
        for name in names or ()
        if len(name.split()) >= 3
        for t in (_folded(part).strip(_EDGE_PUNCT) for part in name.split())
        if len(t) >= 2
    }
    # The surname must be in the run: given names alone also read as clinical words ("hở VAN HAI lá").
    surnames = {_folded(name.split()[0]).strip(_EDGE_PUNCT) for name in names or () if len(name.split()) >= 3}
    out = []
    for words in lines_of(page):
        # A label ("Tuổi:") is never part of the name; lower case is prose ("do điều trị").
        hits = [
            k
            for k, w in enumerate(words)
            if not w[4].endswith(':') and w[4][:1].isupper() and _folded(w[4]).strip(_EDGE_PUNCT) in tokens
        ]
        groups = []
        for k in hits:
            if groups and k - groups[-1][-1] <= 2:
                groups[-1].append(k)
            else:
                groups.append([k])
        for group in groups:
            run = words[group[0] : group[-1] + 1]
            if (
                len(group) >= 2
                and any(_folded(words[k][4]).strip(_EDGE_PUNCT) in surnames for k in group)
                and not any(w[4].endswith(':') for w in run)
            ):  # a label inside ("Thị lực: Bạch") is not a name
                out.append(
                    proposal(
                        'PATIENT_NAME',
                        [w[:4] for w in run],
                        ' '.join(w[4] for w in run),
                        'deid_folder_name',
                        'Tiêu chí /deid: tên người bệnh theo tên folder',
                    )
                )
    return out


def _unique(found) -> list:
    unique = {}
    for q in found:
        unique.setdefault(str(q['rects']), q)
    return list(unique.values())


# Codes the user chose to keep.
_KEPT_CODES = re.compile(r'ket noi|ghep noi|don thuoc')


def _ocr_code_proposals(view) -> list:
    """OCR garbles "người bệnh"/"hồ sơ", so any "Mã …:" label followed by 8+ digits counts, kept codes aside."""
    out = []
    for words in lines_of(view):
        folded = [_folded(w[4]) for w in words]
        for i in range(len(words) - 1):
            if not folded[i].endswith(':'):
                continue
            starts = [j for j in range(max(0, i - 4), i + 1) if folded[j] == 'ma']
            value = words[i + 1][4].strip(_EDGE_PUNCT)
            if (
                starts
                and not _KEPT_CODES.search(' '.join(folded[starts[-1] : i + 1]))
                and sum(c.isdigit() for c in value) >= 8
                and _is_code(value)
            ):
                out.append(
                    proposal(
                        'MEDICAL_RECORD_ID',
                        [words[i + 1][:4]],
                        value,
                        'deid_ocr_code',
                        'Tiêu chí /deid: mã hồ sơ/người bệnh trên trang scan',
                    )
                )
    return out


def ocr_proposals(page, chars, values: dict | None = None, names=None) -> list:
    """The text rules over OCR characters, for scans and photographed pages. Handwriting is not read reliably."""
    # Words the text layer already has were judged by page_proposals; a second, OCR-garbled reading of them
    # over-masks titles and labels.
    # Plain floats: fitz.Rect intersections here took ~20% of all batch time (2026-12-09 profile).
    native = [tuple(fitz.Rect(w[:4]) * page.rotation_matrix) for w in page_words(page)]

    def overlap(a, b):
        return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))

    words = [w for w in _words_of(chars) if sum(overlap(w, box) for box in native) < 0.3 * overlap(w, w)]
    view = PageView(page, words)
    return _unique(
        header_proposals_text(view, ocr=True) + _text_proposals(view, values, names) + _ocr_code_proposals(view)
    )


def page_proposals(page, values: dict | None = None, names=None) -> list:
    """Every /deid proposal for one page; `values` adds the patient folder's known IDs and codes, `names` the
    patient name(s) taken from the folder name."""
    if page.rotation:
        page = PageView(page)
    # The header rules come first, so a logo that is also barcode-shaped stays HOSPITAL_LOGO.
    return _unique(
        header_proposals(page)
        + code_image_proposals(page)
        + _text_proposals(page, values, names)
        + caption_ink_proposals(page)
    )


# Scan and photo pages (dot18). The text rules can vouch only for what OCR reads; a page it cannot read is masked whole.
SCAN_MIN_TEXT = 150  # letters and digits OCR must read: handwriting and photographed ECG strips give a few dozen
_ID_DOCUMENT = re.compile(
    r'can cuoc|chung minh nhan dan|identity card|citizen identity|\bidentity\b[\s\S]*\bcitizen\b'
    r'|\bcitizen\b[\s\S]*\bidentity\b'
)
# On a scan the rules cannot tell a name from a heading by layout alone: every person candidate is masked.
SCAN_AUTO_KINDS = {
    'PATIENT_NAME',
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
}


def is_scan_page(page, native_length) -> bool:
    """No text layer, or a page-sized image under a thin one. A rotated page with text is not one: the rules read it."""
    if native_length == 0:
        return True
    return any(
        r.width >= 0.75 * page.rect.width and r.height >= 0.75 * page.rect.height
        for r in (fitz.Rect(i['bbox']) * page.rotation_matrix & page.rect for i in page_image_info(page))
    )


def scan_mode(page, text) -> str:
    """'FULL_MASK' for a scan page the rules cannot vouch for: OCR reads little (handwriting, strips) or it shows an
    identity card. 'OCR_RULES' for every page OCR can read, flat or photographed: the text rules redact it."""
    if sum(c.isalnum() for c in text) < SCAN_MIN_TEXT or _ID_DOCUMENT.search(_folded(text)):
        return 'FULL_MASK'
    return 'OCR_RULES'


def full_page_proposal(page) -> dict:
    r = page.rect
    return proposal(
        'SCAN_PAGE',
        [(r.x0 + 0.01, r.y0 + 0.01, r.x1 - 0.01, r.y1 - 0.01)],
        'Trang viết tay/giấy tờ tùy thân: che toàn trang',
        'scan_full_page',
        'Quy tắc trang scan: OCR không đọc đủ hoặc là giấy tờ tùy thân, không xác nhận được đã che sạch',
    )


@functools.lru_cache(maxsize=2)
def _lane_constants(pixels):
    """One in each 16-bit lane, and that times 442 (= 512 - 70): the bias of the colour test below."""
    ones = int.from_bytes(b'\x01\x00' * pixels, 'little')
    return ones, ones * (512 - 70)


def _wide(plane):
    """A byte plane as one big int of 16-bit lanes, so a lane can be subtracted from without borrowing from the next."""
    lanes = bytearray(2 * len(plane))
    lanes[::2] = plane
    return int.from_bytes(lanes, 'little')


def _color_ink_cells(samples, width, height, cell):
    """Cells (row * cols + col) of `cell` x `cell` pixels with at least 2 pixels whose largest and smallest channel
    differ by >= 70, for packed RGB rows; the cells on the right and bottom edges may be partial.

    max - min >= 70 holds when some pair of channels differs by >= 70. The test runs on whole planes as big ints: a lane
    holding 442 + a - b (187..697, so it never borrows) has bit 9 set exactly when a - b >= 70. Counting follows the
    same way: add the rows of each cell band, then its columns, in lanes that never overflow (cell <= 15).
    """
    pixels = width * height
    ones, bias = _lane_constants(pixels)
    r, g, b = (_wide(samples[c::3]) for c in range(3))
    rb, gb, bb = r + bias, g + bias, b + bias
    hot = (((rb - g) | (rb - b) | (gb - r) | (gb - b) | (bb - r) | (bb - g)) >> 9) & ones
    # byte y * width + x of `band` counts the ink in rows y..y+cell-1 of column x; only each band's first row is read
    band = sum(hot >> k * 16 * width for k in range(cell)).to_bytes(2 * pixels, 'little')[::2]
    gap = bytes(-width % cell)  # pad each band's first row to whole cells; the zeros are no ink
    first = gap.join(band[y * width : (y + 1) * width] for y in range(0, height, cell))
    counts = sum(int.from_bytes(first[k::cell], 'little') for k in range(cell)).to_bytes(
        -(-width // cell) * -(-height // cell), 'little'
    )
    return {i for i, n in enumerate(counts) if n >= 2}


def scan_color_ink_proposals(page) -> list:
    """Stamps and pen signatures on a flat scan: blobs of saturated colour, where printed forms are black."""
    dpi, cell = 40, 4  # a cell is 4 px = 7.2 pt
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False)  # display coordinates
    width, height = pix.width, pix.height
    assert pix.stride == 3 * width  # an RGB render has no row padding
    cols, rows = -(-width // cell), -(-height // cell)
    marked = _color_ink_cells(pix.samples, width, height, cell)
    scale, out, seen = 72 / dpi, [], set()
    for start in sorted(marked):
        if start in seen:
            continue
        stack, cells = [start], []
        seen.add(start)
        while stack:
            i = stack.pop()
            cells.append(i)
            r, c = divmod(i, cols)
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    j = (r + dr) * cols + c + dc
                    if 0 <= r + dr < rows and 0 <= c + dc < cols and j in marked and j not in seen:
                        seen.add(j)
                        stack.append(j)
        ys, xs = zip(*(divmod(i, cols) for i in cells))
        box = (
            fitz.Rect(
                min(xs) * cell * scale - 3,
                min(ys) * cell * scale - 3,
                (max(xs) + 1) * cell * scale + 3,
                (max(ys) + 1) * cell * scale + 3,
            )
            & page.rect
        )
        # Specks are noise; a colour picture both sides >= 200pt is clinical (the /deid image criterion).
        if min(box.width, box.height) < 10 or min(box.width, box.height) >= 200:
            continue
        out.append(
            proposal(
                'SIGNATURE_IMAGE',
                [box],
                'Dấu/chữ ký màu trên trang scan',
                'deid_scan_color_ink',
                'Quy tắc trang scan: mực màu (dấu đỏ, chữ ký bút xanh)',
            )
        )
    return out
