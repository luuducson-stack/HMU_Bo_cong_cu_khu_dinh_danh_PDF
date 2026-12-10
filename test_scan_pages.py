"""Scan, photo and rotated pages (dot18): every file reaches the approval queue, and what rules cannot read is masked.

dot18 left 14/278 files out of the workspace approval: 2 rotated pages with a text layer, and 12 scans or photos
(handwriting, ECG strips with handwritten names, an identity card, photographed forms).
"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import fitz

import batch
import deid_rules
import engine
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


class ScanModeTests(unittest.TestCase):
    def test_little_ocr_text_is_masked_whole(self):
        doc, page = page_with_image(255)
        self.assertEqual(deid_rules.scan_mode(page, 'ECG 25mm/s'), 'FULL_MASK')

    def test_photo_is_masked_whole_even_with_text(self):
        doc, page = page_with_image(90)  # desk, screen, shadow: little paper white
        self.assertEqual(deid_rules.scan_mode(page, PRINTED), 'FULL_MASK')

    def test_identity_card_is_masked_whole(self):
        doc, page = page_with_image(255)
        self.assertEqual(deid_rules.scan_mode(page, PRINTED + ' Citizen Identity Card CĂN CƯỚC'), 'FULL_MASK')

    def test_cccd_field_label_on_a_form_is_not_an_identity_card(self):
        doc, page = page_with_image(255)
        self.assertEqual(deid_rules.scan_mode(page, PRINTED + ' Số CCCD/CMND:'), 'OCR_RULES')

    def test_flat_readable_scan_keeps_the_text_rules(self):
        doc, page = page_with_image(255)
        self.assertEqual(deid_rules.scan_mode(page, PRINTED), 'OCR_RULES')

    def test_colour_stamp_on_a_flat_scan_is_proposed(self):
        doc, page = page_with_image(255, rgb=(200, 40, 40))
        found = deid_rules.scan_color_ink_proposals(page)
        self.assertEqual(len(found), 1)
        box = fitz.Rect(found[0]['rects'][0])
        self.assertTrue(box.contains(fitz.Rect(200, 300, 300, 400)))  # the blob is at 10x pixels -> pt
        self.assertTrue(found[0]['selected'])
        self.assertEqual(found[0]['rule'], 'deid_scan_color_ink')

    def test_black_print_is_no_colour_ink(self):
        doc, page = page_with_image(255, rgb=(20, 20, 20))
        self.assertEqual(deid_rules.scan_color_ink_proposals(page), [])

    def test_rotated_page_with_text_is_not_a_scan(self):
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((50, 80), 'Phieu xoay')
        page.set_rotation(90)
        self.assertFalse(deid_rules.is_scan_page(page, native_length=10))
        self.assertTrue(deid_rules.is_scan_page(page, native_length=0))


class PrepareScanTests(unittest.TestCase):
    def prepare(self, gray, ocr_text=''):
        root = Path(tempfile.mkdtemp())
        doc, _ = page_with_image(gray)
        doc.save(root / 's.pdf')
        chars = [(i, 0, (10 + i % 80 * 5, 100 + i // 80 * 12, 14 + i % 80 * 5, 110 + i // 80 * 12), c)
                 for i, c in enumerate(ocr_text)]
        with patch.object(engine, 'ocr_pdf_pages', return_value={1: (ocr_text, chars)}):
            review = engine.prepare(root / 's.pdf', root / 'job')
        return root, review

    def test_unreadable_scan_gets_one_selected_full_page_mask_and_exports_blank(self):
        root, review = self.prepare(120)
        page = review['pages'][0]
        self.assertEqual(page['scan_mode'], 'FULL_MASK')
        self.assertEqual([(q['kind'], q['selected']) for q in page['proposals']], [('SCAN_PAGE', True)])
        self.assertEqual(page['protected_rects'], [])
        engine.export(root / 'job', draft=True, output_path=root / 'out.pdf')
        with fitz.open(root / 'out.pdf') as out:
            samples = out[0].get_pixmap(dpi=30).samples
        self.assertEqual(samples.count(255), len(samples))

    def test_flat_scan_selects_every_name_candidate(self):
        _, review = self.prepare(255, PRINTED)
        page = review['pages'][0]
        self.assertEqual(page['scan_mode'], 'OCR_RULES')
        self.assertTrue(all(q['selected'] for q in page['proposals'] if q['kind'] in deid_rules.SCAN_AUTO_KINDS
                            and not q['clinical_overlap']))


class ScanWorkspaceTests(WorkspaceFixture):
    def processed_scan(self, name, gray):
        batch.cancel_job(self.db, self.ids['c'])  # claim_next is FIFO
        source = self.folder / f'{name}.pdf'
        doc, _ = page_with_image(gray)
        doc.save(source)
        with patch.object(engine, 'ocr_pdf_pages', return_value={1: ('', [])}):
            ident = self.add_processed(source)
        self.block(ident, findings=[])
        return ident

    def test_masked_scan_joins_the_workspace_approval(self):
        ident = self.processed_scan('s', 120)
        self.assertEqual((self.entry(ident)['category'], self.entry(ident)['scan_pages']), ('READY_TO_APPROVE', []))

    def test_flat_readable_scan_still_needs_an_eye(self):
        """dot18: the text rules left the card number, record number, surname and pen signature of a printed
        transfer form visible, so such a page is masked by hand and never bulk-approved."""
        batch.cancel_job(self.db, self.ids['c'])  # claim_next is FIFO
        source = self.folder / 'flat.pdf'
        doc, _ = page_with_image(255)
        doc.save(source)
        chars = [(i, 0, (10 + i % 80 * 5, 100 + i // 80 * 12, 14 + i % 80 * 5, 110 + i // 80 * 12), c) for i, c in enumerate(PRINTED)]
        with patch.object(engine, 'ocr_pdf_pages', return_value={1: (PRINTED, chars)}):
            ident = self.add_processed(source)
        self.block(ident, findings=[])
        review = engine.ensure_job(self.review_dir(ident))
        self.assertEqual(review['pages'][0]['scan_mode'], 'OCR_RULES')
        self.assertEqual((self.entry(ident)['category'], self.entry(ident)['scan_pages']), ('NEEDS_EYE', [1]))

    def test_scan_prepared_before_the_scan_rules_still_needs_an_eye(self):
        ident = self.processed_scan('s', 120)
        path = self.review_dir(ident) / 'review.json'
        review = engine.ensure_job(self.review_dir(ident))
        del review['pages'][0]['scan_mode']
        engine.save_json(path, review)
        from output_qc import content_digest
        self.block(ident, findings=[], content_sha256=content_digest(review))  # an old job's QC matched its review
        self.assertEqual((self.entry(ident)['category'], self.entry(ident)['scan_pages']), ('NEEDS_EYE', [1]))


if __name__ == '__main__':
    unittest.main()
