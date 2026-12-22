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
    def test_uses_tesseract(self):
        self.launch(r'/nowhere/Tesseract.EXE', 'page.png', 'stdout', '-l', 'vie+eng', 'tsv')
    def test_tesseract_probe(self):
        self.launch('/nowhere/tesseract', '--version')
    def test_quiet(self):
        pass
    def launch(self, *command):
        try:  # the command does not exist: nothing real runs, but Popen is still asked
            subprocess.Popen(command).wait()
        except OSError:
            pass
'''


class RecordTests(unittest.TestCase):
    def test_records_the_tests_that_start_powershell_or_tesseract_ocr(self):
        popen, path = subprocess.Popen, list(sys.path)
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            (Path(tmp) / 'test_sample_ocr.py').write_text(SAMPLE, encoding='utf8')
            try:
                ids = real_ocr_tests.record(tmp)
            finally:
                sys.path[:] = path
                sys.modules.pop('test_sample_ocr', None)
        self.assertEqual([i.rsplit('.', 1)[1] for i in ids], ['test_uses_ocr', 'test_uses_ocr_by_path', 'test_uses_tesseract'])
        self.assertIs(subprocess.Popen, popen)


if __name__ == '__main__':
    unittest.main()
