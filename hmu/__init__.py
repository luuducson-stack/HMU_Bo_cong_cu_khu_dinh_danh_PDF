"""HMU offline PDF de-identification: repo root, tool version, policy id and the PyMuPDF text-geometry setting."""

from pathlib import Path

import fitz

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSION = 'HMU-PDF-Workflow-2.0'
POLICY = 'remove_names_dob_phone_address_staff_signatures_ids_codes_header_keep_age_gender_clinical_geometry_v21'
fitz.TOOLS.set_small_glyph_heights(True)  # all text geometry depends on this, so it runs on any hmu import
