"""tests/e2e: the scripts stay one `async (page) => {...}` for the Playwright MCP, paths join per platform, make_data.py runs anywhere."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
E2E = ROOT / 'tests' / 'e2e'
NODE = shutil.which('node')
DATA_SCRIPTS = ('func.js', 'ui.js', 'perf_single.js')  # the scripts that open files from the make_data.py folder

COMPILE = """
const vm = require('vm'), fs = require('fs');
for (const file of process.argv.slice(1)) {
  const fn = vm.runInThisContext('(' + fs.readFileSync(file, 'utf8') + '\\n)', {filename: file});
  if (typeof fn !== 'function' || fn.constructor.name !== 'AsyncFunction') throw new Error(file + ' is not an async function');
}
"""
JOIN = """
const [prelude, env] = process.argv.slice(1);
try {
  const make = new Function('process', prelude + '; return dataPath("singles", "old_func.pdf");');
  console.log(JSON.stringify({path: make({env: JSON.parse(env)})}));
} catch (e) { console.log(JSON.stringify({error: e.message})); }
"""


def node(code, *args):
    done = subprocess.run([NODE, '-e', code, *args], capture_output=True, text=True, encoding='utf8', check=False)
    return done


def prelude(script):
    """The lines of `script` from `const DATA_DIR` to `const dataPath`: the code that decides where the data files are."""
    source = (E2E / script).read_text(encoding='utf8')
    found = re.search(r'^[ \t]*const DATA_DIR = .*?^[ \t]*const dataPath = .*?$', source, re.DOTALL | re.MULTILINE)
    assert found, script
    return found.group(0)


@unittest.skipUnless(NODE, 'node is needed to evaluate the e2e scripts')
class E2eScriptTests(unittest.TestCase):
    def test_every_script_is_still_one_async_function(self):
        done = node(COMPILE, *(str(p) for p in sorted(E2E.glob('*.js'))))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_no_script_builds_a_data_path_with_a_fixed_backslash(self):
        for script in DATA_SCRIPTS:
            source = (E2E / script).read_text(encoding='utf8')
            self.assertNotIn("DATA_DIR + ", source, script)
            self.assertNotIn("'singles\\\\'", source, script)
            self.assertIn('dataPath(', source, script)

    def test_data_paths_follow_the_style_of_data_dir(self):
        cases = [
            ({'HMU_E2E_DATA_DIR': '/tmp/hmu e2e'}, '/tmp/hmu e2e/singles/old_func.pdf'),
            ({'HMU_E2E_DATA_DIR': '/tmp/hmu e2e/'}, '/tmp/hmu e2e/singles/old_func.pdf'),
            ({'HMU_E2E_DATA_DIR': 'C:\\data\\x'}, 'C:\\data\\x\\singles\\old_func.pdf'),
            ({'HMU_E2E_DATA_DIR': 'C:\\data\\x\\'}, 'C:\\data\\x\\singles\\old_func.pdf'),
            ({'HMU_E2E_DATA_DIR': 'C:/data/x'}, 'C:/data/x/singles/old_func.pdf'),
        ]
        for script in DATA_SCRIPTS:
            for env, expected in cases:
                with self.subTest(script=script, env=env):
                    done = node(JOIN, prelude(script), json.dumps(env))
                    self.assertEqual(json.loads(done.stdout), {'path': expected}, done.stderr)

    def test_an_unset_data_dir_is_refused_at_once(self):
        for script in DATA_SCRIPTS:
            with self.subTest(script=script):
                done = node(JOIN, prelude(script), '{}')
                self.assertIn('Set DATA_DIR', json.loads(done.stdout)['error'])

    def test_the_old_windows_constant_still_joins_like_before(self):
        # in the MCP the constant is edited by hand: 'C:\\data\\' gave DATA_DIR + 'singles\\' + side + '_func.pdf'
        source = prelude('func.js').replace("'SET_DATA_DIR\\\\'", "'C:\\\\data\\\\'")
        done = node(JOIN, source, '{}')
        self.assertEqual(json.loads(done.stdout), {'path': 'C:\\data\\singles\\old_func.pdf'}, done.stderr)

    def test_the_runner_refuses_bad_use_before_it_needs_a_browser(self):
        run = str(E2E / 'run.mjs')
        for args, text in (
            ([], 'usage'),
            (['nonexistent.js'], 'cannot read'),
            ([str(E2E / 'README.md')], 'cannot load'),
            ([str(E2E / 'ui.js'), '--side', 'sideways'], '--side'),
        ):
            with self.subTest(args=args):
                done = subprocess.run([NODE, run, *args], capture_output=True, text=True, encoding='utf8', check=False)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn(text, done.stderr)
        self.assertEqual(subprocess.run([NODE, run, '--help'], capture_output=True, check=False).returncode, 0)


class MakeDataTests(unittest.TestCase):
    def test_make_data_builds_what_the_scripts_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            done = subprocess.run(
                [sys.executable, '-X', 'utf8', str(E2E / 'make_data.py'), tmp],
                capture_output=True,
                text=True,
                encoding='utf8',
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            data = Path(tmp)
            for name in (
                'not_a_pdf.bin',
                'single_30trang.pdf',
                'singles/old_func.pdf',
                'singles/new_1.pdf',
                'singles/old_3.pdf',
            ):
                self.assertTrue((data / name).is_file(), name)
            self.assertEqual(len(list((data / 'corpus').rglob('*.pdf'))), 5)
            for side in ('old', 'new'):
                config = json.loads((data / f'jobs_{side}' / 'workspace_config.json').read_text(encoding='utf8'))
                for key in ('workspace_dir', 'data_root', 'data_deidentified'):
                    self.assertTrue(Path(config[key]).is_absolute() and Path(config[key]).is_dir(), (side, key))
                self.assertEqual(len(list(Path(config['data_root']).rglob('*.pdf'))), 5)
                self.assertEqual(list(Path(config['data_deidentified']).iterdir()), [])


if __name__ == '__main__':
    unittest.main()
