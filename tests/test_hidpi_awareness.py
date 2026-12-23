"""Regression tests for PerMonitorV2 DPI awareness across WinUI 3 and native popups."""
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "src" if (ROOT / "src").is_dir() else ROOT
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import popup


class TestHiDpiAwareness(unittest.TestCase):
    def test_winui_project_declares_per_monitor_v2_manifest(self):
        csproj = (ROOT / "ui_winui" / "Knock.UI" / "Knock.UI.csproj").read_text(encoding="utf-8")
        manifest_path = ROOT / "ui_winui" / "Knock.UI" / "app.manifest"
        self.assertIn("<ApplicationManifest>app.manifest</ApplicationManifest>", csproj)
        self.assertTrue(manifest_path.is_file(), "Missing WinUI 3 app.manifest")
        manifest = manifest_path.read_text(encoding="utf-8")
        self.assertIn("PerMonitorV2", manifest)
        self.assertIn("true/PM", manifest)

    def test_popup_layers_scale_cleanly_at_150_and_200_dpi(self):
        for scale, exp_card, exp_shadow in [
            (1.0, (440, 96), (520, 176)),
            (1.5, (660, 144), (780, 264)),
            (2.0, (880, 192), (1040, 352)),
        ]:
            card_img, shadow_img = popup._render_native_card_layers(
                "Knock", "HiDPI test message", "light", True, "K", None, "#1677FF",
                scale=scale,
            )
            self.assertEqual(card_img.size, exp_card)
            self.assertEqual(shadow_img.size, exp_shadow)

            cw, ch = card_img.size
            pad_l = round(popup._NATIVE_PAD[0] * scale)
            pad_t = round(popup._NATIVE_PAD[2] * scale)
            # Rounded corners stay strictly alpha == 0 at all DPI scales
            for pt in [(0, 0), (cw - 1, 0), (0, ch - 1), (cw - 1, ch - 1)]:
                self.assertEqual(card_img.getpixel(pt)[3], 0)
            self.assertEqual(card_img.getpixel((cw // 2, ch // 2))[3], 255)
            # Shadow halo visible outside, interior cleanly knocked out
            self.assertGreater(shadow_img.getpixel((pad_l - round(12 * scale), pad_t + ch // 2))[3], 0)
            self.assertEqual(shadow_img.getpixel((pad_l + cw // 2, pad_t + ch // 2))[3], 0)

            composed = popup._render_native_card(
                "Knock", "HiDPI composed", "dark", True, "K", None, "#1677FF",
                scale=scale,
            )
            self.assertEqual(composed.size, exp_shadow)

    @unittest.skipUnless(sys.platform == "win32", "Win32 DPI awareness API requires Windows")
    def test_python_main_enables_per_monitor_v2_in_fresh_process(self):
        probe = (
            f"import ctypes, sys; sys.path.insert(0, {str(SOURCE_ROOT)!r}); "
            "import main; ok = main._enable_dpi_awareness(); "
            "shcore = ctypes.WinDLL('shcore'); "
            "awareness = ctypes.c_int(-1); "
            "hr = shcore.GetProcessDpiAwareness(0, ctypes.byref(awareness)); "
            "u32 = ctypes.WinDLL('user32'); "
            "u32.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p; "
            "u32.AreDpiAwarenessContextsEqual.argtypes = [ctypes.c_void_p, ctypes.c_void_p]; "
            "u32.AreDpiAwarenessContextsEqual.restype = ctypes.c_int; "
            "ctx = u32.GetThreadDpiAwarenessContext(); "
            "is_pmv2 = bool(u32.AreDpiAwarenessContextsEqual(ctx, ctypes.c_void_p(-4))); "
            "print(f'OK={ok} HR={hr} AWARENESS={awareness.value} PMV2={is_pmv2}')"
        )
        out = subprocess.check_output([sys.executable, "-c", probe], text=True).strip()
        self.assertIn("OK=True", out, out)
        self.assertIn("AWARENESS=2", out, out)
        self.assertIn("PMV2=True", out, out)


if __name__ == "__main__":
    unittest.main()
