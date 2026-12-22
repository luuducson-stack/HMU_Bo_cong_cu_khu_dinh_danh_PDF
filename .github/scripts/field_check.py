"""Read the output of `bash kiem_tra_nixos.sh` run on a CI runner and fail on anything that is not expected there.

usage: field_check.py OUTPUT.txt
The script prints a summary block ("TÓM TẮT" ... "HẾT"). Exit 1 when the block is missing, or when a `[KHONG DAT]` line in it
does not match EXPECTED: a CI runner is not a NixOS machine, so these lines are fine there and nowhere else.
"""

import re
import sys
from pathlib import Path

START, END = '===== TÓM TẮT', '===== HẾT'
# (pattern of a [KHONG DAT] line, why it is fine on a CI runner)
EXPECTED = [
    (r'^\[KHONG DAT\] Thư mục Desktop .*\(chưa có\)$', 'the runner user has no Desktop folder and no xdg-user-dirs setup'),
]


def check(text):
    """Return (counts line, expected KHONG DAT lines, unexpected ones, problems)."""
    lines = text.splitlines()
    begin = next((i for i, line in enumerate(lines) if line.startswith(START)), None)
    end = next((i for i, line in enumerate(lines) if line.startswith(END)), None)
    if begin is None or end is None or end < begin:
        return '', [], [], ['the summary block is missing: the script did not finish']
    block = lines[begin + 1 : end]
    counts = next((line for line in block if line.startswith('Kết quả:')), '')
    failed = [line for line in block if line.startswith('[KHONG DAT]')]
    expected = [line for line in failed if any(re.match(pattern, line) for pattern, _ in EXPECTED)]
    return counts, expected, [line for line in failed if line not in expected], ([] if counts else ['no "Kết quả:" line'])


def main(path):
    counts, expected, unexpected, problems = check(Path(path).read_text(encoding='utf8'))
    print(counts)
    for line in expected:
        print('EXPECTED on a CI runner:', line)
    for line in unexpected:
        print('UNEXPECTED:', line)
    for problem in problems:
        print('PROBLEM:', problem)
    return 1 if unexpected or problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
