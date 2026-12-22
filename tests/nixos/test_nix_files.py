"""Checks for nix/pkgs.nix, shell.nix and mo_cong_cu.sh; the launcher runs against a fake nix-shell (Linux only)."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
PKGS_NIX = ROOT / 'nix' / 'pkgs.nix'
SHELL_NIX = ROOT / 'shell.nix'
LAUNCHER = ROOT / 'mo_cong_cu.sh'
KIEM_TRA = ROOT / 'kiem_tra_nixos.sh'
BASH = shutil.which('bash')  # absolute path: the missing-nix-shell test runs with an almost empty PATH

# `nix-shell --run CMD` -> run CMD with bash in the current environment (the test's PATH has a python shim).
FAKE_NIX_SHELL = (
    '#!/bin/bash\n'
    '[ "$1" = --run ] || { echo "fake nix-shell: unexpected arguments: $*" >&2; exit 99; }\n'
    'exec bash -c "$2"\n'
)
# Stand-in for app.py: log argv, exit with the next code from codes.json.
FAKE_APP = """import json, sys
from pathlib import Path
here = Path(__file__).resolve().parent
with (here / 'calls.jsonl').open('a') as f:
    f.write(json.dumps(sys.argv[1:]) + '\\n')
codes = json.loads((here / 'codes.json').read_text())
code = codes.pop(0)
(here / 'codes.json').write_text(json.dumps(codes))
sys.exit(code)
"""


class NixFilesTest(unittest.TestCase):
    def test_requirements_versions_are_in_pkgs_nix(self):
        text = PKGS_NIX.read_text(encoding='utf-8')
        requirements = (ROOT / 'requirements.txt').read_text(encoding='utf-8')
        pins = re.findall(r'^([A-Za-z0-9_.-]+)==([^\s;#]+)', requirements, re.MULTILINE)
        self.assertTrue(pins, 'no name==version line found in requirements.txt')
        for name, version in pins:
            pattern = rf'pname\s*=\s*"{re.escape(name.lower())}"\s*;\s*version\s*=\s*"{re.escape(version)}"\s*;'
            with self.subTest(requirement=f'{name}=={version}'):
                self.assertRegex(text, pattern)

    def test_files_have_no_carriage_return(self):
        for path in (PKGS_NIX, SHELL_NIX, LAUNCHER, KIEM_TRA):
            with self.subTest(file=path.name):
                self.assertNotIn(b'\r', path.read_bytes())

    def test_gitattributes_forces_lf(self):
        lines = (ROOT / '.gitattributes').read_text(encoding='utf-8').splitlines()
        self.assertIn('*.sh text eol=lf', lines)
        self.assertIn('*.nix text eol=lf', lines)

    def test_shell_nix_sets_hmu_nix(self):
        text = SHELL_NIX.read_text(encoding='utf-8')
        self.assertRegex(text, r'HMU_NIX\s*=\s*"1"\s*;')
        self.assertRegex(text, r'PYTHONIOENCODING\s*=\s*"utf-8"\s*;')

    def test_shell_nix_names_a_branch_the_updater_accepts(self):
        # An invalid value would make the updater silently follow dev-2.0 and overwrite the NixOS code.
        from hmu import updater

        found = re.search(r'HMU_UPDATE_BRANCH\s*=\s*"([^"]*)"\s*;', SHELL_NIX.read_text(encoding='utf-8'))
        self.assertIsNotNone(found)
        with patch.dict(os.environ, {'HMU_UPDATE_BRANCH': found.group(1)}):
            self.assertEqual(updater._branch(), found.group(1))


@unittest.skipUnless(sys.platform.startswith('linux'), 'needs bash and a POSIX environment')
class LauncherTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        self.tmp = tmp
        self.tool = tmp / 'tool'
        self.bin = tmp / 'bin'
        self.tool.mkdir()
        self.bin.mkdir()
        shutil.copy(LAUNCHER, self.tool / 'mo_cong_cu.sh')
        (self.tool / 'app.py').write_text(FAKE_APP)
        self._executable('nix-shell', FAKE_NIX_SHELL)
        self._executable('python', f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
        self.env = dict(os.environ, PATH=f'{self.bin}{os.pathsep}{os.environ["PATH"]}')

    def _executable(self, name, text):
        path = self.bin / name
        path.write_text(text)
        path.chmod(0o755)

    def run_launcher(self, codes, *args, env=None):
        (self.tool / 'codes.json').write_text(json.dumps(codes))
        # cwd is NOT the tool dir: the script has to cd into its own directory.
        proc = subprocess.run(
            [BASH, str(self.tool / 'mo_cong_cu.sh'), *args],
            check=False,
            cwd=self.tmp,
            env=env or self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=60,
        )
        calls_file = self.tool / 'calls.jsonl'
        calls = [json.loads(line) for line in calls_file.read_text().splitlines()] if calls_file.exists() else []
        return proc, calls

    def test_exit_42_restarts_once_with_no_browser(self):
        proc, calls = self.run_launcher([42, 0])
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(calls, [[], ['--no-browser']])
        self.assertIn('[HMU CAP NHAT]', proc.stdout)

    def test_own_arguments_are_forwarded_and_quoted(self):
        args = ['--port', '9000', '--root', 'thu muc; echo $HOME']
        proc, calls = self.run_launcher([42, 0], *args)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(calls, [args, [*args, '--no-browser']])

    def test_other_exit_code_is_reported_and_returned(self):
        proc, calls = self.run_launcher([3])
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertEqual(calls, [[]])
        self.assertIn('[HMU LOI] Ung dung dung voi ma loi 3', proc.stdout)
        self.assertNotIn('error_report.json', proc.stdout)

    def test_error_report_path_is_printed_when_it_exists(self):
        (self.tool / 'HMU_JOBS').mkdir()
        (self.tool / 'HMU_JOBS' / 'error_report.json').write_text('{}')
        proc, _ = self.run_launcher([5])
        self.assertEqual(proc.returncode, 5, proc.stdout)
        self.assertIn(str(self.tool / 'HMU_JOBS' / 'error_report.json'), proc.stdout)

    def test_corrupt_source_blocks_start(self):
        (self.tool / 'hmu').mkdir()
        (self.tool / 'hmu' / 'bad.py').write_bytes(b'print(1)\x00')
        (self.tool / 'worse.py').write_bytes(b'\xff\xfe print(1)')
        proc, calls = self.run_launcher([0])
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn('[HMU LOI] Phat hien file ma nguon bi hong', proc.stdout)
        self.assertIn('hmu/bad.py', proc.stdout)
        self.assertIn('worse.py', proc.stdout)
        self.assertEqual(calls, [])

    def test_missing_nix_shell_is_a_clear_error(self):
        bare = self.tmp / 'bare'
        bare.mkdir()
        (bare / 'dirname').symlink_to(shutil.which('dirname'))  # the only external command before the check
        proc, calls = self.run_launcher([0], env=dict(os.environ, PATH=str(bare)))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn('[HMU LOI] Khong tim thay nix-shell', proc.stdout)
        self.assertEqual(calls, [])


PRINT_BLOCK = re.compile(r'^# ---- IN RA.*?^# ---- hết khối IN RA ----$', re.MULTILINE | re.DOTALL)
PRINT_HELPERS = re.compile(r'\b(?:in_ra|dong|dat|khong_dat)\s+"')
# Variables a printing helper may be given: counts, versions, step names, and lines that benchmarks/kiem_tra_nixos.py
# (itself guarded by test_kiem_tra_nixos.py) printed. Never a path or a name taken from the user's folder.
PRINTABLE = {
    'so_tham_so', 'may', 'phien_ban_nixos', 'so_dat', 'so_khong_dat', 'phut', 'dong_da_in',
    'noi_dung', 'lenh_con', 'ma', 'ran', 'ket', 'so_dong', 'so_lo',
}  # fmt: skip
# The only lines that may mention the folder the user picks.
FOLDER_LINES = (
    r'thu_muc="\$\{tham_so_tuyet_doi\[0\]:-\}"',
    r'ban_windows="\$\{tham_so_tuyet_doi\[1\]:-\}"',
    r'if \[ -n "\$thu_muc" \]; then',
    r'chay_python thu-muc "\$thu_muc" \$\{ban_windows:\+"\$ban_windows"\}',
)


class KiemTraScriptTest(unittest.TestCase):
    """kiem_tra_nixos.sh runs on a real machine with patient folders: it may only print counts."""

    def setUp(self):
        self.text = KIEM_TRA.read_text(encoding='utf-8')
        outside = PRINT_BLOCK.sub('', self.text)
        self.code = [line for line in outside.splitlines() if not line.lstrip().startswith('#')]

    def test_print_block_exists_and_is_the_only_place_that_prints(self):
        block = PRINT_BLOCK.search(self.text)
        self.assertIsNotNone(block, 'the "IN RA" block markers are missing')
        self.assertIn("printf '%s\\n'", block.group(0))
        banned = r'\becho\b|\bprintf\b(?! -v)|\bcat\b|\btee\b|\bls\b|\bfind\b|\bset\b.*\s-\w*[xv]\b|xtrace'
        for line in self.code:
            self.assertIsNone(re.search(banned, line), f'prints or traces outside the block: {line.strip()}')

    def test_helpers_are_only_given_counts_and_fixed_texts(self):
        calls = [line for line in self.code if PRINT_HELPERS.search(line)]
        self.assertGreater(len(calls), 10)
        for line in calls:
            self.assertNotIn('$(', line, line)
            used = set(re.findall(r'\$\{?([A-Za-z_]\w*)', line))
            self.assertLessEqual(used, PRINTABLE, f'a printing helper gets {used - PRINTABLE}: {line.strip()}')

    def test_the_picked_folder_only_goes_to_the_python_helper(self):
        for line in self.code:
            if re.search(r'\$\{?(thu_muc|ban_windows)\b', line) or re.match(r'\s*(thu_muc|ban_windows)=', line):
                self.assertTrue(
                    any(re.fullmatch(r'\s*' + pattern, line) for pattern in FOLDER_LINES),
                    f'uses the folder: {line.strip()}',
                )

    def test_python_helper_output_goes_to_a_file_and_its_errors_are_dropped(self):
        calls = [line for line in self.code if 'benchmarks/kiem_tra_nixos.py' in line]
        self.assertTrue(calls)
        for line in calls:
            self.assertIn('> "$tam/ra.txt" 2> /dev/null', line)

    def test_unit_test_log_only_gives_its_summary_lines(self):
        shown = [line for line in self.code if 'unittest.txt' in line and 'grep' in line]
        self.assertEqual(len(shown), 2, shown)
        for line in shown:
            self.assertRegex(line, r"grep -E '\^")

    def test_scan_quality_output_never_reaches_the_screen(self):
        calls = [line for line in self.code if 'benchmarks/nixos_quality.py' in line]
        self.assertEqual(len(calls), 2, calls)
        self.assertIn('> /dev/null 2>&1', calls[0])
        self.assertIn('windows_scan_quality.json', calls[1])
        self.assertIn('\\', calls[1], 'the compare line continues on the next line, which holds the redirections')
        self.assertTrue(any('> "$tam/chat_luong.txt" 2> /dev/null' in line for line in self.code))


@unittest.skipUnless(sys.platform.startswith('linux') and BASH, 'needs bash and a POSIX environment')
class KiemTraStepsTest(unittest.TestCase):
    """A step of kiem_tra_nixos.sh run on its own, with `python` a shell function that stands in for the helpers."""

    def run_step(self, step, python_body, args=''):
        text = KIEM_TRA.read_text(encoding='utf-8')
        block = PRINT_BLOCK.search(text).group(0)
        function = re.search(rf'^{step}\(\) \{{.*?^\}}$', text, re.MULTILINE | re.DOTALL).group(0)
        script = (
            f'set -u\ntam=$(mktemp -d)\ntrap \'rm -rf "$tam"\' EXIT\n{block}\n{function}\n'
            f'python() {{\n{python_body}\n}}\n{step} {args}\nprintf \'%s %s\\n\' "$so_dat" "$so_khong_dat" >&2\n'
        )
        proc = subprocess.run([BASH, '-c', script], check=False, capture_output=True, text=True, timeout=60)
        return proc.stdout.splitlines(), proc.stderr.strip()

    def test_a_stray_line_from_python_is_never_printed(self):
        lines, counts = self.run_step(
            'chay_python',
            'printf "%s\\n" "x|ten benh nhan" "DEM|so dem" "dong le" "DAT|tot" "KHONG DAT|xau" "?|la"',
            'moi-truong',
        )
        self.assertEqual(lines, ['so dem', '[DAT] tot', '[KHONG DAT] xau'])
        self.assertEqual(counts, '1 1')

    def test_output_made_only_of_stray_lines_counts_as_a_stopped_step(self):
        lines, counts = self.run_step('chay_python', 'printf "%s\\n" "x|ten benh nhan"', 'moi-truong')
        self.assertEqual(lines, ['[KHONG DAT] Bước moi-truong dừng bất thường (mã thoát 0)'])
        self.assertEqual(counts, '0 1')

    def quality(self, compare_output, compare_code=0, record_code=0):
        body = (
            'case "$4" in\n'
            f'  record) return {record_code} ;;\n'
            f'  compare) printf "%s\\n" {compare_output}; return {compare_code} ;;\n'
            'esac'
        )
        return self.run_step('chay_do_chat_luong', body)

    def test_scan_quality_ok_is_one_dat_line(self):
        lines, counts = self.quality('"Scan quality: x" "SCAN QUALITY OK"')
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('[DAT] Chất lượng trang scan'), lines)
        self.assertEqual(counts, '1 0')

    def test_scan_quality_fail_prints_only_the_count_not_the_labels(self):
        lines, counts = self.quality(
            '"SCAN QUALITY FAIL: 3 labels masked on Windows are visible here" "  id \'HỒ HỒNG ÁNH\'"', 1
        )
        self.assertEqual(lines, ['[KHONG DAT] Chất lượng trang scan: 3 vùng Windows che mà máy này còn hiện'])
        self.assertEqual(counts, '0 1')

    def test_a_different_corpus_or_a_crash_is_a_stopped_step(self):
        for output, code in (
            ('"CORPUS DIFFERS: the two recordings do not label the same scan corpus"', 1),
            ('"Traceback"', 1),
        ):
            lines, counts = self.quality(output, code)
            self.assertEqual(
                lines, [f'[KHONG DAT] Chất lượng trang scan: so với Windows dừng bất thường (mã thoát {code})']
            )
        self.assertEqual(counts, '0 1')

    def test_a_record_that_fails_is_reported_without_comparing(self):
        lines, counts = self.quality('"SCAN QUALITY OK"', 0, record_code=1)
        self.assertEqual(lines, ['[KHONG DAT] Chất lượng trang scan: không ghi được kết quả trên máy này'])
        self.assertEqual(counts, '0 1')


@unittest.skipUnless(sys.platform.startswith('linux') and BASH, 'needs bash and a POSIX environment')
class KiemTraStartTest(unittest.TestCase):
    """The checks before nix-shell: a wrong argument or a missing nix-shell stops with one clear line."""

    def run_script(self, *args, path=None):
        env = dict(os.environ, PATH=path) if path else None
        env = {k: v for k, v in (env or os.environ).items() if k != 'HMU_KIEM_TRA_TRONG_NIX'}
        return subprocess.run(
            [BASH, str(KIEM_TRA), *args],
            check=False,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=60,
        )

    def test_a_missing_folder_stops_without_printing_its_path(self):
        proc = self.run_script('/khong/co/thu_muc_rieng_tu')
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertIn('Tham số 1 không phải là một thư mục', proc.stdout)
        self.assertNotIn('rieng_tu', proc.stdout)

    def test_more_than_two_arguments_print_the_usage(self):
        proc = self.run_script('a', 'b', 'c')
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertIn('Dùng: bash kiem_tra_nixos.sh', proc.stdout)

    def test_missing_nix_shell_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as bare:
            (Path(bare) / 'dirname').symlink_to(shutil.which('dirname'))  # the only external command before the check
            proc = self.run_script(path=bare)
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn('[HMU LOI] Không thấy nix-shell', proc.stdout)


if __name__ == '__main__':
    unittest.main()
