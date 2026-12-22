"""Compare the func.js record of Linux with the Windows one (docs/nixos/baseline/windows_func.json).

usage: func_diff.py WINDOWS.json LINUX.json --linux-data DIR

Both runs are `tests/e2e/run.mjs tests/e2e/func.js --side old`; the data folder was C:\\hmu_e2e on Windows and DIR here.
Values are normalised first (see norm), then every remaining difference is printed. A difference FAILS the check unless a rule
in ALLOWED explains it. Every rule says why the difference is the platform or the clock and not a defect.
"""

import json
import re
import sys
from pathlib import Path

WINDOWS_DATA = 'C:\\hmu_e2e'
# (dotted key, value on Windows, value on Linux, why this is not a defect). Key and values are full-match regexes.
ALLOWED = [
    (
        r'F1_home\.heading',
        r'Windows 11 Desktop Workspace',
        r'NixOS Desktop Workspace',
        'the heading names the operating system (docs/nixos/plan.md Task 5)',
    ),
]
TOASTS = 'toasts'  # the toasts on screen at that moment, oldest first


def norm(value, linux_data):
    """Path of the data folder, separators, job ids, times, file fingerprints and the old/new side name are not behaviour."""
    text = str(value)
    text = text.replace(WINDOWS_DATA, '<DATA>').replace(linux_data.rstrip('/'), '<DATA>')
    text = re.sub(r'<DATA>[^\s"\'<>|]*', lambda m: m.group(0).replace('\\', '/'), text)
    text = re.sub(r'(ws|jobs)_(old|new)', r'\1_X', text)
    text = re.sub(r'\b(old|new)_func', 'X_func', text)
    # The audit header carries sha256 of working_private.pdf, which the app writes with doc.save(). MuPDF puts a random /ID in
    # every save, so the value differs between any two runs, also on one machine (two saves of one file on Windows: two hashes).
    # The source PDF made by make_data.py is byte-identical on both systems (sha256 7b2e8a3d... in the e2e job log).
    text = re.sub(r'source_fingerprint=[0-9a-f]{64}', 'source_fingerprint=<sha256>', text)
    text = re.sub(r'\b[0-9a-f]{24,40}\b', '<id>', text)
    return re.sub(r'\d{4}-\d\d-\d\d[T ][\d:.+-]+', '<time>', text)


def is_subsequence(short, long):
    items = iter(long)
    return all(any(item == other for other in items) for item in short)


def same_toasts(tree_a, tree_b):
    """A toast stays on screen for a few seconds, so the list depends on how fast the run was: Linux acts faster and still
    shows an older toast that Windows has already lost. Two lists are the same behaviour when one is a subsequence of the other."""
    if isinstance(tree_a, dict) and isinstance(tree_b, dict):
        for key in tree_a.keys() & tree_b.keys():
            a, b = tree_a[key], tree_b[key]
            if key == TOASTS and isinstance(a, list) and isinstance(b, list):
                if is_subsequence(a, b) or is_subsequence(b, a):
                    tree_a[key] = tree_b[key] = ['<toasts: one list contains the other>']
            else:
                same_toasts(a, b)
    return tree_a, tree_b


def flat(obj, prefix, linux_data):
    if isinstance(obj, dict):
        for key, item in obj.items():
            yield from flat(item, f'{prefix}.{key}' if prefix else key, linux_data)
    elif isinstance(obj, list):
        for index, item in enumerate(obj):
            yield from flat(item, f'{prefix}[{index}]', linux_data)
    else:
        yield prefix, norm(obj, linux_data)


def differences(windows, linux, linux_data):
    windows, linux = same_toasts(windows, linux)
    a, b = dict(flat(windows, '', linux_data)), dict(flat(linux, '', linux_data))
    same = sum(1 for key in a if key in b and a[key] == b[key])
    return same, [(key, a.get(key), b.get(key)) for key in sorted(a.keys() | b.keys()) if a.get(key) != b.get(key)]


def explain(key, win, lin):
    for pattern, win_pattern, lin_pattern, why in ALLOWED:
        if re.fullmatch(pattern, key) and re.fullmatch(win_pattern, str(win)) and re.fullmatch(lin_pattern, str(lin)):
            return why
    return None


def main(argv):
    windows_path, linux_path, linux_data = argv[1], argv[2], argv[argv.index('--linux-data') + 1]
    def load(path):
        return json.loads(Path(path).read_text(encoding='utf8'))

    same, diffs = differences(load(windows_path), load(linux_path), linux_data)
    bad = 0
    for key, win, lin in diffs:
        why = explain(key, win, lin)
        bad += why is None
        print(f'--- {key}  [{"ALLOWED: " + why if why else "UNEXPLAINED"}]\n  WINDOWS: {win}\n  LINUX:   {lin}')
    print(f'\n{same} equal, {len(diffs)} different, {bad} unexplained')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
