"""Hash the synthetic parity corpus INPUTS (page text + 72 dpi raster), so two machines can prove they build the same files.

corpus_hashes.py record OUT.json      build every parity case into a temp folder and write the hashes
corpus_hashes.py check BASELINE.json  build again here and print CORPUS OK (exit 0) or every page that differs (exit 1)

Used by the NixOS port: the Windows baseline (docs/nixos/baseline/) is only comparable when both sides start from equal inputs.
"""

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.benchmark_workflow import build_pdf
from benchmarks.parity import CASES


def _page_hashes(pdf):
    import fitz

    with fitz.open(pdf) as doc:
        return [
            {
                'text': hashlib.sha256(page.get_text().encode('utf8')).hexdigest(),
                'raster': hashlib.sha256(page.get_pixmap(dpi=72, alpha=False).samples).hexdigest(),
            }
            for page in doc
        ]


def build_hashes():
    result = {}
    with tempfile.TemporaryDirectory(prefix='hmu_corpus_') as temp:
        temp = Path(temp)
        for name, (count, kind) in CASES.items():
            if kind == 'case':  # same as parity.snapshot: 50 two-page native files
                for i in range(50):
                    pdf = temp / f'{name}_doc_{i:03d}.pdf'
                    build_pdf(pdf, 2, 'native')
                    result[f'{name}/doc_{i:03d}.pdf'] = _page_hashes(pdf)
            else:
                pdf = temp / f'{name}.pdf'
                build_pdf(pdf, count, kind)
                result[f'{name}/input.pdf'] = _page_hashes(pdf)
    return result


def diff(baseline, current):
    out = []
    for key in sorted(baseline.keys() | current.keys()):
        a, b = baseline.get(key), current.get(key)
        if a is None or b is None:
            out.append(f"{key}: only in {'baseline' if b is None else 'this machine'}")
        elif len(a) != len(b):
            out.append(f'{key}: {len(a)} pages in baseline, {len(b)} here')
        else:
            out += [
                f'{key} page {n}: {field} differs'
                for n, (x, y) in enumerate(zip(a, b), 1)
                for field in x
                if x[field] != y[field]
            ]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('record').add_argument('out')
    sub.add_parser('check').add_argument('baseline')
    args = ap.parse_args(argv)
    if args.cmd == 'record':
        Path(args.out).write_text(json.dumps(build_hashes(), indent=1, sort_keys=True), encoding='utf8')
        return 0
    problems = diff(json.loads(Path(args.baseline).read_text(encoding='utf8')), build_hashes())
    print('\n'.join(problems) if problems else 'CORPUS OK')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
