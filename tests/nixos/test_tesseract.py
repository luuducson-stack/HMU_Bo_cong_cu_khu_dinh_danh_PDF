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
    {'t': 'Nguyễn', 'line': '1_0_0/1.1.1', 'x': 10.0, 'y': 20.0, 'w': 100.0, 'h': 30.0},
    {'t': 'Văn', 'line': '1_0_0/1.1.1', 'x': 120.0, 'y': 20.5, 'w': 60.0, 'h': 30.0},
    {'t': 'Ân', 'line': '1_0_0/1.1.1', 'x': 190.0, 'y': 20.0, 'w': 50.0, 'h': 30.0},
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


def tile_png(path, ink, size=(300, 80)):
    """A white grey-scale tile with black rectangles `ink` (x0, y0, x1, y1) on it."""
    pix = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, *size), False)
    pix.set_rect(pix.irect, (255,))
    for rect in ink:
        pix.set_rect(fitz.IRect(*rect), (0,))
    pix.save(path)


def word(text, x, y, w, h, line='1_0_0/1.1.1'):
    return {'t': text, 'line': line, 'x': float(x), 'y': float(y), 'w': float(w), 'h': float(h)}


class WidenToInkTests(unittest.TestCase):
    """Tesseract's box of a one-character word is a slice of the glyph: it has to grow to the ink (measured: a 14 px '7' came
    back 7 px wide). Longer words are exact and are not touched."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'tile.png'

    def widened(self, words, ink, **kwargs):
        tile_png(self.path, ink, **kwargs)
        tesseract._widen_to_ink(words, self.path)
        return [(w['x'], w['x'] + w['w']) for w in words]

    def test_a_clipped_digit_grows_to_both_ends_of_its_ink(self):
        # the glyph is at x 100..114, the box only covers its right half (and a slice past it on the left is blank)
        for box in [(107, 20, 114, 41), (100, 20, 107, 41), (104, 20, 110, 41)]:
            with self.subTest(box=box):
                words = [word('7', box[0], box[1], box[2] - box[0], 21)]
                self.assertEqual(self.widened(words, [(100, 22, 114, 40)]), [(100.0, 114.0)])
                self.assertEqual((words[0]['y'], words[0]['h']), (20.0, 21.0))  # only sideways

    def test_the_next_word_is_not_reached_over_a_space(self):
        words = [word('2', 107, 20, 7, 21)]
        self.assertEqual(self.widened(words, [(100, 22, 114, 40), (122, 22, 140, 40)]), [(100.0, 114.0)])

    def test_it_never_goes_further_than_one_box_height(self):
        words = [word('-', 150, 30, 6, 6)]  # a dash inside a long rule: the rule is 100 px, the reach 6 px
        self.assertEqual(self.widened(words, [(100, 32, 200, 34)]), [(144.0, 162.0)])

    def test_a_one_pixel_gap_inside_a_glyph_is_bridged(self):
        words = [word('%', 110, 20, 6, 21)]
        self.assertEqual(self.widened(words, [(100, 22, 108, 40), (109, 22, 116, 40)]), [(100.0, 116.0)])

    def test_words_of_two_characters_and_more_are_left_alone_without_reading_the_tile(self):
        words = [word('Số', 107, 20, 7, 21), word('132', 50, 20, 9, 21)]
        before = [dict(w) for w in words]
        tesseract._widen_to_ink(words, Path(self.temp.name) / 'missing.png')
        self.assertEqual(words, before)

    def test_a_tile_it_cannot_read_or_without_clear_ink_keeps_the_boxes(self):
        words = [word('7', 107, 20, 7, 21)]
        before = [dict(w) for w in words]
        tesseract._widen_to_ink(words, Path(self.temp.name) / 'missing.png')
        self.assertEqual(words, before)
        self.path.write_bytes(b'not a png')
        tesseract._widen_to_ink(words, self.path)
        self.assertEqual(words, before)
        tile_png(self.path, [])  # blank
        tesseract._widen_to_ink(words, self.path)
        self.assertEqual(words, before)

    def test_a_colour_tile_with_the_word_at_the_edge_works(self):
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 40), False)
        pix.set_rect(pix.irect, (255, 255, 255))
        pix.set_rect(fitz.IRect(0, 5, 10, 35), (0, 0, 0))
        pix.save(self.path)
        words = [word('1', 4, 5, 6, 30)]
        tesseract._widen_to_ink(words, self.path)
        self.assertEqual((words[0]['x'], words[0]['w']), (0.0, 10.0))

    def test_run_batch_widens_and_names_the_line_of_every_word(self):
        tile_png(self.path, [(100, 22, 114, 40)])
        tsv = '\n'.join([HEADER, row(5, 107, 20, 7, 21, 93, '7'), row(5, 130, 20, 50, 21, 93, 'Phạm'), ''])
        batch = [{'page': 1, 'key': '1_0_0', 'x': 0, 'y': 0, 'path': str(self.path)}]
        got = run_batch(FakeTesseract(tsv=tsv), batch)['1_0_0']
        self.assertEqual([(w['t'], w['x'], w['w']) for w in got], [('7', 100.0, 14.0), ('Phạm', 130.0, 50.0)])
        self.assertEqual({w['line'] for w in got}, {'1_0_0/1.1.1'})


class RowGroupingTests(unittest.TestCase):
    """hmu.ocr puts words in rows by their vertical centre; a tilted line must not lose its first word to a second row."""

    @staticmethod
    def tilted_line(line):
        # 17 words 25 pt apart that fall 0.7 pt each: the far left one ('Địa') is 6 pt from the mean of the others
        return [
            {'t': f'w{i}', 'x': 36.0 + 25 * i, 'y': 201.0 - 0.7 * i, 'w': 20.0, 'h': 9.0, **({'line': line} if line else {})}
            for i in range(17)
        ]

    def test_without_line_ids_the_tilt_splits_the_row_as_before(self):
        self.assertGreater(len(ocr._group_words_into_visual_lines(self.tilted_line(None), 1.0, 1.0)), 1)

    def test_words_of_one_tesseract_line_stay_in_one_row(self):
        rows = ocr._group_words_into_visual_lines(self.tilted_line('1_0_0/3.3.1'), 1.0, 1.0)
        self.assertEqual([len(r) for r in rows], [17])
        self.assertEqual(rows[0][0]['text'], 'w0')

    def test_two_lines_that_share_a_height_still_make_one_row(self):
        words = [
            {'t': 'a', 'x': 10.0, 'y': 50.0, 'w': 20.0, 'h': 9.0, 'line': 't/1.1.1'},
            {'t': 'b', 'x': 300.0, 'y': 51.0, 'w': 20.0, 'h': 9.0, 'line': 't/2.1.1'},
        ]
        self.assertEqual([len(r) for r in ocr._group_words_into_visual_lines(words, 1.0, 1.0)], [2])

    def test_two_lines_far_apart_stay_two_rows_even_with_the_same_id_text_in_other_tiles(self):
        words = [
            {'t': 'a', 'x': 10.0, 'y': 50.0, 'w': 20.0, 'h': 9.0, 'line': 't/1.1.1'},
            {'t': 'b', 'x': 10.0, 'y': 90.0, 'w': 20.0, 'h': 9.0, 'line': 't/1.1.2'},
        ]
        self.assertEqual([len(r) for r in ocr._group_words_into_visual_lines(words, 1.0, 1.0)], [1, 1])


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
