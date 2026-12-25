"""Privacy and behavior contracts for the UI-2D2 diagnostics clipboard action."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from diagnostics_report import build_diagnostic_report, _recent_events


class DiagnosticsReportTests(unittest.TestCase):
    def test_report_contains_machine_and_status_without_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = build_diagnostic_report(tmp, version="1.5.0", monitoring=True,
                                           total_apps=5, enabled_apps=3,
                                           update_status="no_update")
            self.assertIn("1.5.0", text)
            self.assertIn("监控状态：开启", text)
            self.assertIn("已登记 5 / 已启用 3", text)
            self.assertIn("Windows 系统：", text)
            self.assertNotIn("settings.json", text)
            self.assertNotIn("MSGNOTIFIER_UI_TOKEN", text)

    def test_logs_have_only_allowlisted_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            private = r"C:\Users\Alice\Private\password.txt"
            email = 'alice@example.com'
            token = 'SECRET-DO-NOT-SHARE'
            values = [
                {"time": "2026-10-14 12:01:02", "event": "app_started",
                 "host": "headless", "version": "1.5.0", "executable": private,
                 "url": "https://private.example/token", "token": token,
                 "user_email": email},
                {"time": "2026-10-14 12:02:04", "event": "check_failed",
                 "error_type": "UpdateManifestError", "error": f'{private} {email} {token}'},
            ]
            (d / "app.log").write_text("\n".join(json.dumps(v) for v in values), encoding="utf-8")
            text = build_diagnostic_report(d, version="1.5.0", monitoring=False,
                                           total_apps=0, enabled_apps=0,
                                           update_status="check_failed")
            self.assertIn("app_started", text)
            self.assertIn("UpdateManifestError", text)
            for secret in (private, email, token, "private.example", "Alice"):
                self.assertNotIn(secret, text)

    def test_bad_lines_and_unsafe_events_filtered(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "app.log"
            p.write_text("broken\n" +
                         json.dumps({"time": "2026-10-14 12:02:04", "event": "app_started"}) +
                         "\n" + json.dumps({"time": "2026-10-14 12:03:04", "event": "foo secret@example.com"}),
                         encoding='utf-8')
            events = _recent_events(p, limit=40)
            self.assertEqual(len(events), 1)

    def test_log_line_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'update.log'
            with p.open('w',encoding='utf-8') as f:
                for i in range(120):
                    f.write(json.dumps({"time":"2026-10-14 12:02:04","event": "check_success",
                                        "code": i})+'\n')
            events=_recent_events(p,limit=20)
            self.assertEqual(len(events),20)
            self.assertIn('code=119', events[-1])
            self.assertNotIn('code=99', '\n'.join(events))

    def test_report_includes_sanitized_appearance_and_render_state_without_pii(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = build_diagnostic_report(
                tmp, version="1.7.0", monitoring=True,
                total_apps=2, enabled_apps=2, update_status="no_update",
                appearance={
                    "template": "win11",
                    "banner_style": "auto",
                    "effective_theme": "dark",
                    "translucent": True,
                    "blur_opacity": 30,
                    "position": "自定义",
                    "has_custom_anchor": True,
                    "popup_scale": 1.15,
                    "stack_mode": "list",
                    "enter_animation": "pop",
                    "slide_direction": "auto",
                    "duration": 5,
                    "pin_until_click": False,
                    "sound_enabled": False,
                    "dnd_enabled": True,
                    # Untrusted / private fields must be dropped
                    "custom_message": "SECRET_MSG",
                    "monitor": r"\\.\DISPLAY_PRIVATE",
                },
                render_state={
                    "native_enabled": True,
                    "backend_alive": True,
                    "gpu_blur_available": True,
                    "flash_hook_available": True,
                    "last_render": {
                        "template": "win11",
                        "theme": "dark",
                        "translucent": True,
                        "blur_mode": "gpu",
                        "blur_opacity": 30,
                        "dark_glass": True,
                        "animation": "pop",
                        "dpi_scale": 1.5,
                        "popup_scale": 1.15,
                        "card_w": 628,
                        "card_h": 162,
                    },
                },
            )
            self.assertIn("外观配置：样式=win11 主题=auto(dark) 磨砂=开(30%)", text)
            self.assertIn("位置=自定义(已自定义) 缩放=115% 排布=list 动画=pop", text)
            self.assertIn("渲染状态：原生弹窗=开 GPU实时模糊=可用 窗口闪烁监听=可用 最近渲染=win11/gpu/30%/dark_glass=是/anim=pop/dpi=1.5/628x162", text)
            self.assertNotIn("SECRET_MSG", text)
            self.assertNotIn("DISPLAY_PRIVATE", text)


if __name__ == '__main__':
    unittest.main()
