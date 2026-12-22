"""Tesseract OCR backend (NixOS/Linux): reads page tiles with `tesseract <tile> stdout -l vie+eng tsv`.

Same contract as hmu.ocr.windows: `run_batch(items, work_dir, index, timeout, on_page_done)` returns the words of every tile
by key, in pixels of the tile. Every tesseract process lives for one tile and is bounded by the batch deadline: a worker that
dies does not leave a long-running OCR behind. Besides the standard library it uses PyMuPDF, to read the tile's pixels.

Two things Tesseract does that the pipeline cannot take as they are (measured on the synthetic scan corpus, tesseract 5.5.5):
- the box of a ONE-character word covers only a slice of the glyph (a 14 px wide '7' comes back 7 px wide, its left half
  missing), where every longer word ends at the ink. `_widen_to_ink` grows those boxes over the ink that touches them;
- the words say which Tesseract line they sit on (`line`), because on a tilted page the far end of a long line is more than
  hmu.ocr's row tolerance away from the rest and the row would split ('Địa' apart from 'chỉ: Số 132 ...').
"""

import functools
import math
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import fitz

LANGUAGES = 'vie+eng'
_COLUMNS = ('level', 'block_num', 'par_num', 'line_num', 'left', 'top', 'width', 'height', 'conf', 'text')


def _run(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ['tesseract', *args],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout,
            check=False,
            # several workers OCR in parallel: Tesseract's own threads would oversubscribe the CPU
            env={**os.environ, 'OMP_THREAD_LIMIT': '1'},
        )
    except FileNotFoundError:
        raise RuntimeError('Tesseract OCR is not installed') from None


@functools.lru_cache(maxsize=1)
def _version() -> str:
    out = _run(['--version'], 15)
    out.check_returncode()
    return (out.stdout or out.stderr).splitlines()[0].split(None, 1)[1]  # 'tesseract 5.5.5' (4.x prints to stderr)


def recognizer_language() -> str:
    """Engine version and languages of the OCR; 'OCR_UNAVAILABLE' when Tesseract cannot say."""
    try:
        return f'tesseract {_version()} {LANGUAGES}'
    except (OSError, RuntimeError, subprocess.SubprocessError, IndexError):
        return 'OCR_UNAVAILABLE'


def _words(tsv: str) -> list[dict]:
    """Words of one tile from Tesseract's TSV: level 5, confidence >= 0, text not empty."""
    lines = tsv.split('\n')
    header = lines[0].rstrip('\r').split('\t')
    try:
        col = {name: header.index(name) for name in _COLUMNS}
        words = []
        for line in lines[1:]:
            row = line.rstrip('\r').split('\t', len(header) - 1)
            if len(row) < len(header) or row[col['level']] != '5':
                continue
            text = row[col['text']].strip()
            if text and float(row[col['conf']]) >= 0:
                words.append(
                    {
                        't': text,
                        'line': f"{row[col['block_num']]}.{row[col['par_num']]}.{row[col['line_num']]}",
                        'x': float(row[col['left']]),
                        'y': float(row[col['top']]),
                        'w': float(row[col['width']]),
                        'h': float(row[col['height']]),
                    }
                )
        return words
    except ValueError:  # a missing column or a number that is not one: never read it as "no words"
        raise RuntimeError('Tesseract returned unreadable output') from None


def _widen_to_ink(words: list[dict], path) -> None:
    """Grow the box of every one-character word sideways over the ink that touches it (in place).

    Stops at a gap of two blank columns, so it never reaches the next word, and at one box height on each side. Never
    raises: a tile it cannot read, or one without clear ink, keeps Tesseract's boxes.
    """
    singles = [w for w in words if len(w['t']) == 1]
    if not singles:
        return
    try:
        pix = fitz.Pixmap(str(path))
        if pix.alpha:
            pix = fitz.Pixmap(pix, 0)
        if pix.colorspace is not None and pix.colorspace.n != 1:
            pix = fitz.Pixmap(fitz.csGRAY, pix)
        gray, stride = pix.samples, pix.stride
    except (RuntimeError, OSError, ValueError, fitz.mupdf.FzErrorBase):
        return
    for word in singles:
        x0, x1 = int(word['x']), math.ceil(word['x'] + word['w'])
        y0, y1 = max(0, int(word['y'])), min(pix.height, math.ceil(word['y'] + word['h']))
        reach = y1 - y0  # a glyph is no wider than it is tall
        start, end = max(0, x0 - reach), min(pix.width, x1 + reach)
        rows = [gray[y * stride + start : y * stride + end] for y in range(y0, y1)]
        if not rows or not rows[0]:
            continue
        darkest = [min(column) for column in zip(*rows)]
        low, paper = min(darkest), max(map(max, rows))
        if paper - low < 64:  # no clear ink here
            continue
        ink = [value < (low + paper) / 2 for value in darkest]
        left, right = x0 - start, x1 - start
        while left > 0 and any(ink[max(0, left - 2) : left]):
            left -= 1
        while right < len(ink) and any(ink[right : right + 2]):
            right += 1
        word['x'], word['w'] = float(start + left), float(right - left)


def run_batch(
    items: list[dict], work_dir: Path, index: int, timeout: float, on_page_done: Callable[[int], None]
) -> dict[str, list[dict]]:
    """OCR one batch of tiles (`{'page', 'key', 'x', 'y', 'path'}`), one tesseract process per tile; words by tile key.

    `timeout` bounds the whole batch. `on_page_done(page)` runs for each tile as soon as it is read. `work_dir` and `index`
    are unused: Tesseract needs no files besides the tiles (they stay in the signature to match the Windows backend).
    """
    deadline = time.monotonic() + timeout

    def run(args):
        try:
            left = deadline - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired(args, timeout)
            return _run(args, left)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f'OCR batch exceeded {timeout}s') from None

    langs = run(['--list-langs'])
    if langs.returncode or 'vie' not in {line.strip() for line in langs.stdout.splitlines()[1:]}:
        raise RuntimeError('Tesseract has no Vietnamese language data (vie)')
    result = {}
    for item in items:
        out = run([str(item['path']), 'stdout', '-l', LANGUAGES, 'tsv'])
        if out.returncode:
            raise RuntimeError(f'OCR Tesseract failed (exit {out.returncode}): {out.stderr.strip()[-500:]}')
        words = _words(out.stdout)
        for word in words:
            word['line'] = f"{item['key']}/{word['line']}"  # unique across the tiles of a page
        _widen_to_ink(words, item['path'])
        result[item['key']] = words
        on_page_done(item['page'])
    return result
