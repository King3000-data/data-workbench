"""start.py: quiet first-time setup, no reinstall when healthy, one clear failure."""
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


def launcher():
    path = Path(__file__).resolve().parents[1] / 'start.py'
    spec = importlib.util.spec_from_file_location('dw_start_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StartTests(unittest.TestCase):
    def setUp(self):
        self.m = launcher()
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.venv = root / '.venv'
        self.python = self.venv / ('Scripts/python.exe' if self.m.os.name == 'nt' else 'bin/python')
        self.patches = [patch.object(self.m, 'ROOT', root), patch.object(self.m, 'VENV', self.venv),
                        patch.object(self.m, 'PYTHON', self.python), patch.object(self.m, 'say', lambda *_: None),
                        patch.object(self.m, 'add_optional', lambda *_: None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def make_python(self):
        self.python.parent.mkdir(parents=True)
        self.python.touch()

    def test_healthy_environment_skips_pip(self):
        self.make_python()
        with patch.object(self.m, 'run', return_value=(True, '[]')) as run:
            self.assertEqual(self.m.prepare(), self.python)
        self.assertEqual(run.call_count, 1)  # only the package check

    def test_missing_package_installs_then_verifies(self):
        self.make_python()
        answers = [(True, '["ftfy"]'), (True, ''), (False, 'first method failed'), (True, ''), (True, '[]')]
        with patch.object(self.m, 'run', side_effect=answers):
            self.assertEqual(self.m.prepare(), self.python)

    def test_creates_environment_with_the_first_usable_python(self):
        def run(cmd, timeout=900):
            if cmd[0] == 'old':
                return False, 'too old'
            if 'venv' in cmd:
                self.make_python()
                return True, ''
            return True, '[]'
        with patch.object(self.m, 'pythons', return_value=[['old'], ['new']]), patch.object(self.m, 'run', side_effect=run):
            self.assertEqual(self.m.prepare(), self.python)

    def test_total_install_failure_raises_once(self):
        self.make_python()
        with patch.object(self.m, 'run', side_effect=[(True, '["ftfy"]'), (False, 'no pip'), (False, 'one'), (False, 'two')]):
            with self.assertRaisesRegex(SystemExit, 'could not be installed'):
                self.m.prepare()

    def test_optional_speedups_never_block_and_are_tried_once(self):
        self.patches[-1].stop()
        self.patches.pop()
        self.venv.mkdir(parents=True)
        calls = []
        def run(cmd, timeout=900):
            calls.append(cmd)
            return False, 'offline'
        with patch.object(self.m, 'run', side_effect=run):
            self.m.add_optional(self.python)          # import check fails, install fails: no exception
            self.m.add_optional(self.python)          # second start: nothing tried again
        self.assertEqual(len(calls), 2)
        self.assertTrue(any('pip' in c for c in calls))

    def test_package_limits_match_requirements(self):
        text = (Path(__file__).resolve().parents[1] / 'requirements.txt').read_text()
        for name in self.m.PACKAGES:
            self.assertIn(name, text)
        self.assertIn('pandas>=2.2,<3', text)  # the protected workflow is verified on pandas 2.x
