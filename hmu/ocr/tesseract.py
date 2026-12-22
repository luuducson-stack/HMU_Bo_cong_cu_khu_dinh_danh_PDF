"""Tesseract OCR backend (NixOS/Linux): reads page tiles with `tesseract <tile> stdout -l vie+eng tsv`.

Same contract as hmu.ocr.windows: `run_batch(items, work_dir, index, timeout, on_page_done)` returns the words of every tile
by key, in pixels of the tile. Every tesseract process lives for one tile and is bounded by the batch deadline: a worker that
dies does not leave a long-running OCR behind. Standard library only.
"""

import functools
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

LANGUAGES = 'vie+eng'
_COLUMNS = ('level', 'left', 'top', 'width', 'height', 'conf', 'text')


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
                        'x': float(row[col['left']]),
                        'y': float(row[col['top']]),
                        'w': float(row[col['width']]),
                        'h': float(row[col['height']]),
                    }
                )
        return words
    except ValueError:  # a missing column or a number that is not one: never read it as "no words"
        raise RuntimeError('Tesseract returned unreadable output') from None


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
        result[item['key']] = _words(out.stdout)
        on_page_done(item['page'])
    return result
