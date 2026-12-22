"""File name extensions are matched without regard to case on every system (Windows globs do, Linux globs do not)."""

import fnmatch
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hmu.batch import release

_RGLOB = Path.rglob


def posix_rglob(self, pattern, **kwargs):
    """Path.rglob the way Linux does it: the pattern is matched with the case of the file name."""
    return (p for p in _RGLOB(self, '*') if fnmatch.fnmatchcase(p.name, pattern))


class MergeReleaseTests(unittest.TestCase):
    def test_a_pdf_with_an_upper_case_extension_is_moved_not_deleted_with_the_staging_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            staging, dest = Path(temp) / 'staging', Path(temp) / 'dest'
            (staging / 'Phiếu').mkdir(parents=True)
            dest.mkdir()
            for name in ('SCAN1.PDF', 'Phiếu/b.pdf', 'Phiếu/C.Pdf'):
                (staging / name).write_bytes(b'%PDF-1.7')
            entries = [{'file': name, 'case_id': 'x'} for name in ('SCAN1.PDF', 'Phiếu/b.pdf', 'Phiếu/C.Pdf')]
            with patch.object(Path, 'rglob', posix_rglob):
                release._merge_loose_release(staging, dest, entries, entries)
            self.assertEqual(
                sorted(p.relative_to(dest).as_posix() for p in dest.rglob('*') if p.is_file()),
                ['Phiếu/C.Pdf', 'Phiếu/b.pdf', 'SCAN1.PDF', 'manifest.json', 'qc.json'],
            )


if __name__ == '__main__':
    unittest.main()
