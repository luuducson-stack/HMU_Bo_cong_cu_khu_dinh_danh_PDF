"""The coordinator and its workers start as modules of the hmu package, from the tool folder."""

from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import fitz

from hmu import REPO_ROOT


class QueueSpawnTests(unittest.TestCase):
    def setUp(self):
        from hmu.batch import coordinator

        self.coordinator = coordinator
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / 'queue' / 'queue.sqlite3'

    def test_coordinator_starts_from_the_tool_folder(self):
        with patch('hmu.batch.coordinator.subprocess.Popen') as popen:
            self.coordinator.start_background(self.db)
        args, kwargs = popen.call_args
        self.assertEqual(kwargs['cwd'], REPO_ROOT)
        command = args[0]
        start = command.index('-m')
        self.assertEqual(command[start : start + 3], ['-m', 'hmu.batch', 'run'])

    def test_worker_starts_from_the_tool_folder(self):
        from hmu import batch

        source = Path(self.temp.name) / 'source.pdf'
        with fitz.open() as doc:
            doc.new_page(width=240, height=180).insert_text((20, 40), 'Clinical stable')
            doc.save(source)
        ident = batch.enqueue(self.db, [source])[0]
        gib = 1024**3
        stats = dict(available_ram=8 * gib, batch_rss=0, free_disk=20 * gib, total_ram=16 * gib)
        active = {}
        with patch('hmu.system.ManagedProcess') as managed:
            self.coordinator._admit_pending_workers(
                self.db,
                active,
                batch.list_jobs(self.db),
                jobs=1,
                ocr_workers=1,
                render_workers=1,
                stats=stats,
                disk_reserve=0,
                stop_event=threading.Event(),
            )
        request = Path(batch.get_job(self.db, ident)['job_dir']) / f"request_{active[ident]['attempt_id']}.json"
        args, kwargs = managed.call_args
        self.assertEqual(args[0], self.coordinator.worker_command(request))
        self.assertEqual(kwargs['cwd'], REPO_ROOT)

    def test_queue_entry_points_answer_help(self):
        for module in ('hmu.batch', 'hmu.batch.worker'):
            with self.subTest(module):
                done = subprocess.run(
                    [sys.executable, '-X', 'utf8', '-m', module, '--help'], cwd=REPO_ROOT, capture_output=True
                )
                self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == '__main__':
    unittest.main()
