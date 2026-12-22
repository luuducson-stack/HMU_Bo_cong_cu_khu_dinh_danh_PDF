"""Parity snapshot one case at a time, so a case that crashes on Linux does not hide the others. Report only.

usage: parity_per_case.py WINDOWS.json OUT.json
Writes OUT.json with the cases that ran, and prints one line per case: equal, differing (first differences) or crashed.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from benchmarks import parity

windows_path, out_path = Path(sys.argv[1]), Path(sys.argv[2])
windows = json.loads(windows_path.read_text(encoding='utf8'))
cases = dict(parity.CASES)
linux, crashed = {}, {}
for name, spec in cases.items():
    parity.CASES = {name: spec}
    part = Path(f'parity_{name}.json')
    try:
        parity.snapshot(str(part))
    except BaseException as e:  # noqa: BLE001 -- SystemExit too: one bad case must not stop the rest
        crashed[name] = f'{type(e).__name__}: {e}'
        print(f'--- {name}: CRASHED {crashed[name]}', flush=True)
        continue
    linux.update(json.loads(part.read_text(encoding='utf8')))
out_path.write_text(json.dumps(linux, indent=1, sort_keys=True), encoding='utf8')

subset = Path('windows_parity_subset.json')
subset.write_text(
    json.dumps({k: v for k, v in windows.items() if k in linux}, indent=1, sort_keys=True), encoding='utf8'
)
diffs = parity.compare(subset, out_path)
print('\n=== per case (Linux vs Windows)')
for name in cases:
    mine = [d for d in diffs if d.startswith(f'{name}/')]
    if name in crashed:
        print(f'{name}: CRASHED  {crashed[name]}')
    elif mine:
        print(f'{name}: DIFFERS  {len(mine)} difference(s); first: {mine[0][:300]}')
    else:
        print(f'{name}: EQUAL')
