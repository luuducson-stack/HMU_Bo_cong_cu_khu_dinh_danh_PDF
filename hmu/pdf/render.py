"""Render PDF pages to lossless PNG previews, in parallel for scanned pages."""

import zlib
import struct
from collections import deque
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path

import fitz


def _png_rows(pix):
    """The pixels as PNG scanlines: a 0 byte (no filter) in front of each row."""
    row = pix.width * 3
    height, stride = pix.height, pix.stride  # each is a call into MuPDF: not once per row
    rows = bytearray((row + 1) * height)
    samples = pix.samples_mv
    for y in range(height):
        start = y * (row + 1) + 1
        rows[start : start + row] = samples[y * stride : y * stride + row]
    return rows


def _write_png(width, height, rows, path):
    """Write lossless RGB PNG with fast deflate."""

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    header = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    Path(path).write_bytes(
        b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(rows, 1)) + chunk(b'IEND', b'')
    )


def _check_rgb(pix):
    if pix.n != 3 or pix.alpha:
        raise ValueError('Preview requires opaque RGB')


def save_preview(pix, path):
    """Write lossless RGB PNG with fast deflate for OCR and private previews."""
    _check_rgb(pix)
    _write_png(pix.width, pix.height, _png_rows(pix), path)


class PreviewWriter:
    """Write preview PNGs while the caller goes on with the next page.

    The caller copies the pixels into scanlines (so no MuPDF object reaches a worker); deflate and the file write run
    on worker threads and release the GIL, so they overlap the caller's Python. At most `pending` pages wait in memory.
    Leave it as a context manager: that waits for every file, and a failed write is raised then (or by the `save`
    that waits for it), unless the caller is already leaving with an error of its own.
    """

    def __init__(self, workers=3, pending=6):
        self._pool = ThreadPoolExecutor(workers, thread_name_prefix='hmu-preview')
        self._futures = deque()
        self._pending = pending

    def save(self, pix, path):
        _check_rgb(pix)
        while len(self._futures) >= self._pending:
            self._futures.popleft().result()
        self._futures.append(self._pool.submit(_write_png, pix.width, pix.height, _png_rows(pix), path))

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self._pool.shutdown(wait=True)
        if exc_type is None:
            for future in self._futures:
                future.result()


def _render_page_batch(pdf_path, page_numbers, dpi, output_dir, progress_cb=None):
    records = []
    with fitz.open(pdf_path) as doc:
        for i, pn in enumerate(page_numbers, 1):
            pix = doc[pn - 1].get_pixmap(dpi=dpi, alpha=False)
            path = Path(output_dir) / f'{pn}.png'
            save_preview(pix, path)
            records.append(dict(page=pn, width=pix.width, height=pix.height, path=str(path)))
            if progress_cb and (i == 1 or i % 15 == 0 or i == len(page_numbers)):
                progress_cb(i, len(page_numbers))
    return records


def _render_scan_pages(pdf_path, page_numbers, dpi, output_dir, progress_cb=None, *, max_workers=None):
    if max_workers is not None and (type(max_workers) is not int or not 1 <= max_workers <= 2):
        raise ValueError('Render workers must be 1 or 2')
    workers = max_workers or (2 if len(page_numbers) >= 64 else 1)
    if workers == 1:
        return _render_page_batch(pdf_path, page_numbers, dpi, output_dir, progress_cb)
    # Each process owns its Document; MuPDF objects must never cross threads/processes.
    records = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(_render_page_batch, str(pdf_path), page_numbers[i::workers], dpi, str(output_dir))
            for i in range(workers)
        ]
        for future in as_completed(futures):
            records.extend(future.result())
            if progress_cb:
                progress_cb(len(records), len(page_numbers))
    if sorted(r['page'] for r in records) != sorted(page_numbers):
        raise RuntimeError('Incomplete rendered page map')
    return sorted(records, key=lambda r: r['page'])
