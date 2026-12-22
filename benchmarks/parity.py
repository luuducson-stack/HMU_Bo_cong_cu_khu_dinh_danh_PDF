"""Redaction-output parity: record what is masked on a synthetic corpus, then diff two recordings.

parity.py snapshot [--source-dir DIR] OUT.json
                                build the corpus, prepare + draft-export every case, write OUT.json
                                (--source-dir runs the code of another checkout, e.g. the d9d4b39 baseline tree)
parity.py compare A.json B.json print PARITY OK (exit 0) or every difference (exit 1)

Each file also records audit_sha256: the audit report with job ids, dates and absolute paths replaced by fixed tokens.
"""

import argparse
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.benchmark_workflow import build_pdf  # noqa: E402

# Same (pages, kind) as benchmark_workflow.main; 'case' is a folder of 50 two-page files.
CASES = {
    'native10': (10, 'native'),
    'scan50': (50, 'scan'),
    'mixed10': (10, 'mixed'),
    'vector20': (20, 'vector'),
    'case50': (100, 'case'),
    'watermark10': (10, 'watermark'),
    'largephoto2': (2, 'largephoto'),
}


# Order matters: paths first, so a hex run inside a path is not split.
_AUDIT_NORMALIZE = [
    (re.compile(r'[A-Za-z]:[\\/][^\s`|"\']*'), '<PATH>'),
    # A POSIX absolute path under a usual top folder; not "mmol/L" or "130/80", which have a word character before the slash.
    (re.compile(r'(?<![\w/.:\\-])/(?:tmp|home|var|root|nix|mnt|run|usr|opt|srv|etc|Users)\b[^\s`|"\']*'), '<PATH>'),
    (re.compile(r'[0-9a-fA-F]{16,}'), '<HEX>'),
    (re.compile(r'\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?'), '<TIME>'),
]


def audit_sha256(text):
    for pattern, token in _AUDIT_NORMALIZE:
        text = pattern.sub(token, text)
    return hashlib.sha256(text.encode('utf8')).hexdigest()


def _record(job, output_pdf):
    import fitz

    review = json.loads((Path(job) / 'review.json').read_text(encoding='utf8'))
    pages = [
        {
            'page': p['page'],
            'proposals': sorted(
                (
                    [q['kind'], q.get('rule', ''), [round(v, 2) for v in r], q['selected']]
                    for q in p['proposals']
                    for r in q['rects']
                ),
                key=json.dumps,
            ),
        }
        for p in review['pages']
    ]
    with fitz.open(output_pdf) as out:
        rasters = [hashlib.sha256(pg.get_pixmap(dpi=72, alpha=False).samples).hexdigest() for pg in out]
    audit = audit_sha256((Path(job) / 'AUDIT_SUMMARY.md').read_text(encoding='utf8'))
    return {'pages': pages, 'raster_sha256': rasters, 'audit_sha256': audit}


def snapshot(out, source_dir=None):
    if source_dir:  # after build_pdf was imported from this checkout; hmu below then comes from source_dir
        source_dir = Path(source_dir).resolve()
        if not (source_dir / 'hmu').is_dir():
            raise SystemExit(f'--source-dir {source_dir} has no hmu/ package (empty or failed extraction?)')
        sys.path.insert(0, str(source_dir))
    import hmu

    # Never record the current tree under the name of another one: a wrong A/B passes as PARITY OK.
    if source_dir and not Path(hmu.__file__).resolve().is_relative_to(source_dir):
        raise SystemExit(f'hmu was imported from {hmu.__file__}, not from --source-dir {source_dir}')
    from hmu.detect import pipeline
    from hmu.pdf import export as pdf_export

    print('source tree', Path(hmu.__file__).resolve().parents[1], flush=True)

    result = {}
    with tempfile.TemporaryDirectory(prefix='hmu_parity_') as temp:
        temp = Path(temp)
        for name, (count, kind) in CASES.items():
            source, job = temp / name, temp / f'{name}_job'
            source.mkdir()
            if kind == 'case':
                for i in range(50):
                    build_pdf(source / f'doc_{i:03d}.pdf', 2, 'native')
                manifest = pipeline.prepare_case(source, job, study_id='BENCH')
                outputs = pdf_export.export_case(job, draft=True)['outputs']
                for item, pdf in zip(manifest['files'], outputs):
                    result[f"{name}/{item['source_name']}"] = _record(job / item['sub_job'], pdf)
            else:
                build_pdf(source / 'input.pdf', count, kind)
                pipeline.prepare(source / 'input.pdf', job, study_id='BENCH')
                pdf, _ = pdf_export.export(job, draft=True)
                result[f'{name}/input.pdf'] = _record(job, pdf)
            print(name, 'recorded', flush=True)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, sort_keys=True), encoding='utf8')


def compare(a, b):
    left, right = (json.loads(Path(p).read_text(encoding='utf8')) for p in (a, b))
    diffs = []
    for key in sorted(left.keys() | right.keys()):
        if key not in left or key not in right:
            diffs.append(f"{key}: only in {'A' if key in left else 'B'}")
            continue
        pa = {p['page']: p['proposals'] for p in left[key]['pages']}
        pb = {p['page']: p['proposals'] for p in right[key]['pages']}
        for n in sorted(pa.keys() | pb.keys()):
            if pa.get(n) != pb.get(n):
                sa, sb = ({json.dumps(x) for x in (p.get(n) or [])} for p in (pa, pb))
                diffs.append(
                    f'{key} page {n}: proposals differ; only in A {sorted(sa - sb)}; only in B {sorted(sb - sa)}'
                )
        ra, rb = left[key]['raster_sha256'], right[key]['raster_sha256']
        if len(ra) != len(rb):
            diffs.append(f'{key}: output has {len(ra)} pages in A, {len(rb)} in B')
        diffs += [f'{key} page {n}: output raster differs' for n, (x, y) in enumerate(zip(ra, rb), 1) if x != y]
        # A recording with the audit hash against one without it is not a pass: re-record the older side.
        audit_a, audit_b = left[key].get('audit_sha256'), right[key].get('audit_sha256')
        if audit_a != audit_b:
            diffs.append(f'{key}: audit report differs')
    return diffs


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='command', required=True)
    snap = sub.add_parser('snapshot')
    snap.add_argument('--source-dir')
    snap.add_argument('out')
    comp = sub.add_parser('compare')
    comp.add_argument('a')
    comp.add_argument('b')
    args = ap.parse_args()
    if args.command == 'snapshot':
        snapshot(args.out, args.source_dir)
    else:
        found = compare(args.a, args.b)
        print('\n'.join(found) if found else 'PARITY OK')
        sys.exit(1 if found else 0)
