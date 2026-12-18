"""Redaction-output parity: record what is masked on a synthetic corpus, then diff two recordings.

parity.py snapshot OUT.json     build the corpus, prepare + draft-export every case, write OUT.json
parity.py compare A.json B.json print PARITY OK (exit 0) or every difference (exit 1)
"""

import hashlib
import json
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
    return {'pages': pages, 'raster_sha256': rasters}


def snapshot(out):
    from hmu.detect import pipeline
    from hmu.pdf import export as pdf_export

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
    return diffs


if __name__ == '__main__':
    usage = 'usage: parity.py snapshot OUT | parity.py compare A B'
    argv = sys.argv[1:]
    if argv[:1] == ['snapshot'] and len(argv) == 2:
        snapshot(argv[1])
    elif argv[:1] == ['compare'] and len(argv) == 3:
        found = compare(argv[1], argv[2])
        print('\n'.join(found) if found else 'PARITY OK')
        sys.exit(1 if found else 0)
    else:
        sys.exit(usage)
