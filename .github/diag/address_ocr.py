"""TEMPORARY diagnostic (fix-address). Removed before the last commit.

For the 3 pages whose address Linux leaves visible: what does Tesseract read from the exact PNG the pipeline gives it, with the
current command and with other resolutions / page segmentation modes, and what proposal does the pipeline end with.
"""

import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import fitz

from benchmarks import scan_corpus
from hmu import ocr
from hmu.detect import pipeline
from hmu.ocr import tesseract

TARGETS = [('bn_chat_luong_khac', 6), ('bn_xetnghiem', 7), ('bn_tomtat', 6)]
SCALE = 200 / 72
VARIANTS = {
    'a current (no --dpi)': [],
    'b --dpi 200': ['--dpi', '200'],
    'c --dpi 200 --psm 4': ['--dpi', '200', '--psm', '4'],
    'd --dpi 200 --psm 6': ['--dpi', '200', '--psm', '6'],
    'e --dpi 200 --psm 11': ['--dpi', '200', '--psm', '11'],
}
_run = tesseract._run


def tess(png, extra):
    cmd = ['tesseract', str(png), 'stdout', '-l', 'vie+eng', *extra, 'tsv']
    out = subprocess.run(
        cmd, capture_output=True, text=True, encoding='utf-8', env={**os.environ, 'OMP_THREAD_LIMIT': '1'}, check=False
    )
    return out.stdout, out.stderr.strip()


def tsv_words(tsv):
    lines = tsv.split('\n')
    header = lines[0].split('\t')
    words = []
    for line in lines[1:]:
        row = dict(zip(header, line.rstrip('\r').split('\t', len(header) - 1)))
        if row.get('level') == '5' and row['text'].strip():
            words.append(
                dict(
                    line=f"{row['block_num']}.{row['par_num']}.{row['line_num']}",
                    text=row['text'],
                    conf=float(row['conf']),
                    box=[float(row[k]) / SCALE for k in ('left', 'top')]
                    + [(float(row['left']) + float(row['width'])) / SCALE, (float(row['top']) + float(row['height'])) / SCALE],
                )
            )
    return words


def band(label):
    return min(r[1] for r in label['rects']) - 5, max(r[3] for r in label['rects']) + 5


def show_band(words, y0, y1):
    for w in sorted((w for w in words if y0 <= (w['box'][1] + w['box'][3]) / 2 <= y1), key=lambda w: w['box'][0]):
        b = ', '.join(f'{v:.1f}' for v in w['box'])
        print(f"      line {w['line']:<7} conf {w['conf']:5.1f}  {w['text']!r:<18} [{b}] pt")


def patch_extra(extra):
    def patched(args, timeout):
        if len(args) > 1 and args[1] == 'stdout':
            args = [*args[:-1], *extra, args[-1]]
        return _run(args, timeout)

    tesseract._run = patched


def pipeline_text(source, page, y0, y1):
    text, chars = ocr.ocr_pdf_pages(source, [page], dpi=200)[page]
    rows = {}
    for _, line, bb, ch in chars:
        if y0 <= (bb[1] + bb[3]) / 2 <= y1:
            rows.setdefault(line, []).append((bb[0], ch))
    return [(line, ''.join(c for _, c in sorted(cs, key=lambda t: t[0])).strip()) for line, cs in sorted(rows.items())]


def png_info(path):
    data = Path(path).read_bytes()
    kinds, pos = [], 8
    while pos < len(data):
        size, kind = struct.unpack('>I4s', data[pos : pos + 8])
        kinds.append(kind.decode())
        pos += 12 + size
    w, h = struct.unpack('>II', data[16:24])
    return f'{w}x{h} px, chunks {sorted(set(kinds))}, pHYs {"present" if "pHYs" in kinds else "ABSENT"}'


def main():
    print('tesseract', subprocess.run(['tesseract', '--version'], capture_output=True, text=True, check=False).stdout.splitlines()[0])
    with tempfile.TemporaryDirectory(prefix='hmu_diag_') as temp:
        temp = Path(temp)
        corpus = scan_corpus.build_corpus(temp / 'corpus', only=[t[0] for t in TARGETS])
        for name, page in TARGETS:
            case = next(c for c in corpus['cases'] if c['case_id'] == name)
            source = temp / 'corpus' / case['file']
            label = next(l for l in case['labels'] if l['page'] == page and l['kind'] == 'ADDRESS_VN')
            meta = case['pages'][page - 1]
            y0, y1 = band(label)
            print('=' * 100)
            print(f"{name} p{page}  raster dpi in the PDF {meta['dpi']}, tilt {meta['angle']}, look {meta['look']}, noise {meta['noise']}")
            print(f"  label {label['text']!r}")
            print(f"  truth first words (pt): {label['rects'][:3]}   y band {y0:.1f}..{y1:.1f}")
            first = None
            for variant, extra in VARIANTS.items():
                patch_extra(extra)
                job = temp / f'{name}_{variant[0]}_job'
                pipeline.prepare(source, job, study_id='BENCH')
                png = job / 'pages' / f'{page}.png'
                if first is None:
                    first = png
                    print('  pipeline PNG:', png_info(png))
                tsv, err = tess(png, extra)
                print(f'  --- variant {variant}')
                print('    tesseract stderr:', err or '(none)')
                show_band(tsv_words(tsv), y0, y1)
                print('    text the pipeline sees in the band:', pipeline_text(source, page, y0, y1))
                review = json.loads((job / 'review.json').read_text(encoding='utf8'))
                found = [
                    (p['kind'], p.get('rule'), p['rects'], p['selected'])
                    for pg in review['pages']
                    if pg['page'] == page
                    for p in pg['proposals']
                    if p['kind'] == 'ADDRESS_VN'
                ]
                print('    ADDRESS_VN proposals on the page:', found or 'NONE')
    tesseract._run = _run


main()
