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

def inner_text(p, qs):
    # Rects are rounded to .001pt and get_textbox counts any overlap, so read sub-word boxes slightly inset.
    return [p.get_textbox(fitz.Rect(r) + (.01, 0, -.01, 0)).strip() for q in qs for r in q['rects']]

class ValueTests(unittest.TestCase):
    def test_label_values_found_labels_and_drug_names_kept(self):
        doc, p = page_with([(40, 200, 'Ma so benh pham: XN2603-0815'), (40, 215, 'Ma NB: 9900000001'), (40, 230, 'Ma ho so: Clariscan')])
        self.assertEqual(d.code_values(p), {'XN2603-0815'})
        self.assertEqual(d.patient_id_values(p), {'9900000001'})
        qs = d.value_proposals(p, {'MEDICAL_RECORD_ID': ['XN2603-0815'], 'PATIENT_ID': ['9900000001']})
        self.assertEqual(sorted(boxed_text(p, qs)), ['9900000001', 'XN2603-0815'])
        self.assertEqual({q['kind'] for q in qs}, {'MEDICAL_RECORD_ID', 'PATIENT_ID'})
        self.assertTrue(all(q['rule'] == 'deid_repeated_value' and q['text'] in boxed_text(p, [q]) and 'id' not in q for q in qs))

    def test_folder_values_reach_unlabelled_repeats(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / '9900000001_NGUYEN_VAN_A'; folder.mkdir()
            for name, text in (('a.pdf', 'Ma NB: 9900000001'), ('b.pdf', 'Ma so ho so: HS-2026-77')):
                doc, _ = page_with([(40, 200, text)]); doc.save(folder / name)
            (folder / 'broken.pdf').write_bytes(b'not a pdf')
            values = d.folder_values(folder)
            self.assertEqual(values, {'MEDICAL_RECORD_ID': ['HS-2026-77'], 'PATIENT_ID': ['9900000001']})
            doc, p = page_with([(300, 760, '9900000001'), (300, 775, 'HS-2026-77')])
            self.assertEqual(len(d.value_proposals(p, values)), 2)

    def test_folder_values_skip_locked_files_and_subfolders(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td); (folder / 'sub').mkdir()
            doc, _ = page_with([(40, 200, 'Ma NB: 9900000001')])
            doc.save(folder / 'locked.pdf', encryption=fitz.PDF_ENCRYPT_AES_256, user_pw='u', owner_pw='o')
            doc.save(folder / 'sub' / 'nested.pdf')
            self.assertEqual(d.folder_values(folder), {'MEDICAL_RECORD_ID': [], 'PATIENT_ID': []})

    def test_value_match_is_whole_word_only(self):
        doc, p = page_with([(40, 200, 'PLT 1234567 x123456 (123456),')])
        self.assertEqual(inner_text(p, d.value_proposals(p, {'PATIENT_ID': ['123456']})), ['123456'])

    def test_glued_value_masks_only_its_own_characters(self):
        doc, p = page_with([(40, 200, 'BN:123456'), (40, 215, '123456/987654'),
                            (40, 230, 'x123456 1234567 123456x 9123456')])
        qs = d.value_proposals(p, {'PATIENT_ID': ['123456', '987654']})
        self.assertEqual(inner_text(p, qs), ['123456', '123456', '987654'])
        self.assertEqual([len(q['rects']) for q in qs], [1, 1, 1])  # each word gets only its own hit
        glued = next(fitz.Rect(w[:4]) for w in p.get_text('words') if w[4] == 'BN:123456')
        self.assertGreater(qs[0]['rects'][0][0], glued.x0 + 5)  # the prefix stays

    def test_value_match_ignores_case(self):
        doc, p = page_with([(40, 200, 'xn2603-0815 BP:Xn2603-0815')])
        qs = d.value_proposals(p, {'MEDICAL_RECORD_ID': ['XN2603-0815']})
        self.assertEqual(inner_text(p, qs), ['xn2603-0815', 'Xn2603-0815'])

    def test_glued_value_without_a_search_hit_masks_the_whole_word(self):
        doc, p = page_with([(40, 200, 'BN:123456')])
        with patch.object(fitz.Page, 'search_for', return_value=[]):
            qs = d.value_proposals(p, {'PATIENT_ID': ['123456']})
        self.assertEqual(boxed_text(p, qs), ['BN:123456'])

    def test_slash_joined_codes_also_count_part_by_part(self):
        for value, parts in (('12345678/XN260301/2026', {'12345678', 'XN260301'}),
                             ('12345678/123456.5/1234', {'12345678'})):  # decimal and short parts stay out
            doc, p = page_with([(40, 200, f'Ma so ho so: {value}')])
            self.assertEqual(d.code_values(p), {value} | parts, value)

    def test_code_fallback_reaches_at_most_200pt_right_of_the_label(self):
        label = (40, 200, 'Ma so benh pham:')
        edge = max(w[2] for w in page_with([label])[1].get_text('words'))
        for y in (201, 215):  # same row, line below
            for gap, expected in ((150, {'12345678'}), (250, set())):
                doc, p = page_with([label, (edge + gap, y, '12345678')])
                self.assertEqual(d.code_values(p), expected, (y, gap))

    def test_code_further_along_the_label_line_beats_the_line_below(self):
        for text in ('So ho so benh an: 12345678', 'So ho so / So BA: 12345678', 'Ma ho so: 12345678 87654321'):
            doc, p = page_with([(40, 200, text), (40, 215, '55555555')])
            self.assertEqual(d.code_values(p), {'12345678'}, text)

    def test_code_glued_to_a_date_keeps_only_its_code_part(self):
        for value, code in (('12345678/12/2026', '12345678'), ('12345678/12/03/2026', '12345678'),
                            ('123456/1/2026', '123456'), ('XN260312/11/2025', 'XN260312'),
                            ('12345678/12-03-2026', '12345678'), ('12345678/14h30', '12345678'),
                            ('2026-03-12/XN260312', 'XN260312')):
            doc, p = page_with([(40, 200, f'Ma so benh pham: {value}'), (40, 215, '55555555')])
            self.assertEqual(d.code_values(p), {code}, value)

    def test_tail_of_a_longer_number_is_not_read_as_a_day(self):
        doc, p = page_with([(40, 200, 'Ma so ho so: 12345678/2026'), (40, 215, '55555555')])
        self.assertEqual(d.code_values(p), {'12345678/2026', '12345678'})

    def test_patient_id_is_looked_for_in_the_next_two_words(self):
        wide = 'W' * 15  # wider than the 90pt same-row fallback, so only the two-word rule can reach past it
        for text, expected in (('Ma NB: BN 9900000001', {'9900000001'}),
                               (f'Ma NB: {wide} 9900000001', {'9900000001'}),
                               (f'Ma NB : - {wide} ... 9900000001', {'9900000001'}),  # punctuation is not a word
                               (f'Ma NB: {wide} so 9900000001', set()),  # third word
                               ('Ma NB: 9900000001 0900000000', {'9900000001'})):
            doc, p = page_with([(40, 200, text)])
            self.assertEqual(d.patient_id_values(p), expected, text)

    def test_letter_and_long_number_codes_stay_accepted(self):
        for value in ('XN2603-0815', 'HS-2026-77', '26A-XNK-12345', 'AAA1234567', '1234567890', '26G1234567'):
            doc, p = page_with([(40, 200, f'Ma so benh pham: {value}')])
            self.assertEqual(d.code_values(p), {value}, value)

    def test_dates_times_decimals_and_short_numbers_are_never_codes(self):
        # A false code is erased from every file in the patient folder.
        bad = ('12/03/2026', '12.03.2026', '12-03-2026', '12/03/26', '2026-03-12', '03/2026', '12/03/2026.', '12/03/2026-',
               '01/02/2026-05/02/2026', '08h30-09h15', '14h30-12/03/2026', '14h30p25', '14:30:25',
               '125.5', '123456.5', '1.250.000', '1234', 'XN-12345',
               '12/03/2026/14h30', '14h30/12/03/2026', 'Ngay12/03/2026', '12-15/03/2026', '12/03/2026-15h',
               '150000-450000', '150.000-450.000', '1000000UI', '12345.67mg', '1000000UI/ml', '450000/ul',
               '150000-450000UI', 'Thang03/2026', '12/03-15/03', '12.03/26',
               '150000/mm3', '4500000/mm3', '250000/cm3', '150000/mm3/12/03/2026', '12/03/2026/150000/mm3')
        for value in bad:
            for lines in ([(40, 200, f'Ma so benh pham: {value}')], [(40, 200, 'Ma so benh pham:'), (40, 215, value)]):
                doc, p = page_with(lines)
                self.assertEqual(d.code_values(p), set(), lines)

    def test_real_code_shapes_and_every_label_accepted(self):
        labels = ('Ma so mau:', 'Ma ket noi:', 'So ho so/So BA:', 'Ma HS:', 'So BP:', 'Ma so benh pham :')
        values = ('12345678', '1234567890', 'XN2603-0815', '26H1234567', 'GPB/26.12345', 'AAA1234567')
        for label, value in zip(labels, values):
            doc, p = page_with([(40, 200, f'{label} {value}.'), (40, 215, '55555555')])  # the line below must not win
            self.assertEqual(d.code_values(p), {value}, label)

    def test_code_fallback_takes_one_value_right_of_or_just_below_the_label(self):
        def codes(*lines): return d.code_values(page_with([(200, 200, 'Ma so benh pham:'), *lines])[1])
        self.assertEqual(codes((160, 215, '12345678')), {'12345678'})  # below, a little to the left
        self.assertEqual(codes((420, 201, '12345678')), {'12345678'})  # same row, separate text line
        self.assertEqual(codes((200, 212, '12345678'), (200, 224, '87654321')), {'12345678'})
        for far in ((100, 215), (200, 245), (40, 201), (200, 185)):  # too far left or below, left on the row, above
            self.assertEqual(codes((*far, '12345678')), set(), far)

    def test_patient_id_fallback_is_same_row_within_90pt(self):
        def ids(*lines): return d.patient_id_values(page_with([(40, 200, 'Ma NB:'), *lines])[1])
        self.assertEqual(ids((110, 202, '9900000001')), {'9900000001'})
        self.assertEqual(ids((200, 202, '9900000001')), set())
        self.assertEqual(ids((40, 215, '9900000001')), set())

    def test_accented_labels_match_in_both_unicode_forms(self):
        cases = ((d.code_values, 'Mã số bệnh phẩm: 12345678'), (d.code_values, 'SỐ HỒ SƠ: 12345678'),
                 (d.patient_id_values, 'Mã người bệnh: 12345678'), (d.patient_id_values, 'MÃ BỆNH NHÂN: 12345678'))
        for values_of, text in cases:
            for form in ('NFC', 'NFD'):  # helv cannot draw accents, so words are fed in as tuples
                words = unicodedata.normalize(form, text).split()
                lines = [[(40 + 60 * i, 200, 95 + 60 * i, 210, w, 0, 0, i) for i, w in enumerate(words)]]
                with patch.object(d, 'lines_of', return_value=lines):
                    self.assertEqual(values_of(None), {'12345678'}, (form, text))
