"""The CI helper scripts under .github/scripts keep their rules: what fails a parity run, what a CI runner may report, what func.js may differ in."""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / '.github' / 'workflows' / 'nixos.yml'
BASH = shutil.which('bash')
LINUX = sys.platform.startswith('linux')


def step_text(name):
    """The text of the workflow step `- name: <name>` (up to the next step), without a YAML parser."""
    text = WORKFLOW.read_text(encoding='utf8')
    start = text.index(f'- name: {name}\n')
    end = re.search(r'^      - ', text[start + 1 :], re.MULTILINE)
    return text[start : start + 1 + end.start()] if end else text[start:]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / '.github' / 'scripts' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ParityRuleTests(unittest.TestCase):
    def test_audit_difference_is_information_only_for_ocr_cases(self):
        parity_check = load('parity_check')
        lines = [
            'scan50/input.pdf: audit report differs',
            'mixed10/input.pdf: audit report differs',
            'native10/input.pdf: audit report differs',
            'scan50/input.pdf page 3: output raster differs',
            'case50/doc_001.pdf page 1: proposals differ; only in A []; only in B []',
            'vector20/input.pdf: only in A',
        ]
        failures, information = parity_check.classify(lines)
        self.assertEqual(information, lines[:2])
        self.assertEqual(failures, lines[2:])

    def test_summary_names_the_state_of_every_case(self):
        parity_check = load('parity_check')
        failures, information = parity_check.classify(
            ['scan50/input.pdf: audit report differs', 'native10/input.pdf page 2: output raster differs']
        )
        rows = parity_check.summary(['native10', 'scan50', 'case50'], failures, information)
        self.assertEqual(
            [row.split(None, 1)[1] for row in rows],
            ['FAIL (1 difference(s))', 'EQUAL (audit report differs: information)', 'EQUAL'],
        )


class FieldCheckTests(unittest.TestCase):
    BLOCK = (
        'noise\n===== TÓM TẮT: chép khối này gửi lại =====\nMáy: Linux x86_64\nKết quả: 5 đạt, {n} không đạt, chạy 3 phút\n'
        '{lines}===== HẾT =====\n'
    )

    def test_only_the_desktop_line_is_expected_on_a_runner(self):
        field_check = load('field_check')
        lines = '[KHONG DAT] Thư mục Desktop công cụ sẽ dùng: ~/Desktop (chưa có)\n'
        counts, expected, unexpected, problems = field_check.check(self.BLOCK.format(n=1, lines=lines))
        self.assertEqual((len(expected), unexpected, problems), (1, [], []))
        self.assertTrue(counts.startswith('Kết quả: 5 đạt'))

    def test_any_other_failed_line_and_a_missing_block_are_reported(self):
        field_check = load('field_check')
        lines = '[KHONG DAT] Unit test: Ran 3 tests; FAILED (errors=1)\n'
        _, _, unexpected, _ = field_check.check(self.BLOCK.format(n=1, lines=lines))
        self.assertEqual(unexpected, [lines.strip()])
        self.assertTrue(field_check.check('the script stopped early\n')[3])


class FuncDiffTests(unittest.TestCase):
    def test_data_folder_separators_ids_and_sides_are_normalised(self):
        func_diff = load('func_diff')
        windows = {'a': 'C:\\hmu_e2e\\ws_old\\Data_Root', 'b': 'job 0123456789abcdef0123456789abcdef at 2026-12-22T10:00:00'}
        linux = {'a': '/tmp/e2e/ws_old/Data_Root', 'b': 'job fedcba9876543210fedcba9876543210 at 2026-12-23 11:00:00'}
        same, diffs = func_diff.differences(windows, linux, '/tmp/e2e')
        self.assertEqual((same, diffs), (2, []))

    def test_a_changed_value_is_reported_with_its_key(self):
        func_diff = load('func_diff')
        same, diffs = func_diff.differences({'x': {'y': ['one']}}, {'x': {'y': ['two']}}, '/tmp/e2e')
        self.assertEqual((same, diffs), (0, [('x.y[0]', 'one', 'two')]))

    def test_toast_lists_match_when_one_contains_the_other_in_order(self):
        func_diff = load('func_diff')
        windows = {'after': {'toasts': ['b', 'c']}, 'other': {'toasts': ['x', 'y']}}
        linux = {'after': {'toasts': ['a', 'b', 'c']}, 'other': {'toasts': ['y', 'x']}}
        _, diffs = func_diff.differences(windows, linux, '/tmp/e2e')
        self.assertEqual([key for key, _, _ in diffs], ['other.toasts[0]', 'other.toasts[1]'])

    def test_source_fingerprint_is_not_compared_and_only_listed_values_are_allowed(self):
        func_diff = load('func_diff')
        _, diffs = func_diff.differences(
            {'audit': 'source_fingerprint=' + 'a' * 64}, {'audit': 'source_fingerprint=' + 'b' * 64}, '/tmp/e2e'
        )
        self.assertEqual(diffs, [])
        self.assertIsNotNone(func_diff.explain('F1_home.heading', 'Windows 11 Desktop Workspace', 'NixOS Desktop Workspace'))
        self.assertIsNone(func_diff.explain('F1_home.heading', 'Windows 11 Desktop Workspace', 'Something else'))
        self.assertIsNone(func_diff.explain('F3_single.audit', 'a', 'b'))


@unittest.skipUnless(LINUX and BASH, 'the step script runs with bash and stand-ins for the programs')
class TesseractLanguageStepTests(unittest.TestCase):
    """The CI step "versions and programs" must fail when Tesseract lacks `vie` or `eng`."""

    def run_step(self, languages):
        scripts = re.findall(r"--run '\n(.*?)\n\s*'", step_text('versions and programs'), re.DOTALL)
        script = next(one for one in scripts if 'list-langs' in one)
        stand_ins = {
            'tesseract': 'if [ "$1" = --list-langs ]; then echo "List of available languages (3):"; '
            f'for l in {languages}; do echo $l; done; else echo tesseract 5.5.0; fi',
            **{name: 'exit 0' for name in ('zenity', 'xdg-user-dir', 'xdg-open', 'systemd-inhibit')},
        }
        with tempfile.TemporaryDirectory() as temp:
            for name, body in stand_ins.items():
                (Path(temp) / name).write_text(f'#!/bin/sh\n{body}\n')
                (Path(temp) / name).chmod(0o755)
            env = {**os.environ, 'PATH': temp + os.pathsep + os.environ['PATH']}
            done = subprocess.run([BASH, '-c', script], env=env, capture_output=True, text=True, encoding='utf8', check=False)
        return done.returncode, done.stdout

    def test_both_languages_pass(self):
        code, out = self.run_step('eng osd vie')
        self.assertEqual(code, 0, out)
        self.assertIn('LANGS OK (vie, eng)', out)

    def test_a_missing_language_fails_the_step(self):
        for languages in ('eng osd', 'osd vie', 'osd'):
            code, out = self.run_step(languages)
            self.assertNotEqual(code, 0, languages)
            self.assertNotIn('LANGS OK', out)


class KvmStepTests(unittest.TestCase):
    """The VM job must not be green when the VM never booted: no usable /dev/kvm fails the job, it is not a skip."""

    def test_no_later_step_is_skipped_by_a_kvm_output_and_the_step_does_not_only_warn(self):
        text = WORKFLOW.read_text(encoding='utf8')
        self.assertNotIn('steps.kvm', text)
        self.assertNotIn('::warning::', step_text('KVM on this runner'))

    @unittest.skipUnless(LINUX and BASH, 'the guard line runs with bash')
    def test_the_guard_fails_without_a_writable_kvm_device_and_passes_with_one(self):
        guard = next(line for line in step_text('KVM on this runner').splitlines() if '[ -w /dev/kvm ]' in line)
        with tempfile.TemporaryDirectory() as temp:
            device = Path(temp) / 'kvm'

            def run():
                script = guard.replace('/dev/kvm', device.as_posix())
                return subprocess.run([BASH, '-c', script], capture_output=True, text=True, encoding='utf8', check=False)

            missing = run()
            self.assertEqual(missing.returncode, 1)
            self.assertIn('::error::', missing.stdout)
            device.write_text('')
            self.assertEqual(run().returncode, 0)


if __name__ == '__main__':
    unittest.main()
