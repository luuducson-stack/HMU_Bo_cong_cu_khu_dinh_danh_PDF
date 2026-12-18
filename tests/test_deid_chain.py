import json, random, tempfile, unicodedata, unittest
from pathlib import Path
from unittest.mock import patch
import fitz
from hmu.detect import page_rules as d

GRAY = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 8, 8), 0)
GRAY.clear_with(90)


def qr_pixmap(seed=7, n=29, module=6, quiet=2):
    """A QR-like gray image: random modules, three finder patterns with their light ring, a light quiet zone."""
    rng = random.Random(seed)
    grid = [[rng.random() < 0.5 for _ in range(n)] for _ in range(n)]
    for ox, oy in ((0, 0), (n - 7, 0), (0, n - 7)):
        for y in range(-1, 8):
            for x in range(-1, 8):
                if 0 <= ox + x < n and 0 <= oy + y < n:
                    grid[oy + y][ox + x] = (
                        0 <= x < 7 and 0 <= y < 7 and (x in (0, 6) or y in (0, 6) or 2 <= x <= 4 and 2 <= y <= 4)
                    )
    side = (n + 2 * quiet) * module

    def dark(px, py):
        gx, gy = px // module - quiet, py // module - quiet
        return 0 <= gx < n and 0 <= gy < n and grid[gy][gx]

    return fitz.Pixmap(
        fitz.csGRAY, side, side, bytes(0 if dark(x, y) else 255 for y in range(side) for x in range(side)), False
    )


def page_with(lines=(), images=(), size=(595, 842)):
    doc = fitz.open()
    p = doc.new_page(width=size[0], height=size[1])
    for x, y, t in lines:
        p.insert_text((x, y), t, fontsize=9)
    for r in images:
        p.insert_image(fitz.Rect(r), pixmap=GRAY, keep_proportion=False)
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
        doc, p = page_with(
            [
                (80, 40, 'BENH VIEN DAI HOC Y HA NOI'),
                (80, 55, 'Khoa Noi tong hop'),
                (40, 70, 'BM.01/XN'),
                (330, 100, 'PHIEU KET QUA XET NGHIEM'),
                (40, 400, 'Glucose 5.2 mmol/L'),
            ],
            images=[(30, 25, 75, 70)],
        )
        qs = d.header_proposals(p)
        self.assertEqual([q['kind'] for q in qs].count('HOSPITAL_LOGO'), 1)
        text = ' '.join(boxed_text(p, [q for q in qs if q['kind'] == 'HOSPITAL_HEADER']))
        for v in ('BENH VIEN', 'Khoa Noi', 'BM.01'):
            self.assertIn(v, text)
        for v in ('PHIEU', 'Glucose'):
            self.assertNotIn(v, text)
        self.assertTrue(all(q['selected'] and q['rule'].startswith('deid_') and 'id' not in q for q in qs))

    def test_accented_and_unaccented_header_match_but_form_title_kept(self):
        header = ['TRUONG DAI HOC Y HA NOI', 'TRƯỜNG ĐẠI HỌC Y HÀ NỘI', 'SỞ Y TẾ HÀ NỘI', 'Mau thuong quy']
        kept = ['PHIEU KHAM BENH VIEN', 'PHIẾU KHÁM BỆNH VIỆN', 'Khoa/Phong: Noi']
        self.assertEqual(header_texts(header + kept), header)

    def test_folded_pattern_applies_only_to_lines_without_any_diacritic(self):
        def nfd(text):
            return unicodedata.normalize('NFD', text)

        hospital = 'BỆNH VIỆN ĐẠI HỌC Y HÀ NỘI'
        masked = ['Mẫu thường', hospital, nfd(hospital), 'TRUONG DAI HOC Y HA NOI']
        kept = [
            'Xét nghiệm máu thường quy',
            nfd('Xét nghiệm máu thường quy'),
            'TRUONG DAI HOC Y HA NOI đ',  # đ alone counts as a diacritic
            'Chuyển từ Bệnh viện tỉnh',
            nfd('Chuyển từ Bệnh viện tỉnh'),
            nfd('PHIẾU KHÁM BỆNH VIỆN'),
        ]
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
        kept = [
            'Thoi gian dieu tri tai Benh vien tu ngay 01/02',
            'Chuyen den tu Benh vien tuyen duoi vi sot cao',
            'Vao vien tai Benh vien tinh',
            'Nhap vien tai: Benh vien tinh',
            'Ra vien tai - Benh vien tinh',
            'Chuyen den Benh vien tinh',
            'Chuyen tu Benh vien tinh',
            'Den tu Benh vien tinh',
            'Chuyen vien tu Benh vien tinh',
            'Chuyen tuyen tu Benh vien tinh',
        ]
        masked = [
            'Kho nha thuoc Benh vien Dai hoc Y',
            'BO Y TE - BENH VIEN DA KHOA',
            'Benh vien Da khoa - noi dieu tri',
            'PHONG KHAM CHUYEN KHOA - BENH VIEN DA KHOA',
            'TRUNG TAM DIEU TRI THEO YEU CAU - BENH VIEN DA KHOA',
            'LODEN TU - BENH VIEN DA KHOA',
        ]  # 'den tu' only as whole words
        found = []
        for text in kept + masked:  # one page each, so every line sits in the header zone
            doc, p = page_with([(40, 40, text)])
            found += [q['text'] for q in d.header_proposals(p)]
        self.assertEqual(found, masked)

    def test_body_sentence_mentioning_another_hospital_is_not_a_header(self):
        doc, p = page_with(
            [
                (40, 40, 'BENH VIEN DAI HOC Y HA NOI'),
                (
                    40,
                    100,
                    'sinh, corticoid, loi tieu, chong dong >> Giai thich cho gia dinh tinh trang benh >> Kinh chuyen benh vien Bach Mai xet lam',
                ),
                (40, 70, 'Kinh chuyen Benh vien Bach Mai'),
            ]
        )
        self.assertEqual([q['text'] for q in d.header_proposals(p)], ['BENH VIEN DAI HOC Y HA NOI'])

    def test_left_right_header_on_one_line_is_still_masked(self):
        # OCR and some forms put the hospital and the national motto on one line: 15 words.
        doc, p = page_with([(40, 70, 'BENH VIEN DAI HOC Y HA NOI        CONG HOA XA HOI CHU NGHIA VIET NAM')])
        self.assertEqual(
            [q['text'] for q in d.header_proposals(p)],
            ['BENH VIEN DAI HOC Y HA NOI CONG HOA XA HOI CHU NGHIA VIET NAM'],
        )

    def test_header_band_is_capped_on_tall_pages(self):
        doc, p = page_with(
            [(40, 40, 'BENH VIEN DAI HOC Y HA NOI'), (40, 250, 'BENH VIEN DAI HOC Y HA NOI')], size=(595, 2000)
        )
        self.assertEqual([q['rects'][0][1] < 100 for q in d.header_proposals(p)], [True])

    def test_short_header_lines_masked_anywhere_across_long_ones_only_on_the_left(self):
        masked = [
            'BM.01/XN',
            'Khoa Noi tong hop',
            'Ghi chu cua Benh vien ve ket qua',  # the last has 8 words
            'Ghi chu ben trai cua Benh vien ve ket qua',
        ]  # long, but starts on the left
        doc, p = page_with(
            [
                (450, 25, masked[0]),
                (420, 40, masked[1]),
                (300, 55, masked[2]),
                (300, 70, 'Ghi chu cua Benh vien ve ket qua nay'),  # 9 words, right half
                (330, 85, 'PHIEU KET QUA BENH VIEN'),
                (40, 100, masked[3]),
            ]
        )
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

    def test_small_signature_images_masked_larger_pictures_kept(self):
        signatures = [(100, 300, 208, 345), (300, 300, 387, 350)]  # 108x45, 87x50
        doc, p = page_with(images=signatures + [(100, 400, 200, 500), (100, 600, 400, 678)])  # 100x100, 300x78
        qs = d.code_image_proposals(p)
        self.assertEqual([q['rects'][0] for q in qs], [list(r) for r in signatures])
        self.assertTrue(all(q['kind'] == 'CODE_IMAGE' and 'chữ ký/con dấu' in q['provenance'] for q in qs))

    def test_large_qr_image_is_masked(self):
        # A bank or invoice-lookup QR is shown big (150-220pt): too large for the small-image rule.
        doc, p = page_with()
        for r in ((60, 500, 210, 650), (300, 500, 520, 720)):
            p.insert_image(fitz.Rect(r), pixmap=qr_pixmap(), keep_proportion=False)
        qs = d.code_image_proposals(p)
        self.assertEqual(
            [(q['kind'], q['rule'], q['selected']) for q in qs], [('CODE_IMAGE', 'deid_qr_image', True)] * 2
        )
        self.assertEqual([q['rects'][0] for q in qs], [[60, 500, 210, 650], [300, 500, 520, 720]])

    def test_qr_with_a_mid_grey_logo_is_masked(self):
        # Real payment QRs are ~88pt and about 15% mid tones (logo, soft edges): dark + light pixels reach only 0.82-0.87.
        pix = qr_pixmap()
        side = pix.width
        pix.set_rect(fitz.IRect(side * 33 // 100, side * 33 // 100, side * 67 // 100, side * 67 // 100), (140,))
        doc, p = page_with()
        p.insert_image(fitz.Rect(60, 500, 148, 588), pixmap=pix, keep_proportion=False)
        self.assertEqual([q['rule'] for q in d.code_image_proposals(p)], ['deid_qr_image'])

    def test_image_clipped_away_by_the_page_is_not_a_qr(self):
        doc, p = page_with()
        self.assertFalse(d._qr_like(p, (-50, -50, -5, -5)))  # outside the page on both axes: an empty pixmap

    def test_large_clinical_pictures_are_not_qr(self):
        rng = random.Random(3)
        text_doc, text_page = page_with(
            [(10, 20 + 14 * i, 'Ket luan: benh nhan tinh, an uong tot') for i in range(12)], size=(200, 200)
        )
        pictures = [
            fitz.Pixmap(
                fitz.csRGB, 200, 200, bytes(rng.randrange(256) for _ in range(200 * 200 * 3)), False
            ),  # colour photo
            fitz.Pixmap(
                fitz.csGRAY, 200, 200, bytes(x * 255 // 199 for _ in range(200) for x in range(200)), False
            ),  # smooth ramp
            text_page.get_pixmap(dpi=72, colorspace=fitz.csGRAY, alpha=False),  # sparse black text on white
            fitz.Pixmap(fitz.csGRAY, 150, 150, bytes(150 * 150), False),
        ]  # solid black
        for i, pix in enumerate(pictures):
            doc, p = page_with()
            p.insert_image(fitz.Rect(100, 300, 100 + pix.width, 300 + pix.height), pixmap=pix, keep_proportion=False)
            self.assertEqual(d.code_image_proposals(p), [], i)

    def test_top_center_barcode_image_is_masked_whole(self):
        doc, p = page_with(images=[(220, 20, 380, 60)])
        self.assertEqual([q['rects'][0] for q in d.code_image_proposals(p)], [[220, 20, 380, 60]])

    def test_signature_sized_top_image_stays_hospital_logo(self):
        doc, p = page_with(images=[(30, 20, 138, 65)])
        self.assertEqual([q['kind'] for q in d.page_proposals(p)], ['HOSPITAL_LOGO'])


def inner_text(p, qs):
    # Rects are rounded to .001pt and get_textbox counts any overlap, so read sub-word boxes slightly inset.
    return [p.get_textbox(fitz.Rect(r) + (0.01, 0, -0.01, 0)).strip() for q in qs for r in q['rects']]


class ValueTests(unittest.TestCase):
    def test_label_values_found_labels_and_drug_names_kept(self):
        doc, p = page_with(
            [
                (40, 200, 'Ma so benh pham: XN2603-0815'),
                (40, 215, 'Ma NB: 9900000001'),
                (40, 230, 'Ma ho so: Clariscan'),
            ]
        )
        self.assertEqual(d.code_values(p), {'XN2603-0815'})
        self.assertEqual(d.patient_id_values(p), {'9900000001'})
        qs = d.value_proposals(p, {'MEDICAL_RECORD_ID': ['XN2603-0815'], 'PATIENT_ID': ['9900000001']})
        self.assertEqual(sorted(boxed_text(p, qs)), ['9900000001', 'XN2603-0815'])
        self.assertEqual({q['kind'] for q in qs}, {'MEDICAL_RECORD_ID', 'PATIENT_ID'})
        self.assertTrue(
            all(q['rule'] == 'deid_repeated_value' and q['text'] in boxed_text(p, [q]) and 'id' not in q for q in qs)
        )

    def test_folder_values_reach_unlabelled_repeats(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / '9900000001_NGUYEN_VAN_A'
            folder.mkdir()
            for name, text in (('a.pdf', 'Ma NB: 9900000001'), ('b.pdf', 'Ma so ho so: HS-2026-77')):
                doc, _ = page_with([(40, 200, text)])
                doc.save(folder / name)
            (folder / 'broken.pdf').write_bytes(b'not a pdf')
            values = d.folder_values(folder)
            self.assertEqual(values, {'MEDICAL_RECORD_ID': ['HS-2026-77'], 'PATIENT_ID': ['9900000001']})
            doc, p = page_with([(300, 760, '9900000001'), (300, 775, 'HS-2026-77')])
            self.assertEqual(len(d.value_proposals(p, values)), 2)

    def test_folder_values_skip_locked_files_and_subfolders(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            (folder / 'sub').mkdir()
            doc, _ = page_with([(40, 200, 'Ma NB: 9900000001')])
            doc.save(folder / 'locked.pdf', encryption=fitz.PDF_ENCRYPT_AES_256, user_pw='u', owner_pw='o')
            doc.save(folder / 'sub' / 'nested.pdf')
            self.assertEqual(d.folder_values(folder), {'MEDICAL_RECORD_ID': [], 'PATIENT_ID': []})

    def test_value_match_is_whole_word_only(self):
        doc, p = page_with([(40, 200, 'PLT 1234567 x123456 (123456),')])
        self.assertEqual(inner_text(p, d.value_proposals(p, {'PATIENT_ID': ['123456']})), ['123456'])

    def test_glued_value_masks_only_its_own_characters(self):
        doc, p = page_with(
            [(40, 200, 'BN:123456'), (40, 215, '123456/987654'), (40, 230, 'x123456 1234567 123456x 9123456')]
        )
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
        for value, parts in (
            ('12345678/XN260301/2026', {'12345678', 'XN260301'}),
            ('12345678/123456.5/1234', {'12345678'}),
        ):  # decimal and short parts stay out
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
        for value, code in (
            ('12345678/12/2026', '12345678'),
            ('12345678/12/03/2026', '12345678'),
            ('123456/1/2026', '123456'),
            ('XN260312/11/2025', 'XN260312'),
            ('12345678/12-03-2026', '12345678'),
            ('12345678/14h30', '12345678'),
            ('2026-03-12/XN260312', 'XN260312'),
        ):
            doc, p = page_with([(40, 200, f'Ma so benh pham: {value}'), (40, 215, '55555555')])
            self.assertEqual(d.code_values(p), {code}, value)

    def test_tail_of_a_longer_number_is_not_read_as_a_day(self):
        doc, p = page_with([(40, 200, 'Ma so ho so: 12345678/2026'), (40, 215, '55555555')])
        self.assertEqual(d.code_values(p), {'12345678/2026', '12345678'})

    def test_patient_id_is_looked_for_in_the_next_two_words(self):
        wide = 'W' * 15  # wider than the 90pt same-row fallback, so only the two-word rule can reach past it
        for text, expected in (
            ('Ma NB: BN 9900000001', {'9900000001'}),
            (f'Ma NB: {wide} 9900000001', {'9900000001'}),
            (f'Ma NB : - {wide} ... 9900000001', {'9900000001'}),  # punctuation is not a word
            (f'Ma NB: {wide} so 9900000001', set()),  # third word
            ('Ma NB: 9900000001 0900000000', {'9900000001'}),
        ):
            doc, p = page_with([(40, 200, text)])
            self.assertEqual(d.patient_id_values(p), expected, text)

    def test_letter_and_long_number_codes_stay_accepted(self):
        for value in ('XN2603-0815', 'HS-2026-77', '26A-XNK-12345', 'AAA1234567', '1234567890', '26G1234567'):
            doc, p = page_with([(40, 200, f'Ma so benh pham: {value}')])
            self.assertEqual(d.code_values(p), {value}, value)

    def test_dates_times_decimals_and_short_numbers_are_never_codes(self):
        # A false code is erased from every file in the patient folder.
        bad = (
            '12/03/2026',
            '12.03.2026',
            '12-03-2026',
            '12/03/26',
            '2026-03-12',
            '03/2026',
            '12/03/2026.',
            '12/03/2026-',
            '01/02/2026-05/02/2026',
            '08h30-09h15',
            '14h30-12/03/2026',
            '14h30p25',
            '14:30:25',
            '125.5',
            '123456.5',
            '1.250.000',
            '1234',
            'XN-12345',
            '12/03/2026/14h30',
            '14h30/12/03/2026',
            'Ngay12/03/2026',
            '12-15/03/2026',
            '12/03/2026-15h',
            '150000-450000',
            '150.000-450.000',
            '1000000UI',
            '12345.67mg',
            '1000000UI/ml',
            '450000/ul',
            '150000-450000UI',
            'Thang03/2026',
            '12/03-15/03',
            '12.03/26',
            '150000/mm3',
            '4500000/mm3',
            '250000/cm3',
            '150000/mm3/12/03/2026',
            '12/03/2026/150000/mm3',
        )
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
        def codes(*lines):
            return d.code_values(page_with([(200, 200, 'Ma so benh pham:'), *lines])[1])

        self.assertEqual(codes((160, 215, '12345678')), {'12345678'})  # below, a little to the left
        self.assertEqual(codes((420, 201, '12345678')), {'12345678'})  # same row, separate text line
        self.assertEqual(codes((200, 212, '12345678'), (200, 224, '87654321')), {'12345678'})
        for far in ((100, 215), (200, 245), (40, 201), (200, 185)):  # too far left or below, left on the row, above
            self.assertEqual(codes((*far, '12345678')), set(), far)

    def test_patient_id_fallback_is_same_row_within_90pt(self):
        def ids(*lines):
            return d.patient_id_values(page_with([(40, 200, 'Ma NB:'), *lines])[1])

        self.assertEqual(ids((110, 202, '9900000001')), {'9900000001'})
        self.assertEqual(ids((200, 202, '9900000001')), set())
        self.assertEqual(ids((40, 215, '9900000001')), set())

    def test_accented_labels_match_in_both_unicode_forms(self):
        cases = (
            (d.code_values, 'Mã số bệnh phẩm: 12345678'),
            (d.code_values, 'SỐ HỒ SƠ: 12345678'),
            (d.patient_id_values, 'Mã người bệnh: 12345678'),
            (d.patient_id_values, 'MÃ BỆNH NHÂN: 12345678'),
        )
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
    p.draw_bezier((400, 650), (430, 620), (450, 680), (480, 640), color=(0, 0, 0.6), width=1.5)


class TextRuleTests(unittest.TestCase):
    def test_bhyt_staff_short_and_printed_by(self):
        doc, p = page_with(
            [
                (40, 200, 'The BHYT: DN4010123456789'),
                (40, 215, 'So the BHYT GD 4 01 0123456789'),
                (40, 300, 'Paracetamol 500mg (VC.Mau) NV.Thu'),
                (40, 800, 'Nguoi in: Tran Van Binh, ngay 01/02/2026'),
                (40, 330, 'BHYT chi tra 80%'),
            ]
        )
        qs = d.bhyt_proposals(p) + d.staff_short_proposals(p)
        masked = boxed_text(p, qs)
        for v in ('DN4010123456789', 'GD', '4', '01', '0123456789', '(VC.Mau)', 'NV.Thu', 'Tran', 'Van', 'Binh,'):
            self.assertIn(v, masked)
        for v in ('Paracetamol', '500mg', 'chi', '80%', 'ngay', '01/02/2026'):
            self.assertNotIn(v, masked)

    def test_signature_ink_under_caption_masked_caption_and_date_kept(self):
        doc, p = page_with([(380, 600, 'Ngay 01 thang 02 nam 2026'), (390, 615, '(Ky va ghi ro ho ten)')])
        sign(p)
        qs = d.caption_ink_proposals(p)
        self.assertEqual(len(qs), 1)
        r = fitz.Rect(qs[0]['rects'][0])
        self.assertTrue(r.contains(fitz.Point(440, 650)))
        caption = p.search_for('(Ky va ghi ro ho ten)')[0]
        self.assertGreaterEqual(r.y0, caption.y1 - 0.5)
        self.assertEqual((qs[0]['kind'], qs[0]['rule']), ('SIGNATURE_IMAGE', 'deid_caption_ink'))

    def test_page_proposals_dedupe(self):
        doc, p = page_with(
            [(80, 40, 'BENH VIEN DAI HOC Y HA NOI'), (40, 200, 'Ma NB: 9900000001')], images=[(400, 40, 560, 80)]
        )
        qs = d.page_proposals(p)
        rect_lists = [json.dumps(q['rects']) for q in qs]
        self.assertEqual(len(rect_lists), len(set(rect_lists)))
        self.assertIn('9900000001', boxed_text(p, qs))

    def test_bhyt_billing_values_and_short_runs_are_kept(self):
        doc, p = page_with(
            [
                (40, 200, 'Quy BHYT 50000'),
                (40, 215, 'Muc huong BHYT: 4'),
                (40, 230, 'BHYT: 1234567'),
                (40, 245, 'Quy BHYT: 150.000 50.000'),
                (40, 260, 'BHYT 50000 . . . 40000'),
                (40, 275, 'Quy (BHYT): 50000'),
            ]
        )
        self.assertEqual(d.bhyt_proposals(p), [])

    def test_bhyt_label_in_parentheses_is_recognised(self):
        for label in ('So the (BHYT):', 'So the (BHYT)', 'So the (BHYT) :', '(B.H.Y.T):', '(The BHYT):'):
            doc, p = page_with([(40, 200, f'{label} DN 4 01 0123456789')])
            self.assertEqual(boxed_text(p, d.bhyt_proposals(p)), ['DN', '4', '01', '0123456789'], label)

    def test_bhyt_card_gives_one_proposal_even_when_punctuated(self):
        for text, expected in (
            ('BHYT: 12345678', ['12345678']),
            ('BHYT: DN4010123456789', ['DN4010123456789']),  # both rules hit this word
            ('B.H.Y.T : DN 4 01 0123456789, gia tri', ['DN', '4', '01', '0123456789,']),
            ('Ma the (DN4010123456789).', ['(DN4010123456789).']),
        ):
            doc, p = page_with([(40, 200, text)])
            qs = d.bhyt_proposals(p)
            self.assertEqual((len(qs), boxed_text(p, qs)), (1, expected), text)
            self.assertEqual(qs[0]['kind'], 'HEALTH_INSURANCE_ID')

    def test_bhyt_run_takes_a_letter_prefixed_part_only_first(self):
        for text, expected in (
            ('BHYT: DN4010123456789 Ho ten: X', ['DN4010123456789']),
            ('BHYT GD 4 01 0123456789', ['GD', '4', '01', '0123456789']),
            ('BHYT: DN 4 01 0123456789 VN', ['DN', '4', '01', '0123456789']),
            ('BHYT: 4 01 0123456789 HN12', ['4', '01', '0123456789']),
        ):
            doc, p = page_with([(40, 200, text)])
            self.assertEqual(boxed_text(p, d.bhyt_proposals(p)), expected, text)

    def test_organism_place_and_exam_abbreviations_are_not_staff_names(self):
        kept = [
            'E.Coli',
            'H.Pylori',
            'S.Aureus',
            'K.Pneumoniae',
            '(E.Coli),',
            'TP.Ha',
            'TX.Son',
            'CT.Scanner',
            'MRI.So',
            'XQ.Phoi',
            '(XQ.Phoi),',
            'SA.Bung',
            'XN.Mau',
            'ECG.Thuong',
            'EKG.Thuong',
            'TM.Chu',
            'HCV.Ab',
            'HBV.Dna',
            'HAV.Igm',
            'HEV.Igg',
            'HIV.Ab',
            'DNA.Dinh',
            'RNA.Dinh',
            'HP.Test',
        ]
        masked = '(VC.Mau) NV.Thu, TT.Lan CTV.Hoa KTV.Hoa.'  # only a whole prefix is excluded, so CTV stays masked
        doc, p = page_with([(40, 200 + 15 * i, t) for i, t in enumerate(kept)] + [(40, 600, masked)])
        self.assertEqual(boxed_text(p, d.staff_short_proposals(p)), masked.split())

    def test_printed_by_keeps_a_following_date_or_time(self):
        for label in ('Nguoi in:', 'Nguoi in :'):
            for tail in ('01/02/2026 14:30', '10:20:05', '14h30', '- 01/02/26', 'NGAY 1'):
                doc, p = page_with([(40, 800, f'{label} Tran Van Binh {tail}')])
                masked = boxed_text(p, d.staff_short_proposals(p))
                self.assertEqual([w for w in masked if w != '-'], ['Tran', 'Van', 'Binh'], (label, tail))
        for text in (
            'Nguoi in: ngay 01/02/2026',
            'Nguoi in :',
            'Nguoi in:',
            'Ban in: Tran Van Binh',
            'Ban in : Tran Van Binh',
            'Nguoi in Tran Van Binh',
            'in : Tran Van Binh',
        ):
            doc, p = page_with([(40, 800, text)])
            self.assertEqual(d.staff_short_proposals(p), [], text)

    def test_staff_rules_match_accented_text_in_both_unicode_forms(self):
        for form in ('NFC', 'NFD'):
            for text, expected in (
                ('Người in: Trần Văn Bình, Ngày 01', ['Trần Văn Bình']),
                ('Người in : Trần Văn Bình, Ngày 01', ['Trần Văn Bình']),
                ('(VC.Máu) ĐD.Hằng', ['VC.Máu', 'ĐD.Hằng']),
                ('ĐM.Chủ (ĐM.Phổi), (VC.Máu)', ['VC.Máu']),
            ):
                with patch.object(d, 'lines_of', return_value=accented_line(text, form)):
                    found = [unicodedata.normalize('NFC', q['text']) for q in d.staff_short_proposals(None)]
                self.assertEqual(found, expected, (form, text))

    def test_overlapping_or_touching_captions_make_one_proposal(self):
        for caption in (
            '(Ky va ghi ro ho ten)',
            '(Ky va ghi ro ho, ten)',
            'Chu ky, ghi ro ho ten',
            'Ky ten - ghi ro ho ten',
            'Chu ky:',
            '(Ky ten)',
            '(Ky ten)   (Ky ten)',
        ):  # 7.5pt apart
            doc, p = page_with([(390, 615, caption)])
            sign(p)
            self.assertEqual(len(d.caption_ink_proposals(p)), 1, caption)

    def test_caption_words_glued_by_punctuation_are_found(self):
        for caption in ('(Ky,ghi ro ho ten)', '(Ky va ghi ro ho,ten)', 'Chu_ky:', 'Ky.ten'):
            doc, p = page_with([(390, 615, caption)])
            sign(p)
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
            ([(370, 645), (385, 665), (400, 645), (415, 665), (430, 645)], (370, 645, 430, 665), ['l'] * 4),
        ):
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
            p.draw_rect(fitz.Rect(frame), radius=0.1)
            self.assertEqual(d.caption_ink_proposals(p), [], frame)

    def test_raster_signature_rect_covers_the_ink_tightly(self):
        ink = fitz.Rect(400, 640, 460, 670)  # inside the caption's x range +/- 45pt
        doc, p = page_with([(390, 615, '(Ky ten)')], images=[ink])
        r = fitz.Rect(d.caption_ink_proposals(p)[0]['rects'][0])
        self.assertTrue(r.contains(ink), r)
        self.assertTrue((ink + (-2.5, -2.5, 2.5, 2.5)).contains(r), r)

    def test_large_picture_under_a_caption_is_not_cut(self):
        for pictures in (
            [(300, 430, 500, 630)],
            [(250, 425, 560, 800)],
            [(0, 0, 595, 842)],  # 200pt a side and up
            [(0, 0, 595, 842), (300, 430, 560, 640)],
        ):  # one large picture on another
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
        white = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 8, 8), 0)
        white.clear_with(255)
        doc, p = page_with([(390, 615, '(Ky ten)')], images=[(0, 0, 595, 842)])
        p.insert_image(fitz.Rect(375, 640, 465, 680), pixmap=white, keep_proportion=False)
        p.insert_text((390, 665), 'Tran Van Binh', fontsize=9)
        self.assertEqual(d.caption_ink_proposals(p), [])

    def test_images_with_a_side_under_200pt_under_a_caption_are_still_masked(self):
        for image in (
            (400, 425, 460, 455),  # signature
            (380, 425, 460, 505),  # stamp
            (300, 425, 499, 624),  # 199pt a side
            (300, 425, 560, 485),  # wide but low
            (400, 425, 460, 640),
        ):  # tall but narrow
            doc, p = page_with([(390, 415, '(Ky ten)')], images=[image])
            self.assertEqual(len(d.caption_ink_proposals(p)), 1, image)

    def test_text_rules_frames_and_batched_grid_under_a_caption_are_not_ink(self):
        doc, p = page_with([(390, 615, '(Ky ten)'), (390, 665, 'Tran Van Binh')])
        p.draw_line((360, 630), (480, 630))
        p.draw_rect(fitz.Rect(360, 640, 480, 700))
        grid = p.new_shape()  # one path holding several rules and a cell
        for y in (645, 677, 697):
            grid.draw_line((362, y), (478, y))
        grid.draw_line((420, 645), (420, 697))
        grid.draw_rect(fitz.Rect(430, 650, 470, 672))
        grid.finish(width=0.5)
        grid.commit()
        self.assertEqual(d.caption_ink_proposals(p), [])
        ink = fitz.Rect(375, 650, 405, 656)
        p.insert_image(ink, pixmap=GRAY, keep_proportion=False)  # ink inside the frame
        r = fitz.Rect(d.caption_ink_proposals(p)[0]['rects'][0])
        self.assertTrue((ink + (-2.5, -2.5, 2.5, 2.5)).contains(r), r)

    def test_specks_no_caption_and_caption_at_the_page_edge_give_nothing(self):
        for lines, images in (
            ([(390, 615, '(Ky ten)')], [(430, 650, 431.5, 651.5)]),  # under 25 pixels
            ([(390, 615, 'Ket luan')], [(400, 640, 470, 670)]),
            ([(390, 840, '(Ky ten)')], []),
        ):
            doc, p = page_with(lines, images=images)
            self.assertEqual(d.caption_ink_proposals(p), [], lines)

    def test_chu_ky_meaning_cycle_is_not_a_signature_caption(self):
        doc, p = page_with(images=[(400, 640, 470, 670)])
        for form in ('NFC', 'NFD'):
            for text, expected in (
                ('Chu kỳ', 0),
                ('CHU KỲ', 0),
                ('Chữ ký', 1),
                ('CHỮ KÝ', 1),
                ('(Ký tên)', 1),
                ('(Chu-kỳ)', 0),
                ('(Chữ-ký)', 1),
                ('(Ký,ghi rõ họ tên)', 1),
            ):
                with patch.object(d, 'lines_of', return_value=accented_line(text, form)):
                    self.assertEqual(len(d.caption_ink_proposals(p)), expected, (form, text))

    def test_page_proposals_runs_every_rule_keeps_the_logo_and_adds_folder_values(self):
        doc, p = page_with(
            [
                (40, 200, 'Ma NB: 9900000001'),
                (40, 215, 'BHYT: DN4010123456789'),
                (40, 230, 'NV.Thu'),
                (300, 760, '9900000001 HS-2026-77'),
                (390, 615, '(Ky ten)'),
            ],
            images=[(400, 40, 560, 80)],
        )
        sign(p)
        values = {'MEDICAL_RECORD_ID': ['HS-2026-77'], 'PATIENT_ID': []}
        qs = d.page_proposals(p, values)
        self.assertEqual([q['kind'] for q in qs if q['rects'] == [[400, 40, 560, 80]]], ['HOSPITAL_LOGO'])
        self.assertEqual(
            {q['kind'] for q in qs},
            {
                'HOSPITAL_LOGO',
                'PATIENT_ID',
                'MEDICAL_RECORD_ID',
                'HEALTH_INSURANCE_ID',
                'HEALTHCARE_STAFF_NAME',
                'SIGNATURE_IMAGE',
            },
        )
        self.assertEqual(boxed_text(p, qs).count('9900000001'), 2)  # the page's own ID reaches its repeat
        self.assertIn('HS-2026-77', boxed_text(p, qs))
        self.assertEqual(values, {'MEDICAL_RECORD_ID': ['HS-2026-77'], 'PATIENT_ID': []})  # caller's dict untouched


from hmu import batch
from hmu.batch import worker as batch_worker
from hmu import qc as output_qc
import hmu
from hmu.detect import names, pipeline
from hmu.jobs import store
from hmu.pdf import export as pdf_export, redact, text as pdf_text
from fakes import patch_prepare_ocr


def save_source(path, lines, images=()):
    doc, _ = page_with(lines, images)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    return path


def selected_rects(data, pn=1):
    return [fitz.Rect(r) for q in data['pages'][pn - 1]['proposals'] if q['selected'] for r in q['rects']]


class EngineIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def prepare(self, src, name='job', **kw):
        with patch_prepare_ocr(return_value={1: ('', [])}):
            return pipeline.prepare(src, self.root / name, case_xml_index=[], **kw)

    def export(self, name='job'):
        with patch_prepare_ocr(return_value={1: ('', [])}):
            pdf_export.export(self.root / name, draft=True)

    def patient_folder(self):
        folder = self.root / 'Data_Root' / '9900000001_NGUYEN_VAN_A'
        return folder, save_source(folder / 'a.pdf', [(40, 200, 'Ma so benh pham: XN2603-0815')])

    def test_prepare_masks_deid_criteria_and_keeps_clinical_and_gender(self):
        src = save_source(
            self.root / 'a.pdf',
            [
                (80, 40, 'BENH VIEN DAI HOC Y HA NOI'),
                (40, 150, 'Ho ten: NGUYEN VAN AN'),
                (300, 150, 'Gioi tinh: Nam'),
                (40, 170, 'Ma NB: 9900000001'),
                (40, 190, 'The BHYT: DN4010123456789'),
                (40, 400, 'Glucose 5.2 mmol/L'),
            ],
            images=[(30, 25, 75, 70), (500, 700, 560, 760), (60, 450, 400, 690)],
        )
        data = self.prepare(src)
        sel = selected_rects(data)
        with fitz.open(src) as doc:
            p = doc[0]
            for v in ('9900000001', 'DN4010123456789', 'BENH'):
                self.assertTrue(any(r.intersects(p.search_for(v)[0]) for r in sel), v)
            gender = next(fitz.Rect(w[:4]) for w in p.get_text('words') if w[4] == 'Nam')
            for keep in (gender, p.search_for('Glucose 5.2')[0], fitz.Rect(60, 450, 400, 690)):
                self.assertFalse(any(r.intersects(keep) for r in sel), keep)
        self.assertTrue(any(r.intersects(fitz.Rect(30, 25, 75, 70)) for r in sel))
        self.assertTrue(any(r.intersects(fitz.Rect(500, 700, 560, 760)) for r in sel))
        ids = [q['id'] for q in data['pages'][0]['proposals']]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(any(i.startswith('p1-deid') for i in ids))
        self.export()

    def exported_ink(self, areas, name='job'):
        """Darkest gray value of each area on the exported first page."""
        with patch_prepare_ocr(return_value={1: ('', [])}):
            out, _ = pdf_export.export(self.root / name, draft=True)
        with fitz.open(out) as final:
            return [
                min(final[0].get_pixmap(dpi=200, clip=fitz.Rect(a), colorspace=fitz.csGRAY, alpha=False).samples)
                for a in areas
            ]

    def test_code_image_and_logo_paint_is_removed_and_text_inside_the_frame_survives(self):
        for kind, frame in (('CODE_IMAGE', (400, 500, 460, 560)), ('HOSPITAL_LOGO', (30, 25, 100, 95))):
            x, y = frame[0], frame[1]
            doc, p = page_with(images=[frame])
            p.insert_text((x + 5, y + 30), 'Lich hen', fontsize=9)  # drawn over the image
            doc.save(self.root / f'{kind}.pdf')
            data = self.prepare(self.root / f'{kind}.pdf', kind)
            self.assertEqual([q['kind'] for q in data['pages'][0]['proposals'] if q['selected']], [kind])
            text, image_only = self.exported_ink([p.search_for('Lich hen')[0], (x + 2, y + 45, x + 55, y + 55)], kind)
            self.assertLess(text, 100, kind)
            self.assertEqual(image_only, 255, kind)

    def test_image_nested_in_a_logo_or_code_frame_is_removed_too(self):
        for kind, frame, inner in (
            ('CODE_IMAGE', (400, 500, 470, 570), (415, 515, 450, 550)),
            ('HOSPITAL_LOGO', (30, 25, 100, 95), (45, 40, 80, 75)),
        ):
            doc, _ = page_with(images=[frame, inner])
            doc.save(self.root / f'{kind}.pdf')
            self.prepare(self.root / f'{kind}.pdf', kind)
            self.assertEqual(self.exported_ink([frame], kind), [255], kind)

    def test_logo_or_code_stamp_over_a_scan_is_white_filled(self):
        for kind, frame in (('CODE_IMAGE', (400, 500, 460, 560)), ('HOSPITAL_LOGO', (30, 25, 100, 95))):
            doc, _ = page_with(images=[(0, 0, 595, 842), frame])  # removing the stamp would show the dark scan
            doc.save(self.root / f'{kind}.pdf')
            with patch.object(d, 'scan_mode', return_value='OCR_RULES'):  # a readable flat scan, not masked whole
                data = self.prepare(self.root / f'{kind}.pdf', kind)
            self.assertEqual([q['kind'] for q in data['pages'][0]['proposals'] if q['selected']], [kind])
            inside, beside = self.exported_ink([frame, (200, 300, 250, 350)], kind)
            self.assertEqual(inside, 255, kind)
            self.assertLess(beside, 100, kind)  # the scan itself stays

    def test_overlapping_code_stamps_are_blank(self):
        frames = [(400, 500, 460, 560), (430, 530, 490, 590)]
        doc, _ = page_with(images=frames)
        doc.save(self.root / 'a.pdf')
        self.prepare(self.root / 'a.pdf')
        self.assertEqual(self.exported_ink(frames), [255, 255])

    def test_selected_rects_without_a_removable_image_are_still_white_filled(self):
        doc, p = page_with([(80, 40, 'BENH VIEN DAI HOC Y HA NOI')])
        for i in range(20):
            p.draw_rect(fitz.Rect(400 + 4 * i, 200, 402 + 4 * i, 230), color=None, fill=(0, 0, 0))
        doc.save(self.root / 'a.pdf')
        self.prepare(self.root / 'a.pdf')
        self.assertEqual(
            self.exported_ink([p.search_for('BENH VIEN')[0] + (0, 2, 0, -1), (401, 202, 475, 228)]), [255, 255]
        )
        for kind in ('CODE_IMAGE', 'HOSPITAL_LOGO'):  # a box of these kinds that matches no image paint
            rect = [30, 25, 100, 95]
            state = {
                'proposals': [{'kind': kind, 'selected': True, 'rects': [rect], 'clinical_overlap': False}],
                'manual_rects': [],
            }
            blank = fitz.open().new_page()
            self.assertEqual(redact.apply_review_to_page(blank, state, 1), ([rect], [], [rect]), kind)
            with self.assertRaises(store.ReviewError):
                redact.apply_review_to_page(blank, {**state, 'protected_rects': [[40, 40, 60, 60]]}, 1)

    def test_policy_is_v21(self):
        self.assertEqual(
            hmu.POLICY,
            'remove_names_dob_phone_address_staff_signatures_ids_codes_header_keep_age_gender_clinical_geometry_v21',
        )

    def test_small_clinical_image_under_a_heading_is_kept_and_left_for_a_human(self):
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 50), False)
        pix.clear_with(90)
        rect = (40, 320, 160, 395)  # 120 x 75: small enough for the code-image rule
        doc, p = page_with([(40, 300, 'HINH ANH NOI SOI'), (40, 450, 'KET LUAN: binh thuong')])
        p.insert_image(fitz.Rect(rect), pixmap=pix, keep_proportion=False)
        src = self.root / 'a.pdf'
        doc.save(src)
        data = self.prepare(src)
        boxes = {q['kind']: q['selected'] for q in data['pages'][0]['proposals'] if q['rects'] == [list(rect)]}
        self.assertEqual(boxes, {'IMAGE_REVIEW': False, 'CODE_IMAGE': False})
        with patch_prepare_ocr(return_value={1: ('', [])}):
            out, _ = pdf_export.export(self.root / 'job', draft=True)
        with fitz.open(out) as final:
            self.assertLess(
                max(final[0].get_pixmap(clip=fitz.Rect(rect) + (5, 5, -5, -5), colorspace=fitz.csGRAY).samples), 120
            )
        with patch('hmu.qc.ocr_pdf_pages', return_value={1: ('', [])}):
            qc = output_qc.verify_output(
                self.root / 'job', Path(out), expected_revision=data['revision'], ocr_workers=1
            )
        self.assertIn(('CODE_IMAGE', 'unselected_source_candidate'), {(f['kind'], f['reason']) for f in qc['findings']})

    def test_engine_logo_branch_selects_logos_and_keeps_wide_pictures(self):
        # The engine skips images of 20x15 pixels or less, so GRAY is too small here.
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 50), False)
        pix.clear_with(200)
        logo = ('HOSPITAL_LOGO', True, 'Logo đầu trang - tự động xóa (tiêu chí /deid)')
        picture = ('IMAGE_REVIEW', False, 'Logo/biểu trưng đầu trang - giữ nguyên')
        # Every rect reaches below the deid rules' top zone; their code-image boxes are filtered out to test the engine alone.
        for i, (rect, expected) in enumerate(
            (
                ((30, 100, 200, 190), picture),  # 170 x 90
                ((30, 100, 190, 190), logo),  # exactly 160 wide
                ((30, 100, 200, 179), logo),  # one side under 80
                ((30, 100, 120, 150), logo),
            )
        ):
            doc, p = page_with([(40, 400, 'Glucose 5.2 mmol/L')])
            p.insert_image(fitz.Rect(rect), pixmap=pix, keep_proportion=False)
            doc.save(self.root / f'{i}.pdf')
            data = self.prepare(self.root / f'{i}.pdf', f'job{i}')
            found = [
                (q['kind'], q['selected'], q['text'])
                for q in data['pages'][0]['proposals']
                if q['rects'] == [list(rect)] and q.get('rule') != 'deid_code_image'
            ]
            self.assertEqual(found, [expected], rect)

    def test_deid_proposal_over_clinical_code_is_left_unselected(self):
        src = save_source(self.root / 'a.pdf', [(80, 40, 'BENH VIEN DA KHOA - J18.9'), (40, 170, 'Ma NB: 9900000001')])
        data = self.prepare(src)
        qs = {q['kind']: q for q in data['pages'][0]['proposals']}
        self.assertEqual((qs['HOSPITAL_HEADER']['selected'], qs['HOSPITAL_HEADER']['clinical_overlap']), (False, True))
        self.assertEqual((qs['PATIENT_ID']['selected'], qs['PATIENT_ID']['clinical_overlap']), (True, False))
        self.export()  # a selected region over a clinical code would abort here

    def test_engine_logo_and_barcode_over_clinical_code_are_left_unselected(self):
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 50), False)
        pix.clear_with(200)
        doc, p = page_with()
        p.insert_image(fitz.Rect(30, 25, 110, 75), pixmap=pix, keep_proportion=False)
        for i in range(20):
            p.draw_rect(fitz.Rect(400 + 4 * i, 200, 402 + 4 * i, 230), color=None, fill=(0, 0, 0))
        for point in ((40, 55), (420, 220)):
            p.insert_text(point, 'J18.9', fontsize=9)
        doc.save(self.root / 'a.pdf')
        qs = [
            q
            for q in self.prepare(self.root / 'a.pdf')['pages'][0]['proposals']
            if q['kind'] in {'HOSPITAL_LOGO', 'BARCODE_CANDIDATE'}
        ]
        self.assertEqual({q['kind'] for q in qs}, {'HOSPITAL_LOGO', 'BARCODE_CANDIDATE'})
        self.assertTrue(all(not q['selected'] and q['clinical_overlap'] for q in qs), qs)
        self.export()

    def test_engine_marks_large_qr_red_without_a_yellow_duplicate(self):
        rect = (60, 500, 210, 650)
        doc, p = page_with([(60, 490, 'Quet QR Code de thanh toan'), (40, 400, 'Glucose 5.2 mmol/L')])
        p.insert_image(fitz.Rect(rect), pixmap=qr_pixmap(), keep_proportion=False)
        doc.save(self.root / 'a.pdf')
        data = self.prepare(self.root / 'a.pdf')
        found = [
            (q['kind'], q['selected'])
            for q in data['pages'][0]['proposals']
            if q['kind'] in {'CODE_IMAGE', 'IMAGE_REVIEW'}
        ]
        self.assertEqual(found, [('CODE_IMAGE', True)])
        self.assertEqual(self.exported_ink([rect]), [255])

    def test_qr_like_picture_under_a_clinical_heading_is_left_for_a_human(self):
        rect = [60, 320, 210, 470]
        doc, p = page_with([(40, 300, 'HINH ANH NOI SOI'), (40, 700, 'KET LUAN: binh thuong')])
        p.insert_image(fitz.Rect(rect), pixmap=qr_pixmap(), keep_proportion=False)
        doc.save(self.root / 'a.pdf')
        found = {
            (q['kind'], q['selected'])
            for q in self.prepare(self.root / 'a.pdf')['pages'][0]['proposals']
            if q['rects'] == [rect]
        }
        self.assertEqual(found, {('IMAGE_REVIEW', False), ('CODE_IMAGE', False)})

    def test_vector_barcode_is_selected(self):
        doc, p = page_with([(40, 400, 'Glucose 5.2 mmol/L')])
        for i in range(20):
            p.draw_rect(fitz.Rect(400 + 4 * i, 200, 402 + 4 * i, 230), color=None, fill=(0, 0, 0))
        doc.save(self.root / 'a.pdf')
        qs = [q for q in self.prepare(self.root / 'a.pdf')['pages'][0]['proposals'] if q['kind'] == 'BARCODE_CANDIDATE']
        self.assertEqual([(q['selected'], q['text']) for q in qs], [(True, 'Mã vạch - tự động xóa (tiêu chí /deid)')])

    def test_prepare_uses_folder_values_and_records_case_seeds(self):
        src = save_source(self.root / 'a.pdf', [(300, 760, 'HS-2026-77')])
        self.assertEqual(selected_rects(self.prepare(src, 'plain')), [])
        data = self.prepare(
            src,
            'seeded',
            external_seeds={'PATIENT_NAME': ['TRAN THI B', 'LE VAN A']},
            deid_values={'MEDICAL_RECORD_ID': ['HS-2026-77'], 'PATIENT_ID': []},
        )
        self.assertEqual([q['kind'] for q in data['pages'][0]['proposals'] if q['selected']], ['MEDICAL_RECORD_ID'])
        self.assertEqual(data['case_seeds'], {'PATIENT_NAME': ['LE VAN A', 'TRAN THI B']})
        stored = json.loads((self.root / 'plain' / 'review.json').read_text(encoding='utf8'))
        self.assertEqual(stored['case_seeds'], {'PATIENT_NAME': []})

    def test_deid_rules_change_invalidates_both_fingerprints(self):
        self.assertIn(
            'hmu/detect/page_rules.py', batch_worker.processing_fingerprint({'source_sha256': 'x'})['code_hashes']
        )
        read, real = [], Path.read_bytes

        def spy(path):
            read.append(path.name)
            return real(path)

        with (
            patch.object(Path, 'read_bytes', spy),
            patch.object(output_qc, 'ocr_settings_fingerprint', return_value={}),
        ):
            output_qc.verifier_fingerprint()
        self.assertIn('page_rules.py', read)

    def test_folder_deid_values_read_sibling_files(self):
        folder = self.root / 'Data_Root' / '9900000001_NGUYEN_VAN_A'
        save_source(folder / 'b.pdf', [(40, 200, 'Ma so benh pham: XN2603-0815')])
        row = {'source_path': str(save_source(folder / 'a.pdf', [(40, 200, 'Phieu')]))}
        self.assertIn('XN2603-0815', batch_worker.folder_deid_values(row)['MEDICAL_RECORD_ID'])

    def test_file_in_a_sub_folder_keeps_its_patient_folder(self):
        folder = self.root / 'Data_Root' / '9900000001_NGUYEN_VAN_A'
        save_source(folder / 'b.pdf', [(40, 200, 'Ma so benh pham: XN2603-0815')])
        row = {'source_path': str(save_source(folder / 'Phieu' / 'a.pdf', [(40, 200, 'Phieu')]))}
        self.assertIn('XN2603-0815', batch_worker.folder_deid_values(row)['MEDICAL_RECORD_ID'])
        self.assertTrue(batch_worker.folder_seeds(row))

    def test_non_patient_folder_gets_no_folder_values(self):
        row = {'source_path': str(save_source(self.root / 'input' / 'a.pdf', [(40, 200, 'Ma NB: 9900000001')]))}
        self.assertIsNone(batch_worker.folder_deid_values(row))

    def test_folder_values_are_cached_until_a_pdf_changes(self):
        folder, src = self.patient_folder()
        jobs = self.root / 'queue' / 'jobs'
        with patch.object(d, 'folder_values', wraps=d.folder_values) as read:
            first = batch_worker.folder_deid_values({'source_path': str(src), 'job_dir': str(jobs / 'one')})
            second = batch_worker.folder_deid_values({'source_path': str(src), 'job_dir': str(jobs / 'two')})
            self.assertEqual((read.call_count, second), (1, first))
            self.assertEqual(len(list((self.root / 'queue' / 'folder_values_private').glob('*.json'))), 1)
            save_source(folder / 'b.pdf', [(40, 200, 'Ma so ho so: HS-2026-77')])
            third = batch_worker.folder_deid_values({'source_path': str(src), 'job_dir': str(jobs / 'one')})
            self.assertEqual(read.call_count, 2)
            self.assertEqual(third['MEDICAL_RECORD_ID'], ['HS-2026-77', 'XN2603-0815'])

    def test_folder_values_are_recomputed_after_a_rule_change(self):
        _, src = self.patient_folder()
        row = {'source_path': str(src), 'job_dir': str(self.root / 'queue' / 'jobs' / 'one')}
        real = Path.read_bytes
        with patch.object(d, 'folder_values', wraps=d.folder_values) as read:
            batch_worker.folder_deid_values(row)
            with patch.object(
                Path, 'read_bytes', lambda path: b'changed' if path.name == 'page_rules.py' else real(path)
            ):
                batch_worker.folder_deid_values(row)
            self.assertEqual(read.call_count, 2)

    def test_folder_values_cache_errors_never_fail_the_job(self):
        _, src = self.patient_folder()
        row = {'source_path': str(src), 'job_dir': str(self.root / 'queue' / 'jobs' / 'one')}
        expected = {'MEDICAL_RECORD_ID': ['XN2603-0815'], 'PATIENT_ID': []}
        for error in (PermissionError('busy'), FileNotFoundError('temp taken by the other worker')):
            with patch.object(store, 'save_json', side_effect=error):
                self.assertEqual(batch_worker.folder_deid_values(row), expected)
        self.assertEqual(batch_worker.folder_deid_values(row), expected)
        (cache,) = (self.root / 'queue' / 'folder_values_private').glob('*.json')
        cache.write_text('{"MEDICAL', encoding='utf8')  # half-written
        self.assertEqual(batch_worker.folder_deid_values(row), expected)
        self.assertEqual(json.loads(cache.read_text(encoding='utf8')), expected)

    def test_partial_folder_values_are_not_cached(self):
        folder, src = self.patient_folder()
        locked = save_source(folder / 'b.pdf', [(40, 200, 'Ma so ho so: HS-2026-77')])
        row = {'source_path': str(src), 'job_dir': str(self.root / 'queue' / 'jobs' / 'one')}
        real = fitz.open

        def busy(path, *args, **kwargs):
            if Path(path).name == 'b.pdf':
                raise PermissionError('locked')
            return real(path, *args, **kwargs)

        skipped = []
        with patch.object(d.fitz, 'open', busy):
            self.assertEqual(d.folder_values(folder, skipped)['MEDICAL_RECORD_ID'], ['XN2603-0815'])
            self.assertEqual(batch_worker.folder_deid_values(row)['MEDICAL_RECORD_ID'], ['XN2603-0815'])
        self.assertEqual(skipped, [locked])
        self.assertEqual(list((self.root / 'queue').glob('folder_values_private/*.json')), [])
        self.assertEqual(batch_worker.folder_deid_values(row)['MEDICAL_RECORD_ID'], ['HS-2026-77', 'XN2603-0815'])

    def test_worker_passes_folder_values_to_prepare(self):
        _, src = self.patient_folder()
        row = {
            'id': 'a' * 32,
            'source_path': str(src),
            'source_name': 'a.pdf',
            'source_sha256': store.sha(src),
            'job_dir': str(self.root / 'queue' / 'jobs' / 'one'),
            'attempt_id': 'x',
        }

        class Stop(Exception):
            pass

        with (
            patch('hmu.batch.store.snapshot_source', return_value=src),
            patch.object(pipeline, 'prepare', side_effect=Stop) as prepare,
        ):
            with self.assertRaises(Stop):
                batch_worker.process_job(row, ocr_workers=1, render_workers=1)
        self.assertEqual(prepare.call_args.kwargs['deid_values']['MEDICAL_RECORD_ID'], ['XN2603-0815'])


class QcTests(unittest.TestCase):
    def review(self, kind='PATIENT_ID', value='9900000001', selected=True):
        return {
            'case_seeds': {'PATIENT_NAME': ['TRẦN VĂN MẪU']},
            'pages': [
                {
                    'page': 1,
                    'manual_rects': [],
                    'proposals': [
                        {
                            'id': 'p1-deid0',
                            'kind': kind,
                            'text': value,
                            'selected': selected,
                            'rects': [[40, 690, 120, 702]],
                            'rule': 'deid_label_value',
                        }
                    ],
                }
            ],
        }

    def leaks(self, line, **kw):
        _, p = page_with([(40, 700, line)])
        return output_qc.leaked_value_findings(self.review(**kw), {1: pdf_text.char_map(p)})

    def test_leaked_value_reported_with_rects(self):
        fs = self.leaks('Ma NB 9900000001')
        self.assertEqual(
            [(f['page'], f['kind'], f['rule'], f['reason']) for f in fs],
            [(1, 'PATIENT_ID', 'qc_leaked_value', 'visible_output_candidate')],
        )
        self.assertTrue(fs[0]['rects'])

    def test_masked_value_gives_no_finding(self):
        self.assertEqual(self.leaks('Ma NB'), [])

    def test_leaked_value_matches_whole_words_only(self):
        for line in ('Ref 199000000012', 'Ref A9900000001', 'Ref 9900000001B'):
            self.assertEqual(self.leaks(line), [], line)
        self.assertEqual([f['text'] for f in self.leaks('NB:9900000001')], ['9900000001'])

    def test_deselected_or_other_kind_values_are_not_searched(self):
        self.assertEqual(self.leaks('Ma NB 9900000001', selected=False), [])
        self.assertEqual(self.leaks('Ma NB 9900000001', kind='NATIONAL_ID'), [])

    def folder(self, line):
        _, p = page_with([(40, 100, line)])
        return output_qc.folder_name_findings(1, *pdf_text.char_map(p), ['TRẦN VĂN MẪU'])

    def test_folder_name_pair_found_single_token_ignored(self):
        fs = self.folder('Nguoi benh: Van Mau da kham. Van ban')
        self.assertEqual(sorted(f['text'] for f in fs), ['Mau', 'Van'])
        self.assertTrue(all(f['rule'] == 'qc_folder_name_pair' and f['rects'] for f in fs))

    def test_folder_name_needs_capitals_and_name_order(self):
        for line in ('van mau', 'Van mau', 'van Mau', 'Mau Van', 'Tran Mau'):
            self.assertEqual(self.folder(line), [], line)

    def test_folder_name_third_word_only_if_next_token(self):
        self.assertEqual([f['text'] for f in self.folder('(TRAN VAN MAU),')], ['TRAN', 'VAN', 'MAU'])
        self.assertEqual([f['text'] for f in self.folder('Tran Van Tran')], ['Tran', 'Van'])

    def test_folder_name_words_must_be_neighbours_on_the_page(self):
        def found(*lines):
            _, p = page_with(lines)
            return [f['text'] for f in output_qc.folder_name_findings(1, *pdf_text.char_map(p), ['TRẦN VĂN MẪU'])]

        self.assertEqual(found((40, 100, 'Van'), (75, 100, 'Mau')), ['Van', 'Mau'])
        self.assertEqual(found((500, 100, 'Van'), (40, 112, 'Mau')), ['Van', 'Mau'])  # wrapped to the next line
        for second in ((300, 100), (40, 160), (300, 112), (75, 60)):  # other column, lines apart, above
            self.assertEqual(found((40, 100, 'Van'), (*second, 'Mau')), [], second)

    def test_folder_name_label_glued_to_first_word_is_ignored(self):
        fs = self.folder('ten:Van Mau')
        self.assertEqual([f['text'] for f in fs], ['Van', 'Mau'])
        self.assertTrue(all(f['rects'] for f in fs))

    def test_folder_name_word_with_trailing_colon_still_counts(self):
        for line in ('Van Mau:', 'Van: Mau', 'Van Mau:.', 'Ten:(Van Mau)'):
            self.assertEqual([f['text'] for f in self.folder(line)], ['Van', 'Mau'], line)
        self.assertEqual([f['text'] for f in self.folder('Tran Van Mau: nhap vien')], ['Tran', 'Van', 'Mau'])
        _, p = page_with([(40, 100, 'ten:Mai Lan')])
        fs = output_qc.folder_name_findings(1, *pdf_text.char_map(p), ['TRẦN MAI LAN'])
        self.assertEqual([f['text'] for f in fs], ['Mai', 'Lan'])

    def test_folder_name_feedback_word_is_not_searched_as_a_seed(self):
        review = lambda rule: {
            'pages': [{'proposals': [dict(kind='PATIENT_NAME', text='Phương', rule=rule, selected=True)]}]
        }
        self.assertEqual(output_qc._seeds(review('v20_strict_field')), {'PATIENT_NAME': ['Phương']})
        self.assertEqual(output_qc._seeds(review('qc_feedback:qc_folder_name_pair')), {})

    def test_feedback_masks_leaks_folder_pairs_and_strict_formats_only(self):
        f = lambda kind, rule, status='PENDING_REVIEW': dict(
            page=1, kind=kind, rule=rule, reason='visible_output_candidate', rects=[[1, 1, 5, 5]], review_status=status
        )
        got = batch_worker.feedback_candidates(
            [
                f('PATIENT_ID', 'qc_leaked_value'),
                f('PATIENT_NAME', 'qc_folder_name_pair'),
                f('HEALTH_INSURANCE_ID', 'bhyt_pattern'),
                f('PHONE_NUMBER_VN', 'phone', 'CONTEXT_REQUIRED'),
                f('HEALTHCARE_STAFF_NAME', 'title_name'),
            ]
        )
        self.assertEqual([g['kind'] for g in got], ['PATIENT_ID', 'PATIENT_NAME', 'HEALTH_INSURANCE_ID'])

    def exported_job(self, lines, **kw):
        temp = tempfile.TemporaryDirectory()  # TestCase.enterContext needs Python 3.11
        self.addCleanup(temp.cleanup)
        src = save_source(Path(temp.name) / 'a.pdf', lines)
        job = src.parent / 'job'
        with patch_prepare_ocr(return_value={1: ('', [])}):
            data = pipeline.prepare(src, job, case_xml_index=[], **kw)
            pdf, _ = pdf_export.export(job, draft=True)
        return src, job, data, pdf

    def verify(self, job, pdf, data, maps=None):
        with patch('hmu.qc.ocr_pdf_pages', return_value=maps or {1: ('', [])}):
            return output_qc.verify_output(job, pdf, expected_revision=data['revision'], ocr_workers=1)

    def test_verify_reports_leaked_values_and_folder_names(self):
        _, job, data, pdf = self.exported_job(
            [(40, 400, 'Glucose 5.2')], external_seeds={'PATIENT_NAME': ['TRẦN VĂN MẪU']}
        )
        data['pages'][0]['proposals'].append(
            dict(
                id='v',
                kind='PATIENT_ID',
                text='9900000001',
                selected=True,
                rects=[[40, 690, 120, 702]],
                rule='deid_repeated_value',
                clinical_overlap=False,
            )
        )
        store.save_json(job / 'review.json', data)
        _, p = page_with([(40, 700, '9900000001'), (40, 500, 'Van Mau')])
        rules = {f['rule'] for f in self.verify(job, pdf, data, {1: pdf_text.char_map(p)})['findings']}
        self.assertLessEqual({'qc_leaked_value', 'qc_folder_name_pair'}, rules)

    def test_deselected_deid_proposal_blocks_qc(self):
        _, job, data, _ = self.exported_job([(80, 40, 'BENH VIEN DAI HOC Y HA NOI')])
        for q in data['pages'][0]['proposals']:
            if q['kind'] == 'HOSPITAL_HEADER':
                q['selected'] = False
        store.save_json(job / 'review.json', data)
        with patch_prepare_ocr(return_value={1: ('', [])}):
            pdf, _ = pdf_export.export(job, draft=True)
        qc = self.verify(job, pdf, data)
        self.assertIn(
            ('HOSPITAL_HEADER', 'unselected_source_candidate'), {(f['kind'], f['reason']) for f in qc['findings']}
        )

    def test_unselected_barcodes_and_deid_rules_are_reported_even_under_image_boxes(self):
        src, job, data, pdf = self.exported_job([(40, 400, 'Glucose 5.2')])
        with fitz.open(src) as doc:
            ink = list(doc[0].search_for('Glucose')[0])
        q = lambda i, kind, rect, selected=False, rule='': dict(
            id=i, kind=kind, text=i, rects=[rect], selected=selected, rule=rule, clinical_overlap=False
        )
        data['pages'][0]['proposals'] = [
            q('logo', 'HOSPITAL_LOGO', [20, 370, 200, 420], selected=True),
            q('code', 'CODE_IMAGE', [300, 370, 500, 420], selected=True),
            q('name', 'PERSON_NAME', ink),  # still readable under a selected logo box
            q('bars', 'BARCODE_CANDIDATE', ink),
            q('caption', 'SIGNATURE_IMAGE', ink, rule='deid_caption_ink:auto_deselected_clinical_overlap'),
            q('picture', 'IMAGE_REVIEW', ink),
            q('blank', 'CODE_IMAGE', [320, 380, 360, 400]),
        ]  # under a code box and proved blank by its pixels
        store.save_json(job / 'review.json', data)
        found = {f.get('proposal_id') for f in self.verify(job, pdf, data)['findings']}
        self.assertEqual(found - {None}, {'name', 'bars', 'caption'})


from hmu.detect import recognizers


class GenderAddressTests(unittest.TestCase):
    def test_gender_word_is_never_an_address(self):
        for v in ('Nam', 'Nữ', 'NU', 'Nam.', 'Nam,', '(Nữ)', '( Nam ):'):
            self.assertFalse(recognizers._valid('ADDRESS_VN', v), v)
        for v in ('Xã Quảng Ninh', 'Nam Định'):
            self.assertTrue(recognizers._valid('ADDRESS_VN', v), v)


import contextlib, importlib.util, io


def load_parity():
    spec = importlib.util.spec_from_file_location(
        'parity', Path(__file__).resolve().parents[1] / 'benchmarks' / 'deid_parity_check.py'
    )
    parity = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(parity)
    return parity


class ParityTests(unittest.TestCase):
    FOLDER = '9900000001_NGUYEN_VAN_A'

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ws = Path(temp.name)
        self.parity = load_parity()

    def pair(self, lines, name='a.pdf', folder=FOLDER):
        """A source whose "export" is an unmasked copy of itself."""
        src = save_source(self.ws / 'Data_Root' / folder / name, lines)
        out = self.ws / 'Data_Deidentified' / folder / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(src.read_bytes())
        return src, out

    def found(self):
        return [(r['kind'], r['page']) for r in self.parity.check(self.ws)]

    def run_cli(self):
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            code = self.parity.main([str(self.ws)])
        return code, text.getvalue()

    def test_parity_reports_unmasked_rule_rect(self):
        self.pair([(40, 200, 'Ma NB: 9900000001')])
        self.assertEqual(self.found(), [('PATIENT_ID', 1)])

    def test_real_export_leaves_no_ink_even_with_text_touching_the_mask(self):
        src, out = self.pair([(40, 200, 'Ma NB: 9900000001'), (40, 300, 'XX:9900000001/KEEP')])
        with patch_prepare_ocr(return_value={1: ('', [])}):
            pipeline.prepare(src, self.ws / 'job', case_xml_index=[])
            exported, _ = pdf_export.export(self.ws / 'job', draft=True)
        out.write_bytes(Path(exported).read_bytes())
        self.assertEqual(self.found(), [])
        code, text = self.run_cli()
        self.assertEqual(code, 0, text)

    def test_folder_values_apply_only_to_patient_folders(self):
        for folder, expected in ((self.FOLDER, 2), ('input', 1)):
            with self.subTest(folder):
                self.pair([(40, 200, 'Ma NB: 9900000001')], 'a.pdf', folder)
                self.pair([(40, 200, 'Phieu 9900000001')], 'b.pdf', folder)  # unlabelled repeat
                self.assertEqual(sum(r['file'].startswith(folder + '/') for r in self.parity.check(self.ws)), expected)

    def test_cli_prints_counts_without_values_or_folder_names_and_flags_unchecked_files(self):
        self.pair([(40, 200, 'Ma NB: 9900000001')])
        code, text = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn('PATIENT_ID: 1', text)
        self.assertIn('a.pdf trang 1', text)
        for secret in ('9900000001', 'NGUYEN'):
            self.assertNotIn(secret, text)
        (self.ws / 'Data_Deidentified' / self.FOLDER / 'a.pdf').unlink()
        code, text = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn('Đã so 0 file', text)
        self.assertIn('chưa kiểm: 1', text)

    def test_rotated_pages_are_counted_and_copy_folders_fail_the_run(self):
        src, _ = self.pair([(40, 200, 'Glucose')])
        with fitz.open(src) as doc:
            doc[0].set_rotation(90)
            data = doc.tobytes()
        src.write_bytes(data)
        code, text = self.run_cli()
        self.assertEqual(code, 0, text)
        self.assertIn('Trang xoay (nên xem lại bằng mắt): 1', text)
        (self.ws / 'Data_Deidentified' / f'{self.FOLDER}_Copy1').mkdir()
        code, text = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn('_CopyN: 1', text)


class LabelledPiiTests(unittest.TestCase):
    """Acceptance leaks: values the engine left visible next to a fixed label (synthetic data)."""

    def masked(self, *lines):
        doc, p = page_with(list(lines))
        return boxed_text(p, d.labelled_pii_proposals(p))

    def test_masks_value_after_each_label(self):
        for text, expected in (
            ('SDT lien he: 0900 111 222', ['0900', '111', '222']),
            ('Gioi tinh: Nam Nam sinh: 1990', ['1990']),
            ('10:20 01/02/2026, KS. Tran Van Thu Binh', ['Tran', 'Van', 'Thu', 'Binh']),
            ('Digital signed by: TRAN VAN BINH', ['TRAN', 'VAN', 'BINH']),
            ('Printed by: BS Binh', ['BS', 'Binh']),
            ('Nguoi thu huong: TRAN VAN BINH', ['TRAN', 'VAN', 'BINH']),
        ):
            self.assertEqual(self.masked((40, 300, text)), expected, text)

    def test_masks_staff_after_role_labels_and_free_text_mobile_numbers(self):
        """dot16: names after these role labels and phone numbers inside sentences stayed visible."""
        for text, expected in (
            ('Chu toa: Tran Van Binh', ['Tran', 'Van', 'Binh']),
            ('Thu ky: Le Thi Mai Anh', ['Le', 'Thi', 'Mai', 'Anh']),
            ('Dieu duong danh may: Pham Thi Lan', ['Pham', 'Thi', 'Lan']),
            ('Bac si phau thuat: Ngo Van Hai', ['Ngo', 'Van', 'Hai']),
            ('Khoa chi dinh: Khoa Ho hap BS Chi dinh: Do Van Tu', ['Do', 'Van', 'Tu']),
            ('Bac si tien hanh thu thuat: Vu Dinh Son', ['Vu', 'Dinh', 'Son']),
            ('18:34 27/03/2026, CN. Tran Thi Mai', ['Tran', 'Thi', 'Mai']),
            ('09:36 30/03/2026, Nguyen Phuc Minh', ['Nguyen', 'Phuc', 'Minh']),
            ('Y kien lanh dao khoa Ths.BS Le Minh Hang', ['Le', 'Minh', 'Hang']),
            ('lien he SDT BS Van 0912345678 gio hanh chinh', ['0912345678']),
            ('DT: 0912.345.678', ['0912.345.678']),
            ('Lien he nguoi nha (0987654321) khi can', ['(0987654321)']),
            ('Hotline +84 912 345 678', ['+84', '912', '345', '678']),
            ('Goi 0912 345 678 de hen', ['0912', '345', '678']),
        ):
            self.assertEqual(self.masked((40, 300, text)), expected, text)

    def test_role_labels_leave_captions_and_clinical_text(self):
        self.assertEqual(
            self.masked(
                (40, 200, 'Thu ky: (Ky, ghi ro ho ten)'),
                (40, 220, 'Chi dinh: Noi soi Phe quan'),
                (40, 240, 'Ma phieu: 0212345678901'),
                (40, 260, 'So luong: 0912'),
                (40, 280, 'Ngay 03/04/2026, Khoa Noi tong hop'),
                (40, 300, 'BS Chi dinh Noi soi'),
            ),
            [],
        )

    def test_masks_typed_name_under_signature_caption(self):
        found = self.masked((397, 480, 'KE TOAN'), (376, 498, '(Ky, ghi ro ho ten)'), (395, 561, 'Tran Van Binh'))
        self.assertEqual(found, ['Tran', 'Van', 'Binh'])

    def test_leaves_other_text(self):
        self.assertEqual(
            self.masked(
                (40, 200, 'Nguoi thu huong: BENH VIEN DAI HOC'),
                (40, 215, 'Nam sinh hoc'),
                (40, 230, 'Tuoi: 36'),
                (376, 498, '(Ky, ghi ro ho ten)'),
                (395, 540, 'Ket qua binh thuong'),
                (395, 640, 'Tran Van Binh'),
            ),
            [],
        )


def ocr_chars(*lines):
    """(offset, line, bbox, char) tuples as OCR returns them, spaces included; synthetic geometry."""
    chars, offset = [], 0
    for number, (x, y, text) in enumerate(lines):
        for i, c in enumerate(text):
            chars.append((offset, number, (x + 5 * i, y, x + 5 * i + 5, y + 10), c))
            offset += 1
        offset += 1
    return chars


class SurnameKimTests(unittest.TestCase):
    def found(self, text):
        return [f.text for f in recognizers.analyze_hmu_document([text])[0][0] if 'NAME' in f.entity_type]

    def test_kim_is_a_surname(self):
        for text in (
            'Họ và tên: Kim Thị Mẫu    Giới tính: Nam',
            'BS. Kim Thị Mẫu',
            'Họ tên: KIM THỊ MẪU\nNăm sinh: 1990',
        ):
            self.assertEqual([t.lower() for t in self.found(text)], ['kim thị mẫu'], text)

    def test_needles_are_not_names(self):
        for text in ('Kim luồn tĩnh mạch các số các cỡ', 'KIM LUỒN TĨNH MẠCH', 'Vật tư: Kim Tiêm Nhựa'):
            self.assertEqual(self.found(text), [], text)


class NameLikeMedicalWordTests(unittest.TestCase):
    """dot16: given names spelled like medical words ("Nghiêm" ~ "nghiệm") were dropped even after a name label."""

    found = SurnameKimTests.found

    def test_names_that_fold_like_medical_words(self):
        for name in ('KIM VĂN NGHIÊM', 'TRẦN VĂN NGHIÊM', 'Lê Thị Trang', 'HOÀNG XUÂN TRƯỜNG', 'NGUYỄN VĂN LƯƠNG'):
            for text in (f'Họ tên người bệnh: {name}\n Năm sinh: 1949', f'Họ và tên: {name}    Giới tính: Nam'):
                self.assertIn(name.lower(), [t.lower() for t in self.found(text)], text)

    def test_folder_seed_with_such_a_name_is_masked_everywhere(self):
        findings = recognizers.analyze_hmu_document(
            ['Người bệnh: TRẦN VĂN NGHIÊM\nKết quả xét nghiệm'], external_seeds={'PATIENT_NAME': ['TRẦN VĂN NGHIÊM']}
        )[0][0]
        self.assertIn('TRẦN VĂN NGHIÊM', [f.text for f in findings if f.entity_type == 'PATIENT_NAME'])

    def test_medical_headings_are_still_not_names(self):
        for text in (
            'Họ tên: Kết quả xét nghiệm',
            'Trường Đại học Y Hà Nội',
            'Phiếu xét nghiệm huyết học',
            'Trang 1/2',
            'Định lượng Glucose',
            'Khoa Nội tổng hợp',
        ):
            self.assertEqual(self.found(text), [], text)


class FolderNameAndPhotoTests(unittest.TestCase):
    def test_folder_name_words_are_masked_without_a_label(self):
        doc, p = page_with(
            [
                (40, 100, 'KIM VAN NGHIEM'),
                (40, 130, 'Nguoi in: NGUYEN TUOI 56 tuoi'),
                (40, 160, 'Kim Van Nghiem Tuoi: 60'),
                (40, 190, 'do dieu tri kim tiem'),
                (40, 220, 'Kim luon cho Van'),
            ]
        )
        found = [q['text'] for q in d.folder_name_proposals(p, ['KIM VĂN NGHIÊM', 'NGUYỄN THỊ TUỔI'])]
        self.assertEqual(found, ['KIM VAN NGHIEM', 'NGUYEN TUOI', 'Kim Van Nghiem'])
        self.assertEqual(d.folder_name_proposals(p, ['KIM NGHIÊM']), [])  # two words need context

    def test_given_names_alone_and_labels_are_not_the_folder_name(self):
        """2026-12-09: "hở VAN HAI lá" and "Thị lực: Bạch" were masked for folders NGUYỄN VĂN HẢI / ... THỊ BẠCH."""
        doc, p = page_with([(40, 100, 'Ho VAN HAI La nhe'), (40, 130, 'Thi luc: Bach noi')])
        self.assertEqual(d.folder_name_proposals(p, ['NGUYỄN VĂN HẢI', 'TRẦN THỊ BẠCH']), [])

    def test_garbled_ocr_header_and_name_on_a_photo(self):
        doc, p = page_with()
        chars = ocr_chars(
            (40, 20, 'So Y TE TINH NINH'),
            (40, 40, 'BCNH VIC.N DA KHOA'),
            (40, 200, 'ten benh: NGUYEN TUOI'),
            (40, 400, 'Phieu chup cat lop vi tinh'),
        )
        texts = [q['text'] for q in d.ocr_proposals(p, chars, None, ['NGUYỄN THỊ TƯƠI'])]
        self.assertEqual(sorted(texts), sorted(['So Y TE TINH NINH', 'BCNH VIC.N DA KHOA', 'NGUYEN TUOI']))


class ConfirmedNameRepeatTests(unittest.TestCase):
    def test_validated_rules_are_selected_except_risky_shapes(self):
        from types import SimpleNamespace as F

        ok = lambda rule, text: names.validated_name_rule(F(rule=rule, text=text, review_status='CONTEXT_REQUIRED'))
        self.assertTrue(ok('memorized_staff_mid_given:x', 'Thị Lan'))
        self.assertFalse(ok('memorized_staff_mid_given:x', 'Van Hai'))  # also "hở van hai lá"
        self.assertTrue(ok('v20_title_name', 'Nguyen Van An'))
        self.assertFalse(ok('v20_title_name:FIELD_GEOMETRY_REQUIRED_REVIEW', 'Nguyen Van An'))
        self.assertFalse(ok('memorized_patient_given_signature', 'Thị Lan'))  # 75% in dot16: stays for review

    def test_a_name_selected_once_is_selected_where_it_was_only_proposed(self):
        def q(kind, text, selected, **extra):
            return dict(kind=kind, text=text, selected=selected, rule='r', **extra)

        pages = [
            {'proposals': [q('HEALTHCARE_STAFF_NAME', 'Lê Văn An', True)]},
            {
                'proposals': [
                    q('HEALTHCARE_STAFF_NAME', 'Lé Văn An', False),
                    q('PERSON_NAME_UNCLASSIFIED', 'Văn Bình', False),
                    q('HEALTHCARE_STAFF_NAME', 'Lê Văn An', False, clinical_overlap=True),
                    q('IMAGE_REVIEW', 'Lê Văn An', False),
                ]
            },
        ]
        pages[1]['proposals'].append(q('PERSON_NAME_UNCLASSIFIED', 'Lê văn an', False))  # prose, not a name
        names.select_confirmed_name_repeats(pages)
        self.assertEqual([p['selected'] for p in pages[1]['proposals']], [True, False, False, False, False])

    def test_names_joined_by_nbsp_still_match(self):
        """Engine proposal text puts U+00A0 between words; dropping it made every name one word."""
        pages = [
            {'proposals': [dict(kind='HEALTHCARE_STAFF_NAME', text='Lê Văn An', selected=True, rule='r')]},
            {'proposals': [dict(kind='HEALTHCARE_STAFF_NAME', text='Lê Văn An', selected=False, rule='r')]},
        ]
        names.select_confirmed_name_repeats(pages)
        self.assertTrue(pages[1]['proposals'][0]['selected'])


class ScanAndRotatedTests(unittest.TestCase):
    def test_text_rules_run_on_ocr_chars(self):
        doc, p = page_with()
        chars = ocr_chars(
            (40, 40, 'BENH VIEN DAI HOC Y HA NOI'),
            (380, 60, 'Ma ho so: 2609990001'),
            (380, 150, 'SDT lien he:0900 111 222'),
            (40, 170, 'Ma nguoi benh:2609990002'),
            (40, 300, 'Nam sinh:1990'),
            (40, 640, 'Digital signed by:LE VAN GIA'),
            (40, 700, 'Glucose 5.3 mmol/L'),
        )
        texts = ' | '.join(q['text'] for q in d.ocr_proposals(p, chars))
        for value in ('BENH VIEN', '2609990001', '0900 111 222', '2609990002', '1990', 'LE VAN GIA'):
            self.assertIn(value, texts)
        self.assertNotIn('Glucose', texts)

    def test_garbled_ocr_code_labels_still_mask_but_kept_codes_stay(self):
        doc, p = page_with()
        chars = ocr_chars(
            (40, 160, 'Mä ngtröi benh: 2609990002'),
            (40, 190, 'Mä so: 2609990001'),
            (40, 220, 'Mä két nói: 99905758'),
            (40, 250, 'Mä ghép nói: 99906968'),
            (40, 280, 'Mä don thuóc: 99934269'),
            (40, 310, 'Số: 999301/2026'),
        )
        self.assertEqual([q['text'] for q in d.ocr_proposals(p, chars)], ['2609990002', '2609990001'])

    def test_ocr_ignores_what_the_text_layer_already_has(self):
        doc, p = page_with([(40, 60, 'KET QUA SOI PHE QUAN')])
        word = p.get_text('words')[0]
        chars = ocr_chars((word[0], word[1], 'BENH VIEN DAI HOC Y'))
        self.assertEqual(d.ocr_proposals(p, chars), [])

    def test_folder_codes_are_found_in_ocr_words(self):
        doc, p = page_with()
        found = d.ocr_proposals(p, ocr_chars((40, 300, 'ref 2609990001')), {'MEDICAL_RECORD_ID': ['2609990001']})
        self.assertEqual([q['text'] for q in found], ['2609990001'])

    def test_rotated_page_boxes_are_in_display_coordinates(self):
        doc = fitz.open()
        page = doc.new_page(width=842, height=595)
        page.set_rotation(90)
        point = fitz.Point(40, 300) * page.derotation_matrix  # text reads upright on the displayed page
        page.insert_text(point, 'Nguoi thu huong: TRAN VAN BINH', fontsize=9, rotate=90)
        found = [q for q in d.page_proposals(page) if q['rule'] == 'deid_beneficiary']
        self.assertEqual([q['text'] for q in found], ['TRAN VAN BINH'])
        box = fitz.Rect(found[0]['rects'][0])
        self.assertTrue(page.rect.contains(box) and 285 < box.y0 < 305 and box.x0 > 90, box)
