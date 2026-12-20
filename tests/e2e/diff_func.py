"""So hai kết quả của func.js (bản cũ và bản mới), bỏ qua phần khác nhau do tên thư mục, mã job và giờ.

Dùng: python diff_func.py func_result_old.json func_result_new.json
"""

import json
import re
import sys


def norm(s):
    s = re.sub(r'(ws|jobs)_(old|new)', r'\1_X', s)
    s = re.sub(r'\b(old|new)_func', 'X_func', s)
    s = re.sub(r'\b[0-9a-f]{24,40}\b', '<id>', s)
    s = re.sub(r'\d{4}-\d\d-\d\d[T ][\d:.+-]+', '<time>', s)
    return s


def flat(o, pre=''):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from flat(v, f'{pre}.{k}' if pre else k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from flat(v, f'{pre}[{i}]')
    else:
        yield pre, norm(str(o))


def load(path):
    with open(path, encoding='utf8') as f:
        return dict(flat(json.load(f)))


a, b = load(sys.argv[1]), load(sys.argv[2])
same = diff = 0
for k in sorted(set(a) | set(b), key=lambda k: (k.split('.')[0], k)):
    if a.get(k) == b.get(k):
        same += 1
        continue
    diff += 1
    print(f'--- {k}\n  OLD: {a.get(k, "<không có>")[:400]}\n  NEW: {b.get(k, "<không có>")[:400]}')
print(f'\n{same} giá trị giống nhau, {diff} khác nhau')
