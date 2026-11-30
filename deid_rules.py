"""Port of /deid skill scripts 8–12 as page-level proposals; run inside engine.prepare so QC verifies them."""
import re

from hmu_recognizers import _strip_accents

HOSP = re.compile(r'(?i)b[ệe]nh\s*vi[ệe]n|hanoi medical|university hospital|n[ơo]i tri th[ứu]c|s[ởo] y t[ếe]|tr[ưu][ờo]ng đ[ạa]i h[ọo]c|^bm\.\d|m[ẫa]u th[ưu][ờo]ng|^khoa\s+(?!/)[^:]*$|vilas|accreditation')
# HOSP's literal đ misses unaccented "dai hoc", so a folded copy is matched against folded text.
_HOSP_FOLDED = re.compile(_strip_accents(HOSP.pattern))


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
        folded = _strip_accents(text)
        box = [min(w[0] for w in words), min(w[1] for w in words), max(w[2] for w in words), max(w[3] for w in words)]
        if (box[1] < .14 * height and box[0] < .5 * width and _HOSP_FOLDED.search(folded)
                and not folded.lower().startswith('phieu')):
            out.append(proposal('HOSPITAL_HEADER', [box], text, 'deid_hospital_header', 'Tiêu chí /deid: tên bệnh viện ở đầu trang'))
    for image in page.get_image_info():
        x0, y0, x1, y1 = image['bbox']
        if y1 < .15 * height and y1 - y0 <= 120 and x1 - x0 < .5 * width:
            out.append(proposal('HOSPITAL_LOGO', [image['bbox']], 'Logo đầu trang', 'deid_hospital_logo', 'Tiêu chí /deid: logo ở đầu trang'))
    return out


def code_image_proposals(page) -> list:
    width, height = page.rect.width, page.rect.height
    out = []
    for image in page.get_image_info():
        x0, y0, x1, y1 = image['bbox']
        w, h = x1 - x0, y1 - y0
        # Below the letterhead, a full-width image may be a strip of the scan itself; masking it blanks content.
        if w >= .9 * width and y1 >= .15 * height:
            continue
        if not (w >= .9 * width and h >= .9 * height) and ((w >= 2.5 * h and h <= 70 and w >= 25) or (12 < w < 80 and 12 < h < 80)):
            out.append(proposal('CODE_IMAGE', [image['bbox']], 'Ảnh mã vạch/QR', 'deid_code_image', 'Tiêu chí /deid: ảnh cỡ mã vạch/QR'))
    return out
