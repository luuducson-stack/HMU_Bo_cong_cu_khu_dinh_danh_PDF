"""Tests of the release-zip updater (updater.py since 98c11b0); the network is replaced by a fake _fetch."""

import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import updater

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
        with patch.object(updater, '_fetch', side_effect=updater.UpdateError('Không kết nối được GitHub.')):
            with self.assertRaisesRegex(updater.UpdateError, 'Không kết nối'):
                updater.check_for_updates(self.state)

    def test_the_2_0_tool_follows_the_dev_2_0_branch_not_dev(self):
        refs = f'001e# service=git-upload-pack\n{SHA1} refs/heads/dev\n{SHA2} refs/heads/dev-2.0\n{SHA1} refs/heads/main\n'.encode()
        with patch.object(updater, '_fetch', return_value=refs):
            self.assertEqual(updater.latest_commit(), SHA2)
        self.assertTrue(updater.ZIP_URL.endswith('/zip/refs/heads/dev-2.0'))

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


if __name__ == '__main__':
    unittest.main()
