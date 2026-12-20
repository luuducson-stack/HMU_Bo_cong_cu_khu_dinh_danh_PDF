"""Per-file RAM reservation for the queue and the peak RSS a worker reports."""

import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import fakes
import fitz

from benchmarks.benchmark_workflow import build_pdf
from hmu import batch
from hmu.batch import coordinator, worker
from hmu.batch.store import GIB, QueueLimits

MIB = 1024**2


class EstimateTests(unittest.TestCase):
    def test_estimate_small_file(self):
        self.assertLessEqual(coordinator.peak_estimate({'pages': 10}, ocr_workers=4), 400 * MIB)

    def test_estimate_large_scan(self):
        # 697 MiB is the sampled peak of the real 71-page scan with 4 OCR workers (benchmarks/README.md).
        self.assertGreaterEqual(coordinator.peak_estimate({'pages': 71}, ocr_workers=4), 697 * MIB)

    def test_estimate_grows_with_pages_and_ocr_workers(self):
        small = coordinator.peak_estimate({'pages': 63}, ocr_workers=4)
        self.assertEqual(small, coordinator.peak_estimate({'pages': 63}, ocr_workers=1))  # serial OCR under 64 pages
        self.assertGreater(coordinator.peak_estimate({'pages': 64}, ocr_workers=4), small)
        self.assertGreater(
            coordinator.peak_estimate({'pages': 100}, ocr_workers=4),
            coordinator.peak_estimate({'pages': 100}, ocr_workers=2),
        )

    def test_estimate_clamped(self):
        self.assertEqual(coordinator.peak_estimate({'pages': 5000}, ocr_workers=4), QueueLimits.MAX_WORKER_PEAK_BYTES)
        self.assertGreaterEqual(
            coordinator.peak_estimate({'pages': 1}, ocr_workers=1), QueueLimits.MIN_WORKER_PEAK_BYTES
        )

    def test_unknown_page_count_falls_back_to_the_old_constant(self):
        for row in ({}, {'pages': None}, {'pages': 0}, {'pages': -3}, {'pages': 'x'}):
            with self.subTest(row=row):
                self.assertEqual(coordinator.peak_estimate(row, ocr_workers=4), QueueLimits.WORKER_PEAK_BYTES)


class AdmitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / 'queue' / 'queue.sqlite3'

    def enqueue(self, kind, pages, count):
        sources = []
        for n in range(count):
            path = self.root / f'src{n}' / f'{kind}{n}.pdf'
            path.parent.mkdir()
            build_pdf(path, pages, kind)
            with fitz.open(path) as doc:  # distinct bytes, or the queue marks the copies DUPLICATE
                doc[0].insert_text((40, 380), f'Copy {n}')
                doc.saveIncr()
            sources.append(path)
        batch.enqueue(self.db, sources)

    def admit(self, *, available, jobs, ocr_workers=1, total=12 * GIB):
        stats = {'available_ram': available, 'batch_rss': 0, 'free_disk': 50 * GIB, 'total_ram': total}
        active = {}
        with patch('hmu.system.ManagedProcess'):
            _, admitted = coordinator._admit_pending_workers(
                self.db,
                active,
                batch.list_jobs(self.db),
                jobs=jobs,
                ocr_workers=ocr_workers,
                render_workers=1,
                stats=stats,
                disk_reserve=0,
                stop_event=threading.Event(),
            )
        return admitted, stats

    def test_admit_three_small_with_2_5gib_available(self):
        self.enqueue('native', 10, 3)
        admitted, stats = self.admit(available=int(2.5 * GIB), jobs=3)
        self.assertEqual(admitted, 3)  # the fixed 512 MiB reservation admitted only 2
        # the books use the same estimate that was checked, not the constant
        each = coordinator.peak_estimate({'pages': 10}, ocr_workers=1)
        self.assertEqual(stats['available_ram'], int(2.5 * GIB) - 3 * each)
        self.assertEqual(stats['batch_rss'], 3 * each)

    def test_admit_refuses_big_scan_when_low(self):
        self.enqueue('native', 200, 1)  # the estimate depends on pages only, not on the kind
        self.assertEqual(self.admit(available=int(1.5 * GIB), jobs=1, ocr_workers=4)[0], 0)
        self.assertEqual(self.admit(available=int(1.5 * GIB), jobs=1, ocr_workers=1)[0], 0)

    def test_check_admits_small_file_the_constant_would_refuse(self):
        self.enqueue('native', 10, 1)
        self.assertEqual(self.admit(available=int(1.65 * GIB), jobs=1)[0], 1)  # 1.65 - 0.5 is below the 1.2 floor

    def test_check_refuses_big_file_the_constant_would_admit(self):
        self.enqueue('native', 200, 1)
        self.assertEqual(self.admit(available=2 * GIB, jobs=1, ocr_workers=4)[0], 0)  # 2.0 - 0.5 passes the floor

    def test_big_scan_reserves_more_than_the_old_constant(self):
        self.enqueue('native', 71, 1)
        admitted, stats = self.admit(available=8 * GIB, jobs=1, ocr_workers=4)
        self.assertEqual(admitted, 1)
        self.assertGreaterEqual(stats['batch_rss'], 697 * MIB)
        self.assertGreater(stats['batch_rss'], QueueLimits.WORKER_PEAK_BYTES)


class WorkerPeakTests(unittest.TestCase):
    def test_worker_result_has_peak_rss(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / 'queue' / 'queue.sqlite3'
            source = root / 'native3.pdf'
            build_pdf(source, 3, 'native')
            batch.enqueue(db, [source])
            row = batch.claim_next(db)
            with (
                fakes.patch_prepare_ocr(return_value={}),
                patch('hmu.qc.ocr_pdf_pages', return_value={n: ('Clinical stable', []) for n in (1, 2, 3)}),
            ):
                result = worker.process_job(row, ocr_workers=1, render_workers=1)
            self.assertGreater(result['peak_rss_bytes'], 0)
            self.assertEqual(result['peak_rss_bytes'], int(result['peak_rss_bytes']))

    def test_rss_is_sampled_at_most_once_per_second_and_once_before_the_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / 'queue' / 'queue.sqlite3'
            source = root / 'native3.pdf'
            build_pdf(source, 3, 'native')
            batch.enqueue(db, [source])
            row = batch.claim_next(db)
            now = [100.0]
            frozen = SimpleNamespace(**{name: getattr(time, name) for name in dir(time) if name != 'monotonic'}, monotonic=lambda: now[0])
            calls = []

            def tree_rss():
                calls.append(now[0])
                return 700_000_000 + len(calls)

            with (
                fakes.patch_prepare_ocr(return_value={}),
                patch('hmu.qc.ocr_pdf_pages', return_value={n: ('Clinical stable', []) for n in (1, 2, 3)}),
                patch.object(worker, 'time', frozen),
                patch.object(worker.system, 'tree_rss', tree_rss),
            ):
                result = worker.process_job(row, ocr_workers=1, render_workers=1)
            # Clock frozen: the first progress() samples, the many later ones do not, the final read always does.
            self.assertEqual(len(calls), 2)
            self.assertEqual(result['peak_rss_bytes'], 700_000_002)

    def test_old_result_without_peak_rss_still_publishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / 'queue' / 'queue.sqlite3'
            source = root / 'native1.pdf'
            build_pdf(source, 1, 'native')
            ident = batch.enqueue(db, [source])[0]
            batch.claim_next(db)
            batch.set_stage_result(db, ident, expected_state='PREPARING', result={'state': 'NEEDS_REVIEW', 'pages': 1})
            self.assertEqual(batch.get_job(db, ident)['state'], 'NEEDS_REVIEW')


if __name__ == '__main__':
    unittest.main()
