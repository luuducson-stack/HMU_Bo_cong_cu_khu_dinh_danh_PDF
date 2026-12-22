"""File name extensions are matched without regard to case on every system (Windows globs do, Linux globs do not)."""

import fnmatch
import json
import tempfile
import types
import unicodedata
import unittest
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest.mock import patch

import fitz

from hmu.batch import release, worker
from hmu.detect import page_rules, pipeline
from hmu.detect.recognizers import build_case_xml_index
from hmu.jobs import store
from hmu.pdf.files import by_extension, windows_order
from hmu.web.routes import review
from hmu.web.state import AppState

_GLOB = Path.glob
_RGLOB = Path.rglob


def posix_glob(self, pattern, **kwargs):
    """Path.glob the way Linux does it for a one-name pattern: matched with the case of the file name."""
    if '/' in pattern:
        return _GLOB(self, pattern, **kwargs)
    return (p for p in _GLOB(self, '*') if fnmatch.fnmatchcase(p.name, pattern))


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


def write_pdf(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open() as doc:
        doc.new_page(width=595, height=842).insert_text((40, 200), text, fontsize=9)
        doc.save(path)
    return path


class ExtensionFilterTests(unittest.TestCase):
    """The filter and the order are the same on every OS (this runs on Windows and on Linux)."""

    def test_any_letter_case_of_the_extension_is_kept_and_nothing_else(self):
        names = ['A.PDF', 'b.pdf', 'c.Pdf', 'd.pdf.txt', 'pdf', 'e.xml', 'f.PDF.bak']
        self.assertEqual([p.name for p in by_extension(map(Path, names), '.pdf')], ['A.PDF', 'b.pdf', 'c.Pdf'])
        self.assertEqual([p.name for p in by_extension(map(Path, names), '.xml')], ['e.xml'])

    def test_the_order_is_the_one_windows_gives_to_paths(self):
        names = ['B.pdf', 'a.PDF', 'c.pdf', 'Đ.pdf', 'đa.pdf', 'Á.pdf', 'á2.pdf', 'xml/B.xml', 'XML/a.xml', 'Pdf/c.xml']
        paths = [PureWindowsPath('C:/Data/9900000001_AN', name) for name in names]
        self.assertEqual(sorted(paths, key=windows_order), sorted(paths))
        posix = [PurePosixPath('/data/9900000001_AN', name) for name in names]  # a Linux path list: same order
        self.assertEqual(
            [p.relative_to('/data/9900000001_AN').as_posix() for p in sorted(posix, key=windows_order)],
            [p.relative_to('C:/Data/9900000001_AN').as_posix() for p in sorted(paths)],
        )

    def test_two_names_that_differ_only_in_case_keep_a_fixed_order(self):
        names = ['x/a.pdf', 'x/A.pdf']
        posix = [PurePosixPath(name) for name in names]
        flipped = [PurePosixPath(name) for name in reversed(names)]
        self.assertEqual(sorted(posix, key=windows_order), sorted(flipped, key=windows_order))


class UpperCaseExtensionSites:
    """Every place that lists a patient folder sees `A.PDF` next to `b.pdf`; subclasses choose how the globbing behaves."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_folder_values_read_the_upper_case_file(self):
        folder = self.root / '9900000001_NGUYEN_VAN_A'
        write_pdf(folder / 'A.PDF', 'Ma NB: 9900000001')
        write_pdf(folder / 'b.pdf', 'Ma so ho so: HS-2026-77')
        self.assertEqual(
            page_rules.folder_values(folder), {'MEDICAL_RECORD_ID': ['HS-2026-77'], 'PATIENT_ID': ['9900000001']}
        )

    def test_the_folder_value_cache_notices_a_change_in_the_upper_case_file(self):
        folder = self.root / 'Data_Root' / '9900000001_NGUYEN_VAN_A'
        write_pdf(folder / 'A.PDF', 'Ma NB: 9900000001')
        source = write_pdf(folder / 'b.pdf', 'Ma so ho so: HS-2026-77')
        row = {'source_path': str(source), 'job_dir': str(self.root / 'queue' / 'jobs' / 'one')}
        self.assertEqual(worker.folder_deid_values(row)['PATIENT_ID'], ['9900000001'])
        write_pdf(folder / 'A.PDF', 'Ma NB: 9900000002 and more text')
        self.assertEqual(worker.folder_deid_values(row)['PATIENT_ID'], ['9900000002'])

    def test_a_case_folder_prepares_the_upper_case_file_in_windows_order(self):
        case = self.root / 'case'
        for name in ('B.PDF', 'a.pdf'):
            write_pdf(case / name, f'Glucose 5.2 mmol/L {name}')
        manifest = pipeline.prepare_case(case, self.root / 'job', study_id='UPPER')
        self.assertEqual([f['source_name'] for f in manifest['files']], ['a.pdf', 'B.PDF'])

    def test_an_upper_case_xml_is_read_for_the_case(self):
        name = 'NGUYỄN VĂN AN'
        case = self.root / unicodedata.normalize('NFC', name)
        case.mkdir()
        (case / (name + '.XML')).write_text(
            '<ROOT><HO_TEN>' + name + '</HO_TEN><DIEN_THOAI>0912345678</DIEN_THOAI></ROOT>', encoding='utf8'
        )
        write_pdf(case / 'A.PDF', 'Glucose 5.2')
        self.assertEqual(len(build_case_xml_index(case)), 1)

    def test_an_open_folder_matches_its_earlier_case_with_the_upper_case_file(self):
        folder = self.root / 'folder'
        sources = [write_pdf(folder / name, f'Glucose 5.2 {name}') for name in ('A.PDF', 'b.pdf')]
        queue = self.root / 'queue'
        case = queue / 'one' / 'case'
        case.mkdir(parents=True)
        files = [{'source_name': src.name, 'sub_job': f's{n}'} for n, src in enumerate(sources)]
        (case / 'case_manifest.json').write_text(
            json.dumps({'source_path': str(folder), 'files': files, 'complete': True}), encoding='utf8'
        )
        shas = {f's{n}': store.sha(src) for n, src in enumerate(sources)}
        state = types.SimpleNamespace(
            root=queue, case_root=None, active=None, read_review=lambda job: {'source_sha256': shas[job.name]}
        )
        found = AppState.find_reusable_open_path(state, folder)
        self.assertIsNotNone(found, 'A.PDF was left out, so the earlier case no longer matched the folder')
        self.assertEqual((found[0], found[2]), (case.resolve(), True))

    def test_the_legacy_workspace_lookup_finds_the_upper_case_file(self):
        scan = write_pdf(self.root / '1.DHYHN' / '9900000001 NGUYEN VAN A' / 'SCAN.PDF', 'Glucose 5.2')
        with patch.object(review, '_WORKSPACE_ROOTS', [self.root]):
            self.assertEqual(review._find_original_in_workspace('9900000001 NGUYEN VAN A.pdf'), scan)


class LinuxGlobTests(UpperCaseExtensionSites, unittest.TestCase):
    """Path.glob and rglob made case-sensitive, so a Windows machine runs the Linux case too."""

    def setUp(self):
        super().setUp()
        for name, replacement in (('glob', posix_glob), ('rglob', posix_rglob)):
            patcher = patch.object(Path, name, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)


class NativeGlobTests(UpperCaseExtensionSites, unittest.TestCase):
    """The globbing of the OS the tests run on: case-sensitive on Linux (red without the fix), case-blind on Windows."""


if __name__ == '__main__':
    unittest.main()
