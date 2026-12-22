"""UI-2B1 routing/path regression tests, safe outside Windows.

Tests the actual main.py dispatcher; extracts only one pure path-discovery
method from headless_core.py to avoid importing platform-only pystray/COM.
"""
import ast
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import main

ROOT = Path(__file__).resolve().parents[1]


class TestDefaultStartup(unittest.TestCase):
    def test_double_click_defaults_to_headless_with_initial_window(self):
        calls = []
        class FakeCore:
            def __init__(self, **kwargs): calls.append(('init', kwargs))
            def run(self): calls.append(('run', None))
        with patch.dict(sys.modules, {'headless_core': types.SimpleNamespace(HeadlessCore=FakeCore)}):
            with patch.object(main, '_acquire_single_instance', return_value=True):
                with patch.object(sys, 'argv', ['main.py']):
                    self.assertEqual(main.run_application(), 0)
        self.assertEqual(calls[0], ('init', {'launch_initial': True,
                                             'show_request_event': main._SHOW_REQUEST_EVENT,
                                             'install_shutdown_event': main._INSTALL_SHUTDOWN_EVENT}))
        self.assertEqual(calls[1][0], 'run')

    def test_tray_starts_headless_without_window(self):
        result = []
        class FakeCore:
            def __init__(self, **kwargs): result.append(kwargs)
            def run(self): pass
        with patch.dict(sys.modules, {'headless_core': types.SimpleNamespace(HeadlessCore=FakeCore)}):
            with patch.object(main, '_acquire_single_instance', return_value=True):
                with patch.object(sys, 'argv', ['main.py','--tray']):
                    self.assertEqual(main.run_application(), 0)
        self.assertFalse(result[0]['launch_initial'])

    def test_legacy_remains_opt_in(self):
        calls = []
        class FakeLegacy:
            def __init__(self, **kwargs): calls.append(('init', kwargs))
            def run(self): calls.append(('run', {}))
        with patch.dict(sys.modules, {'settings_app': types.SimpleNamespace(SettingsApp=FakeLegacy)}):
            with patch.object(main, '_acquire_single_instance', return_value=True):
                with patch.object(sys, 'argv', ['main.py', '--legacy-tk']):
                    self.assertEqual(main.run_application(), 0)
        self.assertEqual(calls, [('init', {'start_minimized': False}), ('run', {})])

    def test_preview_alias_still_routes_to_headless(self):
        calls = []
        class FakeCore:
            def __init__(self, **kwargs): calls.append(kwargs)
            def run(self): pass
        with patch.dict(sys.modules, {'headless_core': types.SimpleNamespace(HeadlessCore=FakeCore)}):
            with patch.object(main, '_acquire_single_instance', return_value=True):
                with patch.object(sys, 'argv', ['main.py','--winui-preview']):
                    self.assertEqual(main.run_application(), 0)
        self.assertTrue(calls[0]['launch_initial'])

    def test_conflicting_modes_rejected_without_launch(self):
        with patch.object(main, '_acquire_single_instance') as lock:
            with patch.object(sys, 'argv', ['main.py','--legacy-tk','--winui-preview']):
                self.assertEqual(main.run_application(), 2)
        lock.assert_not_called()

    def test_development_data_isolated_even_without_preview_flag(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.dict(os.environ, {'KNOCK_DEV_DATA_DIR': temp}):
                with patch.object(sys, 'argv', ['main.py']):
                    spec = importlib.util.spec_from_file_location('core_settings_ui2b1_isolated',
                                                                  ROOT / 'src' / 'core_settings.py')
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    self.assertEqual(mod._DATA_DIR, os.path.abspath(temp))


class TestWinuiDiscovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (ROOT / 'src' / 'headless_core.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        core = next(x for x in tree.body if isinstance(x, ast.ClassDef)
                    and x.name == 'HeadlessCore')
        method = next(x for x in core.body if isinstance(x, ast.FunctionDef)
                      and x.name == '_find_winui_exe')
        namespace = {'os': os, 'sys': sys, 'Path': Path,
                     '_BASE': str(ROOT)}
        exec(compile(ast.Module(body=[method], type_ignores=[]),
                     str(ROOT / 'src' / 'headless_core.py'), 'exec'), namespace)
        cls.lookup = staticmethod(namespace['_find_winui_exe'])
        cls.namespace = namespace

    def test_explicit_environment_path_takes_precedence(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / 'WinUI.exe'; exe.write_bytes(b'x')
            with patch.dict(os.environ, {'KNOCK_WINUI_EXE': str(exe)}):
                self.assertEqual(self.lookup(None), str(exe.resolve()))

    def test_bad_explicit_path_does_not_start_stale_debug_build(self):
        with patch.dict(os.environ, {'KNOCK_WINUI_EXE': '/missing/UI.exe'}):
            self.assertIsNone(self.lookup(None))

    def test_frozen_installer_candidate_is_resolved(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            exe = base / 'ui_winui' / 'Knock.UI' / 'Knock.UI.exe'
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b'x')
            with patch.dict(os.environ, {'KNOCK_WINUI_EXE': '', 'MSGNOTIFIER_WINUI_EXE': ''}):
                # Clear explicit override so packaged layout discovery is exercised.
                os.environ.pop('KNOCK_WINUI_EXE', None)
                os.environ.pop('MSGNOTIFIER_WINUI_EXE', None)
                with patch.object(sys, 'frozen', True, create=True):
                    with patch.object(sys, 'executable', str(base / 'Knock.exe')):
                        self.assertEqual(self.lookup(None), str(exe.resolve()))


if __name__ == '__main__':
    unittest.main()
