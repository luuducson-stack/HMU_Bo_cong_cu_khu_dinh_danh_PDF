"""benchmarks/kiem_tra_nixos.py, the helper of kiem_tra_nixos.sh: it must print numbers only, and count right."""

import ast
import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from benchmarks import compare_outputs, kiem_tra_nixos, parity
from benchmarks.benchmark_workflow import build_pdf
from tests.nixos.test_extension_case import posix_rglob  # Path.rglob the way Linux does it

ROOT = Path(__file__).resolve().parents[2]
LINE = re.compile(r'^(DAT|KHONG DAT|DEM)\|[^|\n]+$')


def run(function, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        function(*args)
    return out.getvalue(), err.getvalue()


class PrintGuardTests(unittest.TestCase):
    def test_every_print_goes_through_the_one_function(self):
        tree = ast.parse((ROOT / 'benchmarks' / 'kiem_tra_nixos.py').read_text(encoding='utf8'))
        for function in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            for call in [c for c in ast.walk(function) if isinstance(c, ast.Call)]:
                name = ast.unparse(call.func)
                if name == 'print' or name.endswith('.write'):
                    self.assertEqual(function.name, '_in', f'{name} outside _in (line {call.lineno})')

    def test_expected_versions_are_the_pins_of_requirements(self):
        pins = dict(re.findall(r'^(\w+)==(\S+)', (ROOT / 'requirements.txt').read_text(encoding='utf8'), re.MULTILINE))
        self.assertEqual(pins['pymupdf'], kiem_tra_nixos.EXPECTED['pymupdf'])
        self.assertEqual(pins['pypdf'], kiem_tra_nixos.EXPECTED['pypdf'])


class FolderTests(unittest.TestCase):
    def test_a_folder_of_pdfs_gives_numbers_and_no_name(self):
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as scratch:
            folder = Path(work) / '123456_NGUYEN VAN AN' / 'Phieu_rieng_tu'
            folder.mkdir(parents=True)
            build_pdf(folder / 'benh_an_ten_rieng.pdf', 2, 'native')
            (folder / 'hong_ten_rieng.pdf').write_bytes(b'this is not a pdf')
            with patch('tempfile.tempdir', scratch):
                out, err = run(kiem_tra_nixos.thu_muc, work)
            self.assertEqual(list(Path(scratch).iterdir()), [], 'the temp folder is deleted at the end')
        self.assertEqual(err, '')
        lines = out.splitlines()
        self.assertTrue(all(LINE.match(line) for line in lines), out)
        for secret in ('rieng', 'NGUYEN', '123456', 'Phieu', work, scratch, '.pdf'):
            self.assertNotIn(secret, out)
        self.assertIn('KHONG DAT|Đã xử lý 1 / 2 file; 1 file lỗi (', out)
        self.assertIn('DEM|Trang: 2, trong đó scan 0, cần OCR 0', lines)
        self.assertTrue(any(line.startswith('DEM|Vùng đề xuất PATIENT_NAME: ') for line in lines), out)

    def test_pdfs_are_found_whatever_the_case_of_the_extension_and_only_counted(self):
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as scratch:
            folder = Path(work) / '123456_NGUYEN VAN AN'
            folder.mkdir()
            for name in ('ten_rieng_a.pdf', 'ten_rieng_b.PDF', 'ten_rieng_c.Pdf'):
                build_pdf(folder / name, 1, 'native')
            with patch('tempfile.tempdir', scratch), patch.object(Path, 'rglob', posix_rglob):
                out, err = run(kiem_tra_nixos.thu_muc, work)
        self.assertEqual(err, '')
        self.assertIn('DAT|Đã xử lý 3 / 3 file', out)
        self.assertIn('DEM|File có đuôi không viết thường hoàn toàn (như .PDF): 2 / 3', out.splitlines())
        for secret in ('rieng', 'NGUYEN', '123456', work, '.pdf', 'Pdf)'):
            self.assertNotIn(secret, out)

    def test_the_comparison_with_windows_reads_an_upper_case_extension_too(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / 'in' / '123456_NGUYEN VAN AN'
            folder.mkdir(parents=True)
            build_pdf(folder / 'phieu.PDF', 1, 'native')
            jsonl = Path(work) / 'compare.jsonl'
            argv = ['compare_outputs.py', str(Path(work) / 'in'), str(jsonl), f'WINDOWS={Path(work) / "out"}']
            with patch.object(sys, 'argv', argv), patch.object(Path, 'rglob', posix_rglob):
                run(compare_outputs.main)
            records = [json.loads(line) for line in jsonl.read_text(encoding='utf8').splitlines()]
        self.assertEqual([r['rel'] for r in records], [str(Path('123456_NGUYEN VAN AN') / 'phieu.PDF')])

    def test_an_error_message_with_a_file_name_is_never_printed(self):
        with tempfile.TemporaryDirectory() as work:
            build_pdf(Path(work) / 'ten_rieng_tu.pdf', 1, 'native')
            with patch('hmu.batch.worker.process_job', side_effect=OSError(f'cannot read {work}/ten_rieng_tu.pdf')):
                out, err = run(kiem_tra_nixos.thu_muc, work)
        self.assertTrue(out.startswith('KHONG DAT|Đã xử lý 0 / 1 file; 1 file lỗi (OSError x1)\n'), out)
        self.assertNotIn('rieng_tu', out + err)

    def test_an_empty_folder_is_reported_not_crashed(self):
        with tempfile.TemporaryDirectory() as work:
            out, _ = run(kiem_tra_nixos.thu_muc, work)
        self.assertEqual(out, 'KHONG DAT|Thư mục hồ sơ không có file PDF nào\n')


class ComparisonTests(unittest.TestCase):
    @staticmethod
    def record(words, scan=None, missing=()):
        page = {'n': 1, 'words': len(words), 'w': [[f'w{i}', tag, 0, 0, state] for i, (tag, state) in enumerate(words)]}
        if scan:
            page['scan_changed'] = scan
        return {'i': 0, 'rel': 'x', 'missing': list(missing), 'pages': [page]}

    def count(self, *records):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'compare.jsonl'
            path.write_text('\n'.join(json.dumps(r) for r in records), encoding='utf8')
            out, _ = run(kiem_tra_nixos._print_comparison, path)
        return out.splitlines()

    def test_a_name_shown_by_nixos_and_masked_by_windows_fails(self):
        shown_masked = {'NIXOS': 'shown', 'WINDOWS': 'masked'}
        both_masked = {'NIXOS': 'masked', 'WINDOWS': 'masked'}
        nixos_masks_more = {'NIXOS': 'masked', 'WINDOWS': 'shown'}
        lines = self.count(
            self.record(
                [('NAME', both_masked), ('NAME', shown_masked), ('OTHER', nixos_masks_more), ('PHONE', {'NIXOS': None})]
            )
        )
        self.assertIn('KHONG DAT|Tên, SĐT, BHYT: NixOS lộ thêm 1 từ so với Windows (cần 0)', lines)
        self.assertIn('DEM|Từ loại NAME: 2 từ; còn hiện: NixOS 1, Windows 0; NixOS lộ thêm 1, che thêm 0', lines)
        self.assertIn('DEM|Từ loại OTHER: 1 từ; còn hiện: NixOS 0, Windows 1; NixOS lộ thêm 0, che thêm 1', lines)
        self.assertFalse(
            any('PHONE' in line and line.startswith('DEM|Từ loại') for line in lines), 'no word judged by both'
        )

    def test_no_extra_leak_passes_and_scan_pages_are_counted_by_masked_share(self):
        lines = self.count(
            self.record([('NAME', {'NIXOS': 'masked', 'WINDOWS': 'masked'})], scan={'NIXOS': 0.10, 'WINDOWS': 0.10}),
            self.record([], scan={'NIXOS': 0.05, 'WINDOWS': 0.10}, missing=['WINDOWS']),
            self.record([], scan={'NIXOS': 0.20, 'WINDOWS': 0.10}),
        )
        self.assertIn('DAT|Tên, SĐT, BHYT: NixOS lộ thêm 0 từ so với Windows (cần 0)', lines)
        self.assertIn('DEM|So với Windows: 3 file, 1 file thiếu bản Windows hoặc bản NixOS', lines)
        self.assertTrue(
            any(
                '3 trang so được; diện tích che: NixOS ít hơn Windows 1, nhiều hơn 1, như nhau 1' in line
                for line in lines
            )
        )


class ParityCountTests(unittest.TestCase):
    def test_only_text_cases_are_counted_and_each_differing_case_once(self):
        def entry(raster):
            return {'pages': [], 'raster_sha256': [raster], 'audit_sha256': 'a'}

        keys = [
            'native10/input.pdf',
            'vector20/input.pdf',
            'case50/doc_000.pdf',
            'case50/doc_001.pdf',
            'watermark10/input.pdf',
        ]
        windows = {key: entry('same') for key in keys} | {'scan50/input.pdf': entry('only the scan case')}

        def fake_snapshot(out, source_dir=None):
            here = {key: entry('same') for key in keys}
            here['case50/doc_000.pdf'] = entry('other')
            here['case50/doc_001.pdf'] = entry('other')
            here['vector20/input.pdf'] = entry('other')
            Path(out).write_text(json.dumps(here), encoding='utf8')

        with tempfile.TemporaryDirectory() as temp:
            baseline = Path(temp) / 'windows_parity.json'
            baseline.write_text(json.dumps(windows), encoding='utf8')
            with patch.object(parity, 'snapshot', fake_snapshot):
                out, _ = run(kiem_tra_nixos.parity_chu, baseline)
        self.assertEqual(out, 'KHONG DAT|Trang chữ: 2 bộ giống Windows, 2 bộ khác (4 bộ, 3 chỗ lệch)\n')
        self.assertEqual(len(parity.CASES), 7, 'parity.CASES is put back')


if __name__ == '__main__':
    unittest.main()
