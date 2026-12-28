# -*- coding: utf-8 -*-
"""Regression tests for popup templates (macOS / Win11), unified real-time GPU
frosted glass, 3 discrete presets (20/50/80), adaptive dark/light contrast,
3-layer Z-order click-through, and theme persistence.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import popup
import popup_glass
import popup_layout_editor
import popup_native
from ui_bridge_adapter import SettingsBridgeAdapter


class TestPopupTemplatesAndGlass(unittest.TestCase):
    def test_two_templates_dimensions_corners_and_hover_close(self):
        # macOS: 440x96, r=22; outer corners stay strictly transparent even on hover,
        # while the in-card top-right circular 'x' (center 413,29) replaces the timestamp cleanly
        mac_rest, mac_shadow = popup._render_native_card_layers(
            "微信", "可能有新的消息！", "light", True, "微", None, "#07C160",
            template="macos", translucent=False, hover_state="none",
        )
        self.assertEqual(mac_rest.size, (440, 96))
        self.assertEqual(mac_rest.getpixel((2, 2))[3], 0)
        self.assertEqual(mac_rest.getpixel((437, 2))[3], 0)
        self.assertEqual(mac_shadow.size, (520, 176))

        mac_hover, _ = popup._render_native_card_layers(
            "微信", "可能有新的消息！", "light", True, "微", None, "#07C160",
            template="macos", translucent=False, hover_state="card", skip_shadow=True,
        )
        self.assertEqual(mac_hover.size, (440, 96))
        self.assertEqual(mac_hover.getpixel((2, 2))[3], 0)
        self.assertEqual(mac_hover.getpixel((437, 2))[3], 0)
        self.assertNotEqual(mac_rest.getpixel((413, 29)), mac_hover.getpixel((413, 29)))

        # Windows 11 native Fluent 2: 364x94, r=8 (outer corner (0,0) transparent)
        w11_light, w11_sh = popup._render_native_card_layers(
            "微信", "可能有新的消息！", "light", True, "微", None, "#07C160",
            template="win11", translucent=False, hover_state="none",
        )
        self.assertEqual(w11_light.size, (364, 94))
        self.assertEqual(w11_light.getpixel((0, 0))[3], 0)
        self.assertEqual(w11_light.getpixel((182, 47))[3], 255)
        self.assertIsNotNone(w11_sh)

        # Windows 11 close button shows clear hover and pressed tiles even at 0% crystal glass
        w11_rest_0, _ = popup._render_native_card_layers(
            "Knock", "Hover check", "light", True, "K", None, "#0067C0",
            template="win11", translucent=True, blur_opacity=0, gpu_blur=True,
            hover_state="none", skip_shadow=True,
        )
        w11_hover_0, _ = popup._render_native_card_layers(
            "Knock", "Hover check", "light", True, "K", None, "#0067C0",
            template="win11", translucent=True, blur_opacity=0, gpu_blur=True,
            hover_state="close", skip_shadow=True,
        )
        w11_press_0, _ = popup._render_native_card_layers(
            "Knock", "Hover check", "light", True, "K", None, "#0067C0",
            template="win11", translucent=True, blur_opacity=0, gpu_blur=True,
            hover_state="close_pressed", skip_shadow=True,
        )
        # Pixel inside top-left corner of the 28x28 close button (326..354, 11..39)
        self.assertEqual(w11_rest_0.getpixel((330, 15))[3], 1)
        self.assertGreaterEqual(w11_hover_0.getpixel((330, 15))[3], 40)
        self.assertGreater(w11_press_0.getpixel((330, 15))[3], w11_hover_0.getpixel((330, 15))[3])

        # macOS close pill also renders distinct hover and pressed feedback at top-right (413, 29)
        mac_close, _ = popup._render_native_card_layers(
            "微信", "可能有新的消息！", "light", True, "微", None, "#07C160",
            template="macos", translucent=False, hover_state="close", skip_shadow=True,
        )
        mac_press, _ = popup._render_native_card_layers(
            "微信", "可能有新的消息！", "light", True, "微", None, "#07C160",
            template="macos", translucent=False, hover_state="close_pressed", skip_shadow=True,
        )
        self.assertNotEqual(mac_close.getpixel((406, 29)), mac_hover.getpixel((406, 29)))
        self.assertNotEqual(mac_press.getpixel((406, 29)), mac_close.getpixel((406, 29)))

        # Legacy unknown template names safely fall back to macos
        self.assertEqual(popup_glass.normalize_popup_template("win10"), "macos")
        self.assertEqual(popup_glass.normalize_popup_template("win11"), "win11")

    def test_frosted_presets_gpu_tint_alpha_and_cpu_fallback(self):
        self.assertEqual(popup_glass.VALID_BLUR_OPACITIES, (0, 30, 60))
        self.assertEqual(popup_glass.DEFAULT_BLUR_OPACITY, 30)
        self.assertEqual(popup_glass.normalize_blur_opacity(-5), 0)
        self.assertEqual(popup_glass.normalize_blur_opacity(10), 0)
        self.assertEqual(popup_glass.normalize_blur_opacity(25), 30)
        self.assertEqual(popup_glass.normalize_blur_opacity(50), 60)
        self.assertEqual(popup_glass.normalize_blur_opacity(80), 60)
        self.assertEqual(popup_glass.normalize_blur_opacity("bad"), 30)
        # 0% keeps >= 1 alpha inside card so WS_EX_LAYERED remains clickable/hoverable
        self.assertEqual(popup_glass.get_frost_params(0)["tint_alpha"], 1)
        self.assertEqual(popup_glass.get_frost_params(30)["tint_alpha"], 76)
        self.assertEqual(popup_glass.get_frost_params(60)["tint_alpha"], 153)

        bg = Image.new("RGB", (488, 148), (40, 110, 210))
        for tmpl in ("macos", "win11"):
            spec = popup.get_template_metrics(tmpl)
            for preset in (0, 30, 60):
                # GPU blur surface: translucent glass interior, 0 alpha outside corners
                gpu_card, _ = popup._render_native_card_layers(
                    "Knock", "GPU frosted preview", "light", True, "K", None, "#0067C0",
                    template=tmpl, translucent=True, blur_opacity=preset,
                    gpu_blur=True, skip_shadow=True,
                )
                self.assertEqual(gpu_card.size, (spec["w"], spec["h"]))
                self.assertEqual(gpu_card.getpixel((0, 0))[3], 0)
                mid_alpha = gpu_card.getpixel((spec["w"] - 14, spec["h"] - 14))[3]
                self.assertEqual(mid_alpha, popup_glass.FROST_PRESETS[preset]["tint_alpha"])

                # CPU fallback surface: opaque composited frosted card inside corners
                cpu_card, _ = popup._render_native_card_layers(
                    "Knock", "CPU fallback preview", "dark", True, "K", None, "#0067C0",
                    template=tmpl, translucent=True, blur_opacity=preset,
                    gpu_blur=False, backdrop_image=bg, backdrop_pad=24,
                    skip_shadow=True,
                )
                self.assertEqual(cpu_card.size, (spec["w"], spec["h"]))
                self.assertEqual(cpu_card.getpixel((0, 0))[3], 0)
                self.assertEqual(cpu_card.getpixel((spec["w"] - 14, spec["h"] - 14))[3], 255)

    def test_adaptive_dark_light_contrast_over_black_vs_white_windows(self):
        # Solid mode strictly obeys light/dark theme
        self.assertFalse(popup_glass.should_use_dark_glass("light", 10.0, translucent=False))
        self.assertTrue(popup_glass.should_use_dark_glass("dark", 250.0, translucent=False))

        # Dark theme always renders dark glass + white text
        self.assertTrue(popup_glass.should_use_dark_glass("dark", 245.0, translucent=True, blur_opacity=20))

        # Light theme + translucent ON: black IDE switches to smoked dark glass + white text;
        # white browser keeps bright frosted glass + dark text
        self.assertTrue(popup_glass.should_use_dark_glass("light", 24.0, translucent=True, blur_opacity=30))
        self.assertFalse(popup_glass.should_use_dark_glass("light", 240.0, translucent=True, blur_opacity=30))
        self.assertTrue(popup_glass.should_use_dark_glass("light", 24.0, translucent=True, blur_opacity=60))
        self.assertFalse(popup_glass.should_use_dark_glass("light", 130.0, translucent=True, blur_opacity=60))

        # Render difference verification: dark_glass_override=True produces dark smoked tint vs light tint
        dark_card, _ = popup._render_native_card_layers(
            "Knock", "Contrast check", "light", True, "K", None, "#0067C0",
            template="macos", translucent=True, blur_opacity=50,
            gpu_blur=True, dark_glass_override=True, skip_shadow=True,
        )
        light_card, _ = popup._render_native_card_layers(
            "Knock", "Contrast check", "light", True, "K", None, "#0067C0",
            template="macos", translucent=True, blur_opacity=50,
            gpu_blur=True, dark_glass_override=False, skip_shadow=True,
        )
        self.assertLess(dark_card.getpixel((420, 80))[0], 50)
        self.assertGreater(light_card.getpixel((420, 80))[0], 220)

    def test_close_button_hitbox_helper(self):
        item = {"close_rect": (328, 8, 356, 34)}
        self.assertTrue(popup_native.NativePopupBackend._point_in_close_rect(item, 340, 20))
        self.assertFalse(popup_native.NativePopupBackend._point_in_close_rect(item, 150, 50))
        self.assertFalse(popup_native.NativePopupBackend._point_in_close_rect({}, 10, 10))

    def test_layout_editor_supports_both_templates(self):
        for tmpl in ("macos", "win11"):
            canvas, _, hit_boxes = popup_layout_editor._render_editor_surface(
                dpi_scale=1.0, user_scale=1.0, style="dark", rounded=True,
                lang="zh-CN", toolbar_above=False, hover_zone=None,
                active_zone=None, icon_path=None, template=tmpl,
            )
            self.assertGreater(canvas.size[0], 350)
            self.assertIn("save", hit_boxes)
            self.assertIn("card", hit_boxes)

    def test_bridge_validates_and_persists_style_frost_presets_and_theme(self):
        saved = []

        class FakeApp:
            cfg = {"targets": {}, "position": "右上", "duration": 5}
            monitoring = False

        adapter = SettingsBridgeAdapter(FakeApp(), lambda c: saved.append(dict(c)))
        snap = adapter.handle({
            "action": "patch_settings",
            "values": {
                "popup_template": "win11",
                "popup_translucent": True,
                "popup_blur_opacity": 60,
                "banner_style": "dark",
            },
        })
        self.assertEqual(snap["popup_template"], "win11")
        self.assertTrue(snap["popup_translucent"])
        self.assertEqual(snap["popup_blur_opacity"], 60)
        self.assertEqual(snap["banner_style"], "dark")
        self.assertNotIn("popup_glass_mode", snap)
        self.assertEqual(len(saved), 1)

        snap0 = adapter.handle({"action": "patch_settings", "values": {"popup_blur_opacity": 0}})
        self.assertEqual(snap0["popup_blur_opacity"], 0)
        snap30 = adapter.handle({"action": "patch_settings", "values": {"popup_blur_opacity": 30}})
        self.assertEqual(snap30["popup_blur_opacity"], 30)

        for bad in (
            {"popup_template": "win10"},
            {"popup_template": "ubuntu"},
            {"popup_translucent": "yes"},
            {"popup_glass_mode": "liquid"},
            {"popup_blur_opacity": -1},
            {"popup_blur_opacity": 20},
            {"popup_blur_opacity": 50},
            {"popup_blur_opacity": 80},
            {"popup_blur_opacity": True},
            {"banner_style": "sepia"},
        ):
            with self.assertRaises(ValueError):
                adapter.handle({"action": "patch_settings", "values": bad})

    @unittest.skipUnless(sys.platform == "win32", "Win32 GPU blur requires Windows 10 1803+")
    def test_realtime_gpu_blur_3layer_zorder_clickthrough_and_cleanup(self):
        import ctypes, time

        user32 = ctypes.windll.user32
        GW_HWNDNEXT = 2
        GWL_EXSTYLE = -20
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_NOREDIRECTIONBITMAP = 0x00200000

        backend = popup_native.NativePopupBackend()
        orig_class = popup_native.CLASS_NAME
        popup_native.CLASS_NAME = f"KnockGpuBlurTest_{time.time_ns()}"
        try:
            ver = sys.getwindowsversion()
            if ver.major >= 10 and ver.build >= 17134:
                self.assertTrue(backend.has_gpu_blur())

            card_img, shadow_img = popup._render_native_card_layers(
                "Knock", "Real-time GPU blur test", "light", True, "K", None, "#0067C0",
                template="macos", translucent=True, blur_opacity=50,
                gpu_blur=backend.has_gpu_blur(),
            )
            spec = popup.get_template_metrics("macos")
            card_rect = (spec["pad"][0], spec["pad"][2], card_img.size[0], card_img.size[1])
            blur_spec = {"corner_radius": float(spec["cr"]), "blur_amount": 20.0}

            self.assertTrue(
                backend.show(
                    card_img, 4000, position="右上", card_rect=card_rect,
                    shadow_image=shadow_img, enter_animation="fade",
                    gpu_blur_spec=blur_spec if backend.has_gpu_blur() else None,
                )
            )
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                if backend._stack and backend._windows[backend._stack[0]].get("slide_complete"):
                    break
                time.sleep(0.02)

            self.assertEqual(len(backend._stack), 1)
            card_hwnd = backend._stack[0]
            item = backend._windows[card_hwnd]
            shadow_hwnd = item["shadow_hwnd"]
            blur_surf = item.get("blur_surface")

            if backend.has_gpu_blur():
                self.assertIsNotNone(blur_surf)
                blur_hwnd = blur_surf.hwnd
                self.assertTrue(user32.IsWindow(blur_hwnd))

                # Blur HWND must be non-redirection + click-through
                ex_blur = user32.GetWindowLongW(blur_hwnd, GWL_EXSTYLE)
                self.assertTrue(ex_blur & WS_EX_TRANSPARENT)
                self.assertTrue(ex_blur & WS_EX_NOREDIRECTIONBITMAP)

                # Strict Z-order: card -> blur -> shadow
                nxt = user32.GetWindow(card_hwnd, GW_HWNDNEXT)
                while nxt and not user32.IsWindowVisible(nxt):
                    nxt = user32.GetWindow(nxt, GW_HWNDNEXT)
                self.assertEqual(nxt, blur_hwnd)

                nxt2 = user32.GetWindow(blur_hwnd, GW_HWNDNEXT)
                while nxt2 and not user32.IsWindowVisible(nxt2):
                    nxt2 = user32.GetWindow(nxt2, GW_HWNDNEXT)
                self.assertEqual(nxt2, shadow_hwnd)

                # Clean fade-out destroys card, blur, and shadow cleanly
                backend._start_fade(card_hwnd)
                deadline = time.monotonic() + 2.5
                while time.monotonic() < deadline and backend._stack:
                    time.sleep(0.02)
                self.assertEqual(len(backend._stack), 0)
                self.assertFalse(user32.IsWindow(blur_hwnd))
                self.assertFalse(user32.IsWindow(shadow_hwnd))
        finally:
            backend.stop()
            if backend._thread is not None:
                backend._thread.join(timeout=3.0)
            if backend._click_thread is not None:
                backend._click_thread.join(timeout=3.0)
            popup_native.CLASS_NAME = orig_class


if __name__ == "__main__":
    unittest.main()
