"""Linux parity against the Windows baseline, with the Task 9b rule. Exit 1 on a real difference.

usage: parity_check.py WINDOWS.json LINUX_OUT.json

Runs `benchmarks/parity.py snapshot` here, compares with the Windows recording and sorts every difference line:
- a proposal difference, an output raster difference, a page count difference or a missing case FAILS, in every case;
- `audit report differs` is information only for the cases that use OCR (scan50, mixed10, largephoto2): the audit report quotes
  the text OCR read, and Tesseract spells it differently from Windows OCR. For a case without OCR it FAILS.
"""

from collections import defaultdict
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from benchmarks import parity  # noqa: E402

OCR_CASES = {'scan50', 'mixed10', 'largephoto2'}
AUDIT_LINE = ': audit report differs'


def classify(lines, ocr_cases=OCR_CASES):
    """Split compare() lines into (failures, information); a line starts with `<case>/<file>`."""
    failures, information = [], []
    for line in lines:
        is_audit = line.endswith(AUDIT_LINE)
        (information if is_audit and line.split('/')[0] in ocr_cases else failures).append(line)
    return failures, information


def summary(cases, failures, information):
    """One line per case: EQUAL, EQUAL with an audit note, or the number of differences."""
    rows = defaultdict(lambda: [0, 0])
    for index, lines in enumerate((failures, information)):
        for line in lines:
            rows[line.split('/')[0]][index] += 1
    out = []
    for case in cases:
        bad, note = rows[case]
        out.append(f'{case:12} ' + (f'FAIL ({bad} difference(s))' if bad else 'EQUAL' + (' (audit report differs: information)' if note else '')))
    return out


def main(windows_json, out_json):
    import json

    parity.snapshot(out_json)
    lines = parity.compare(windows_json, out_json)
    failures, information = classify(lines)
    cases = list(json.loads(Path(windows_json).read_text(encoding='utf8')).keys())
    cases = list(dict.fromkeys(key.split('/')[0] for key in cases))
    print('\n=== parity, Linux vs Windows')
    print('\n'.join(summary(cases, failures, information)))
    for line in information:
        print('INFO', line)
    for line in failures:
        print('FAIL', line)
    print(f'\n{"PARITY FAIL" if failures else "PARITY OK"}: {len(failures)} failing, {len(information)} information')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], sys.argv[2]))
