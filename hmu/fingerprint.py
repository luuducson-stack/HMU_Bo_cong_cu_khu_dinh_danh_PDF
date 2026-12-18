"""Which source files make up the processing code, the verifier and the rules, and their content hashes."""

import hashlib

from hmu import REPO_ROOT

# Paths relative to the repo root, or globs such as 'dir/**/*.py'.
# hmu/__init__.py sets the PyMuPDF glyph-height option that all text geometry depends on.
PROCESSING = (
    'hmu/__init__.py',
    'engine.py',
    'hmu/detect/page_rules.py',
    'hmu/detect/recognizers.py',
    'hmu/ocr/**/*.py',
    'output_qc.py',
    'batch_worker.py',
)
VERIFIER = (
    'hmu/__init__.py',
    'output_qc.py',
    'engine.py',
    'hmu/detect/page_rules.py',
    'hmu/detect/recognizers.py',
    'hmu/ocr/**/*.py',
)
RULES = ('hmu/detect/page_rules.py',)


def code_hashes(patterns: tuple[str, ...]) -> dict[str, str]:
    """Map posix path (relative to the repo root, sorted) to the sha256 of the file content."""
    found = {}
    for pattern in patterns:
        paths = sorted(REPO_ROOT.glob(pattern))
        if not paths:
            raise FileNotFoundError(f'fingerprint pattern matches no file: {pattern}')
        for path in paths:
            found[path.relative_to(REPO_ROOT).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return dict(sorted(found.items()))
