import json, tempfile, unicodedata, unittest
from pathlib import Path
from unittest.mock import patch
import fitz
import deid_rules as d

GRAY = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 8, 8), 0); GRAY.clear_with(90)

def page_with(lines=(), images=(), size=(595, 842)):
    doc = fitz.open(); p = doc.new_page(width=size[0], height=size[1])
    for x, y, t in lines: p.insert_text((x, y), t, fontsize=9)
    for r in images: p.insert_image(fitz.Rect(r), pixmap=GRAY, keep_proportion=False)
    return doc, p

def boxed_text(p, qs):
    return [p.get_textbox(fitz.Rect(r)).strip() for q in qs for r in q['rects']]

def header_texts(texts):
    # helv cannot draw accents, so lines are fed in as word tuples, all at one height inside the header zone.
    lines = [[(40 + 60 * i, 40, 95 + 60 * i, 50, w, 0, 0, i) for i, w in enumerate(t.split())] for t in texts]
    with patch.object(d, 'lines_of', return_value=lines):
        return [q['text'] for q in d.header_proposals(page_with()[1])]

class HeaderTests(unittest.TestCase):
    def test_header_lines_and_logo_selected_title_and_body_kept(self):
        doc, p = page_with([(80, 40, 'BENH VIEN DAI HOC Y HA NOI'), (80, 55, 'Khoa Noi tong hop'), (40, 70, 'BM.01/XN'),
                            (330, 100, 'PHIEU KET QUA XET NGHIEM'), (40, 400, 'Glucose 5.2 mmol/L')], images=[(30, 25, 75, 70)])
        qs = d.header_proposals(p)
        self.assertEqual([q['kind'] for q in qs].count('HOSPITAL_LOGO'), 1)
        text = ' '.join(boxed_text(p, [q for q in qs if q['kind'] == 'HOSPITAL_HEADER']))
        for v in ('BENH VIEN', 'Khoa Noi', 'BM.01'): self.assertIn(v, text)
        for v in ('PHIEU', 'Glucose'): self.assertNotIn(v, text)
        self.assertTrue(all(q['selected'] and q['rule'].startswith('deid_') and 'id' not in q for q in qs))

    def test_accented_and_unaccented_header_match_but_form_title_kept(self):
        header = ['TRUONG DAI HOC Y HA NOI', 'TRƯỜNG ĐẠI HỌC Y HÀ NỘI', 'SỞ Y TẾ HÀ NỘI', 'Mau thuong quy']
        kept = ['PHIEU KHAM BENH VIEN', 'PHIẾU KHÁM BỆNH VIỆN', 'Khoa/Phong: Noi']
        self.assertEqual(header_texts(header + kept), header)

    def test_folded_pattern_applies_only_to_lines_without_any_diacritic(self):
        def nfd(text): return unicodedata.normalize('NFD', text)
        hospital = 'BỆNH VIỆN ĐẠI HỌC Y HÀ NỘI'
        masked = ['Mẫu thường', hospital, nfd(hospital), 'TRUONG DAI HOC Y HA NOI']
        kept = ['Xét nghiệm máu thường quy', nfd('Xét nghiệm máu thường quy'),
                'TRUONG DAI HOC Y HA NOI đ',  # đ alone counts as a diacritic
                'Chuyển từ Bệnh viện tỉnh', nfd('Chuyển từ Bệnh viện tỉnh'), nfd('PHIẾU KHÁM BỆNH VIỆN')]
        self.assertEqual(header_texts(masked + kept), masked)

    def test_wide_banner_and_body_images_are_not_logos(self):
        doc, p = page_with(images=[(20, 20, 400, 90), (30, 300, 75, 345)])
        self.assertEqual([q for q in d.header_proposals(p) if q['kind'] == 'HOSPITAL_LOGO'], [])

    def test_large_top_image_is_logo_only_up_to_160_wide(self):
        for rect, expected in (((30, 5, 230, 115), []), ((30, 10, 170, 110), [[30, 10, 170, 110]])):
            doc, p = page_with(images=[rect])
            self.assertEqual([q['rects'][0] for q in d.header_proposals(p) if q['kind'] == 'HOSPITAL_LOGO'], expected)

    def test_hospital_mention_after_clinical_narrative_is_not_a_header(self):
        # After the first two, each kept line ends its lead-in with a different narrative phrase.
        kept = ['Thoi gian dieu tri tai Benh vien tu ngay 01/02', 'Chuyen den tu Benh vien tuyen duoi vi sot cao',
                'Vao vien tai Benh vien tinh', 'Nhap vien tai: Benh vien tinh', 'Ra vien tai - Benh vien tinh',
                'Chuyen den Benh vien tinh', 'Chuyen tu Benh vien tinh', 'Den tu Benh vien tinh',
                'Chuyen vien tu Benh vien tinh', 'Chuyen tuyen tu Benh vien tinh']
        masked = ['Kho nha thuoc Benh vien Dai hoc Y', 'BO Y TE - BENH VIEN DA KHOA', 'Benh vien Da khoa - noi dieu tri',
                  'PHONG KHAM CHUYEN KHOA - BENH VIEN DA KHOA', 'TRUNG TAM DIEU TRI THEO YEU CAU - BENH VIEN DA KHOA',
                  'LODEN TU - BENH VIEN DA KHOA']  # 'den tu' only as whole words
        found = []
        for text in kept + masked:  # one page each, so every line sits in the header zone
            doc, p = page_with([(40, 40, text)])
            found += [q['text'] for q in d.header_proposals(p)]
        self.assertEqual(found, masked)

    def test_short_header_lines_masked_anywhere_across_long_ones_only_on_the_left(self):
        masked = ['BM.01/XN', 'Khoa Noi tong hop', 'Ghi chu cua Benh vien ve ket qua',  # the last has 8 words
                  'Ghi chu ben trai cua Benh vien ve ket qua']  # long, but starts on the left
        doc, p = page_with([(450, 25, masked[0]), (420, 40, masked[1]), (300, 55, masked[2]),
                            (300, 70, 'Ghi chu cua Benh vien ve ket qua nay'),  # 9 words, right half
                            (330, 85, 'PHIEU KET QUA BENH VIEN'), (40, 100, masked[3])])
        self.assertEqual([q['text'] for q in d.header_proposals(p)], masked)

class CodeImageTests(unittest.TestCase):
    def test_barcode_and_qr_images_masked_big_medical_image_kept(self):
        doc, p = page_with(images=[(400, 300, 560, 340), (500, 700, 560, 760), (60, 400, 400, 700)])
        rects = [fitz.Rect(q['rects'][0]) for q in d.code_image_proposals(p)]
        self.assertEqual(len(rects), 2)
        self.assertFalse(any(r.intersects(fitz.Rect(60, 400, 400, 700)) for r in rects))

    def test_full_width_strip_masked_only_as_letterhead_banner(self):
        # A scan stored as horizontal strips must not be blanked; only a top-of-page banner counts.
        doc, p = page_with(images=[(0, 300, 595, 350), (0, 20, 595, 70)])
        self.assertEqual([q['rects'][0] for q in d.code_image_proposals(p)], [[0, 20, 595, 70]])

    def test_margined_strip_kept_banner_and_mid_page_barcode_masked(self):
        doc, p = page_with(images=[(36, 300, 559, 350), (0, 20, 595, 70), (400, 500, 560, 540)])
        self.assertEqual([q['rects'][0] for q in d.code_image_proposals(p)], [[0, 20, 595, 70], [400, 500, 560, 540]])
