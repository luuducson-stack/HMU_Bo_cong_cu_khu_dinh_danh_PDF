"""Scan quality of this machine against the Windows one: does anything Windows masked stay visible here?

nixos_quality.py record OUT.json            build the synthetic scan corpus (benchmarks/scan_corpus.py), prepare + draft-export
                                            every file, record per label whether the OUTPUT pixels are masked, the selected
                                            proposals, QC warnings and wall time per file
nixos_quality.py compare WINDOWS.json THIS.json
                                            per field kind: masked on Windows, masked here, leaked here but masked on Windows;
                                            exit 1 when that last number is above 0, else print SCAN QUALITY OK

A label counts as masked when at least 95% of every one of its rects is covered by redaction fill in the output PDF.
The fill is pure white, so the test counts white pixels; a rect that was already (nearly) white in the input cannot prove
anything, and a label with no other rect is left out as untestable. Run `record` on Windows once, keep the file, and run it again on the other machine.
"""

import argparse
import hashlib
import json
import math
import platform
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import fitz

from benchmarks import scan_corpus
from benchmarks.benchmark_accuracy import evaluate_regions

DPI = 200  # the export resolution
THRESHOLD = 0.95  # share of a label rect that must be fill for the label to count as masked
SLOWER_LIMIT = 3.0  # plan section 5: report to the user when this machine is more than 3 times slower
_WHITE = bytes(1 if value >= 253 else 0 for value in range(256))


def coverage(page, rect, dpi=DPI):
    """Share of the pixels inside `rect` (PDF points) that are white fill; only whole pixels inside the rect count."""
    scale = dpi / 72
    x0, y0, x1, y1 = (v * scale for v in rect)
    inner = fitz.IRect(math.ceil(x0), math.ceil(y0), math.floor(x1), math.floor(y1))
    if inner.is_empty:  # a rect under two pixels wide: take every pixel it touches
        inner = fitz.IRect(math.floor(x0), math.floor(y0), math.ceil(x1), math.ceil(y1))
    pix = page.get_pixmap(dpi=dpi, clip=fitz.Rect(inner) / scale, colorspace=fitz.csRGB, alpha=False)
    flags = pix.samples.translate(_WHITE)
    count = pix.width * pix.height
    both = int.from_bytes(flags[0::3], 'big') & int.from_bytes(flags[1::3], 'big') & int.from_bytes(flags[2::3], 'big')
    return both.bit_count() / count if count else 0.0


def _measure(label, output_doc, source_doc):
    page = label['page'] - 1
    out = [coverage(output_doc[page], r) for r in label['rects']]
    src = [coverage(source_doc[page], r) for r in label['rects']]
    inked = [i for i, c in enumerate(src) if c < THRESHOLD]  # a rect that is white in the input proves nothing
    return {
        'id': label['entity_id'],
        'page': label['page'],
        'kind': label['kind'],
        'action': label['action'],
        'text': label['text'],
        'rects': label['rects'],
        'coverage': round(min((out[i] for i in inked), default=1.0), 3),
        'testable': bool(inked),
        'masked': bool(inked) and all(out[i] >= THRESHOLD for i in inked),
    }


def _proposals(job):
    review = json.loads((Path(job) / 'review.json').read_text(encoding='utf8'))
    return review, [
        {
            'page': p['page'],
            'kind': q['kind'],
            'rule': q.get('rule', ''),
            'selected': q['selected'],
            'rects': [[round(v, 2) for v in r] for r in q['rects']],
        }
        for p in review['pages']
        for q in p['proposals']
    ]


def labels_digest(corpus):
    """Hash of what a label IS (id, page, kind, action, text), not of where it sits: stable across machines."""
    items = [
        [c['case_id'], l['entity_id'], l['page'], l['kind'], l['action'], l['text']]
        for c in corpus['cases']
        for l in c['labels']
    ]
    return hashlib.sha256(json.dumps(items, ensure_ascii=False).encode('utf8')).hexdigest()


def record(out, only=None):
    from hmu.detect import pipeline
    from hmu.pdf import export as pdf_export
    from hmu.qc import verify_output

    result = {
        'platform': platform.platform(),
        'python': platform.python_version(),
        'pymupdf': fitz.VersionBind,
        'files': {},
    }
    with tempfile.TemporaryDirectory(prefix='hmu_quality_') as temp:
        temp = Path(temp)
        corpus = scan_corpus.build_corpus(temp / 'corpus', only=only)
        result['labels_sha256'] = labels_digest(corpus)
        for case in corpus['cases']:
            source, job = temp / 'corpus' / case['file'], temp / f"{case['case_id']}_job"
            t0 = time.perf_counter()
            pipeline.prepare(source, job, study_id='BENCH')
            t1 = time.perf_counter()
            pdf, _ = pdf_export.export(job, draft=True)
            t2 = time.perf_counter()
            review, proposals = _proposals(job)
            verification = verify_output(job, pdf, expected_revision=review['revision'], ocr_workers=1)
            t3 = time.perf_counter()
            with fitz.open(pdf) as output_doc, fitz.open(source) as source_doc:
                labels = [_measure(label, output_doc, source_doc) for label in case['labels']]
            result['files'][case['file']] = {
                'pages': len(case['pages']),
                'seconds': {
                    'prepare': round(t1 - t0, 2),
                    'export': round(t2 - t1, 2),
                    'verify': round(t3 - t2, 2),
                    'total': round(t3 - t0, 2),
                },
                'qc_status': verification['status'],
                'qc_findings': len(verification['findings']),
                'unreadable_pages': len(verification['unreadable_pages']),
                'proposals': proposals,
                'labels': labels,
            }
            print(case['file'], 'recorded', flush=True)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True), encoding='utf8')


def _labels(rec):
    return {l['id']: dict(l, file=name) for name, f in rec['files'].items() for l in f['labels']}


def _inset(rect, by=0.6):
    """A label rect pulled in from each side: an OCR box may stop a fraction of a point short of the ink, and still masks it."""
    x0, y0, x1, y1 = rect
    return [x0 + by, y0 + by, x1 - by, y1 - by] if x1 - x0 > 2 * by and y1 - y0 > 2 * by else rect


def _recall(rec):
    """Share of must_redact labels whose every word box lies inside a selected proposal of the same kind (benchmark_accuracy)."""
    totals = {}
    for f in rec['files'].values():
        for kind in {l['kind'] for l in f['labels'] if l['action'] == 'must_redact'}:
            mine = [dict(l, rects=[_inset(r) for r in l['rects']]) for l in f['labels'] if l['kind'] == kind]
            score = evaluate_regions(mine, f['proposals'])['selection']
            hit, miss = totals.get(kind, (0, 0))
            totals[kind] = (hit + score['tp'], miss + score['fn'])
    return totals


def _row(*cells, widths):
    return '  '.join(str(c).ljust(w) if i == 0 else str(c).rjust(w) for i, (c, w) in enumerate(zip(cells, widths)))


def compare(win_path, here_path, write=print):
    """Print the comparison; return the process exit code (1 when something Windows masked is visible here)."""
    win, here = (json.loads(Path(p).read_text(encoding='utf8')) for p in (win_path, here_path))
    if win['labels_sha256'] != here['labels_sha256'] or win['files'].keys() != here['files'].keys():
        write('CORPUS DIFFERS: the two recordings do not label the same scan corpus, so they cannot be compared')
        return 1
    lw, lh = _labels(win), _labels(here)
    redact = [i for i, l in lw.items() if l['action'] == 'must_redact' and l['testable'] and lh[i]['testable']]
    preserve = [i for i, l in lw.items() if l['action'] == 'must_preserve']
    untestable = sum(1 for i, l in lw.items() if l['action'] == 'must_redact') - len(redact)

    write('Scan quality: labels masked in the output PDF (>= 95% of every word box covered by fill)')
    widths = (22, 7, 14, 12, 20, 12)
    write(_row('kind', 'labels', 'masked Windows', 'masked here', 'leaked here only', 'leaked both', widths=widths))
    leaked_here, leaked_both = [], []
    totals = [0] * 5
    for kind in scan_corpus.REDACT_KINDS:
        ids = [i for i in redact if lw[i]['kind'] == kind]
        mw = sum(lw[i]['masked'] for i in ids)
        mh = sum(lh[i]['masked'] for i in ids)
        only_here = [i for i in ids if lw[i]['masked'] and not lh[i]['masked']]
        both = [i for i in ids if not lw[i]['masked'] and not lh[i]['masked']]
        leaked_here += only_here
        leaked_both += both
        row = [len(ids), mw, mh, len(only_here), len(both)]
        totals = [a + b for a, b in zip(totals, row)]
        write(_row(kind, *row, widths=widths))
    write(_row('TOTAL', *totals, widths=widths))
    if untestable:
        write(f'({untestable} labels are untestable: white in the input already; left out)')

    write('')
    write('Clinical values that must stay visible, masked by the tool (should be 0 on both sides)')
    pw = (22, 7, 14, 12)
    write(_row('kind', 'labels', 'masked Windows', 'masked here', widths=pw))
    for kind in scan_corpus.PRESERVE_KINDS:
        ids = [i for i in preserve if lw[i]['kind'] == kind]
        write(_row(kind, len(ids), sum(lw[i]['masked'] for i in ids), sum(lh[i]['masked'] for i in ids), widths=pw))

    write('')
    write('Share of must_redact labels inside a selected proposal (benchmark_accuracy.evaluate_regions, informational)')
    rw, rh = _recall(win), _recall(here)
    for kind in scan_corpus.REDACT_KINDS:
        cells = []
        for rec in (rw, rh):
            hit, miss = rec.get(kind, (0, 0))
            cells.append(f'{hit}/{hit + miss}')
        write(f'  {kind.ljust(22)} Windows {cells[0].rjust(8)}   here {cells[1].rjust(8)}')

    write('')
    qw = sum(f['qc_findings'] for f in win['files'].values())
    qh = sum(f['qc_findings'] for f in here['files'].values())
    write(f'QC warnings: Windows {qw}, here {qh} (more here is accepted)')
    tw = sum(f['seconds']['total'] for f in win['files'].values())
    th = sum(f['seconds']['total'] for f in here['files'].values())
    ratio = th / tw if tw else float('inf')
    write(
        f'Time: Windows {tw:.1f} s, here {th:.1f} s, ratio {ratio:.2f}'
        + (f'  SLOWER THAN {SLOWER_LIMIT:g}x: tell the user' if ratio > SLOWER_LIMIT else '')
    )

    if leaked_both:
        write('')
        write(f'Information only: {len(leaked_both)} labels are visible on BOTH sides')
        for i in leaked_both:
            write(f"  {i} {lw[i]['text']!r}")
    write('')
    if leaked_here:
        write(f'SCAN QUALITY FAIL: {len(leaked_here)} labels masked on Windows are visible here')
        for i in leaked_here:
            write(f"  {i} {lw[i]['text']!r} coverage here {lh[i]['coverage']}")
        return 1
    write('SCAN QUALITY OK')
    return 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='command', required=True)
    rec = sub.add_parser('record')
    rec.add_argument('--files', help='comma separated corpus file names without .pdf (default: all)')
    rec.add_argument('out')
    comp = sub.add_parser('compare')
    comp.add_argument('windows')
    comp.add_argument('here')
    args = ap.parse_args()
    if args.command == 'record':
        record(args.out, only=args.files.split(',') if args.files else None)
    else:
        sys.exit(compare(args.windows, args.here))
