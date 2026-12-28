"""Regression tests for custom popup size, position, list mode, animations, and layout editor."""
from __future__ import annotations

import pathlib
import sys
import time
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "src" if (ROOT / "src").is_dir() else ROOT
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import popup
import popup_layout_editor
import popup_native
from popup_stack_layout import (
    MAX_POPUP_SCALE,
    MIN_POPUP_SCALE,
    anchor_position,
    clamp_popup_scale,
    normalize_custom_anchor,
    resolve_slide_direction,
    slide_start_xy,
    slot_position,
)
from ui_bridge_adapter import SettingsBridgeAdapter


class TestPopupLayoutGeometry(unittest.TestCase):
    def test_clamp_popup_scale_and_anchor_normalization(self):
        self.assertEqual(clamp_popup_scale(0.2), MIN_POPUP_SCALE)
        self.assertEqual(clamp_popup_scale(2.5), MAX_POPUP_SCALE)
        self.assertEqual(clamp_popup_scale(1.126), 1.13)
        self.assertEqual(clamp_popup_scale("bad"), 1.0)
        self.assertEqual(clamp_popup_scale(float("nan")), 1.0)

        norm = normalize_custom_anchor({"monitor": r"\\.\DISPLAY2", "rel_x": 1.4, "rel_y": -0.2})
        self.assertEqual(norm, {"monitor": r"\\.\DISPLAY2", "rel_x": 1.0, "rel_y": 0.0})
        self.assertIsNone(normalize_custom_anchor({"rel_x": "nope", "rel_y": 0.5}))
        self.assertIsNone(normalize_custom_anchor(None))

    def test_top_bottom_center_and_custom_anchor_roundtrip(self):
        work = (0, 0, 1920, 1040)
        card_rect = (40, 36, 440, 96)
        win_w, win_h = 520, 176

        # Top-center horizontally centered
        tx, ty = anchor_position("顶部", win_w, win_h, card_rect, work, 1.0)
        self.assertEqual(tx + 40, (1920 - 440) // 2)
        self.assertEqual(ty + 36, 64)

        # Bottom-center horizontally centered near bottom
        bx, by = anchor_position("底部", win_w, win_h, card_rect, work, 1.0)
        self.assertEqual(bx + 40, (1920 - 440) // 2)
        self.assertEqual(by + 36 + 96, 1040 - 64)

        # Custom anchor roundtrip via editor helper
        mon = {"device": r"\\.\DISPLAY2", "work_rect": (1920, 0, 3840, 1040)}
        anchor = popup_layout_editor.card_rect_to_custom_anchor(2120, 180, 440, 96, mon)
        ax, ay = anchor_position("自定义", win_w, win_h, card_rect, mon["work_rect"], 1.0, custom_anchor=anchor)
        self.assertAlmostEqual(ax + 40, 2120, delta=1)
        self.assertAlmostEqual(ay + 36, 180, delta=1)

    def test_list_mode_vertical_tiling_has_zero_overlap(self):
        work = (0, 0, 1920, 1040)
        card_rect = (40, 36, 440, 96)
        # Top-right: expands downward
        base_x, base_y = anchor_position("右上", 520, 176, card_rect, work, 1.0)
        p0 = slot_position(base_x, base_y, 0, "右上", 1.0, work_rect=work, image_size=(520, 176),
                           card_rect=card_rect, stack_mode="list", list_gap=10)
        p1 = slot_position(base_x, base_y, 1, "右上", 1.0, work_rect=work, image_size=(520, 176),
                           card_rect=card_rect, stack_mode="list", list_gap=10)
        p2 = slot_position(base_x, base_y, 2, "右上", 1.0, work_rect=work, image_size=(520, 176),
                           card_rect=card_rect, stack_mode="list", list_gap=10)
        self.assertEqual(p0[0], p1[0])
        self.assertEqual(p1[0], p2[0])
        self.assertEqual(p1[1] - p0[1], 96 + 10)
        self.assertEqual(p2[1] - p1[1], 96 + 10)

        # Bottom-right: expands upward
        b_x, b_y = anchor_position("右下", 520, 176, card_rect, work, 1.0)
        q0 = slot_position(b_x, b_y, 0, "右下", 1.0, work_rect=work, image_size=(520, 176),
                           card_rect=card_rect, stack_mode="list", list_gap=10)
        q1 = slot_position(b_x, b_y, 1, "右下", 1.0, work_rect=work, image_size=(520, 176),
                           card_rect=card_rect, stack_mode="list", list_gap=10)
        self.assertEqual(q0[1] - q1[1], 96 + 10)

    def test_slide_direction_resolution_and_start_xy(self):
        work = (0, 0, 1920, 1040)
        card_rect = (40, 36, 440, 96)
        bx, by = anchor_position("右上", 520, 176, card_rect, work, 1.0)

        self.assertEqual(resolve_slide_direction("右上", "auto", bx, by, card_rect, work), "right")
        self.assertEqual(resolve_slide_direction("顶部", "auto", bx, by, card_rect, work), "top")
        self.assertEqual(resolve_slide_direction("底部", "auto", bx, by, card_rect, work), "bottom")
        # User overrides top-right card to slide in from top edge
        self.assertEqual(resolve_slide_direction("右上", "top", bx, by, card_rect, work), "top")

        # Near top edge -> offscreen slide without fade
        sx, sy, fade = slide_start_xy(bx, by, "top", 520, 176, card_rect, work, 1.0)
        self.assertEqual(sx, bx)
        self.assertLess(sy, 0)
        self.assertFalse(fade)

        # Center of screen -> short-travel slide paired with fade
        cx, cy = 700, 450
        sx2, sy2, fade2 = slide_start_xy(cx, cy, "top", 520, 176, card_rect, work, 1.0)
        self.assertEqual(sx2, cx)
        self.assertLess(sy2, cy)
        self.assertGreater(sy2, 0)
        self.assertTrue(fade2)


class TestCornerResizeAndRendering(unittest.TestCase):
    def test_corner_resize_locks_aspect_ratio_clamps_bounds_and_pins_opposite_corner(self):
        work = (0, 0, 1920, 1040)
        # Drag bottom-right corner outward beyond max -> clamps at 1.35, top-left stays pinned at (200, 150)
        scale, cx, cy, cw, ch = popup_layout_editor.compute_corner_resize("br", 200, 150, 1200, 500, 1.0, work)
        self.assertEqual(scale, MAX_POPUP_SCALE)
        self.assertEqual((cx, cy), (200, 150))
        self.assertEqual((cw, ch), (round(440 * 1.35), round(96 * 1.35)))

        # Drag bottom-right corner inward below min -> clamps at 0.75
        scale_min, cx2, cy2, cw2, ch2 = popup_layout_editor.compute_corner_resize("br", 200, 150, 260, 170, 1.0, work)
        self.assertEqual(scale_min, MIN_POPUP_SCALE)
        self.assertEqual((cx2, cy2), (200, 150))
        self.assertEqual((cw2, ch2), (round(440 * 0.75), round(96 * 0.75)))

        # Drag top-left corner -> bottom-right anchor stays pinned at (1000, 500)
        scale_tl, cx3, cy3, cw3, ch3 = popup_layout_editor.compute_corner_resize("tl", 1000, 500, 500, 390, 1.0, work)
        self.assertGreaterEqual(scale_tl, MIN_POPUP_SCALE)
        self.assertLessEqual(scale_tl, MAX_POPUP_SCALE)
        self.assertEqual((cx3 + cw3, cy3 + ch3), (1000, 500))

    def test_scaled_native_layers_preserve_clickthrough_corners(self):
        for dpi_scale, size_scale in ((1.0, 0.75), (1.0, 1.35), (1.5, 0.85), (1.5, 1.2)):
            card_img, shadow_img = popup._render_native_card_layers(
                "Knock", "Scaled preview", "light", True, "K", None, "#0067C0",
                scale=dpi_scale, size_scale=size_scale,
            )
            total = dpi_scale * size_scale
            self.assertEqual(card_img.size, (round(440 * total), round(96 * total)))
            self.assertEqual(card_img.getpixel((0, 0))[3], 0)
            self.assertEqual(card_img.getpixel((card_img.size[0] // 2, card_img.size[1] // 2))[3], 255)
            self.assertGreater(shadow_img.size[0], card_img.size[0])

    def test_editor_surface_renders_all_hitboxes_in_both_languages(self):
        for lang, toolbar_above in (("zh-CN", False), ("en-US", True)):
            canvas, (ox, oy), hit_boxes = popup_layout_editor._render_editor_surface(
                dpi_scale=1.25, user_scale=1.0, style="light", rounded=True,
                lang=lang, toolbar_above=toolbar_above, hover_zone="br", active_zone=None,
                icon_path=None,
            )
            self.assertGreater(canvas.size[0], 400)
            self.assertGreater(canvas.size[1], 140)
            for key in ("tl", "tr", "bl", "br", "save", "reset", "cancel", "card"):
                self.assertIn(key, hit_boxes)


class TestBridgeAndNativeAnimations(unittest.TestCase):
    def test_bridge_validates_and_persists_new_appearance_settings(self):
        saved = []

        class FakeApp:
            cfg = {"targets": {}, "position": "右下", "duration": 5}
            monitoring = False

        adapter = SettingsBridgeAdapter(FakeApp(), lambda c: saved.append(dict(c)))
        snap = adapter.handle({
            "action": "patch_settings",
            "values": {
                "position": "自定义",
                "popup_scale": 1.15,
                "custom_anchor": {"monitor": r"\\.\DISPLAY2", "rel_x": 0.25, "rel_y": 0.75},
                "stack_mode": "list",
                "enter_animation": "pop",
                "slide_direction": "top",
            },
        })
        self.assertEqual(snap["position"], "自定义")
        self.assertEqual(snap["popup_scale"], 1.15)
        self.assertEqual(snap["custom_anchor"], {"monitor": r"\\.\DISPLAY2", "rel_x": 0.25, "rel_y": 0.75})
        self.assertEqual(snap["stack_mode"], "list")
        self.assertEqual(snap["enter_animation"], "pop")
        self.assertEqual(snap["slide_direction"], "top")
        self.assertEqual(len(saved), 1)

        for bad_values in (
            {"popup_scale": 0.5},
            {"popup_scale": 2.0},
            {"popup_scale": True},
            {"stack_mode": "grid"},
            {"enter_animation": "spin"},
            {"slide_direction": "diagonal"},
            {"position": "正中"},
        ):
            with self.assertRaises(ValueError):
                adapter.handle({"action": "patch_settings", "values": bad_values})

    def test_default_position_and_pop_spring_overshoot(self):
        from core_settings import DEFAULTS
        self.assertEqual(DEFAULTS["position"], "右上")
        self.assertEqual(DEFAULTS["stack_mode"], "list")
        self.assertEqual(DEFAULTS["enter_animation"], "pop")
        self.assertEqual(DEFAULTS["popup_template"], "macos")
        self.assertTrue(DEFAULTS["popup_translucent"])
        self.assertEqual(DEFAULTS["popup_blur_opacity"], 30)
        # Spring pop curve: starts below 1.0, overshoots above 1.03, lands cleanly at 1.0
        self.assertAlmostEqual(popup_native._pop_spring_scale(0.0), popup_native.POP_START_SCALE, places=4)
        self.assertAlmostEqual(popup_native._pop_spring_scale(1.0), 1.0, places=4)
        samples = [popup_native._pop_spring_scale(i / 40.0) for i in range(41)]
        self.assertGreater(max(samples), 1.03)
        self.assertLess(max(samples), 1.08)

        # Mirrored Q-bounce pop-out curve: starts at 1.0, swells above 1.03, shrinks to POP_START_SCALE
        self.assertAlmostEqual(popup_native._pop_exit_scale(0.0), 1.0, places=4)
        self.assertAlmostEqual(popup_native._pop_exit_scale(1.0), popup_native.POP_START_SCALE, places=4)
        exit_samples = [popup_native._pop_exit_scale(i / 40.0) for i in range(41)]
        self.assertGreater(max(exit_samples), 1.03)
        self.assertLess(max(exit_samples), 1.08)

        # Slide-out curve is the exact time-reverse of slide-in
        for p in (0.0, 0.25, 0.5, 0.75, 1.0):
            self.assertEqual(
                popup_native._slide_out_x(1000, 1400, p),
                popup_native._slide_x(1400, 1000, 1.0 - p),
            )

        # Fade-in S-curve: calm initial ramp (no flash), symmetric midpoint, clean 1.0 end
        self.assertEqual(popup_native._fade_in_ease(0.0), 0.0)
        self.assertLess(popup_native._fade_in_ease(0.25), 0.20)
        self.assertAlmostEqual(popup_native._fade_in_ease(0.5), 0.5, places=4)
        self.assertEqual(popup_native._fade_in_ease(1.0), 1.0)
        self.assertGreaterEqual(popup_native.FADE_IN_DURATION_MS, 300)

        # Native C premultiplied BGRA conversion preserves transparent & opaque pixels accurately
        from PIL import Image
        probe = Image.new("RGBA", (2, 1), (0, 0, 0, 0))
        probe.putpixel((0, 0), (10, 20, 30, 0))
        probe.putpixel((1, 0), (10, 20, 30, 255))
        raw = popup_native.to_bgra_premultiplied(probe)
        self.assertEqual(list(raw[:4]), [0, 0, 0, 0])
        self.assertEqual(list(raw[4:8]), [30, 20, 10, 255])

    @unittest.skipUnless(sys.platform == "win32", "Win32 native backend required")
    def test_native_backend_runs_fade_pop_and_top_slide_in_list_mode(self):
        backend = popup_native.NativePopupBackend()
        orig_class = popup_native.CLASS_NAME
        popup_native.CLASS_NAME = f"KnockPopupAnimTest_{time.time_ns()}"
        try:
            card_img, shadow_img = popup._render_native_card_layers(
                "Knock", "Animation test", "light", True, "K", None, "#0067C0",
                scale=1.0, size_scale=0.85,
            )
            pad_l = round(popup._NATIVE_PAD[0] * 0.85)
            pad_t = round(popup._NATIVE_PAD[2] * 0.85)
            card_rect = (pad_l, pad_t, card_img.size[0], card_img.size[1])

            for anim, direction in (("slide", "top"), ("fade", "auto"), ("pop", "auto")):
                ok = backend.show(
                    card_img, 4000, position="右上", card_rect=card_rect,
                    shadow_image=shadow_img, stack_mode="list",
                    enter_animation=anim, slide_direction=direction,
                )
                self.assertTrue(ok)

            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                if len(backend._stack) == 3 and all(
                    backend._windows.get(h, {}).get("slide_complete") for h in backend._stack
                ):
                    break
                time.sleep(0.02)

            self.assertEqual(len(backend._stack), 3)
            ys = [backend._windows[h]["final_y"] for h in backend._stack]
            # List mode: all 3 popups have distinct non-overlapping vertical positions
            self.assertEqual(len(set(ys)), 3)
            self.assertGreaterEqual(abs(ys[0] - ys[1]), card_img.size[1])

            # Trigger mirrored exit animations (slide-out, fade-out, Q-bounce pop-out) and verify clean teardown
            for h in list(backend._stack):
                backend._start_fade(h)
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline and backend._stack:
                time.sleep(0.02)
            self.assertEqual(len(backend._stack), 0)
        finally:
            backend.stop()
            if backend._thread is not None:
                backend._thread.join(timeout=3.0)
            if backend._click_thread is not None:
                backend._click_thread.join(timeout=3.0)
            popup_native.CLASS_NAME = orig_class

    @unittest.skipUnless(sys.platform == "win32", "Win32 DwmFlush VSync required")
    def test_vsync_driver_scales_to_144hz_sleeps_at_idle_and_falls_back_on_dwm_error(self):
        import ctypes
        import ctypes.wintypes as wt

        # 1) High-refresh 144Hz VSync pacing exceeds legacy 10ms SetTimer ceiling (>100fps)
        #    and sleeps cleanly with zero wakeups once animations finish.
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateWaitableTimerExW.restype = wt.HANDLE
        k32.CreateWaitableTimerExW.argtypes = [ctypes.c_void_p, wt.LPCWSTR, wt.DWORD, wt.DWORD]
        k32.SetWaitableTimer.restype = wt.BOOL
        k32.SetWaitableTimer.argtypes = [
            wt.HANDLE, ctypes.POINTER(ctypes.c_longlong), wt.LONG,
            ctypes.c_void_p, ctypes.c_void_p, wt.BOOL,
        ]
        k32.WaitForSingleObject.restype = wt.DWORD
        k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
        k32.CloseHandle.argtypes = [wt.HANDLE]

        htimer = k32.CreateWaitableTimerExW(None, None, 0x2, 0x1F0003)
        self.assertTrue(htimer)
        orig_class = popup_native.CLASS_NAME
        backend = popup_native.NativePopupBackend()
        popup_native.CLASS_NAME = f"KnockVsync144Test_{time.time_ns()}"
        try:
            period_100ns = -int(round(10_000_000 / 144.0))

            def flush_144hz():
                due = ctypes.c_longlong(period_100ns)
                k32.SetWaitableTimer(htimer, ctypes.byref(due), 0, None, None, False)
                k32.WaitForSingleObject(htimer, 1000)
                return 0

            backend._dwm_flush = flush_144hz
            card_img, shadow_img = popup._render_native_card_layers(
                "Knock", "144Hz VSync test", "light", True, "K", None, "#0067C0",
                scale=1.0, size_scale=1.0, template="macos", translucent=True, blur_opacity=30,
            )
            pad_l, pad_t = popup._NATIVE_PAD[0], popup._NATIVE_PAD[2]
            card_rect = (pad_l, pad_t, card_img.size[0], card_img.size[1])
            # Fade (320ms) verifies VSync pacing exceeds Windows' ~64Hz WM_TIMER ceiling
            # even on 2-core CI VMs without PIL resize CPU noise.
            ok = backend.show(
                card_img, 4000, position="右上", card_rect=card_rect,
                shadow_image=shadow_img, stack_mode="list", enter_animation="fade",
                gpu_blur_spec={"corner_radius": 22.0, "blur_amount": 20.0},
            )
            self.assertTrue(ok)
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                if backend._stack and all(
                    backend._windows.get(h, {}).get("slide_complete") for h in backend._stack
                ):
                    break
                time.sleep(0.01)

            self.assertEqual(len(backend._stack), 1)
            self.assertGreaterEqual(backend._last_anim_fps, 85.0)
            self.assertGreaterEqual(backend._vsync_ticks, 25)

            # Also exercise pop + zero-resize GPU blur visual rect path end-to-end.
            ticks_before_pop = backend._vsync_ticks
            ok_pop = backend.show(
                card_img, 4000, position="右上", card_rect=card_rect,
                shadow_image=shadow_img, stack_mode="list", enter_animation="pop",
                gpu_blur_spec={"corner_radius": 22.0, "blur_amount": 20.0},
            )
            self.assertTrue(ok_pop)
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                if len(backend._stack) == 2 and all(
                    backend._windows.get(h, {}).get("slide_complete") for h in backend._stack
                ):
                    break
                time.sleep(0.01)
            self.assertEqual(len(backend._stack), 2)
            self.assertGreater(backend._vsync_ticks - ticks_before_pop, 10)
            # Idle check: VSync worker must sleep (0 ticks while idle)
            ticks_before_idle = backend._vsync_ticks
            time.sleep(0.12)
            self.assertEqual(backend._vsync_ticks, ticks_before_idle)
            self.assertFalse(backend._vsync_active.is_set())
        finally:
            backend.stop()
            if backend._thread is not None:
                backend._thread.join(timeout=3.0)
            if backend._click_thread is not None:
                backend._click_thread.join(timeout=3.0)
            popup_native.CLASS_NAME = orig_class
            k32.CloseHandle(htimer)

        # 2) If DwmFlush fails at runtime (e.g. DWM disabled/RDP), backend cleanly
        #    falls back to legacy SetTimer so animations never stall.
        backend2 = popup_native.NativePopupBackend()
        popup_native.CLASS_NAME = f"KnockVsyncFallbackTest_{time.time_ns()}"
        try:
            backend2._dwm_flush = lambda: -2144980991  # DWM_E_COMPOSITIONDISABLED
            card_img, shadow_img = popup._render_native_card_layers(
                "Knock", "Fallback timer test", "light", True, "K", None, "#0067C0",
                scale=1.0, size_scale=1.0,
            )
            pad_l, pad_t = popup._NATIVE_PAD[0], popup._NATIVE_PAD[2]
            card_rect = (pad_l, pad_t, card_img.size[0], card_img.size[1])
            ok = backend2.show(
                card_img, 4000, position="右上", card_rect=card_rect,
                shadow_image=shadow_img, stack_mode="list", enter_animation="slide",
            )
            self.assertTrue(ok)
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                if backend2._stack and all(
                    backend2._windows.get(h, {}).get("slide_complete") for h in backend2._stack
                ):
                    break
                time.sleep(0.02)
            self.assertEqual(len(backend2._stack), 1)
            self.assertTrue(backend2._windows[backend2._stack[0]]["slide_complete"])
            self.assertFalse(backend2._vsync_enabled)
        finally:
            backend2.stop()
            if backend2._thread is not None:
                backend2._thread.join(timeout=3.0)
            if backend2._click_thread is not None:
                backend2._click_thread.join(timeout=3.0)
            popup_native.CLASS_NAME = orig_class


if __name__ == "__main__":
    unittest.main()
