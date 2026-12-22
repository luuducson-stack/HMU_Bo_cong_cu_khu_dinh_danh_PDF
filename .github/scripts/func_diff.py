"""Compare the func.js record of Linux with the Windows one (docs/nixos/baseline/windows_func.json).

usage: func_diff.py WINDOWS.json LINUX.json --linux-data DIR

Both runs are `tests/e2e/run.mjs tests/e2e/func.js --side old`; the data folder was C:\\hmu_e2e on Windows and DIR here.
Values are normalised first (data folder -> <DATA>, path separators, job ids, times, ws_old/jobs_old), then every remaining
difference is printed. A difference FAILS the check unless a rule in ALLOWED explains it: platform text or a path.
"""

import json
import re
import sys

WINDOWS_DATA = 'C:\\hmu_e2e'
# (regex on the dotted key, why this difference is not a defect)
ALLOWED = []


def norm(value, linux_data):
    text = str(value)
    text = text.replace(WINDOWS_DATA, '<DATA>').replace(linux_data.rstrip('/'), '<DATA>')
    text = re.sub(r'<DATA>[^\s"\'<>|]*', lambda m: m.group(0).replace('\\', '/'), text)
    text = re.sub(r'(ws|jobs)_(old|new)', r'\1_X', text)
    text = re.sub(r'\b(old|new)_func', 'X_func', text)
    text = re.sub(r'\b[0-9a-f]{24,40}\b', '<id>', text)
    return re.sub(r'\d{4}-\d\d-\d\d[T ][\d:.+-]+', '<time>', text)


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
    a, b = dict(flat(windows, '', linux_data)), dict(flat(linux, '', linux_data))
    same = sum(1 for key in a if key in b and a[key] == b[key])
    diffs = [(key, a.get(key), b.get(key)) for key in sorted(a.keys() | b.keys()) if a.get(key) != b.get(key)]
    return same, diffs


def explain(key):
    return next((why for pattern, why in ALLOWED if re.search(pattern, key)), None)


def main(argv):
    windows_path, linux_path, linux_data = argv[1], argv[2], argv[argv.index('--linux-data') + 1]
    load = lambda path: json.load(open(path, encoding='utf8'))  # noqa: E731
    same, diffs = differences(load(windows_path), load(linux_path), linux_data)
    bad = 0
    for key, win, lin in diffs:
        why = explain(key)
        bad += why is None
        print(f'--- {key}  [{"ALLOWED: " + why if why else "UNEXPLAINED"}]\n  WINDOWS: {win}\n  LINUX:   {lin}')
    print(f'\n{same} equal, {len(diffs)} different, {bad} unexplained')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
