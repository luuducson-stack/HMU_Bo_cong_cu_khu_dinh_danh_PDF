import copy
import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path

from benchmarks import parity

SNAPSHOT = {
    'native10/input.pdf': {
        'pages': [
            {'page': 1, 'proposals': [['NAME', 'name_label', [10.0, 10.0, 50.0, 20.0], True]]},
            {'page': 2, 'proposals': [['NAME', 'name_label', [10.0, 10.0, 50.0, 20.0], True]]},
        ],
        'raster_sha256': ['aa', 'bb'],
    }
}


class ParityCompareTests(unittest.TestCase):
    def compare(self, changed):
        return self.compare_pair(SNAPSHOT, changed)

    def compare_pair(self, left, right):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / 'a.json', Path(tmp) / 'b.json'
            a.write_text(json.dumps(left), encoding='utf8')
            b.write_text(json.dumps(right), encoding='utf8')
            return parity.compare(a, b)

    def test_identical_snapshots_have_no_difference(self):
        self.assertEqual(self.compare(copy.deepcopy(SNAPSHOT)), [])

    def test_a_moved_rect_is_reported_with_file_and_page(self):
        changed = copy.deepcopy(SNAPSHOT)
        changed['native10/input.pdf']['pages'][1]['proposals'][0][2] = [10.0, 10.0, 50.0, 21.0]
        diffs = self.compare(changed)
        self.assertEqual(len(diffs), 1)
        self.assertIn('native10/input.pdf', diffs[0])
        self.assertIn('page 2', diffs[0])

    def test_a_changed_output_raster_is_reported(self):
        changed = copy.deepcopy(SNAPSHOT)
        changed['native10/input.pdf']['raster_sha256'][0] = 'cc'
        self.assertEqual(len(self.compare(changed)), 1)

    def test_audit_hash_present_on_one_side_only_is_a_difference(self):
        a, b = copy.deepcopy(SNAPSHOT), copy.deepcopy(SNAPSHOT)
        self.assertEqual(self.compare(b), [])  # both recorded before audit_sha256 existed
        a['native10/input.pdf']['audit_sha256'] = 'x'
        self.assertEqual(len(self.compare_pair(a, b)), 1)
        self.assertEqual(len(self.compare_pair(b, a)), 1)
        b['native10/input.pdf']['audit_sha256'] = 'x'
        self.assertEqual(self.compare_pair(a, b), [])
        b['native10/input.pdf']['audit_sha256'] = 'y'
        self.assertEqual(len(self.compare_pair(a, b)), 1)


class SnapshotSourceDirTests(unittest.TestCase):
    def test_source_dir_without_hmu_package_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as raised:
            parity.snapshot(Path(tmp) / 'out.json', source_dir=tmp)
        self.assertIn('no hmu/', str(raised.exception))

    def test_hmu_imported_from_another_tree_is_refused(self):
        import sys

        import hmu  # already imported from this checkout, so a different --source-dir cannot supply it

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'hmu').mkdir()
            saved = list(sys.path)
            try:
                with self.assertRaises(SystemExit) as raised:
                    parity.snapshot(Path(tmp) / 'out.json', source_dir=tmp)
            finally:
                sys.path[:] = saved
        self.assertIn(str(Path(hmu.__file__)), str(raised.exception))


class AuditNormalizeTests(unittest.TestCase):
    def test_job_ids_dates_and_paths_do_not_change_the_hash(self):
        one = 'job_id=0123456789abcdef0123456789abcdef; at 2026-12-19T10:11:12Z; C:\\Temp\\a\\x.pdf; BN An'
        two = 'job_id=fedcba9876543210fedcba9876543210; at 2027-01-02 03:04; D:/tmp/b/y.pdf; BN An'
        self.assertEqual(parity.audit_sha256(one), parity.audit_sha256(two))
        self.assertNotEqual(parity.audit_sha256(one), parity.audit_sha256(two.replace('BN An', 'BN Ba')))


# What _AUDIT_NORMALIZE was before POSIX paths were added: the baseline audit hashes in docs/nixos/baseline were made with it.
_WINDOWS_ONLY = [
    (re.compile(r'[A-Za-z]:[\\/][^\s`|"\']*'), '<PATH>'),
    (re.compile(r'[0-9a-fA-F]{16,}'), '<HEX>'),
    (re.compile(r'\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?'), '<TIME>'),
]


def windows_only_sha256(text):
    for pattern, token in _WINDOWS_ONLY:
        text = pattern.sub(token, text)
    return hashlib.sha256(text.encode('utf8')).hexdigest()


class PosixAuditPathTests(unittest.TestCase):
    def test_windows_path_normalisation_is_unchanged(self):
        samples = [
            'src C:\\Users\\Admin\\Desktop\\a b\\x.pdf done',
            'src `D:/tmp/b/y.pdf` | z',
            'path "E:\\HoSo\\BN 01\\file.pdf" and \'F:/x/y\'',
            'Glucose 5.2 mmol/L, huyết áp 130/80, và/hoặc 1/2; ngày 2026-12-19T10:11:12Z; job 0123456789abcdef0123',
            'no path at all',
        ]
        self.assertEqual(parity._AUDIT_NORMALIZE[0], (_WINDOWS_ONLY[0][0], '<PATH>'))
        for text in samples:
            with self.subTest(text=text):
                self.assertEqual(parity.audit_sha256(text), windows_only_sha256(text))

    def test_posix_paths_normalise_to_the_same_hash_as_windows_paths(self):
        windows = 'source C:\\Temp\\hmu_parity_ab12\\native10_job\\x.pdf; `C:\\Users\\a\\b` | "D:/z"'
        posix = 'source /tmp/hmu_parity_cd34/native10_job/x.pdf; `/home/runner/a/b` | "/nix/store/xx-z"'
        self.assertEqual(parity.audit_sha256(windows), parity.audit_sha256(posix))

    def test_slashes_in_clinical_text_are_not_paths(self):
        for text in ('Glucose 5.2 mmol/L', 'HA 130/80 mmHg', 'và/hoặc', 'kg/m2 và 1/2', 'url x/tmp not a root path'):
            with self.subTest(text=text):
                self.assertEqual(parity.audit_sha256(text), windows_only_sha256(text))


if __name__ == '__main__':
    unittest.main()
