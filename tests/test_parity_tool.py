import copy
import json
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


if __name__ == '__main__':
    unittest.main()
