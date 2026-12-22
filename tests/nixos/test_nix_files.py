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

ROOT = Path(__file__).resolve().parents[2]
PKGS_NIX = ROOT / 'nix' / 'pkgs.nix'
SHELL_NIX = ROOT / 'shell.nix'
LAUNCHER = ROOT / 'mo_cong_cu.sh'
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
        for path in (PKGS_NIX, SHELL_NIX, LAUNCHER):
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


if __name__ == '__main__':
    unittest.main()
