"""Render PDF pages to lossless PNG previews, in parallel for scanned pages."""

import zlib
import struct
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import fitz


def save_preview(pix, path):
    """Write lossless RGB PNG with fast deflate for OCR and private previews."""
    if pix.n != 3 or pix.alpha:
        raise ValueError('Preview requires opaque RGB')
    row = pix.width * 3
    rows = bytearray((row + 1) * pix.height)
    samples = pix.samples_mv
    for y in range(pix.height):
        start = y * (row + 1) + 1
        rows[start : start + row] = samples[y * pix.stride : y * pix.stride + row]

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    header = struct.pack('>IIBBBBB', pix.width, pix.height, 8, 2, 0, 0, 0)
    Path(path).write_bytes(
        b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(rows, 1)) + chunk(b'IEND', b'')
    )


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
