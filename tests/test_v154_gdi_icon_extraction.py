"""Regression tests: ctypes GDI icon extraction without win32ui/MFC."""
from __future__ import annotations

import ast
import ctypes
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import win_utils

ROOT = Path(__file__).resolve().parents[1]


class GdiIconExtractionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_win_utils_has_no_win32ui_dependency(self):
        src = (ROOT / 'src' / 'win_utils.py').read_text(encoding='utf-8')
        tree = ast.parse(src)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split('.')[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split('.')[0])
        self.assertNotIn('win32ui', imported)
        self.assertNotIn('win32con', imported)

    def test_hook_pystray_spec_and_builder_remediation_invariants(self):
        hook_spec = importlib.util.spec_from_file_location(
            'hook_pystray_test', ROOT / 'packaging' / 'hooks' / 'hook-pystray.py'
        )
        hook_mod = importlib.util.module_from_spec(hook_spec)
        hook_spec.loader.exec_module(hook_mod)
        self.assertEqual('py', hook_mod.module_collection_mode)

        spec_text = (ROOT / 'packaging' / 'Knock.spec').read_text(encoding='utf-8')
        self.assertNotIn("collect_data_files('tkinterdnd2')", spec_text)
        self.assertIn("os.path.join(_root, 'packaging', 'hooks')", spec_text)
        self.assertIn("'pywin'", spec_text)
        self.assertIn("'win32ui'", spec_text)

        builder_text = (ROOT / 'scripts' / 'build_installer.py').read_text(encoding='utf-8')
        self.assertIn("'--locked-mode'", builder_text)
        self.assertIn("'--no-restore'", builder_text)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows GDI test only')
    def test_shell_extract_icon_renders_256px_transparent_png_without_gdi_leak(self):
        explorer = Path(r'C:\Windows\explorer.exe')
        if not explorer.is_file():
            self.skipTest('explorer.exe missing')

        kernel32 = ctypes.windll.kernel32
        user32 = ctypes.windll.user32
        proc = kernel32.GetCurrentProcess()
        user32.GetGuiResources.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetGuiResources.restype = ctypes.c_uint

        warm = self.dir / 'warm.png'
        self.assertTrue(win_utils.extract_icon(str(explorer), str(warm), size=256))
        self.assertNotIn('win32ui', sys.modules)

        before = user32.GetGuiResources(proc, 0)
        for i in range(10):
            out = self.dir / f'explorer_{i}.png'
            self.assertTrue(win_utils.extract_icon(str(explorer), str(out), size=256))
        after = user32.GetGuiResources(proc, 0)
        self.assertLessEqual(after - before, 0)

        with Image.open(warm) as im:
            self.assertEqual((256, 256), im.size)
            self.assertEqual('RGBA', im.mode)
            self.assertIsNotNone(im.getchannel('A').getbbox())

    @unittest.skipUnless(sys.platform == 'win32', 'Windows GDI test only')
    def test_extract_icon_ex_fallback_path(self):
        explorer = Path(r'C:\Windows\explorer.exe')
        if not explorer.is_file():
            self.skipTest('explorer.exe missing')

        out = self.dir / 'fallback.png'
        with patch('win_utils._shell_extract_hicon', return_value=None):
            ok = win_utils.extract_icon(str(explorer), str(out), size=256)
        self.assertTrue(ok)
        with Image.open(out) as im:
            self.assertEqual((256, 256), im.size)
            self.assertIsNotNone(im.getchannel('A').getbbox())

    @unittest.skipUnless(sys.platform == 'win32', 'Windows GDI test only')
    def test_empty_alpha_channel_returns_none_and_destroys_hicon_once(self):
        # Create a 32x32 completely transparent/zero-alpha HICON.
        zero_hicon = ctypes.windll.user32.CreateIcon(
            None, 32, 32, 1, 32, b'\xff' * (32 * 32 // 8), b'\x00' * (32 * 32 * 4)
        )
        self.assertTrue(zero_hicon)
        destroy_calls = []
        orig_destroy = ctypes.windll.user32.DestroyIcon

        def tracked_destroy(handle):
            destroy_calls.append(handle)
            return orig_destroy(handle)

        out = self.dir / 'empty_alpha.png'
        with patch('win_utils._shell_extract_hicon', return_value=int(zero_hicon)), \
             patch.object(ctypes.windll.user32, 'DestroyIcon', side_effect=tracked_destroy):
            ok = win_utils.extract_icon('dummy.exe', str(out), size=32)

        self.assertFalse(ok)
        self.assertFalse(out.exists())
        self.assertEqual([int(zero_hicon)], destroy_calls)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows GDI test only')
    def test_gdi_failure_cleans_up_without_invalid_select_or_double_free(self):
        class Fn:
            def __init__(self, impl):
                self._impl = impl
            def __call__(self, *args):
                return self._impl(*args)

        class FakeGdi32:
            def __init__(self):
                self.calls = []
                self.CreateCompatibleDC = Fn(lambda hdc: (self.calls.append(('CreateCompatibleDC', hdc)), 0x1002)[1])
                self.CreateDIBSection = Fn(self._create_dib)
                self.SelectObject = Fn(lambda hdc, obj: (self.calls.append(('SelectObject', hdc, obj)), ctypes.c_void_p(-1).value)[1])
                self.DeleteObject = Fn(lambda obj: (self.calls.append(('DeleteObject', obj)), 1)[1])
                self.DeleteDC = Fn(lambda hdc: (self.calls.append(('DeleteDC', hdc)), 1)[1])

            def _create_dib(self, *args):
                args[3]._obj.value = 0x2000
                self.calls.append(('CreateDIBSection',))
                return 0x3003

        class FakeUser32:
            def __init__(self):
                self.calls = []
                self.GetDC = Fn(lambda hwnd: (self.calls.append(('GetDC', hwnd)), 0x1001)[1])
                self.ReleaseDC = Fn(lambda hwnd, hdc: (self.calls.append(('ReleaseDC', hwnd, hdc)), 1)[1])
                self.DrawIconEx = Fn(lambda *args: (_ for _ in ()).throw(AssertionError('DrawIconEx must not run after SelectObject error')))

        fake_gdi = FakeGdi32()
        fake_user = FakeUser32()
        orig_windll = ctypes.WinDLL

        def fake_windll(name, **kwargs):
            if name == 'gdi32':
                return fake_gdi
            if name == 'user32':
                return fake_user
            return orig_windll(name, **kwargs)

        with patch('ctypes.WinDLL', side_effect=fake_windll):
            with self.assertRaises(OSError):
                win_utils._paint_icon(0x9999, 32)

        # Must only call SelectObject once (must NOT restore HGDI_ERROR), then clean up bitmap, mem_dc, screen_dc.
        self.assertEqual([
            ('CreateCompatibleDC', 0x1001),
            ('CreateDIBSection',),
            ('SelectObject', 0x1002, 0x3003),
            ('DeleteObject', 0x3003),
            ('DeleteDC', 0x1002),
        ], fake_gdi.calls)
        self.assertEqual([
            ('GetDC', None),
            ('ReleaseDC', None, 0x1001),
        ], fake_user.calls)


if __name__ == '__main__':
    unittest.main()
