"""Tests of the release-zip updater (updater.py since 98c11b0); the network is replaced by a fake _fetch."""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from hmu import updater

SHA1, SHA2 = 'a' * 40, 'b' * 40


def release(sha, files):
    """A GitHub-style zip: one root folder, the commit SHA in the archive comment."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for rel, text in files.items():
            z.writestr('HMU-dev/' + rel, text)
        z.comment = sha.encode()
    return buf.getvalue()


class UpdaterTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / 'repo'
        self.state = self.repo / 'HMU_JOBS'
        self.repo.mkdir()
        (self.repo / 'app.py').write_text('VERSION = 1\n', encoding='utf-8')
        (self.repo / 'MO_CONG_CU.bat').write_text('old launcher', encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def apply(self, zip_bytes, **kw):
        with patch.object(updater, '_fetch', return_value=zip_bytes):
            return updater.apply_update(self.repo, self.state, run_pip=False, run_smoke_test=False, **kw)

    def test_check_reports_new_commit_and_offline(self):
        refs = f'001e# service=git-upload-pack\n{SHA2} refs/heads/{updater.BRANCH}\n'.encode()
        with patch.object(updater, '_fetch', return_value=refs):
            info = updater.check_for_updates(self.state)
        self.assertEqual((info['latest_commit'], info['update_available']), (SHA2, True))
        self.assertEqual(info['branch'], updater.BRANCH)  # the page names the branch it follows
        with patch.object(updater, '_fetch', side_effect=updater.UpdateError('Không kết nối được GitHub.')):
            with self.assertRaisesRegex(updater.UpdateError, 'Không kết nối'):
                updater.check_for_updates(self.state)

    def test_the_2_0_tool_follows_the_dev_2_0_branch_not_dev(self):
        refs = f'001e# service=git-upload-pack\n{SHA1} refs/heads/dev\n{SHA2} refs/heads/dev-2.0\n{SHA1} refs/heads/main\n'.encode()
        with patch.object(updater, 'BRANCH', 'dev-2.0'), patch.object(updater, '_fetch', return_value=refs):
            self.assertEqual(updater.latest_commit(), SHA2)

    def test_apply_writes_changed_files_skips_protected_paths_and_rolls_back(self):
        out = self.apply(
            release(
                SHA1,
                {
                    'app.py': 'VERSION = 2\n',
                    'new.py': 'x = 1\n',
                    'MO_CONG_CU.bat': 'evil',
                    'HMU_JOBS/x.json': '{}',
                    '.venv/y.py': 'z',
                },
            )
        )
        self.assertEqual((out['status'], out['to_commit'], out['changed_files']), ('updated', SHA1, 2))
        self.assertEqual((self.repo / 'app.py').read_text(encoding='utf-8'), 'VERSION = 2\n')
        self.assertEqual((self.repo / 'MO_CONG_CU.bat').read_text(encoding='utf-8'), 'old launcher')
        self.assertFalse((self.repo / 'HMU_JOBS' / 'x.json').exists())
        self.assertFalse((self.repo / '.venv').exists())
        self.assertEqual(updater.current_version(self.state)['commit'], SHA1)
        self.assertEqual(self.apply(release(SHA1, {'app.py': 'VERSION = 2\n'}))['status'], 'noop')

        back = updater.rollback(self.repo, self.state, run_pip=False, run_smoke_test=False)
        self.assertEqual(back['status'], 'rolled_back')
        self.assertEqual((self.repo / 'app.py').read_text(encoding='utf-8'), 'VERSION = 1\n')
        self.assertFalse((self.repo / 'new.py').exists())
        self.assertFalse(updater.current_version(self.state)['can_rollback'])

    def test_failed_smoke_test_restores_the_old_files(self):
        with (
            patch.object(updater, '_fetch', return_value=release(SHA1, {'app.py': 'VERSION = 2\n'})),
            patch.object(updater, '_run_smoke_test', side_effect=RuntimeError('import failed')),
        ):
            with self.assertRaisesRegex(updater.UpdateError, 'đã khôi phục bản cũ'):
                updater.apply_update(self.repo, self.state, run_pip=False)
        self.assertEqual((self.repo / 'app.py').read_text(encoding='utf-8'), 'VERSION = 1\n')
        self.assertIsNone(updater.current_version(self.state)['commit'])

    def test_unsafe_or_unsigned_packages_are_refused(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('HMU-dev/../outside.py', 'x')
            z.comment = SHA1.encode()
        with self.assertRaisesRegex(updater.UpdateError, 'đường dẫn nguy hiểm'):
            self.apply(buf.getvalue())
        with self.assertRaisesRegex(updater.UpdateError, 'thiếu mã commit'):
            self.apply(release('not-a-sha', {'app.py': 'x'}))
        self.assertIsNone(updater.current_version(self.state)['commit'])

    def pip_run(self, nix, rollback=False):
        """Apply (or roll back) a release that changes requirements.txt with run_pip on; return the mocked subprocess.run."""
        (self.repo / 'requirements.txt').write_text('pymupdf==1\n', encoding='utf-8')
        env = {'HMU_NIX': nix} if nix is not None else {}
        run = MagicMock(return_value=MagicMock(returncode=0, stdout='', stderr=''))
        with (
            patch.dict(os.environ, env),
            patch.object(updater.subprocess, 'run', run),
            patch.object(updater, '_fetch', return_value=release(SHA1, {'requirements.txt': 'pymupdf==2\n'})),
        ):
            if nix is None:
                os.environ.pop('HMU_NIX', None)
            out = updater.apply_update(self.repo, self.state, run_smoke_test=False)
            if rollback:
                updater.rollback(self.repo, self.state, run_smoke_test=False)
        return out, run

    def test_under_nix_pip_never_runs_in_apply_or_rollback(self):
        out, run = self.pip_run('1', rollback=True)
        self.assertEqual((out['status'], out['pip_installed']), ('updated', False))
        run.assert_not_called()
        self.assertEqual((self.repo / 'requirements.txt').read_text(encoding='utf-8'), 'pymupdf==1\n')

    def test_without_nix_pip_still_runs_in_apply_and_rollback(self):
        for nix in (None, '0'):  # only the exact value "1" switches pip off
            with self.subTest(HMU_NIX=nix):
                shutil.rmtree(self.state, ignore_errors=True)
                out, run = self.pip_run(nix, rollback=True)
                self.assertTrue(out['pip_installed'])
                self.assertEqual(run.call_count, 2)
                for call in run.call_args_list:
                    self.assertEqual(call.args[0][1:4], ['-m', 'pip', 'install'])

    def test_smoke_import_uses_the_current_python_and_does_not_look_for_a_venv(self):
        run = MagicMock(return_value=MagicMock(returncode=0, stdout='', stderr=''))
        with (
            patch.dict(os.environ, {'HMU_NIX': '1'}),
            patch.object(updater.subprocess, 'run', run),
            patch.object(updater.system, 'venv_python', side_effect=AssertionError('looked for .venv')),
        ):
            updater._run_smoke_test(self.repo, ('app',))
        self.assertEqual(run.call_args.args[0], [sys.executable, '-c', 'import app'])

    def test_the_shell_launcher_may_be_updated_but_the_bat_launcher_may_not(self):
        self.assertFalse(updater._is_protected('mo_cong_cu.sh'))
        self.assertTrue(updater._is_protected('MO_CONG_CU.bat'))
        out = self.apply(release(SHA1, {'mo_cong_cu.sh': 'echo new\n', 'MO_CONG_CU.bat': 'evil'}))
        self.assertEqual(out['changed_files'], 1)
        self.assertEqual((self.repo / 'mo_cong_cu.sh').read_text(encoding='utf-8'), 'echo new\n')

    @unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('bash'), 'needs bash on Linux')
    def test_a_running_bash_keeps_reading_the_old_launcher_after_the_update_replaces_it(self):
        script = self.repo / 'mo_cong_cu.sh'
        script.write_text('echo ready\nsleep 2\necho OLD\n', encoding='utf-8')
        proc = subprocess.Popen(['bash', str(script)], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(proc.stdout.readline(), 'ready\n')  # bash is inside the file now
            updater._write_atomic(script, b'echo NEW\n')
            out, _ = proc.communicate(timeout=20)
        finally:
            proc.kill()
            proc.wait()
            proc.stdout.close()
        self.assertEqual(out, 'OLD\n')
        self.assertEqual(script.read_text(encoding='utf-8'), 'echo NEW\n')


REPO_ROOT = Path(__file__).resolve().parents[1]


class UpdateBranchTests(unittest.TestCase):
    """HMU_UPDATE_BRANCH picks the branch (shell.nix sets it on NixOS); without it Windows keeps dev-2.0, elsewhere nixos/port."""

    def interpreter_sees(self, **env):
        """(BRANCH, ZIP_URL) as a fresh interpreter computes them at import."""
        full = {k: v for k, v in os.environ.items() if k != 'HMU_UPDATE_BRANCH'} | env
        done = subprocess.run(
            [sys.executable, '-X', 'utf8', '-c', 'from hmu import updater; print(updater.BRANCH, updater.ZIP_URL)'],
            cwd=REPO_ROOT,
            env=full,
            capture_output=True,
            text=True,
            encoding='utf-8',
            check=True,
        )
        return done.stdout.split()

    def test_the_default_of_this_machine_reaches_the_url(self):
        expected = 'dev-2.0' if os.name == 'nt' else 'nixos/port'
        branch, url = self.interpreter_sees()
        self.assertEqual(branch, expected)
        self.assertTrue(url.endswith(f'/zip/refs/heads/{expected}'))

    def test_the_default_is_dev_2_0_on_windows_and_nixos_port_elsewhere(self):
        for platform, expected in (('windows', 'dev-2.0'), ('linux', 'nixos/port')):
            with (
                self.subTest(platform=platform),
                patch.object(updater.system, 'PLATFORM', platform),
                patch.dict(os.environ),
            ):
                os.environ.pop('HMU_UPDATE_BRANCH', None)
                self.assertEqual(updater._branch(), expected)

    def test_the_environment_variable_beats_the_default_on_both(self):
        for platform in ('windows', 'linux'):
            with (
                self.subTest(platform=platform),
                patch.object(updater.system, 'PLATFORM', platform),
                patch.dict(os.environ, {'HMU_UPDATE_BRANCH': 'dev-2.0'}),
            ):
                self.assertEqual(updater._branch(), 'dev-2.0')
            with (
                self.subTest(platform=platform, value='other'),
                patch.object(updater.system, 'PLATFORM', platform),
                patch.dict(os.environ, {'HMU_UPDATE_BRANCH': 'nixos/port'}),
            ):
                self.assertEqual(updater._branch(), 'nixos/port')

    def test_the_environment_variable_is_used(self):
        branch, url = self.interpreter_sees(HMU_UPDATE_BRANCH='nixos/port')
        self.assertEqual(branch, 'nixos/port')
        self.assertTrue(url.endswith('/zip/refs/heads/nixos/port'))
        refs = (
            f'001e# service=git-upload-pack\n{SHA1} refs/heads/nixos/port-old\n{SHA2} refs/heads/nixos/port\n'.encode()
        )
        with patch.object(updater, 'BRANCH', 'nixos/port'), patch.object(updater, '_fetch', return_value=refs):
            self.assertEqual(updater.latest_commit(), SHA2)

    def test_a_value_that_is_not_a_plain_branch_name_falls_back(self):
        for value in ('', ' ', 'a b', 'x;y', 'x?y=1', 'a#b', '../x', 'a/../b', 'nixos/port\n', 'nhánh', 'a' * 101):
            with (
                self.subTest(value=value),
                patch.object(updater.system, 'PLATFORM', 'windows'),
                patch.dict(os.environ, {'HMU_UPDATE_BRANCH': value}),
            ):
                self.assertEqual(updater._branch(), 'dev-2.0')
        for value in ('nixos/port', 'release-1.2_x', 'a' * 100):
            with self.subTest(value=value), patch.dict(os.environ, {'HMU_UPDATE_BRANCH': value}):
                self.assertEqual(updater._branch(), value)


if __name__ == '__main__':
    unittest.main()
