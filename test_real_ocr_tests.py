import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from benchmarks import real_ocr_tests

# Harmless real commands: the trailing words only have to look like the OCR launch.
SAMPLE = '''import subprocess, sys, unittest
class Sample(unittest.TestCase):
    def test_uses_ocr(self):
        subprocess.Popen([sys.executable, '-c', 'pass', 'powershell', '-File']).wait()
    def test_uses_ocr_by_path(self):
        subprocess.Popen([sys.executable, '-c', 'pass', r'C:\\x\\PowerShell.EXE', '-file']).wait()
    def test_language_probe(self):
        subprocess.run([sys.executable, '-c', 'pass', 'powershell', '-Command'])
    def test_quiet(self):
        pass
'''


class RecordTests(unittest.TestCase):
    def test_records_the_test_that_starts_powershell_ocr(self):
        popen, path = subprocess.Popen, list(sys.path)
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            (Path(tmp) / 'test_sample_ocr.py').write_text(SAMPLE, encoding='utf8')
            try:
                ids = real_ocr_tests.record(tmp)
            finally:
                sys.path[:] = path
                sys.modules.pop('test_sample_ocr', None)
        self.assertEqual([i.rsplit('.', 1)[1] for i in ids], ['test_uses_ocr', 'test_uses_ocr_by_path'])
        self.assertIs(subprocess.Popen, popen)


if __name__ == '__main__':
    unittest.main()
