"""Tesseract OCR backend (hmu/ocr/tesseract.py): TSV parsing, the deadline and the errors run on fake processes everywhere;
the real engine reads a rendered page on Linux when tesseract is installed."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz

from hmu import errors, ocr
from hmu.ocr import tesseract, windows

HEADER = 'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext'
LANGS = 'List of available languages in "/usr/share/tessdata/" (2):\neng\nvie\n'
VERSION = 'tesseract 5.5.5\n leptonica-1.87.0\n  libpng 1.6.43\n'


def row(level, left, top, width, height, conf, text):
    return f'{level}\t1\t1\t1\t1\t1\t{left}\t{top}\t{width}\t{height}\t{conf}\t{text}'


TSV = '\n'.join(
    [
        HEADER,
        row(1, 0, 0, 800, 200, -1, ''),
        row(2, 0, 0, 800, 200, -1, ''),
        row(3, 0, 0, 800, 200, -1, ''),
        row(4, 10, 20, 230, 30, -1, ''),
        row(5, 10, 20, 100, 30, 96.401772, 'Nguyễn'),
        row(5, 120, 20.5, 60, 30, 95, 'Văn'),
        row(5, 190, 20, 50, 30, 0, 'Ân'),
        row(5, 300, 20, 40, 30, -1, 'noise'),
        row(5, 350, 20, 40, 30, 90, ''),
        row(5, 400, 20, 40, 30, 90, '  '),
        '',
    ]
)
WORDS = [
    {'t': 'Nguyễn', 'x': 10.0, 'y': 20.0, 'w': 100.0, 'h': 30.0},
    {'t': 'Văn', 'x': 120.0, 'y': 20.5, 'w': 60.0, 'h': 30.0},
    {'t': 'Ân', 'x': 190.0, 'y': 20.0, 'w': 50.0, 'h': 30.0},
]


def items(*pages):
    return [{'page': p, 'key': f'{p}_0_{i}', 'x': 0, 'y': i, 'path': f'/tmp/p{p}_{i}.png'} for i, p in enumerate(pages)]


class FakeTesseract:
    """Stands for subprocess.run: answers --list-langs and --version, returns `tsv` for a tile; keeps every call."""

    def __init__(self, tsv=TSV, langs=LANGS, returncode=0, stderr='', after_tile=None):
        self.tsv, self.langs, self.returncode, self.stderr, self.after_tile = tsv, langs, returncode, stderr, after_tile
        self.calls = []

    def __call__(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))
        if cmd[1:] == ['--list-langs']:
            return subprocess.CompletedProcess(cmd, 0, self.langs, '')
        if cmd[1:] == ['--version']:
            return subprocess.CompletedProcess(cmd, 0, VERSION, '')
        if self.after_tile:
            self.after_tile()
        return subprocess.CompletedProcess(cmd, self.returncode, self.tsv, self.stderr)

    @property
    def tiles(self):
        return [c for c in self.calls if c[0][1] not in ('--list-langs', '--version')]


def patched(fake):
    return patch.object(tesseract.subprocess, 'run', side_effect=fake)


def run_batch(fake, batch=None, timeout=60, on_page_done=lambda page: None):
    with patched(fake):
        return tesseract.run_batch(items(1) if batch is None else batch, Path('.'), 0, timeout, on_page_done)


class TesseractBatchTests(unittest.TestCase):
    def test_only_confident_words_come_back_with_float_boxes(self):
        words = run_batch(FakeTesseract())['1_0_0']
        self.assertEqual(words, WORDS)
        self.assertTrue(all(type(w[k]) is float for w in words for k in 'xywh'))

    def test_command_line_and_environment(self):
        fake = FakeTesseract()
        run_batch(fake, timeout=60)
        [(cmd, kwargs)] = fake.tiles
        self.assertEqual(cmd, ['tesseract', '/tmp/p1_0.png', 'stdout', '-l', 'vie+eng', 'tsv'])
        self.assertEqual(kwargs['env']['OMP_THREAD_LIMIT'], '1')
        self.assertEqual(kwargs['encoding'], 'utf-8')
        self.assertTrue(0 < kwargs['timeout'] <= 60)

    def test_on_page_done_runs_once_per_tile_in_order_as_each_tile_finishes(self):
        fake, seen = FakeTesseract(), []
        run_batch(fake, items(3, 1, 3, 2), on_page_done=lambda page: seen.append((page, len(fake.tiles))))
        self.assertEqual(seen, [(3, 1), (1, 2), (3, 3), (2, 4)])

    def test_result_keys_are_exactly_the_item_keys(self):
        batch = items(1, 1, 2)
        self.assertEqual(set(run_batch(FakeTesseract(), batch)), {item['key'] for item in batch})
        self.assertEqual(run_batch(FakeTesseract(), []), {})

    def test_tile_without_words_is_an_empty_list(self):
        self.assertEqual(run_batch(FakeTesseract(tsv=HEADER + '\n' + row(1, 0, 0, 9, 9, -1, '') + '\n')), {'1_0_0': []})

    def test_missing_binary_says_so_in_english_and_vietnamese(self):
        with self.assertRaises(RuntimeError) as caught:
            run_batch(FileNotFoundError('tesseract'))
        self.assertEqual(str(caught.exception), 'Tesseract OCR is not installed')
        message = errors.vi_message(str(caught.exception))
        self.assertIn('Chưa cài Tesseract', message)
        self.assertNotIn('Lỗi hệ thống', message)

    def test_missing_vietnamese_data_stops_before_any_tile(self):
        fake = FakeTesseract(langs='List of available languages in "/x" (1):\neng\n')
        with self.assertRaises(RuntimeError) as caught:
            run_batch(fake)
        self.assertEqual(str(caught.exception), 'Tesseract has no Vietnamese language data (vie)')
        self.assertEqual(fake.tiles, [])
        self.assertIn('dữ liệu tiếng Việt', errors.vi_message(str(caught.exception)))

    def test_failed_process_reports_the_exit_code_and_stderr_tail(self):
        fake = FakeTesseract(returncode=1, stderr='Error opening data file\n' + 'x' * 600 + 'the end\n')
        with self.assertRaises(RuntimeError) as caught:
            run_batch(fake, items(1, 2))
        text = str(caught.exception)
        self.assertTrue(text.startswith('OCR Tesseract failed (exit 1): '))
        self.assertTrue(text.endswith('the end'))
        self.assertNotIn('Error opening', text)
        self.assertEqual(len(fake.tiles), 1)
        self.assertTrue(errors.vi_message(text).startswith('OCR bằng Tesseract thất bại (mã 1): '))

    def test_output_that_is_not_tsv_is_an_error_not_an_empty_page(self):
        for tsv in ('', 'garbage\n', HEADER + '\n' + row(5, 'left', 1, 2, 3, 90, 'word') + '\n'):
            with self.subTest(tsv=tsv), self.assertRaises(RuntimeError) as caught:
                run_batch(FakeTesseract(tsv=tsv))
            self.assertEqual(str(caught.exception), 'Tesseract returned unreadable output')
        self.assertIn('Tesseract', errors.vi_message('Tesseract returned unreadable output'))

    def test_exceeded_timeout_has_the_windows_message(self):
        with self.assertRaisesRegex(RuntimeError, r'^OCR batch exceeded 5s$'):
            run_batch(subprocess.TimeoutExpired('tesseract', 5), timeout=5)
        with self.assertRaisesRegex(RuntimeError, r'^OCR batch exceeded 0s$'):
            run_batch(FakeTesseract(), timeout=0)
        self.assertIn('OCR quá thời gian', errors.vi_message('OCR batch exceeded 5s'))

    def test_the_timeout_is_one_deadline_for_the_whole_batch(self):
        clock = [100.0]
        fake = FakeTesseract(after_tile=lambda: clock.__setitem__(0, clock[0] + 4))  # every tile takes 4 s
        with (
            patch.object(tesseract.time, 'monotonic', side_effect=lambda: clock[0]),
            self.assertRaisesRegex(RuntimeError, r'^OCR batch exceeded 10s$'),
        ):
            run_batch(fake, items(1, 2, 3, 4), timeout=10)
        self.assertEqual([round(kwargs['timeout']) for _, kwargs in fake.tiles], [10, 6, 2])


class TesseractLanguageTests(unittest.TestCase):
    def setUp(self):
        tesseract._version.cache_clear()
        self.addCleanup(tesseract._version.cache_clear)

    def test_language_is_the_version_and_the_languages_and_is_cached(self):
        fake = FakeTesseract()
        with patched(fake):
            self.assertEqual(tesseract.recognizer_language(), 'tesseract 5.5.5 vie+eng')
            self.assertEqual(tesseract.recognizer_language(), 'tesseract 5.5.5 vie+eng')
        self.assertEqual(len(fake.calls), 1)

    def test_language_never_raises_and_is_not_remembered_when_it_failed(self):
        with patch.object(tesseract.subprocess, 'run', side_effect=FileNotFoundError('tesseract')):
            self.assertEqual(tesseract.recognizer_language(), 'OCR_UNAVAILABLE')
        with patch.object(tesseract.subprocess, 'run', side_effect=subprocess.TimeoutExpired('tesseract', 15)):
            self.assertEqual(tesseract.recognizer_language(), 'OCR_UNAVAILABLE')
        with patched(FakeTesseract()):
            self.assertEqual(tesseract.recognizer_language(), 'tesseract 5.5.5 vie+eng')


class BackendChoiceTests(unittest.TestCase):
    def test_backend_follows_the_operating_system(self):
        self.assertIs(ocr.backend, windows if os.name == 'nt' else tesseract)

    def test_pages_go_through_the_backend_that_is_patched(self):
        with tempfile.TemporaryDirectory() as td:
            pdf = Path(td) / 'blank.pdf'
            with fitz.open() as doc:
                doc.new_page(width=300, height=200)
                doc.save(pdf)
            seen = []

            def fake(batch, work_dir, index, timeout, on_page_done):
                seen.append(batch)
                for item in batch:
                    on_page_done(item['page'])
                return {item['key']: [{'t': 'Glucose', 'x': 10, 'y': 10, 'w': 80, 'h': 20}] for item in batch}

            with patch('hmu.ocr.backend.run_batch', side_effect=fake):
                text = ocr.ocr_pdf_pages(pdf, [1])[1][0]
        self.assertEqual(len(seen), 1)
        self.assertIn('Glucose', text)


LINUX_WITH_TESSERACT = sys.platform.startswith('linux') and shutil.which('tesseract')


@unittest.skipUnless(LINUX_WITH_TESSERACT, 'needs Linux with tesseract (vie, eng)')
class RealTesseractTests(unittest.TestCase):
    def test_scanned_page_is_read_through_ocr_pdf_pages(self):
        with tempfile.TemporaryDirectory() as td:
            pdf = Path(td) / 'scan.pdf'
            with fitz.open() as source:
                page = source.new_page(width=600, height=200)
                page.insert_htmlbox(  # built-in fonts that carry the Vietnamese letters
                    fitz.Rect(30, 30, 570, 170), '<p style="font-size:24pt">Họ tên: NGUYEN VAN AN<br>SĐT 0912345678</p>'
                )
                png = page.get_pixmap(dpi=200, alpha=False).tobytes('png')
            with fitz.open() as doc:  # the page as a picture only: no text layer left to read
                scan = doc.new_page(width=600, height=200)
                scan.insert_image(scan.rect, stream=png)
                doc.save(pdf)
            text, chars = ocr.ocr_pdf_pages(pdf, [1])[1]
        self.assertIn('NGUYEN VAN AN', text)
        self.assertIn('0912345678', text)
        self.assertTrue(chars)
        self.assertTrue(
            all(
                0 <= bbox[0] < bbox[2] <= 600 and 0 <= bbox[1] < bbox[3] <= 200
                for _, _, bbox, ch in chars
                if ch.strip()
            )
        )

    def test_version_and_languages_come_from_the_real_binary(self):
        tesseract._version.cache_clear()
        self.addCleanup(tesseract._version.cache_clear)
        self.assertRegex(tesseract.recognizer_language(), r'^tesseract \d+\.\d+\S* vie\+eng$')


if __name__ == '__main__':
    unittest.main()
