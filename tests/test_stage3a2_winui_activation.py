"""Stage 3A.2: WinUI HWND discovery is independent of foreground rights.

Execute the actual production method via AST to avoid importing pystray,
COM and desktop-only dependencies on non-Windows test runners.
"""
from __future__ import annotations

import ast
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load_activation():
    path = ROOT / 'src' / 'headless_core.py'
    tree = ast.parse(path.read_text(encoding='utf-8'))
    owner = next(node for node in tree.body
                 if isinstance(node, ast.ClassDef) and node.name == 'HeadlessCore')
    method = next(node for node in owner.body
                  if isinstance(node, ast.FunctionDef)
                  and node.name == '_activate_winui_window')
    method.decorator_list = []  # Compile the actual body as a plain function.
    ns = {}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), 'exec'), ns)
    return ns['_activate_winui_window']


class FakeWindows:
    def __init__(self, windows, *, show_error=None, focus_error=None):
        # Entries: (hwnd, process_id, class_name, minimized, valid).
        self.windows = {entry[0]: entry for entry in windows}
        self.order = [entry[0] for entry in windows]
        self.show_error = show_error
        self.focus_error = focus_error
        self.calls = []

    def EnumWindows(self, callback, data):
        for hwnd in self.order:
            self.calls.append(('enum', hwnd))
            if callback(hwnd, data) is False:
                break

    def IsWindow(self, hwnd):
        return self.windows[hwnd][4]

    def GetWindowThreadProcessId(self, hwnd):
        return (0, self.windows[hwnd][1])

    def GetClassName(self, hwnd):
        return self.windows[hwnd][2]

    def IsIconic(self, hwnd):
        return self.windows[hwnd][3]

    def ShowWindow(self, hwnd, mode):
        self.calls.append(('show', hwnd, mode))
        if self.show_error is not None:
            raise self.show_error

    def SetForegroundWindow(self, hwnd):
        self.calls.append(('focus', hwnd))
        if self.focus_error is not None:
            raise self.focus_error

    def run(self, pid):
        fake_gui = types.SimpleNamespace(
            EnumWindows=self.EnumWindows, IsWindow=self.IsWindow,
            GetClassName=self.GetClassName, IsIconic=self.IsIconic,
            ShowWindow=self.ShowWindow, SetForegroundWindow=self.SetForegroundWindow,
        )
        fake_process = types.SimpleNamespace(
            GetWindowThreadProcessId=self.GetWindowThreadProcessId)
        with patch.dict(sys.modules, {'win32gui': fake_gui,
                                      'win32process': fake_process}):
            return load_activation()(pid)


class WinuiActivationTests(unittest.TestCase):
    def test_matching_visible_window_is_shown_and_focused(self):
        fake = FakeWindows([(100, 99, 'OtherApp', False, True),
                            (101, 42, 'WinUIDesktopWin32WindowClass', False, True),
                            (102, 42, 'WinUIDesktopWin32WindowClass', False, True)])
        self.assertTrue(fake.run(42))
        self.assertEqual(fake.calls, [
            ('enum', 100), ('enum', 101), ('show', 101, 5), ('focus', 101)])

    def test_minimized_window_uses_restore(self):
        fake = FakeWindows([(11, 42, 'WinUIDesktopWin32WindowClass', True, True)])
        self.assertTrue(fake.run(42))
        self.assertIn(('show', 11, 9), fake.calls)

    def test_foreground_denied_does_not_hide_found_hwnd(self):
        fake = FakeWindows([(11, 42, 'WinUIDesktopWin32WindowClass', False, True),
                            (12, 42, 'WinUIDesktopWin32WindowClass', False, True)],
                           focus_error=PermissionError('foreground denied'))
        self.assertTrue(fake.run(42))
        self.assertEqual(fake.calls, [('enum', 11), ('show', 11, 5), ('focus', 11)])

    def test_show_failure_still_allows_focus_attempt_and_reports_hwnd(self):
        fake = FakeWindows([(11, 42, 'WinUIDesktopWin32WindowClass', False, True)],
                           show_error=OSError('window state changed'))
        self.assertTrue(fake.run(42))
        self.assertEqual(fake.calls, [('enum', 11), ('show', 11, 5), ('focus', 11)])

    def test_unrelated_or_invalid_windows_are_not_activated(self):
        fake = FakeWindows([(10, 42, 'NotTheFrontend', False, True),
                            (11, 99, 'WinUIDesktopWin32WindowClass', False, True),
                            (12, 42, 'WinUIDesktopWin32WindowClass', False, False)])
        self.assertFalse(fake.run(42))
        self.assertFalse(any(call[0] in ('show', 'focus') for call in fake.calls))

    def test_desktop_child_bridge_alias_matches(self):
        fake = FakeWindows([(11, 42, 'SomeDesktopChildSiteBridgeHost', False, True)])
        self.assertTrue(fake.run(42))
        self.assertEqual(fake.calls, [('enum', 11), ('show', 11, 5), ('focus', 11)])


if __name__ == '__main__':
    unittest.main()
