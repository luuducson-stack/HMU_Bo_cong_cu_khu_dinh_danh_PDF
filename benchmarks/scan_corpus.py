"""Deterministic synthetic scan corpus with ground-truth labels. Synthetic data only: no patient data.

    python benchmarks/scan_corpus.py OUT_DIR       # writes OUT_DIR/<file>.pdf and OUT_DIR/labels.json

Every page is drawn as a native page first, then rasterised and put back as an image-only page, so it has no text layer and
needs OCR. The built-in MuPDF fonts that cover Vietnamese (Charis SIL, Noto Serif) are reached through insert_htmlbox: the base-14
fonts that insert_text uses have no Vietnamese diacritics.

labels.json follows benchmarks/benchmark_accuracy.py: per case, `labels` with `page`, `kind`, `rects` (PDF points) and
`action` (`must_redact` or `must_preserve`). A label has one rect per word, tight around the ink, so a mask that follows the
OCR word boxes covers it however much the page is tilted.
"""

import argparse
import hashlib
import json
import math
import random
import sys
import unicodedata
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SEED = 20261222
PAGE_W, PAGE_H = 595, 842
# Background drawn around the page so a tilted raster is cropped from inside the paper; 36 pt is whole pixels at 200 and 300 dpi.
MARGIN = 36
INK_DPI = 300  # resolution of the clean render the ink boxes are measured on

REDACT_KINDS = ('PATIENT_NAME', 'PHONE_NUMBER_VN', 'HEALTH_INSURANCE_ID', 'DATE_OF_BIRTH', 'ADDRESS_VN')
PRESERVE_KINDS = ('LAB_GLUCOSE', 'LAB_CREATININ', 'GENDER', 'PATIENT_AGE')

# Label strings the recognizers key on (hmu/detect/recognizers.py, hmu/detect/names.py).
NAME_LABELS = ('Họ tên:', 'Họ và tên:', 'Họ tên người bệnh:')
DOB_LABELS = ('Ngày sinh:', 'Sinh ngày:')
PHONE_LABELS = ('Điện thoại:', 'Số điện thoại:', 'SĐT:')
ADDRESS_LABEL = 'Địa chỉ:'
BHYT_LABEL = 'Số thẻ BHYT:'

SURNAMES = [
    'Nguyễn',
    'Trần',
    'Lê',
    'Phạm',
    'Hoàng',
    'Huỳnh',
    'Phan',
    'Vũ',
    'Võ',
    'Đặng',
    'Bùi',
    'Đỗ',
    'Hồ',
    'Ngô',
    'Dương',
    'Lý',
]
MALE_MIDDLE = ['Văn', 'Hữu', 'Đức', 'Minh', 'Quang', 'Thanh', 'Xuân', 'Công']
FEMALE_MIDDLE = ['Thị', 'Ngọc', 'Hồng', 'Thanh', 'Kim', 'Bích']
MALE_GIVEN = [
    'An',
    'Bình',
    'Dũng',
    'Hưng',
    'Khánh',
    'Nam',
    'Phúc',
    'Quân',
    'Sơn',
    'Trường',
    'Vinh',
    'Đạt',
    'Tuấn',
    'Hiếu',
]
FEMALE_GIVEN = [
    'Ánh',
    'Châu',
    'Giang',
    'Hạnh',
    'Lan',
    'Mai',
    'Oanh',
    'Thảo',
    'Uyên',
    'Yến',
    'Linh',
    'Ngân',
    'Phượng',
    'Trang',
]
STREETS = [
    'Lê Văn Lương',
    'Nguyễn Trãi',
    'Trần Hưng Đạo',
    'Phạm Ngọc Thạch',
    'Hoàng Quốc Việt',
    'Lý Thường Kiệt',
    'Cách Mạng Tháng Tám',
]
WARDS = ['Nhân Chính', 'Bến Thành', 'Phạm Đình Hổ', 'Láng Hạ', 'Thành Công', 'Tân Định', 'Cát Linh']
DISTRICTS = ['Thanh Xuân', 'Hai Bà Trưng', 'Đống Đa', 'Cầu Giấy', 'Ba Đình', 'Quận 1', 'Quận 3']
CITIES = ['Hà Nội', 'TP. Hồ Chí Minh', 'Đà Nẵng', 'Hải Phòng']
BHYT_PREFIXES = ['HC', 'DN', 'GD', 'TE', 'HN', 'CN', 'HT']
FILLER = [
    'Bệnh nhân vào viện vì đau ngực, khó thở khi gắng sức, đã điều trị ngoại trú không đỡ.',
    'Tiền sử: tăng huyết áp 5 năm, đái tháo đường típ 2, đang dùng metformin 850 mg.',
    'Khám: tỉnh, tiếp xúc tốt, mạch 82 lần/phút, huyết áp 130/80 mmHg, SpO2 97%.',
    'Tim đều, phổi thông khí rõ, bụng mềm, gan lách không sờ thấy.',
    'Chẩn đoán: Đái tháo đường típ 2, tăng huyết áp độ 2.',
    'Hướng xử trí: theo dõi đường huyết, chế độ ăn, tái khám sau hai tuần.',
]

# One entry per file: its raster dpi, its tilt in degrees (the sign alternates page by page), speckle noise, templates and type size.
_STYLES = ('mixed', 'upper', 'ascii')
FILES = [
    {'name': 'bn_hanhchinh_a', 'dpi': 200, 'angle': 0.0, 'noise': False, 'templates': ('admin', 'lab'), 'size': 11.0},
    {'name': 'bn_hanhchinh_b', 'dpi': 300, 'angle': 1.0, 'noise': False, 'templates': ('lab', 'admin'), 'size': 11.0},
    {'name': 'bn_xetnghiem', 'dpi': 200, 'angle': 0.6, 'noise': True, 'templates': ('lab', 'summary'), 'size': 10.5},
    {'name': 'bn_tomtat', 'dpi': 300, 'angle': 1.4, 'noise': True, 'templates': ('summary', 'admin'), 'size': 10.5},
    {
        'name': 'bn_chat_luong_khac',
        'dpi': 200,
        'angle': 0.9,
        'noise': True,
        'templates': ('admin', 'lab', 'summary'),
        'size': 11.0,
    },
]
PAGES_PER_FILE = 8


def _ascii(text):
    text = text.replace('Đ', 'D').replace('đ', 'd')
    return ''.join(c for c in unicodedata.normalize('NFD', text) if not unicodedata.combining(c))


def _digits(rng, n):
    return ''.join(rng.choice('0123456789') for _ in range(n))


def _person(rng, style):
    female = rng.random() < 0.5
    name = ' '.join(
        [
            rng.choice(SURNAMES),
            rng.choice(FEMALE_MIDDLE if female else MALE_MIDDLE),
            rng.choice(FEMALE_GIVEN if female else MALE_GIVEN),
        ]
    )
    if style == 'upper':
        name = name.upper()
    elif style == 'ascii':
        name = _ascii(name).upper()
    return name, 'Nữ' if female else 'Nam'


def _values(rng, style, page_index):
    """The synthetic identity and clinical values of one page."""
    name, gender = _person(rng, style)
    age = rng.randint(18, 89)
    phone = '09' + _digits(rng, 8)
    if page_index % 2 == 0:  # 09xx xxx xxx on even pages, 09xxxxxxxx on odd pages
        phone = f'{phone[:4]} {phone[4:7]} {phone[7:]}'
    bhyt = rng.choice(BHYT_PREFIXES) + _digits(rng, 13)
    return {
        'PATIENT_NAME': name,
        'GENDER': gender,
        'PATIENT_AGE': str(age),
        'DATE_OF_BIRTH': f'{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/{2026 - age - rng.randint(0, 1)}',
        'PHONE_NUMBER_VN': phone,
        'HEALTH_INSURANCE_ID': bhyt,
        'ADDRESS_VN': (
            f'{rng.choice(["Số ", ""])}{rng.randint(1, 240)} {rng.choice(STREETS)}, phường {rng.choice(WARDS)}, '
            f'quận {rng.choice(DISTRICTS)}, {rng.choice(CITIES)}'
        ).replace('quận Quận', 'Quận'),
        'LAB_GLUCOSE': f'Glucose {rng.randint(39, 98) / 10:.1f}',
        'LAB_CREATININ': f'Creatinin {rng.randint(55, 140)}',
    }


class _Cell:
    """One htmlbox: `label value suffix`; the value words (if `kind`) are what the ground truth labels."""

    def __init__(self, box, label='', value='', suffix='', kind=None, action=None, size=11.0, bold=False):
        self.box, self.label, self.value, self.suffix = fitz.Rect(box), label, value, suffix
        self.kind, self.action, self.size, self.bold = kind, action, size, bold

    @property
    def text(self):
        return ' '.join(part for part in (self.label, self.value, self.suffix) if part)


def _layout(template, values, rng, size):
    """Cells of one page, in page coordinates (without MARGIN)."""
    cells = []
    y = [58.0]

    def row(*specs, gap=26.0):
        for x, w, label, key, suffix in specs:
            action = 'must_redact' if key in REDACT_KINDS else 'must_preserve' if key in PRESERVE_KINDS else None
            value = values[key] if key else ''
            cells.append(
                _Cell(
                    (x, y[0], x + w, y[0] + size * 1.3 + 4), label, value, suffix, key if action else None, action, size
                )
            )
        y[0] += gap

    def text(line, x=40.0, w=515.0, bold=False, gap=22.0, font=None):
        font = font or size
        cells.append(_Cell((x, y[0], x + w, y[0] + font * 1.3 + 4), value='', suffix=line, size=font, bold=bold))
        y[0] += gap

    name_label, dob_label = rng.choice(NAME_LABELS), rng.choice(DOB_LABELS)
    phone_label = rng.choice(PHONE_LABELS)
    text('SỞ Y TẾ HÀ NỘI', gap=18.0)
    text('BỆNH VIỆN ĐA KHOA TRUNG TÂM', bold=True, gap=30.0)
    if template == 'admin':
        text('PHIẾU KHÁM BỆNH', font=size + 3, bold=True, gap=34.0)
        row((40, 300, name_label, 'PATIENT_NAME', ''), (360, 195, 'Giới tính:', 'GENDER', ''))
        row((40, 300, dob_label, 'DATE_OF_BIRTH', ''), (360, 195, 'Tuổi:', 'PATIENT_AGE', ''))
        row((40, 515, ADDRESS_LABEL, 'ADDRESS_VN', ''))
        row((40, 515, phone_label, 'PHONE_NUMBER_VN', ''))
        row((40, 515, BHYT_LABEL, 'HEALTH_INSURANCE_ID', ''), gap=34.0)
        for line in FILLER[:4]:
            text(line)
        y[0] += 10
        row((40, 250, '', 'LAB_GLUCOSE', 'mmol/L'), (330, 225, '', 'LAB_CREATININ', 'µmol/L'), gap=30.0)
        text(FILLER[4])
        text(FILLER[5])
    elif template == 'lab':
        text('PHIẾU KẾT QUẢ XÉT NGHIỆM SINH HÓA', font=size + 2, bold=True, gap=34.0)
        row((40, 300, name_label, 'PATIENT_NAME', ''), (360, 195, 'Tuổi:', 'PATIENT_AGE', ''))
        row((40, 300, dob_label, 'DATE_OF_BIRTH', ''), (360, 195, 'Giới tính:', 'GENDER', ''))
        row((40, 515, ADDRESS_LABEL, 'ADDRESS_VN', ''))
        row((40, 515, BHYT_LABEL, 'HEALTH_INSURANCE_ID', ''))
        row((40, 515, 'SĐT:' if rng.random() < 0.5 else phone_label, 'PHONE_NUMBER_VN', ''), gap=34.0)
        text('Bệnh phẩm: Máu toàn phần', w=250.0, gap=0.0)
        text('Khoa: Nội tổng hợp', x=330.0, w=225.0, gap=30.0)
        for x, w, title in (
            (40, 150, 'Xét nghiệm'),
            (190, 100, 'Kết quả'),
            (300, 90, 'Đơn vị'),
            (400, 155, 'Trị số bình thường'),
        ):
            text(title, x=x, w=w, bold=True, gap=0.0)
        y[0] += 26
        row((40, 330, '', 'LAB_GLUCOSE', 'mmol/L'), gap=0.0)
        text('3.9 - 6.4', x=400.0, w=155.0)
        row((40, 330, '', 'LAB_CREATININ', 'µmol/L'), gap=0.0)
        text('62 - 106', x=400.0, w=155.0)
        for line, normal in (('Ure 4.8 mmol/L', '2.5 - 7.5'), ('AST (GOT) 28 U/L', '40'), ('ALT (GPT) 31 U/L', '41')):
            text(line, w=330.0, gap=0.0)
            text(normal, x=400.0, w=155.0)
        y[0] += 8
        text(FILLER[3])
        text(FILLER[1])
    else:  # summary
        text('TÓM TẮT BỆNH ÁN', font=size + 3, bold=True, gap=34.0)
        row((40, 515, name_label, 'PATIENT_NAME', ''), gap=24.0)
        row((40, 250, 'Giới tính:', 'GENDER', ''), (330, 225, 'Tuổi:', 'PATIENT_AGE', ''), gap=24.0)
        row((40, 515, dob_label, 'DATE_OF_BIRTH', ''), gap=24.0)
        row((40, 515, ADDRESS_LABEL, 'ADDRESS_VN', ''), gap=24.0)
        row((40, 515, phone_label, 'PHONE_NUMBER_VN', ''), gap=24.0)
        row((40, 515, BHYT_LABEL, 'HEALTH_INSURANCE_ID', ''), gap=34.0)
        for line in FILLER[:3]:
            text(line)
        y[0] += 8
        text('Kết quả cận lâm sàng:', bold=True, gap=24.0)
        row((60, 230, '', 'LAB_GLUCOSE', 'mmol/L'), (330, 225, '', 'LAB_CREATININ', 'µmol/L'), gap=30.0)
        for line in FILLER[3:]:
            text(line)
    return cells


def _css(cell, ink):
    weight = 'bold' if cell.bold else 'normal'
    return f'margin:0;font-size:{cell.size}pt;line-height:1.2;font-weight:{weight};color:{ink}'


def _draw_cells(page, cells, ink, offset):
    for cell in cells:
        box = cell.box + (offset, offset, offset, offset)
        spare, scale = page.insert_htmlbox(box, f'<p style="{_css(cell, ink)}">{cell.text}</p>')
        if spare < 0 or scale != 1:
            raise ValueError(f'text does not fit its box: {cell.text!r}')


def _ink_bbox(pix, box):
    """Tight bounding box (page points) of the dark ink of the gray page render `pix` (INK_DPI) inside `box`, or None."""
    scale = INK_DPI / 72
    x0, y0 = max(0, math.floor(box.x0 * scale)), max(0, math.floor(box.y0 * scale))
    x1, y1 = min(pix.width, math.ceil(box.x1 * scale)), min(pix.height, math.ceil(box.y1 * scale))
    data, stride = pix.samples, pix.stride
    rows = [y for y in range(y0, y1) if min(data[y * stride + x0 : y * stride + x1]) < 128]
    cols = [x for x in range(x0, x1) if min(data[y0 * stride + x : y1 * stride + x : stride]) < 128]
    if not rows or not cols:
        return None
    return fitz.Rect(cols[0] / scale, rows[0] / scale, (cols[-1] + 1) / scale, (rows[-1] + 1) / scale)


def _word_rects(cells):
    """{cell index: [(word, tight ink Rect in page coordinates without MARGIN)]}: ink measured on a clean black-on-white page."""
    with fitz.open() as doc:
        page = doc.new_page(width=PAGE_W + 2 * MARGIN, height=PAGE_H + 2 * MARGIN)
        _draw_cells(page, cells, '#000000', MARGIN)
        words = page.get_text('words')
        render = page.get_pixmap(dpi=INK_DPI, colorspace=fitz.csGRAY, alpha=False)
        found = {}
        for i, cell in enumerate(cells):
            box = cell.box + (MARGIN, MARGIN, MARGIN, MARGIN)
            inside = sorted(
                (w for w in words if box.contains(fitz.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))), key=lambda w: w[0]
            )
            joined = unicodedata.normalize('NFC', ' '.join(w[4] for w in inside))
            if joined != unicodedata.normalize('NFC', ' '.join(cell.text.split())):
                raise ValueError(f'words {joined!r} differ from the drawn text {cell.text!r}')
            found[i] = [(w[4], _ink_bbox(render, fitz.Rect(w[:4]))) for w in inside]
            found[i] = [(w, r - (MARGIN, MARGIN, MARGIN, MARGIN)) for w, r in found[i] if r is not None]
    return found


def _paint_page(page, look, noise, rng):
    """Background, paper and speckle noise of the native page (the text comes last)."""
    full = page.rect
    paper = {'normal': 1.0, 'lowcontrast': 0.86, 'photo': 0.92}[look]
    if look == 'photo':  # grey table all round, a shadow along two edges, the sheet 22 pt inside the page
        page.draw_rect(full, color=None, fill=(0.5,) * 3)
        sheet = fitz.Rect(MARGIN + 22, MARGIN + 22, full.x1 - MARGIN - 22, full.y1 - MARGIN - 22)
        page.draw_rect(sheet + (-8, -4, 8, 10), color=None, fill=(0.36,) * 3)
        page.draw_rect(sheet, color=None, fill=(paper,) * 3)
    else:
        page.draw_rect(full, color=None, fill=(paper,) * 3)
    if noise:
        specks = (
            page.new_shape()
        )  # one content stream write for all specks: draw_rect per speck re-parses the page each time
        for _ in range(700):
            x, y = rng.uniform(0, full.x1), rng.uniform(0, full.y1)
            size = rng.uniform(0.3, 0.9)
            specks.draw_rect(fitz.Rect(x, y, x + size, y + size))
            specks.finish(color=None, fill=(rng.uniform(0.55, 0.85),) * 3)
        specks.commit()


def _rasterise(native, dpi, angle):
    """(gray Pixmap of the PAGE_W x PAGE_H paper area, the point transform that was applied to the native page)."""
    scale = dpi / 72
    centre = fitz.Point(native.rect.width / 2, native.rect.height / 2)
    move = (
        fitz.Matrix(1, 0, 0, 1, -centre.x, -centre.y) * fitz.Matrix(angle) * fitz.Matrix(1, 0, 0, 1, centre.x, centre.y)
    )
    pix = native.get_pixmap(matrix=move * fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False)
    crop = fitz.IRect(
        round(MARGIN * scale), round(MARGIN * scale), round((MARGIN + PAGE_W) * scale), round((MARGIN + PAGE_H) * scale)
    )
    if not fitz.IRect(pix.irect).contains(crop):
        raise ValueError('tilt too large for the margin')
    out = fitz.Pixmap(pix.colorspace, crop, False)
    out.copy(pix, crop)
    out.set_origin(0, 0)
    return out, move


def _to_page(rect, move):
    """Ink rect of the upright page -> the axis-aligned rect of the same word on the tilted, cropped page."""
    shifted = fitz.Rect(rect) + (MARGIN, MARGIN, MARGIN, MARGIN)
    corners = [fitz.Point(x, y) * move for x in (shifted.x0, shifted.x1) for y in (shifted.y0, shifted.y1)]
    box = fitz.Rect(
        min(p.x for p in corners), min(p.y for p in corners), max(p.x for p in corners), max(p.y for p in corners)
    )
    return [round(v - MARGIN, 2) for v in box]


def _page_plan(file_spec, file_index, page_index):
    """What this page looks like: template, name style, tilt, noise and look, all fixed by position so coverage is guaranteed."""
    templates = file_spec['templates']
    plan = {
        'template': templates[page_index % len(templates)],
        'style': _STYLES[(page_index + file_index) % 3],
        'dpi': file_spec['dpi'],
        'angle': file_spec['angle'] * (1 if page_index % 2 == 0 else -1) if file_spec['angle'] else 0.0,
        'noise': file_spec['noise'],
        'look': 'normal',
        'size': file_spec['size'],
    }
    if file_spec['name'] == 'bn_chat_luong_khac':
        if page_index == 0:
            plan.update(look='lowcontrast', angle=0.0)
        elif page_index == 1:
            plan.update(look='photo', angle=1.2)
        elif page_index % 2:
            plan.update(dpi=300, angle=-0.5)
    return plan


def _build_page(doc, file_spec, file_index, page_index, rng, file_name):
    plan = _page_plan(file_spec, file_index, page_index)
    values = _values(rng, plan['style'], page_index)
    cells = _layout(plan['template'], values, rng, plan['size'])
    words = _word_rects(cells)

    with fitz.open() as scratch:
        native = scratch.new_page(width=PAGE_W + 2 * MARGIN, height=PAGE_H + 2 * MARGIN)
        _paint_page(native, plan['look'], plan['noise'], rng)
        ink = '#8a8a8a' if plan['look'] == 'lowcontrast' else '#000000'
        _draw_cells(native, cells, ink, MARGIN)
        pix, move = _rasterise(native, plan['dpi'], plan['angle'])

    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    page.insert_image(page.rect, stream=pix.tobytes('png'))
    labels = []
    seen = {}
    for i, cell in enumerate(cells):
        if not cell.kind:
            continue
        skip = len(cell.label.split())
        rects = [_to_page(r, move) for _, r in words[i][skip : skip + len(cell.value.split())]]
        n = seen[cell.kind] = seen.get(cell.kind, 0) + 1
        labels.append(
            {
                'entity_id': f'{file_name}-p{page_index + 1}-{cell.kind}-{n}',
                'page': page_index + 1,
                'kind': cell.kind,
                'text': cell.value,
                'rects': rects,
                'action': cell.action,
            }
        )
    return {
        'labels': labels,
        'meta': {k: plan[k] for k in ('template', 'style', 'dpi', 'angle', 'noise', 'look')},
        'raster_sha256': hashlib.sha256(pix.samples).hexdigest(),
    }


def build_corpus(out_dir, only=None):
    """Write the corpus PDFs and labels.json into `out_dir`; return the labels dict. `only`: file names to build."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = []
    for file_index, spec in enumerate(FILES):
        if only and spec['name'] not in only:
            continue
        rng = random.Random(f'{SEED}/{spec["name"]}')
        labels, pages = [], []
        with fitz.open() as doc:
            for page_index in range(PAGES_PER_FILE):
                built = _build_page(doc, spec, file_index, page_index, rng, spec['name'])
                labels += built['labels']
                pages.append(dict(built['meta'], raster_sha256=built['raster_sha256']))
            doc.set_metadata({'creationDate': 'D:20261222000000', 'modDate': 'D:20261222000000'})
            path = out_dir / f'{spec["name"]}.pdf'
            doc.save(path, no_new_id=True, garbage=4, deflate=True)
        cases.append(
            {
                'case_id': spec['name'],
                'file': path.name,
                'source_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                'pages': pages,
                'labels': labels,
            }
        )
    result = {'corpus': 'hmu-scan-corpus-1', 'seed': SEED, 'cases': cases}
    (out_dir / 'labels.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf8')
    return result


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out_dir')
    args = ap.parse_args()
    built = build_corpus(args.out_dir)
    print(
        sum(len(c['pages']) for c in built['cases']), 'pages,', sum(len(c['labels']) for c in built['cases']), 'labels'
    )
