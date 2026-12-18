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
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / 'a.json', Path(tmp) / 'b.json'
            a.write_text(json.dumps(SNAPSHOT), encoding='utf8')
            b.write_text(json.dumps(changed), encoding='utf8')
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


if __name__ == '__main__':
    unittest.main()
