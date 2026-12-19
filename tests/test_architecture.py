"""Guards for the hmu package layout: stubs at the root, no import cycles, OS checks in one place."""

import ast
import importlib
import pkgutil
import unittest
from pathlib import Path

import hmu
from hmu import fingerprint

REPO_ROOT = Path(__file__).resolve().parents[1]
HMU_DIR = REPO_ROOT / 'hmu'
# Old root modules that moved into hmu/. Each task that moves a file adds it here.
STUBS = [
    'error_pipeline',
    'batch_runtime',
    'ocr_helper',
    'hmu_recognizers',
    'deid_rules',
    'engine',
    'output_qc',
    'batch',
    'batch_worker',
    'delivery',
    'case_approval',
    'updater',
]
STUB_TARGETS = {
    'error_pipeline': 'hmu/errors.py',
    'batch_runtime': 'hmu/system/',
    'ocr_helper': 'hmu/ocr/',
    'hmu_recognizers': 'hmu/detect/recognizers.py',
    'deid_rules': 'hmu/detect/page_rules.py',
    'engine': 'hmu/detect/',
    'output_qc': 'hmu/qc.py',
    'batch': 'hmu/batch/',
    'batch_worker': 'hmu/batch/worker.py',
    'delivery': 'hmu/delivery.py',
    'case_approval': 'hmu/case_approval.py',
    'updater': 'hmu/updater.py',
}


def hmu_files():
    return sorted(p for p in HMU_DIR.rglob('*.py'))


def module_name(path):
    parts = list(path.relative_to(REPO_ROOT).with_suffix('').parts)
    return '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)


def top_level_imports(body):
    """Import nodes that run when the module loads: skips function bodies, keeps class, if and try blocks."""
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
        elif not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for field in ('body', 'orelse', 'finalbody', 'handlers'):
                yield from top_level_imports(getattr(node, field, []))


def import_graph():
    files = {module_name(p): p for p in hmu_files()}
    graph = {}
    for name, path in files.items():
        package = name if path.name == '__init__.py' else name.rpartition('.')[0]
        edges = set()
        for node in top_level_imports(ast.parse(path.read_text(encoding='utf8')).body):
            if isinstance(node, ast.Import):
                bases = [(alias.name, []) for alias in node.names]
            else:
                base = node.module or ''
                if node.level:
                    root = '.'.join(package.split('.')[: len(package.split('.')) - node.level + 1])
                    base = f'{root}.{base}' if base else root
                bases = [(base, [alias.name for alias in node.names])]
            for base, names in bases:
                for target in [base] + [f'{base}.{n}' for n in names]:
                    if target in files and target != name:
                        edges.add(target)
        graph[name] = edges
    return graph


def find_cycle(graph):
    state, stack = {}, []

    def visit(name):
        state[name] = 'open'
        stack.append(name)
        for nxt in sorted(graph[name]):
            if state.get(nxt) == 'open':
                return stack[stack.index(nxt) :] + [nxt]
            if nxt not in state and (cycle := visit(nxt)):
                return cycle
        stack.pop()
        state[name] = 'done'
        return None

    for name in sorted(graph):
        if name not in state and (cycle := visit(name)):
            return cycle
    return None


def hmu_module_names():
    return [m.name for m in pkgutil.walk_packages(hmu.__path__, 'hmu.') if not m.name.endswith('__main__')]


class ArchitectureTests(unittest.TestCase):
    def test_old_root_modules_are_stubs_pointing_to_hmu(self):
        for name in STUBS:
            with self.subTest(name):
                self.assertEqual(len((REPO_ROOT / f'{name}.py').read_text(encoding='utf8').splitlines()), 1)
                with self.assertRaises(ImportError) as caught:
                    importlib.import_module(name)
                self.assertIn('hmu', str(caught.exception))
                self.assertIn(STUB_TARGETS[name], str(caught.exception))

    def test_root_python_files_are_app_and_stubs(self):
        self.assertEqual({p.name for p in REPO_ROOT.glob('*.py')}, {'app.py'} | {f'{s}.py' for s in STUBS})

    def test_processing_fingerprint_covers_all_detection_code(self):
        def code(*dirs):
            return {p.relative_to(REPO_ROOT).as_posix() for d in dirs for p in (HMU_DIR / d).rglob('*.py')}

        expected = code('detect', 'pdf', 'ocr', 'jobs') | {'hmu/qc.py', 'hmu/batch/worker.py', 'hmu/__init__.py'}
        self.assertEqual(set(fingerprint.code_hashes(fingerprint.PROCESSING)), expected)
        self.assertEqual(set(fingerprint.code_hashes(fingerprint.VERIFIER)), expected - {'hmu/batch/worker.py'})

    def test_no_import_cycles_between_hmu_modules(self):
        cycle = find_cycle(import_graph())
        self.assertIsNone(cycle, 'import cycle: ' + ' -> '.join(cycle or []))

    def test_os_checks_live_only_in_system_and_ocr(self):
        for path in hmu_files():
            if path.relative_to(HMU_DIR).parts[0] in ('system', 'ocr'):
                continue
            text = path.read_text(encoding='utf8')
            with self.subTest(str(path.relative_to(REPO_ROOT))):
                self.assertNotIn('os.name', text)
                self.assertNotIn('sys.platform', text)

    def test_every_hmu_module_imports(self):
        for name in hmu_module_names():
            with self.subTest(name):
                importlib.import_module(name)

    def test_every_hmu_module_says_what_it_does(self):
        for name in ['hmu'] + hmu_module_names():
            with self.subTest(name):
                self.assertTrue((importlib.import_module(name).__doc__ or '').strip())

    def test_fingerprints_cover_only_real_code(self):
        for label in ('PROCESSING', 'VERIFIER', 'RULES'):
            hashes = fingerprint.code_hashes(getattr(fingerprint, label))
            self.assertTrue(hashes, label)
            for rel in hashes:
                with self.subTest(f'{label}: {rel}'):
                    text = (REPO_ROOT / rel).read_text(encoding='utf8')
                    self.assertFalse(text.startswith('raise ImportError'), 'a stub is not code')
        for label in ('PROCESSING', 'VERIFIER'):
            self.assertIn('hmu/__init__.py', fingerprint.code_hashes(getattr(fingerprint, label)), label)
        found = fingerprint.code_hashes(('hmu/**/*.py',))  # glob form, used once files move into hmu/
        self.assertIn('hmu/fingerprint.py', found)
        self.assertEqual(list(found), sorted(found))
        with self.assertRaises(FileNotFoundError):  # a renamed file must not silently drop out of a fingerprint
            fingerprint.code_hashes(('no_such_module.py',))
