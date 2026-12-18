"""The OCR front end builds page maps from the words the backend returns, whatever backend produced them."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz

from hmu import ocr


class OcrBackendSeamTests(unittest.TestCase):
    def test_pages_are_built_from_backend_words(self):
        with tempfile.TemporaryDirectory() as td:
            pdf = Path(td) / 'blank.pdf'
            with fitz.open() as doc:
                doc.new_page(width=300, height=200)
                doc.save(pdf)

            def fake(items, work_dir, index, timeout, on_page_done):
                for item in items:
                    on_page_done(item['page'])
                return {item['key']: [{'t': 'Glucose', 'x': 10, 'y': 10, 'w': 80, 'h': 20}] for item in items}

            calls = []
            with patch('hmu.ocr.windows.run_batch', side_effect=fake):
                result = ocr.ocr_pdf_pages(pdf, [1], progress_cb=lambda done, total: calls.append((done, total)))
        self.assertIn('Glucose', result[1][0])
        self.assertIn((1, 1), calls)


if __name__ == '__main__':
    unittest.main()
