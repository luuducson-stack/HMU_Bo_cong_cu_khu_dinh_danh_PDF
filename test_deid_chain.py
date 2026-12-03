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

def accented_line(text, form='NFC', x=400, y=600):
    # helv cannot draw accents, so accented lines are fed in as word tuples.
    words = unicodedata.normalize(form, text).split()
    return [[(x + 25 * i, y, x + 22 + 25 * i, y + 10, w, 0, 0, i) for i, w in enumerate(words)]]

def sign(p):
    p.draw_bezier((400, 650), (430, 620), (450, 680), (480, 640), color=(0, 0, .6), width=1.5)

class TextRuleTests(unittest.TestCase):
    def test_bhyt_staff_short_and_printed_by(self):
        doc, p = page_with([(40, 200, 'The BHYT: DN4010123456789'), (40, 215, 'So the BHYT GD 4 01 0123456789'),
                            (40, 300, 'Paracetamol 500mg (VC.Mau) NV.Thu'), (40, 800, 'Nguoi in: Tran Van Binh, ngay 01/02/2026'),
                            (40, 330, 'BHYT chi tra 80%')])
        qs = d.bhyt_proposals(p) + d.staff_short_proposals(p)
        masked = boxed_text(p, qs)
        for v in ('DN4010123456789', 'GD', '4', '01', '0123456789', '(VC.Mau)', 'NV.Thu', 'Tran', 'Van', 'Binh,'):
            self.assertIn(v, masked)
        for v in ('Paracetamol', '500mg', 'chi', '80%', 'ngay', '01/02/2026'): self.assertNotIn(v, masked)

    def test_signature_ink_under_caption_masked_caption_and_date_kept(self):
        doc, p = page_with([(380, 600, 'Ngay 01 thang 02 nam 2026'), (390, 615, '(Ky va ghi ro ho ten)')])
        sign(p)
        qs = d.caption_ink_proposals(p)
        self.assertEqual(len(qs), 1); r = fitz.Rect(qs[0]['rects'][0])
        self.assertTrue(r.contains(fitz.Point(440, 650)))
        caption = p.search_for('(Ky va ghi ro ho ten)')[0]
        self.assertGreaterEqual(r.y0, caption.y1 - .5)
        self.assertEqual((qs[0]['kind'], qs[0]['rule']), ('SIGNATURE_IMAGE', 'deid_caption_ink'))

    def test_page_proposals_dedupe_and_skip_rotated_pages(self):
        doc, p = page_with([(80, 40, 'BENH VIEN DAI HOC Y HA NOI'), (40, 200, 'Ma NB: 9900000001')], images=[(400, 40, 560, 80)])
        qs = d.page_proposals(p)
        rect_lists = [json.dumps(q['rects']) for q in qs]
        self.assertEqual(len(rect_lists), len(set(rect_lists)))
        self.assertIn('9900000001', boxed_text(p, qs))
        p.set_rotation(90); self.assertEqual(d.page_proposals(p), [])

    def test_bhyt_billing_values_and_short_runs_are_kept(self):
        doc, p = page_with([(40, 200, 'Quy BHYT 50000'), (40, 215, 'Muc huong BHYT: 4'), (40, 230, 'BHYT: 1234567'),
                            (40, 245, 'Quy BHYT: 150.000 50.000'), (40, 260, 'BHYT 50000 . . . 40000'),
                            (40, 275, 'Quy (BHYT): 50000')])
        self.assertEqual(d.bhyt_proposals(p), [])

    def test_bhyt_label_in_parentheses_is_recognised(self):
        for label in ('So the (BHYT):', 'So the (BHYT)', 'So the (BHYT) :', '(B.H.Y.T):', '(The BHYT):'):
            doc, p = page_with([(40, 200, f'{label} DN 4 01 0123456789')])
            self.assertEqual(boxed_text(p, d.bhyt_proposals(p)), ['DN', '4', '01', '0123456789'], label)

    def test_bhyt_card_gives_one_proposal_even_when_punctuated(self):
        for text, expected in (('BHYT: 12345678', ['12345678']),
                               ('BHYT: DN4010123456789', ['DN4010123456789']),  # both rules hit this word
                               ('B.H.Y.T : DN 4 01 0123456789, gia tri', ['DN', '4', '01', '0123456789,']),
                               ('Ma the (DN4010123456789).', ['(DN4010123456789).'])):
            doc, p = page_with([(40, 200, text)])
            qs = d.bhyt_proposals(p)
            self.assertEqual((len(qs), boxed_text(p, qs)), (1, expected), text)
            self.assertEqual(qs[0]['kind'], 'HEALTH_INSURANCE_ID')

    def test_bhyt_run_takes_a_letter_prefixed_part_only_first(self):
        for text, expected in (('BHYT: DN4010123456789 Ho ten: X', ['DN4010123456789']),
                               ('BHYT GD 4 01 0123456789', ['GD', '4', '01', '0123456789']),
                               ('BHYT: DN 4 01 0123456789 VN', ['DN', '4', '01', '0123456789']),
                               ('BHYT: 4 01 0123456789 HN12', ['4', '01', '0123456789'])):
            doc, p = page_with([(40, 200, text)])
            self.assertEqual(boxed_text(p, d.bhyt_proposals(p)), expected, text)

    def test_organism_place_and_exam_abbreviations_are_not_staff_names(self):
        kept = ['E.Coli', 'H.Pylori', 'S.Aureus', 'K.Pneumoniae', '(E.Coli),', 'TP.Ha', 'TX.Son', 'CT.Scanner',
                'MRI.So', 'XQ.Phoi', '(XQ.Phoi),', 'SA.Bung', 'XN.Mau', 'ECG.Thuong', 'EKG.Thuong',
                'TM.Chu', 'HCV.Ab', 'HBV.Dna', 'HAV.Igm', 'HEV.Igg', 'HIV.Ab', 'DNA.Dinh', 'RNA.Dinh', 'HP.Test']
        masked = '(VC.Mau) NV.Thu, TT.Lan CTV.Hoa KTV.Hoa.'  # only a whole prefix is excluded, so CTV stays masked
        doc, p = page_with([(40, 200 + 15 * i, t) for i, t in enumerate(kept)] + [(40, 600, masked)])
        self.assertEqual(boxed_text(p, d.staff_short_proposals(p)), masked.split())

    def test_printed_by_keeps_a_following_date_or_time(self):
        for label in ('Nguoi in:', 'Nguoi in :'):
            for tail in ('01/02/2026 14:30', '10:20:05', '14h30', '- 01/02/26', 'NGAY 1'):
                doc, p = page_with([(40, 800, f'{label} Tran Van Binh {tail}')])
                masked = boxed_text(p, d.staff_short_proposals(p))
                self.assertEqual([w for w in masked if w != '-'], ['Tran', 'Van', 'Binh'], (label, tail))
        for text in ('Nguoi in: ngay 01/02/2026', 'Nguoi in :', 'Nguoi in:', 'Ban in: Tran Van Binh',
                     'Ban in : Tran Van Binh', 'Nguoi in Tran Van Binh', 'in : Tran Van Binh'):
            doc, p = page_with([(40, 800, text)])
            self.assertEqual(d.staff_short_proposals(p), [], text)

    def test_staff_rules_match_accented_text_in_both_unicode_forms(self):
        for form in ('NFC', 'NFD'):
            for text, expected in (('Người in: Trần Văn Bình, Ngày 01', ['Trần Văn Bình']),
                                   ('Người in : Trần Văn Bình, Ngày 01', ['Trần Văn Bình']),
                                   ('(VC.Máu) ĐD.Hằng', ['VC.Máu', 'ĐD.Hằng']),
                                   ('ĐM.Chủ (ĐM.Phổi), (VC.Máu)', ['VC.Máu'])):
                with patch.object(d, 'lines_of', return_value=accented_line(text, form)):
                    found = [unicodedata.normalize('NFC', q['text']) for q in d.staff_short_proposals(None)]
                self.assertEqual(found, expected, (form, text))

    def test_overlapping_or_touching_captions_make_one_proposal(self):
        for caption in ('(Ky va ghi ro ho ten)', '(Ky va ghi ro ho, ten)', 'Chu ky, ghi ro ho ten',
                        'Ky ten - ghi ro ho ten', 'Chu ky:', '(Ky ten)', '(Ky ten)   (Ky ten)'):  # 7.5pt apart
            doc, p = page_with([(390, 615, caption)]); sign(p)
            self.assertEqual(len(d.caption_ink_proposals(p)), 1, caption)

    def test_caption_words_glued_by_punctuation_are_found(self):
        for caption in ('(Ky,ghi ro ho ten)', '(Ky va ghi ro ho,ten)', 'Chu_ky:', 'Ky.ten'):
            doc, p = page_with([(390, 615, caption)]); sign(p)
            self.assertEqual(len(d.caption_ink_proposals(p)), 1, caption)

    def test_neighbouring_captions_further_than_10pt_apart_stay_separate(self):
        for spaces in (5, 40):  # 12.5pt and 100pt of blank between them
            doc, p = page_with([(250, 615, '(Ky ten)' + ' ' * spaces + '(Ky ten)')])
            self.assertEqual(len(list(d.lines_of(p))), 1)
            self.assertEqual(len(d._caption_boxes(next(d.lines_of(p)))), 2, spaces)
        left, right = fitz.Rect(255, 640, 290, 660), fitz.Rect(385, 650, 420, 670)  # one signature under each
        for ink in (left, right):
            p.insert_image(ink, pixmap=GRAY, keep_proportion=False)
        rects = [fitz.Rect(q['rects'][0]) for q in d.caption_ink_proposals(p)]
        self.assertEqual(len(rects), 2)
        for rect, ink in zip(rects, (left, right)):
            self.assertTrue(rect.contains(ink) and (ink + (-2.5, -2.5, 2.5, 2.5)).contains(rect), rect)

    def assert_mask_is(self, p, ink):
        qs = d.caption_ink_proposals(p)
        self.assertEqual(len(qs), 1, ink)
        r = fitz.Rect(qs[0]['rects'][0])
        self.assertTrue(r.contains(ink) and (ink + (-2.5, -2.5, 2.5, 2.5)).contains(r), (r, ink))

    def test_every_stroke_of_a_multi_path_vector_signature_is_masked(self):
        doc, p = page_with([(390, 615, '(Ky ten)')])
        # Separate paths. The curves are monotone, so each one reaches the corners of its own box.
        p.draw_bezier((370, 645), (378, 645), (385, 665), (392, 665))
        p.draw_bezier((394, 668), (402, 668), (410, 642), (418, 642))
        p.draw_bezier((420, 650), (427, 650), (431, 658), (438, 658))
        p.draw_bezier((430, 672), (437, 672), (447, 674), (454, 674))  # only 2pt tall
        p.draw_line((372, 680), (402, 690))  # slanted
        p.draw_line((440, 686), (455, 686))  # level, but under 20pt
        self.assert_mask_is(p, fitz.Rect(370, 642, 455, 690))

    def test_slanted_quad_and_polyline_strokes_are_ink(self):
        for points, ink, items in (
                ([(380, 645), (440, 660), (420, 690), (370, 665), (380, 645)], (370, 645, 440, 690), ['qu']),
                ([(370, 645), (385, 665), (400, 645), (415, 665), (430, 645)], (370, 645, 430, 665), ['l'] * 4)):
            doc, p = page_with([(390, 615, '(Ky ten)')])
            p.draw_polyline(points, lineJoin=1)  # a mitred corner would put ink well past its point
            self.assertEqual([item[0] for drawing in p.get_drawings() for item in drawing['items']], items)
            self.assert_mask_is(p, fitz.Rect(ink))

    def test_level_or_upright_line_counts_as_ruling_only_from_20pt(self):
        for end, expected in (((390, 660), 0), ((389, 660), 1), ((370, 680), 0), ((370, 679), 1)):
            doc, p = page_with([(390, 615, '(Ky ten)')])
            p.draw_line((370, 660), end)
            self.assertEqual(len(d.caption_ink_proposals(p)), expected, end)

    def test_curved_path_under_100_by_40pt_gets_no_edge_bands(self):
        for ink in ((360, 640, 450, 685), (350, 640, 460, 675)):  # too narrow, too low
            doc, p = page_with([(390, 615, '(Ky ten)')])
            x0, y0, x1, y1 = ink
            p.draw_bezier((x0, y0), (x0 + 30, y0), (x1 - 30, y1), (x1, y1))
            self.assert_mask_is(p, fitz.Rect(ink))

    def test_box_drawn_with_lines_and_rounded_frame_are_not_ink(self):
        box = [(362, 648), (462, 648), (462, 698), (362, 698), (362, 648)]
        doc, p = page_with([(390, 615, '(Ky ten)')])
        p.draw_polyline(box)
        self.assertEqual([item[0] for drawing in p.get_drawings() for item in drawing['items']], ['qu'])
        self.assertEqual(d.caption_ink_proposals(p), [])
        for frame in ((355, 640, 455, 680), (350, 630, 460, 690)):  # exactly 100 x 40, and larger
            doc, p = page_with([(390, 615, '(Ky ten)')])
            p.draw_rect(fitz.Rect(frame), radius=.1)
            self.assertEqual(d.caption_ink_proposals(p), [], frame)

    def test_raster_signature_rect_covers_the_ink_tightly(self):
        ink = fitz.Rect(400, 640, 460, 670)  # inside the caption's x range +/- 45pt
        doc, p = page_with([(390, 615, '(Ky ten)')], images=[ink])
        r = fitz.Rect(d.caption_ink_proposals(p)[0]['rects'][0])
        self.assertTrue(r.contains(ink), r)
        self.assertTrue((ink + (-2.5, -2.5, 2.5, 2.5)).contains(r), r)

    def test_large_picture_under_a_caption_is_not_cut(self):
        for pictures in ([(300, 430, 500, 630)], [(250, 425, 560, 800)], [(0, 0, 595, 842)],  # 200pt a side and up
                         [(0, 0, 595, 842), (300, 430, 560, 640)]):  # one large picture on another
            doc, p = page_with([(390, 415, '(Ky ten)')], images=pictures)
            self.assertEqual(d.caption_ink_proposals(p), [], pictures)
        sign_image = fitz.Rect(400, 425, 450, 445)  # a signature between the caption and a picture
        doc, p = page_with([(390, 415, '(Ky ten)')], images=[sign_image, (300, 455, 520, 675)])
        r = fitz.Rect(d.caption_ink_proposals(p)[0]['rects'][0])
        self.assertTrue(r.contains(sign_image) and (sign_image + (-2.5, -2.5, 2.5, 2.5)).contains(r), r)

    def test_signature_image_on_a_scan_background_is_masked(self):
        # The background is dark too, so a tight rect shows that only the smaller image counted.
        for signature in (fitz.Rect(400, 640, 460, 670), fitz.Rect(380, 630, 460, 710)):  # signature, stamp
            doc, p = page_with([(390, 615, '(Ky ten)')], images=[(0, 0, 595, 842), signature])
            qs = d.caption_ink_proposals(p)
            self.assertEqual(len(qs), 1, signature)
            r = fitz.Rect(qs[0]['rects'][0])
            self.assertTrue(r.contains(signature) and (signature + (-2.5, -2.5, 2.5, 2.5)).contains(r), r)

    def test_blank_small_image_on_a_scan_brings_back_neither_background_nor_text(self):
        white = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 8, 8), 0); white.clear_with(255)
        doc, p = page_with([(390, 615, '(Ky ten)')], images=[(0, 0, 595, 842)])
        p.insert_image(fitz.Rect(375, 640, 465, 680), pixmap=white, keep_proportion=False)
        p.insert_text((390, 665), 'Tran Van Binh', fontsize=9)
        self.assertEqual(d.caption_ink_proposals(p), [])

    def test_images_with_a_side_under_200pt_under_a_caption_are_still_masked(self):
        for image in ((400, 425, 460, 455),  # signature
                      (380, 425, 460, 505),  # stamp
                      (300, 425, 499, 624),  # 199pt a side
                      (300, 425, 560, 485),  # wide but low
                      (400, 425, 460, 640)):  # tall but narrow
            doc, p = page_with([(390, 415, '(Ky ten)')], images=[image])
            self.assertEqual(len(d.caption_ink_proposals(p)), 1, image)

    def test_text_rules_frames_and_batched_grid_under_a_caption_are_not_ink(self):
        doc, p = page_with([(390, 615, '(Ky ten)'), (390, 665, 'Tran Van Binh')])
        p.draw_line((360, 630), (480, 630))
        p.draw_rect(fitz.Rect(360, 640, 480, 700))
        grid = p.new_shape()  # one path holding several rules and a cell
        for y in (645, 677, 697): grid.draw_line((362, y), (478, y))
        grid.draw_line((420, 645), (420, 697)); grid.draw_rect(fitz.Rect(430, 650, 470, 672))
        grid.finish(width=.5); grid.commit()
        self.assertEqual(d.caption_ink_proposals(p), [])
        ink = fitz.Rect(375, 650, 405, 656)
        p.insert_image(ink, pixmap=GRAY, keep_proportion=False)  # ink inside the frame
        r = fitz.Rect(d.caption_ink_proposals(p)[0]['rects'][0])
        self.assertTrue((ink + (-2.5, -2.5, 2.5, 2.5)).contains(r), r)

    def test_specks_no_caption_and_caption_at_the_page_edge_give_nothing(self):
        for lines, images in (([(390, 615, '(Ky ten)')], [(430, 650, 431.5, 651.5)]),  # under 25 pixels
                              ([(390, 615, 'Ket luan')], [(400, 640, 470, 670)]),
                              ([(390, 840, '(Ky ten)')], [])):
            doc, p = page_with(lines, images=images)
            self.assertEqual(d.caption_ink_proposals(p), [], lines)

    def test_chu_ky_meaning_cycle_is_not_a_signature_caption(self):
        doc, p = page_with(images=[(400, 640, 470, 670)])
        for form in ('NFC', 'NFD'):
            for text, expected in (('Chu kỳ', 0), ('CHU KỲ', 0), ('Chữ ký', 1), ('CHỮ KÝ', 1), ('(Ký tên)', 1),
                                   ('(Chu-kỳ)', 0), ('(Chữ-ký)', 1), ('(Ký,ghi rõ họ tên)', 1)):
                with patch.object(d, 'lines_of', return_value=accented_line(text, form)):
                    self.assertEqual(len(d.caption_ink_proposals(p)), expected, (form, text))

    def test_page_proposals_runs_every_rule_keeps_the_logo_and_adds_folder_values(self):
        doc, p = page_with([(40, 200, 'Ma NB: 9900000001'), (40, 215, 'BHYT: DN4010123456789'), (40, 230, 'NV.Thu'),
                            (300, 760, '9900000001 HS-2026-77'), (390, 615, '(Ky ten)')], images=[(400, 40, 560, 80)])
        sign(p)
        values = {'MEDICAL_RECORD_ID': ['HS-2026-77'], 'PATIENT_ID': []}
        qs = d.page_proposals(p, values)
        self.assertEqual([q['kind'] for q in qs if q['rects'] == [[400, 40, 560, 80]]], ['HOSPITAL_LOGO'])
        self.assertEqual({q['kind'] for q in qs}, {'HOSPITAL_LOGO', 'PATIENT_ID', 'MEDICAL_RECORD_ID',
                         'HEALTH_INSURANCE_ID', 'HEALTHCARE_STAFF_NAME', 'SIGNATURE_IMAGE'})
        self.assertEqual(boxed_text(p, qs).count('9900000001'), 2)  # the page's own ID reaches its repeat
        self.assertIn('HS-2026-77', boxed_text(p, qs))
        self.assertEqual(values, {'MEDICAL_RECORD_ID': ['HS-2026-77'], 'PATIENT_ID': []})  # caller's dict untouched
