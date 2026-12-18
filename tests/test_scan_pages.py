"""Scan, photo and rotated pages (dot18): every file reaches the approval queue, and what rules cannot read is masked.

dot18 left 14/278 files out of the workspace approval: 2 rotated pages with a text layer, and 12 scans or photos
(handwriting, ECG strips with handwritten names, an identity card, photographed forms).
"""

from pathlib import Path
import tempfile
import unittest

import fitz

from hmu import batch
from hmu.detect import page_rules
from hmu.detect import pipeline
from hmu.jobs import store
from hmu.pdf import export as pdf_export
from fakes import patch_prepare_ocr
from test_workspace_approval import WorkspaceFixture


def page_with_image(gray=230, size=(500, 700), rgb=None):
    doc = fitz.open()
    page = doc.new_page(width=size[0], height=size[1])
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 50, 70), False)
    pix.clear_with(gray)
    if rgb:  # a coloured blob (a stamp) in the middle of a white scan
        for y in range(30, 40):
            for x in range(20, 30):
                pix.set_pixel(x, y, rgb)
    page.insert_image(page.rect, pixmap=pix, keep_proportion=False)
    return doc, page


PRINTED = 'Phieu chuyen co so kham benh chua benh bao hiem y te ' * 6  # ~250 letters an OCR read off a flat scan


def ocr_chars(text):
    """Fake OCR characters like the engine's char_map: one row per text line (wrapped at 80), 5pt apart."""
    chars, offset, row = [], 0, 0
    for line in text.split('\n'):
        for start in range(0, max(len(line), 1), 80):
            chars += [
                (offset + start + i, row, (10 + i * 5, 100 + row * 12, 14 + i * 5, 110 + row * 12), c)
                for i, c in enumerate(line[start : start + 80])
            ]
            row += 1
        offset += len(line) + 1
    return chars


class ScanModeTests(unittest.TestCase):
    def test_little_ocr_text_is_masked_whole(self):
        doc, page = page_with_image(255)
        self.assertEqual(page_rules.scan_mode(page, 'ECG 25mm/s'), 'FULL_MASK')

    def test_photo_with_readable_text_uses_the_ocr_rules(self):
        doc, page = page_with_image(
            90
        )  # desk, screen, shadow: OCR read it, so the text rules decide, not the paper white
        self.assertEqual(page_rules.scan_mode(page, PRINTED), 'OCR_RULES')

    def test_grey_scan_with_text_uses_the_ocr_rules(self):
        doc, page = page_with_image(170)  # a grey scan has little paper white
        self.assertEqual(page_rules.scan_mode(page, PRINTED), 'OCR_RULES')

    def test_identity_card_is_masked_whole(self):
        doc, page = page_with_image(255)
        self.assertEqual(page_rules.scan_mode(page, PRINTED + ' Citizen Identity Card CĂN CƯỚC'), 'FULL_MASK')

    def test_cccd_field_label_on_a_form_is_not_an_identity_card(self):
        doc, page = page_with_image(255)
        self.assertEqual(page_rules.scan_mode(page, PRINTED + ' Số CCCD/CMND:'), 'OCR_RULES')

    def test_flat_readable_scan_keeps_the_text_rules(self):
        doc, page = page_with_image(255)
        self.assertEqual(page_rules.scan_mode(page, PRINTED), 'OCR_RULES')

    def test_colour_stamp_on_a_flat_scan_is_proposed(self):
        doc, page = page_with_image(255, rgb=(200, 40, 40))
        found = page_rules.scan_color_ink_proposals(page)
        self.assertEqual(len(found), 1)
        box = fitz.Rect(found[0]['rects'][0])
        self.assertTrue(box.contains(fitz.Rect(200, 300, 300, 400)))  # the blob is at 10x pixels -> pt
        self.assertTrue(found[0]['selected'])
        self.assertEqual(found[0]['rule'], 'deid_scan_color_ink')

    def test_black_print_is_no_colour_ink(self):
        doc, page = page_with_image(255, rgb=(20, 20, 20))
        self.assertEqual(page_rules.scan_color_ink_proposals(page), [])

    def test_rotated_page_with_text_is_not_a_scan(self):
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((50, 80), 'Phieu xoay')
        page.set_rotation(90)
        self.assertFalse(page_rules.is_scan_page(page, native_length=10))
        self.assertTrue(page_rules.is_scan_page(page, native_length=0))


class PrepareScanTests(unittest.TestCase):
    def prepare(self, gray, ocr_text=''):
        root = Path(tempfile.mkdtemp())
        doc, _ = page_with_image(gray)
        doc.save(root / 's.pdf')
        with patch_prepare_ocr(return_value={1: (ocr_text, ocr_chars(ocr_text))}):
            review = pipeline.prepare(root / 's.pdf', root / 'job')
        return root, review

    def test_unreadable_scan_gets_one_selected_full_page_mask_and_exports_blank(self):
        root, review = self.prepare(120)
        page = review['pages'][0]
        self.assertEqual(page['scan_mode'], 'FULL_MASK')
        self.assertEqual([(q['kind'], q['selected']) for q in page['proposals']], [('SCAN_PAGE', True)])
        self.assertEqual(page['protected_rects'], [])
        pdf_export.export(root / 'job', draft=True, output_path=root / 'out.pdf')
        with fitz.open(root / 'out.pdf') as out:
            samples = out[0].get_pixmap(dpi=30).samples
        self.assertEqual(samples.count(255), len(samples))

    def test_flat_scan_selects_every_name_candidate(self):
        _, review = self.prepare(255, PRINTED)
        page = review['pages'][0]
        self.assertEqual(page['scan_mode'], 'OCR_RULES')
        self.assertTrue(
            all(
                q['selected']
                for q in page['proposals']
                if q['kind'] in page_rules.SCAN_AUTO_KINDS and not q['clinical_overlap']
            )
        )

    def test_grey_scan_redacts_only_identifiers(self):
        text = PRINTED + '\nHo ten: NGUYEN VAN AN\nGioi tinh: Nam   Tuoi: 67\nGlucose 5.2 mmol/L'
        _, review = self.prepare(170, text)
        page = review['pages'][0]
        self.assertEqual(page['scan_mode'], 'OCR_RULES')
        self.assertNotIn('SCAN_PAGE', [q['kind'] for q in page['proposals']])
        chosen = [q for q in page['proposals'] if q['selected']]
        self.assertIn('NGUYEN VAN AN', [q['text'] for q in chosen if q['kind'] == 'PATIENT_NAME'])
        chars = ocr_chars(text)
        for keep in ('Nam', '67', '5.2'):  # gender, age and a result stay readable
            start = text.rindex(keep)
            box = fitz.Rect([c[2] for c in chars if c[0] == start][0]) | fitz.Rect(
                [c[2] for c in chars if c[0] == start + len(keep) - 1][0]
            )
            self.assertFalse(any(fitz.Rect(r).intersects(box) for q in chosen for r in q['rects']), keep)


class ScanWorkspaceTests(WorkspaceFixture):
    def processed_scan(self, name, gray):
        batch.cancel_job(self.db, self.ids['c'])  # claim_next is FIFO
        source = self.folder / f'{name}.pdf'
        doc, _ = page_with_image(gray)
        doc.save(source)
        with patch_prepare_ocr(return_value={1: ('', [])}):
            ident = self.add_processed(source)
        self.block(ident, findings=[])
        return ident

    def test_masked_scan_joins_the_workspace_approval(self):
        ident = self.processed_scan('s', 120)
        self.assertEqual((self.entry(ident)['category'], self.entry(ident)['scan_pages']), ('READY_TO_APPROVE', []))

    def readable_scan(self, name, gray):
        batch.cancel_job(self.db, self.ids['c'])  # claim_next is FIFO
        source = self.folder / f'{name}.pdf'
        doc, _ = page_with_image(gray)
        doc.save(source)
        with patch_prepare_ocr(return_value={1: (PRINTED, ocr_chars(PRINTED))}):
            ident = self.add_processed(source)
        self.block(ident, findings=[])
        review = store.ensure_job(self.review_dir(ident))
        self.assertEqual(review['pages'][0]['scan_mode'], 'OCR_RULES')
        return ident

    def test_flat_readable_scan_still_needs_an_eye(self):
        """dot18: the text rules left the card number, record number, surname and pen signature of a printed
        transfer form visible, so such a page is masked by hand and never bulk-approved."""
        ident = self.readable_scan('flat', 255)
        self.assertEqual((self.entry(ident)['category'], self.entry(ident)['scan_pages']), ('NEEDS_EYE', [1]))

    def test_grey_photo_scan_with_text_needs_an_eye(self):
        ident = self.readable_scan('grey', 170)
        self.assertEqual((self.entry(ident)['category'], self.entry(ident)['scan_pages']), ('NEEDS_EYE', [1]))

    def test_scan_prepared_before_the_scan_rules_still_needs_an_eye(self):
        ident = self.processed_scan('s', 120)
        path = self.review_dir(ident) / 'review.json'
        review = store.ensure_job(self.review_dir(ident))
        del review['pages'][0]['scan_mode']
        store.save_json(path, review)
        from hmu.qc import content_digest

        self.block(ident, findings=[], content_sha256=content_digest(review))  # an old job's QC matched its review
        self.assertEqual((self.entry(ident)['category'], self.entry(ident)['scan_pages']), ('NEEDS_EYE', [1]))


if __name__ == '__main__':
    unittest.main()
