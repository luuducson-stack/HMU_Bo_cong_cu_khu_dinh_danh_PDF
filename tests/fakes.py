"""Test helpers shared by several test files."""

from contextlib import contextmanager
from unittest.mock import MagicMock, patch


@contextmanager
def patch_prepare_ocr(**kwargs):
    """One fake OCR for both places prepare-side code looks it up: hmu.detect.pipeline and hmu.jobs.store.

    Before the split a single patch of engine.ocr_pdf_pages covered prepare and ensure_job; QC (output_qc) is not covered.
    """
    fake = MagicMock(**kwargs)
    with patch('hmu.detect.pipeline.ocr_pdf_pages', fake), patch('hmu.jobs.store.ocr_pdf_pages', fake):
        yield fake
