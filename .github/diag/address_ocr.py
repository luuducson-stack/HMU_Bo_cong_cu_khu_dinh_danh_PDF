"""TEMPORARY diagnostic (fix-address, round 2). Removed before the last commit.

Round 1 showed `--dpi 200` and `--psm` change nothing on the 3 pages. Round 2: how far are Tesseract's word boxes from the ink
(per word), which Tesseract knobs move the box of a one-digit word, and how hmu.ocr groups the words of the tilted line.
"""

import hashlib
import json
import os
import re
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
from hmu.pdf import render

TARGETS = [('bn_chat_luong_khac', 6), ('bn_xetnghiem', 7), ('bn_tomtat', 6)]
S = 200 / 72
KNOBS = {
    'current': [],
    '--dpi 200': ['--dpi', '200'],
    '-c thresholding_method=1': ['-c', 'thresholding_method=1'],
    '-c thresholding_method=2 (Sauvola)': ['-c', 'thresholding_method=2'],
    '--oem 1': ['--oem', '1'],
    '--oem 0 (legacy)': ['--oem', '0'],
    '-c lstm_choice_mode=1': ['-c', 'lstm_choice_mode=1'],
}


def tess(png, extra, fmt='tsv'):
    cmd = ['tesseract', str(png), 'stdout', '-l', 'vie+eng', *extra, fmt]
    out = subprocess.run(
        cmd, capture_output=True, text=True, encoding='utf-8', env={**os.environ, 'OMP_THREAD_LIMIT': '1'}, check=False
    )
    return out.stdout, out.stderr.strip()[-300:]


def tsv_words(tsv):
    lines = tsv.split('\n')
    header = lines[0].split('\t')
    words = []
    for line in lines[1:]:
        row = dict(zip(header, line.rstrip('\r').split('\t', len(header) - 1)))
        if row.get('level') == '5' and row['text'].strip():
            left, top, width, height = (int(row[k]) for k in ('left', 'top', 'width', 'height'))
            words.append(dict(line=f"{row['block_num']}.{row['par_num']}.{row['line_num']}", t=row['text'], box=[left, top, left + width, top + height]))
    return words


def ink_extent(gray, width, box, limit=60):
    """(px the ink continues left of the box, px it continues right of it): columns with a dark pixel in the box rows."""
    x0, y0, x1, y1 = box
    cols = {}
    for x in range(max(0, x0 - limit), min(width, x1 + limit)):
        cols[x] = any(gray[y * width + x] < 128 for y in range(y0, y1))
    left = x0
    gap = 0
    for x in range(x0 - 1, max(-1, x0 - limit - 1), -1):
        if cols.get(x):
            left, gap = x, 0
        else:
            gap += 1
            if gap > 3:
                break
    right = x1
    gap = 0
    for x in range(x1, min(width, x1 + limit)):
        if cols.get(x):
            right, gap = x + 1, 0
        else:
            gap += 1
            if gap > 3:
                break
    return x0 - left, right - x1


def main():
    print('tesseract', subprocess.run(['tesseract', '--version'], capture_output=True, text=True, check=False).stdout.splitlines()[0])
    with tempfile.TemporaryDirectory(prefix='hmu_diag_') as temp:
        temp = Path(temp)
        corpus = scan_corpus.build_corpus(temp / 'corpus', only=[t[0] for t in TARGETS])
        for name, page in TARGETS:
            case = next(c for c in corpus['cases'] if c['case_id'] == name)
            source = temp / 'corpus' / case['file']
            label = next(l for l in case['labels'] if l['page'] == page and l['kind'] == 'ADDRESS_VN')
            y0 = min(r[1] for r in label['rects']) - 5
            y1 = max(r[3] for r in label['rects']) + 5
            print('=' * 100)
            print(f"{name} p{page}: {label['text']!r}")
            print(f"  truth: first word {label['rects'][0]} pt = px {[round(v * S) for v in label['rects'][0]]}")
            # the PNG the pipeline gives to Tesseract, and my own render of it
            job = temp / f'{name}_job'
            pipeline.prepare(source, job, study_id='BENCH')
            job_png = job / 'pages' / f'{page}.png'
            with fitz.open(source) as doc:
                pix = doc[page - 1].get_pixmap(dpi=200, alpha=False)
            png = temp / f'{name}_{page}.png'
            render.save_preview(pix, png)
            print(f'  PNG {pix.width}x{pix.height}: pipeline file == my render: {job_png.read_bytes() == png.read_bytes()}')
            gray = bytes(fitz.Pixmap(fitz.csGRAY, pix).samples)

            # S1: every word of the address row: Tesseract box against the ink around it
            tsv, _ = tess(png, [])
            words = [w for w in tsv_words(tsv) if y0 * S <= (w['box'][1] + w['box'][3]) / 2 <= y1 * S]
            print('  S1 word box vs ink (px; "ink +L/+R" = how far the ink goes on past each side of the Tesseract box):')
            for w in words:
                left, right = ink_extent(gray, pix.width, w['box'])
                print(f"      {w['t']!r:<10} box px {w['box']}  width {w['box'][2] - w['box'][0]:>3}  ink +L {left:>2}  +R {right:>2}")

            # S2: does a Tesseract option move the box of the first value word?
            first_px = [round(v * S) for v in label['rects'][0]]
            print(f'  S2 boxes (px) of the words around the first value word, truth {first_px}:')
            for knob, extra in KNOBS.items():
                out, err = tess(png, extra)
                ws = [w for w in tsv_words(out) if y0 * S <= (w['box'][1] + w['box'][3]) / 2 <= y1 * S][:4]
                print(f"      {knob:<36} {[(w['t'], w['box'][0], w['box'][2]) for w in ws] or 'NO WORDS'} {err[-120:] if err else ''}")
            out, _ = tess(png, ['-c', 'hocr_char_boxes=1'], 'hocr')
            cinfo = re.findall(r"ocrx_cinfo' title='bbox (\d+) (\d+) (\d+) (\d+); x_conf [\d.]+'>([^<]*)<", out)
            near = [(c[4], int(c[0]), int(c[2])) for c in cinfo if first_px[0] - 40 <= int(c[0]) <= first_px[2] + 60 and y0 * S <= int(c[1]) <= y1 * S]
            print('      char boxes (hocr_char_boxes=1) around the first word:', near[:6])
            for crop_name, crop in (('digit crop', fitz.IRect(first_px[0] - 40, first_px[1] - 20, first_px[2] + 40, first_px[3] + 20)),):
                piece = fitz.Pixmap(pix.colorspace, crop, False)
                piece.copy(pix, crop)
                piece.set_origin(0, 0)
                cp = temp / 'crop.png'
                render.save_preview(piece, cp)
                for psm in ('7', '8', '10'):
                    out, _ = tess(cp, ['--psm', psm, '--dpi', '200'])
                    print(f"      {crop_name} psm {psm}: crop origin x {crop.x0}: {[(w['t'], w['box'][0] + crop.x0, w['box'][2] + crop.x0) for w in tsv_words(out)]}")

            # S3: how hmu.ocr turns these words into rows (the 'Địa chỉ:' label must stay in the row of its value)
            item = {'page': page, 'key': f'{page}_0_0', 'x': 0, 'y': 0, 'path': str(png)}
            raw = tesseract.run_batch([item], temp, 0, 120, lambda p: None)[item['key']]
            pw, ph = 595, 842
            rows = ocr._group_words_into_visual_lines(raw, pw / pix.width, ph / pix.height)
            print('  S3 rows of the address band (text, yc pt, h pt):')
            for row in rows:
                if any(y0 <= w['yc'] <= y1 for w in row):
                    print(f"      {len(row):>2} words: {' '.join(w['text'] for w in row)[:90]!r}  yc {[round(w['yc'], 2) for w in row][:3]}..{[round(w['yc'], 2) for w in row][-2:]}")
            drift = [w for row in rows for w in row if y0 <= w['yc'] <= y1]
            if drift:
                print(f"      yc range of the band words: {min(w['yc'] for w in drift):.2f} .. {max(w['yc'] for w in drift):.2f}; first word h {drift[0]['h']:.2f} (row tolerance = max(5.5, 0.55 h))")


main()
