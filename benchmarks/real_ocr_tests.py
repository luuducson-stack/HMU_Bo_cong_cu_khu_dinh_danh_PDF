"""List the tests that start the real OCR (a powershell process launched with -File, or a tesseract process reading a tile).

    real_ocr_tests.py START_DIR OUT.txt   run unittest discovery in START_DIR, write the sorted test ids, one per line

Tests fake the OCR with patch(...); a patch that stops matching after a module move still passes but runs the slow
real OCR. Diff this list before and after a move. Popen is only observed: the real one always runs.
"""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _is_ocr(args):
    # The language probes do not count: PowerShell's uses -Command (only -File counts), tesseract's (--version,
    # --list-langs) have no `stdout`. Only list commands are inspected (shortcut: a str command is ignored).
    parts = [str(a).lower() for a in args] if isinstance(args, (list, tuple)) else []
    if parts and Path(parts[0]).stem == 'tesseract':
        return 'stdout' in parts
    return '-file' in parts and any(p == 'powershell' or p.endswith(('powershell', 'powershell.exe')) for p in parts)


def record(start_dir):
    outer = subprocess.Popen
    real = getattr(outer, '_hmu_real', outer)  # see through a detector already running this one (the self-test)
    hits, current = set(), ['']

    class Spy(real):
        _hmu_real = real

        def __init__(self, *args, **kwargs):
            if _is_ocr(args[0] if args else kwargs.get('args')):
                hits.add(current[0])
            super().__init__(*args, **kwargs)

    class Result(unittest.TextTestResult):
        def startTest(self, test):
            current[0] = test.id()
            super().startTest(test)

    subprocess.Popen = Spy
    try:
        suite = unittest.TestLoader().discover(start_dir, 'test*.py', start_dir)
        unittest.TextTestRunner(resultclass=Result).run(suite)
    finally:
        subprocess.Popen = outer
    return sorted(hits)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    ids = record(sys.argv[1])
    out = Path(sys.argv[2])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(''.join(i + '\n' for i in ids), encoding='utf8', newline='\n')
    print(f'{len(ids)} test(s) reach the real OCR -> {out}')
