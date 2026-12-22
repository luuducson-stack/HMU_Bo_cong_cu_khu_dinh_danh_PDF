"""Linux behaviour that the system-layer and Tesseract tests do not reach: names counted in bytes, case-sensitive file names,
a closed terminal, a missing systemd-inhibit and a Tesseract without Vietnamese data.

These need a real Linux (file system, sessions, signals, tesseract), so they skip elsewhere; CI runs them inside the nix-shell.
"""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # the shared fixtures live in tests/, not tests/nixos/

import test_workspace_approval as approval
from test_queue_qc_improvements import make_pdf

from benchmarks.benchmark_workflow import build_pdf
from hmu import REPO_ROOT, batch, delivery, ocr, system
from hmu.batch.store import RUNNING
from hmu.detect import pipeline
from hmu.errors import vi_message
from hmu.jobs import store
from hmu.system import linux

LINUX = sys.platform.startswith('linux')
TESSERACT = shutil.which('tesseract')
FILE_NAME_MAX = 255  # bytes, Linux; Windows counts UTF-16 characters and allows the same name 3 times as long in bytes
GIB = 1024**3
ROOMY = {'total_ram': 12 * GIB, 'available_ram': 8 * GIB, 'batch_rss': 100_000_000, 'free_disk': 20 * GIB}


def case_sensitive(directory):
    probe = Path(directory) / 'Probe'
    probe.touch()
    try:
        return not (Path(directory) / 'probe').exists()
    finally:
        probe.unlink()


def assert_clear_vietnamese(test, exc, *needles):
    """The message the user reads: Vietnamese, naming the problem, not the generic fallback for an unknown English error."""
    raw = str(exc)
    shown = vi_message(raw)
    test.assertFalse(shown.startswith('Lỗi hệ thống'), f'untranslated error: {raw!r}')
    test.assertNotRegex(raw, r'(?i)errno|file name too long|traceback')
    for needle in needles:
        test.assertRegex(shown, needle, shown)
    return shown


class QueueFixture(approval.WorkspaceFixture):
    """Data_Root with the patient folder of WorkspaceFixture; `approved()` finishes the queue and approves the workspace."""

    approve = approval.ApproveWorkspaceTests.approve

    def drain(self):
        """Process every queued file. WorkspaceFixture leaves `c.pdf` queued, and claim_next takes the OLDEST queued file,
        so add_processed() of another file before this would process c and then fail with 'Queue state changed'."""
        while row := batch.claim_next(self.db):
            batch.finish_worker(self.db, row['id'], self.process(row))

    def approved(self):
        self.drain()
        return self.approve(batch.workspace_issues(self.db, self.data_root))


@unittest.skipUnless(LINUX, 'the 255-BYTE name limit is a Linux file system rule')
class LongVietnameseNameTests(unittest.TestCase):
    """A Vietnamese letter such as 'ễ' is 3 bytes: a name that is short in characters can pass 255 bytes."""

    def vietnamese_name(self, stem_bytes, suffix='.pdf'):
        stem = 'ễ' * ((stem_bytes - 1) // 3) + 'a' * ((stem_bytes - 1) % 3 + 1)
        name = stem + suffix
        self.assertEqual(len(stem.encode('utf8')), stem_bytes)
        return name

    def test_source_that_fits_but_whose_qc_file_name_does_not_is_refused_before_anything_is_written(self):
        name = self.vietnamese_name(250)  # 254 bytes with .pdf: a legal file name; x.qc.json would be 258
        self.assertLessEqual(len(name.encode('utf8')), FILE_NAME_MAX)
        self.assertGreater(len(Path(name).with_suffix('.qc.json').name.encode('utf8')), FILE_NAME_MAX)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            source = tmp / name
            build_pdf(source, 1, 'native')
            job = tmp / 'job'
            pipeline.prepare(source, job, study_id='LONGNAME')
            store.approve_all_pages(job)
            destination = tmp / 'out'
            with self.assertRaises(ValueError) as caught:
                delivery.export_reviewed_folder(job, str(destination), internal_root=tmp / 'jobs')
            assert_clear_vietnamese(self, caught.exception, r'255|byte')
            self.assertFalse(destination.exists(), 'nothing may be created for an export that cannot be stored')


@unittest.skipUnless(LINUX, 'the 255-BYTE name limit is a Linux file system rule')
class LongPatientFolderTests(QueueFixture):
    def test_a_patient_folder_whose_copy_suffix_passes_255_bytes_is_refused_without_touching_the_first_export(self):
        folder = '9900000002_' + 'ễ' * 79 + 'ab'  # 250 bytes: just fits; "_Copy1" makes 256
        self.assertEqual(len(folder.encode('utf8')), 250)
        self.drain()
        self.add_processed(make_pdf(self.data_root / folder / 'x.pdf', 'Phieu x'))
        self.approved()
        out = self.root / 'out'
        first = batch.release_folder(self.db, [str(self.data_root)], out)
        self.assertEqual((len(first['exported']), first['pending']), (4, []))
        before = sorted(p.name for p in out.iterdir())
        with self.assertRaises(ValueError) as caught:
            batch.release_folder(self.db, [str(self.data_root)], out)
        assert_clear_vietnamese(self, caught.exception, r'255|byte')
        self.assertEqual(sorted(p.name for p in out.iterdir()), before)


@unittest.skipUnless(LINUX, 'names that differ only in letter case need a case-sensitive file system')
class CaseOnlyNameTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        if not case_sensitive(self.root):
            self.skipTest('this file system ignores letter case, so two such files cannot exist')

    def test_a_case_export_with_both_files_refuses_instead_of_letting_one_overwrite_the_other(self):
        source = self.root / 'src'
        for name in ('Phieu.pdf', 'phieu.pdf'):  # make_pdf creates the folder; different text, so not one duplicate
            make_pdf(source / name, f'Phieu {name}')
        self.assertEqual({p.name for p in source.iterdir()}, {'Phieu.pdf', 'phieu.pdf'})
        job = self.root / 'case'
        manifest = pipeline.prepare_case(source, job, study_id='CASEONLY')
        self.assertEqual(len(manifest['files']), 2)
        for item in manifest['files']:
            store.approve_all_pages(job / item['sub_job'])
        destination = self.root / 'out'
        with self.assertRaises(ValueError) as caught:
            delivery.export_reviewed_folder(job, str(destination), internal_root=self.root / 'jobs')
        assert_clear_vietnamese(self, caught.exception, r'Trùng tên')
        self.assertFalse(destination.exists())


@unittest.skipUnless(LINUX, 'names that differ only in letter case need a case-sensitive file system')
class CaseOnlyQueueTests(QueueFixture):
    def test_the_queue_releases_both_files_under_names_a_case_insensitive_disk_keeps_apart(self):
        if not case_sensitive(self.root):
            self.skipTest('this file system ignores letter case, so two such files cannot exist')
        self.drain()
        for name in ('Phieu.pdf', 'phieu.pdf'):  # different text: the same bytes would make the second one a DUPLICATE
            self.add_processed(make_pdf(self.folder / name, f'Phieu {name}'))
        self.approved()
        released = batch.release_folder(self.db, [str(self.data_root)], self.root / 'out')
        self.assertEqual((len(released['exported']), released['pending']), (5, []))
        outputs = [Path(item['output']) for item in released['exported']]
        self.assertTrue(all(p.is_file() for p in outputs))
        self.assertEqual(
            len({str(p).casefold() for p in outputs}), 5, 'two outputs would collide on a case-insensitive disk'
        )


def alive(pid):
    """True while `pid` runs; a zombie (dead, not yet reaped) does not count."""
    try:
        state = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return False
    return state != 'Z'


# What the server does when the user starts a queue from the terminal: put files in the queue, start the coordinator, stay up.
SERVER = """
import sys, time
from pathlib import Path
from hmu import batch
from hmu.batch import coordinator
db = Path(sys.argv[1])
batch.enqueue(db, [Path(p) for p in sys.argv[2:]])
print(coordinator.start_background(db, jobs=1), flush=True)
time.sleep(600)
"""


@unittest.skipUnless(LINUX, 'sessions and SIGHUP are POSIX')
@unittest.skipUnless(TESSERACT, 'the worker OCRs its own output, which needs tesseract (the nix-shell has it)')
class ClosedTerminalTests(unittest.TestCase):
    def test_the_coordinator_outlives_the_server_that_started_it_and_finishes_the_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sources = []
            for i in range(2):
                sources.append(tmp / f'ho_so_{i}.pdf')
                build_pdf(sources[-1], 3 + i, 'native')  # 3 and 4 pages: equal bytes would make the second a DUPLICATE
            db = tmp / 'queue' / 'queue.sqlite3'
            # The server runs in its own session and process group, as a terminal's shell would start it.
            server = subprocess.Popen(
                [sys.executable, '-X', 'utf8', '-c', SERVER, str(db), *map(str, sources)],
                cwd=REPO_ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            self.addCleanup(server.wait)
            self.addCleanup(lambda: server.poll() is None and server.kill())
            line = server.stdout.readline()
            self.assertTrue(
                line.strip().isdigit(),
                f'the server printed {line!r}: {server.poll() is not None and server.stderr.read()}',
            )
            coordinator_pid = int(line)
            self.addCleanup(self.kill_group, coordinator_pid)
            server_sid = os.getsid(server.pid)

            deadline = time.monotonic() + 60
            while not any(r['state'] in RUNNING for r in batch.list_jobs(db)):
                self.assertLess(time.monotonic(), deadline, 'the queue never started')
                time.sleep(0.2)

            # "Close the terminal": the hang-up reaches every process of the server's group, then the server is gone.
            os.killpg(server.pid, signal.SIGHUP)
            server.kill()
            server.wait()
            self.assertFalse(alive(server.pid))

            self.assertTrue(alive(coordinator_pid), 'the coordinator died with the server')
            self.assertNotEqual(
                os.getsid(coordinator_pid), server_sid, 'the coordinator is still in the server session'
            )
            self.assertNotEqual(os.getpgid(coordinator_pid), server.pid)

            deadline = time.monotonic() + 240
            while any(r['state'] in {'QUEUED', *RUNNING} for r in batch.list_jobs(db)):
                self.assertLess(time.monotonic(), deadline, 'the queue did not finish without the server')
                time.sleep(0.5)
            rows = batch.list_jobs(db)
            self.assertEqual(sorted(r['state'] for r in rows), ['NEEDS_REVIEW'] * 2, rows)
            deadline = time.monotonic() + 30
            while alive(coordinator_pid):  # nothing left to do: the coordinator ends by itself
                self.assertLess(time.monotonic(), deadline, 'the coordinator did not exit after the queue drained')
                time.sleep(0.2)

    @staticmethod
    def kill_group(pid):
        try:
            os.killpg(pid, signal.SIGKILL)  # the coordinator leads its own group; its workers are in it too
        except (ProcessLookupError, PermissionError):
            pass


def path_without(directory, *tools):
    """A PATH made of one folder that has links to `tools` only, so everything else (systemd-inhibit) is missing."""
    for tool in tools:
        found = shutil.which(tool)
        if found:
            os.symlink(found, Path(directory) / tool)
    return str(directory)


@unittest.skipUnless(LINUX, 'systemd-inhibit is a Linux tool')
class MissingSystemdInhibitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()

    def test_keep_awake_without_systemd_inhibit_is_a_quiet_no_op(self):
        with patch.dict(os.environ, {'PATH': path_without(self.bin)}):
            self.assertIsNone(shutil.which('systemd-inhibit'))
            with system.keep_awake():
                pass

    @unittest.skipUnless(TESSERACT, 'the worker OCRs its own output, which needs tesseract (the nix-shell has it)')
    def test_the_queue_still_runs_to_the_end_without_systemd_inhibit(self):
        source = self.root / 'ho_so.pdf'
        build_pdf(source, 2, 'native')
        db = self.root / 'queue' / 'queue.sqlite3'
        ident = batch.enqueue(db, [source])[0]
        with (
            patch.dict(os.environ, {'PATH': path_without(self.bin, 'tesseract')}),
            patch('hmu.system.resources', return_value=ROOMY),
        ):
            self.assertIsNone(shutil.which('systemd-inhibit'))
            result = batch.run_queue(db, jobs=1, ocr_workers=1, render_workers=1)
        row = batch.get_job(db, ident)
        self.assertEqual(row['state'], 'NEEDS_REVIEW', row)
        self.assertTrue(Path(row['result']['output']).is_file())
        self.assertEqual(result['max_active_jobs'], 1)


class KeepAwakeNoticeTests(unittest.TestCase):
    """The coordinator's stderr goes to coordinator.log, so a refused inhibitor must reach the user through the queue status."""

    def run_queue_with(self, notice, admit_message=''):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'ho_so.pdf'
            build_pdf(source, 1, 'native')
            db = Path(temp) / 'queue' / 'queue.sqlite3'
            batch.enqueue(db, [source])
            stop, statuses, admitted = threading.Event(), [], []
            real_save = store.save_json

            def spy(path, data, *args, **kwargs):
                if Path(path).name == 'coordinator_status.json':
                    statuses.append(dict(data))
                return real_save(path, data, *args, **kwargs)

            def admit(db_path, active, *args, **kwargs):
                if admitted:  # second round: the fake worker is finished, stop the loop
                    stop.set()
                    return '', 0
                admitted.append(1)
                active['fake'] = {'process': MagicMock(), 'attempt_id': 'a', 'started': time.monotonic()}
                return admit_message, 1

            def reap(db_path, active, *args, **kwargs):
                active.clear()
                return True

            @contextmanager
            def keep_awake():
                yield notice

            with (
                patch('hmu.batch.coordinator._admit_pending_workers', admit),
                patch('hmu.batch.coordinator._reap_active_workers', reap),
                patch('hmu.system.keep_awake', keep_awake),
                patch('hmu.system.resources', return_value=ROOMY),
                patch.object(store, 'save_json', spy),
            ):
                batch.run_queue(db, jobs=1, ocr_workers=1, render_workers=1, stop_event=stop)
        return statuses

    def test_the_refusal_is_in_the_status_while_the_queue_runs_and_gone_when_it_stops(self):
        statuses = self.run_queue_with(linux.INHIBIT_FAILED)
        running = [s for s in statuses if s['pid']]
        self.assertTrue(running)
        self.assertEqual({s['message'] for s in running}, {linux.INHIBIT_FAILED})
        self.assertEqual(statuses[-1]['pid'], None)
        self.assertEqual(statuses[-1]['message'], '')

    def test_nothing_is_added_when_the_machine_is_held_awake_or_the_platform_says_nothing(self):
        for notice in ('', None):
            with self.subTest(notice=notice):
                self.assertEqual({s['message'] for s in self.run_queue_with(notice)}, {''})

    def test_a_waiting_message_is_not_hidden_by_the_notice(self):
        statuses = self.run_queue_with(linux.INHIBIT_FAILED, admit_message='Chờ cắm nguồn điện để chạy không giám sát.')
        self.assertEqual(statuses[0]['message'], 'Chờ cắm nguồn điện để chạy không giám sát.')


# A tesseract that has English only, as real tesseract reports it when `-l vie+eng` cannot load `vie`.
TESSERACT_WITHOUT_VIE = """#!/bin/sh
case "$*" in
  *--version*) echo "tesseract 5.3.4"; exit 0 ;;
  *--list-langs*) echo 'List of available languages in "/usr/share/tessdata/" (2):'; echo eng; echo osd; exit 0 ;;
esac
echo "Error opening data file /usr/share/tessdata/vie.traineddata" >&2
echo "Please make sure the TESSDATA_PREFIX environment variable is set to your \\"tessdata\\" directory." >&2
echo "Failed loading language 'vie'" >&2
echo "Tesseract couldn't load any languages!" >&2
echo "Could not initialize tesseract." >&2
exit 1
"""


@unittest.skipUnless(LINUX, 'a shell script stands in for tesseract')
class TesseractWithoutVietnameseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        bin_dir = self.root / 'bin'
        bin_dir.mkdir()
        shim = bin_dir / 'tesseract'
        shim.write_text(TESSERACT_WITHOUT_VIE)
        shim.chmod(0o755)
        patcher = patch.dict(os.environ, {'PATH': str(bin_dir)})
        patcher.start()
        self.addCleanup(patcher.stop)
        ocr.ocr_settings_fingerprint.cache_clear()  # it may have been computed with the real tesseract
        self.addCleanup(ocr.ocr_settings_fingerprint.cache_clear)
        self.scan = self.root / 'scan.pdf'
        build_pdf(self.scan, 1, 'scan')

    def test_ocr_says_in_vietnamese_that_the_vietnamese_data_is_missing(self):
        with self.assertRaises((RuntimeError, OSError, ValueError)) as caught:
            ocr.ocr_pdf_pages(self.scan, [1])
        assert_clear_vietnamese(self, caught.exception, r'(?i)\bvie\b|tiếng Việt')

    def test_preparing_a_scan_fails_instead_of_passing_it_on_without_ocr(self):
        job = self.root / 'job'
        with self.assertRaises((RuntimeError, OSError, ValueError)) as caught:
            pipeline.prepare(self.scan, job, study_id='NOVIE')
        assert_clear_vietnamese(self, caught.exception, r'(?i)\bvie\b|tiếng Việt')
        self.assertFalse((job / 'review.json').exists(), 'a scan page must not get a review without OCR')


if __name__ == '__main__':
    unittest.main()
