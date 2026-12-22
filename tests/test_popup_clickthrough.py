"""Regression tests for native popup shadow & corner cross-process click-through."""
import ctypes
import pathlib
import sys
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "src" if (ROOT / "src").is_dir() else ROOT
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import popup
import popup_native


class TestPopupClickThroughLayers(unittest.TestCase):
    def test_separated_layers_alpha_and_dimensions(self):
        card_img, shadow_img = popup._render_native_card_layers(
            "Knock", "New message", "light", True, "K", None, "#1677FF"
        )
        self.assertEqual(card_img.size, (popup._NATIVE_CARD_W, popup._NATIVE_CARD_H))
        pad_l, pad_r, pad_t, pad_b = popup._NATIVE_PAD
        self.assertEqual(
            shadow_img.size,
            (popup._NATIVE_CARD_W + pad_l + pad_r, popup._NATIVE_CARD_H + pad_t + pad_b),
        )

        # Card corners outside r=22 must be strictly alpha == 0 (no Lanczos ringing)
        cw, ch = card_img.size
        for pt in [(0, 0), (cw - 1, 0), (0, ch - 1), (cw - 1, ch - 1), (2, 2), (cw - 3, ch - 3)]:
            self.assertEqual(card_img.getpixel(pt)[3], 0, f"corner {pt} leaked non-zero alpha")

        # Card interior must be fully opaque (clickable)
        self.assertEqual(card_img.getpixel((cw // 2, ch // 2))[3], 255)

        # Shadow must be visible outside all 4 card sides
        for pt in [
            (pad_l - 12, pad_t + ch // 2),
            (pad_l + cw + 12, pad_t + ch // 2),
            (pad_l + cw // 2, pad_t - 10),
            (pad_l + cw // 2, pad_t + ch + 14),
        ]:
            self.assertGreater(shadow_img.getpixel(pt)[3], 0, f"shadow missing at {pt}")

        # Shadow interior behind solid card must be knocked out (clean fade-out)
        self.assertEqual(shadow_img.getpixel((pad_l + cw // 2, pad_t + ch // 2))[3], 0)

        # Backward-compatible composed renderer still produces full 520x176 RGBA
        composed = popup._render_native_card(
            "Knock", "New message", "dark", True, "K", None, "#1677FF"
        )
        self.assertEqual(composed.size, shadow_img.size)
        self.assertEqual(composed.getpixel((pad_l + cw // 2, pad_t + ch // 2))[3], 255)
        self.assertGreater(composed.getpixel((pad_l - 12, pad_t + ch // 2))[3], 0)

    @unittest.skipUnless(sys.platform == "win32", "Win32 HWND hit-test requires Windows")
    def test_win32_shadow_and_rounded_corners_click_through_and_z_order(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        GWL_EXSTYLE = -20
        GW_HWNDNEXT = 2

        user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetWindowRect.restype = ctypes.c_int
        user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(popup_native.RECT)]
        user32.WindowFromPoint.restype = ctypes.c_void_p
        user32.WindowFromPoint.argtypes = [popup_native.POINT]
        user32.GetWindow.restype = ctypes.c_void_p
        user32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.IsWindow.restype = ctypes.c_int
        user32.IsWindow.argtypes = [ctypes.c_void_p]
        user32.IsWindowVisible.restype = ctypes.c_int
        user32.IsWindowVisible.argtypes = [ctypes.c_void_p]

        def next_visible_below(hwnd):
            cur = user32.GetWindow(hwnd, GW_HWNDNEXT)
            while cur and not user32.IsWindowVisible(cur):
                cur = user32.GetWindow(cur, GW_HWNDNEXT)
            return cur

        def is_above(top_hwnd, bottom_hwnd):
            cur = user32.GetWindow(top_hwnd, GW_HWNDNEXT)
            while cur:
                if cur == bottom_hwnd:
                    return True
                cur = user32.GetWindow(cur, GW_HWNDNEXT)
            return False

        backend = popup_native.NativePopupBackend()
        orig_class = popup_native.CLASS_NAME
        popup_native.CLASS_NAME = f"KnockPopupClickThroughTest_{time.time_ns()}"
        created_hwnds = []
        try:
            card_img, shadow_img = popup._render_native_card_layers(
                "Knock", "Hit-test verification", "light", True, "K", None, "#1677FF"
            )
            pad_l, pad_r, pad_t, pad_b = popup._NATIVE_PAD
            card_rect = (pad_l, pad_t, popup._NATIVE_CARD_W, popup._NATIVE_CARD_H)

            ok = backend.show(
                card_img,
                duration_ms=5000,
                position="右上",
                card_rect=card_rect,
                shadow_image=shadow_img,
            )
            self.assertTrue(ok)

            # Wait for slide-in animation (~180ms) to finish and settle
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if backend._stack:
                    item = backend._windows.get(backend._stack[0])
                    if item and item.get("slide_complete"):
                        break
                time.sleep(0.02)

            self.assertEqual(len(backend._stack), 1)
            card1 = backend._stack[0]
            item1 = backend._windows[card1]
            shadow1 = item1["shadow_hwnd"]
            self.assertTrue(card1 and shadow1)
            created_hwnds.extend([card1, shadow1])

            # Check extended styles: shadow MUST have WS_EX_TRANSPARENT, card MUST NOT
            s_ex = user32.GetWindowLongPtrW(shadow1, GWL_EXSTYLE)
            c_ex = user32.GetWindowLongPtrW(card1, GWL_EXSTYLE)
            self.assertTrue(s_ex & popup_native.WS_EX_LAYERED)
            self.assertTrue(s_ex & popup_native.WS_EX_TRANSPARENT)
            self.assertTrue(c_ex & popup_native.WS_EX_LAYERED)
            self.assertFalse(c_ex & popup_native.WS_EX_TRANSPARENT)

            # Check exact screen geometry alignment between card and shadow
            c_rc = popup_native.RECT()
            s_rc = popup_native.RECT()
            self.assertTrue(user32.GetWindowRect(card1, ctypes.byref(c_rc)))
            self.assertTrue(user32.GetWindowRect(shadow1, ctypes.byref(s_rc)))
            self.assertEqual((c_rc.right - c_rc.left, c_rc.bottom - c_rc.top), card_img.size)
            self.assertEqual((s_rc.right - s_rc.left, s_rc.bottom - s_rc.top), shadow_img.size)
            self.assertEqual((c_rc.left - s_rc.left, c_rc.top - s_rc.top), (pad_l, pad_t))

            # Z-order: shadow1 is the immediate next visible window behind card1
            self.assertEqual(next_visible_below(card1), shadow1)

            # OS hit-test: card center MUST hit card1
            center_hit = user32.WindowFromPoint(
                popup_native.POINT((c_rc.left + c_rc.right) // 2, (c_rc.top + c_rc.bottom) // 2)
            )
            self.assertEqual(center_hit, card1)

            # OS hit-test: all 4 shadow halo sides + 4 rounded-corner cutouts MUST pass through
            passthrough_pts = [
                # Shadow halo (where shadow alpha > 0)
                (c_rc.left - 12, (c_rc.top + c_rc.bottom) // 2),
                (c_rc.right + 12, (c_rc.top + c_rc.bottom) // 2),
                ((c_rc.left + c_rc.right) // 2, c_rc.top - 10),
                ((c_rc.left + c_rc.right) // 2, c_rc.bottom + 14),
                # Rounded-corner cutouts inside card bounding box (alpha == 0)
                (c_rc.left + 2, c_rc.top + 2),
                (c_rc.right - 3, c_rc.top + 2),
                (c_rc.left + 2, c_rc.bottom - 3),
                (c_rc.right - 3, c_rc.bottom - 3),
            ]
            for px, py in passthrough_pts:
                hit = user32.WindowFromPoint(popup_native.POINT(px, py))
                self.assertNotIn(
                    hit,
                    (card1, shadow1),
                    f"Point ({px}, {py}) was blocked by popup/shadow HWND {hit}",
                )

            # Show a 2nd popup and verify stacked Z-order: card2 -> shadow2 -> card1 -> shadow1
            ok2 = backend.show(
                card_img,
                duration_ms=5000,
                position="右上",
                card_rect=card_rect,
                shadow_image=shadow_img,
            )
            self.assertTrue(ok2)
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if len(backend._stack) == 2:
                    item2 = backend._windows.get(backend._stack[1])
                    if item2 and item2.get("slide_complete"):
                        break
                time.sleep(0.02)

            self.assertEqual(len(backend._stack), 2)
            card2 = backend._stack[1]
            shadow2 = backend._windows[card2]["shadow_hwnd"]
            created_hwnds.extend([card2, shadow2])
            self.assertEqual(next_visible_below(card2), shadow2)
            self.assertEqual(next_visible_below(card1), shadow1)
            self.assertTrue(is_above(shadow2, card1), "Front shadow must sit above older card")
        finally:
            backend.stop()
            if backend._thread is not None:
                backend._thread.join(timeout=3.0)
            if backend._click_thread is not None:
                backend._click_thread.join(timeout=3.0)
            popup_native.CLASS_NAME = orig_class

        # Verify zero leaked HWNDs after backend exits
        for h in created_hwnds:
            self.assertFalse(user32.IsWindow(h), f"Leaked HWND {h} after stop()")


if __name__ == "__main__":
    unittest.main()
