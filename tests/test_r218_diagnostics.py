from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from app_log import AppLog, MAX_AUDIO_DIAGNOSTIC_BYTES
from diagnostic_bundle import create_diagnostic_bundle, _read_audio_events, _MAX_AUDIO_LOG_BYTES


class AudioDiagnosticLogTests(unittest.TestCase):
    def test_diagnostic_event_allowlist_drops_secrets_and_raw_identifiers(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = AppLog(tmp)
            log.record_diagnostic(
                "audio_rising_edge",
                app="QQ", process="QQ.exe", pid=1234, state=1,
                iid_fp="0123456789abcdef", peak=0.8, prev_peak=0.0,
                threshold=0.01, meter_ok=True,
                raw_iid="PRIVATE-IID", token="SECRET-TOKEN",
                window_title="private chat title",
            )
            raw = Path(tmp, "audio_diagnostics.jsonl").read_text(encoding="utf-8")
            self.assertIn("audio_rising_edge", raw)
            self.assertIn("QQ.exe", raw)
            for secret in ("PRIVATE-IID", "SECRET-TOKEN", "private chat title", "raw_iid", "token"):
                self.assertNotIn(secret, raw)

    def test_audio_log_is_bounded_and_rotates_one_previous_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = AppLog(tmp)
            log.record_diagnostic("audio_peak_sample", app="QQ", process="QQ.exe",
                                  pid=1, peak=0.5, meter_ok=True)
            path = Path(tmp, "audio_diagnostics.jsonl")
            self.assertTrue(path.exists())
            # Simulate reaching the cap, then ensure next event rotates safely.
            path.write_bytes(b"x" * MAX_AUDIO_DIAGNOSTIC_BYTES)
            log.record_diagnostic("audio_peak_sample", app="QQ", process="QQ.exe",
                                  pid=1, peak=0.6, meter_ok=True)
            self.assertTrue(Path(tmp, "audio_diagnostics.jsonl.1").exists())
            self.assertLess(path.stat().st_size, 2048)

    def test_bundle_contains_audio_chain_and_never_raw_settings(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            data = Path(tmp)
            # Deliberately create private source files: they must never be copied.
            (data / "settings.json").write_text(
                '{"account":"alice@example.com","api_key":"SECRET"}', encoding="utf-8")
            (data / ".env").write_text("API_KEY=SECRET", encoding="utf-8")
            log = AppLog(tmp)
            log.record("app_started", version="1.5.2", executable=r"C:\\Users\\Alice\\app.exe")
            log.record_diagnostic("audio_session_discovered", app="QQ", process="QQ.exe",
                                  pid=1234, state=0, iid_fp="0123456789abcdef",
                                  peak=0.0, meter_ok=True, reason="session_discovered")
            log.record_diagnostic("audio_rising_edge", app="QQ", process="QQ.exe",
                                  pid=1234, state=1, iid_fp="0123456789abcdef",
                                  peak=0.75, prev_peak=0.0, threshold=0.01, meter_ok=True)
            log.record_diagnostic("notification_suppressed", app="QQ", process="QQ.exe",
                                  reason="target_foreground", is_foreground=True)
            log.record_diagnostic("popup_requested", app="QQ", process="QQ.exe",
                                  is_foreground=False)
            log.record_diagnostic("popup_result", app="QQ", process="QQ.exe",
                                  result="native_accepted")

            bundle = create_diagnostic_bundle(
                tmp, version="1.5.2", monitoring=True, update_status="no_update",
                targets=[{"display_name":"QQ","process_name":"QQ.exe","enabled":True}],
                output_dir=out,
            )
            self.assertTrue(bundle.exists())
            with zipfile.ZipFile(bundle) as archive:
                self.assertIsNone(archive.testzip())
                names = set(archive.namelist())
                self.assertIn("events/audio_diagnostics.jsonl", names)
                self.assertIn("diagnostics.txt", names)
                self.assertIn("manifest.json", names)
                self.assertNotIn("settings.json", names)
                self.assertNotIn(".env", names)
                all_text = b"".join(archive.read(n) for n in names if n.endswith((".jsonl", ".txt", ".json")))
                for secret in (b"alice@example.com", b"SECRET", b"C:\\\\Users\\\\Alice", b"api_key"):
                    self.assertNotIn(secret, all_text)
                events = [json.loads(x) for x in archive.read("events/audio_diagnostics.jsonl").splitlines()]
                self.assertEqual(
                    ["audio_session_discovered", "audio_rising_edge",
                     "notification_suppressed", "popup_requested", "popup_result"],
                    [x["event"] for x in events],
                )
                sums = archive.read("SHA256SUMS.txt").decode("utf-8")
                self.assertIn(hashlib.sha256(archive.read("manifest.json")).hexdigest(), sums)

    def test_bundle_marks_event_limit_and_export_window(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            log = AppLog(tmp)
            for i in range(1203):
                log.record_diagnostic("popup_requested", app="QQ", process="QQ.exe", pid=i)
            bundle = create_diagnostic_bundle(
                tmp, version="1.5.2", monitoring=True, update_status="no_update",
                targets=[], output_dir=out,
            )
            with zipfile.ZipFile(bundle) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(1200, manifest["audio_event_count"])
                self.assertEqual(1200, manifest["audio_event_limit"])
                self.assertTrue(manifest["event_limit_reached"])
                self.assertTrue(manifest["event_window_may_be_truncated"])
                self.assertIsNotNone(manifest["audio_event_window_start"])
                self.assertIsNotNone(manifest["audio_event_window_end"])
                self.assertIn("截断", archive.read("diagnostics.txt").decode("utf-8"))

    def test_rotated_only_audio_log_marks_manifest_and_report_truncated(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            log = AppLog(tmp)
            log.record_diagnostic("popup_requested", app="QQ", process="QQ.exe", pid=1)
            source = Path(tmp, "audio_diagnostics.jsonl")
            rotated = Path(tmp, "audio_diagnostics.jsonl.1")
            source.replace(rotated)
            bundle = create_diagnostic_bundle(
                tmp, version="1.5.2", monitoring=True, update_status="no_update",
                targets=[], output_dir=out,
            )
            with zipfile.ZipFile(bundle) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                report = archive.read("diagnostics.txt").decode("utf-8")
                self.assertTrue(manifest["event_window_may_be_truncated"])
                self.assertIn("截断", report)

    def test_oversized_active_audio_log_marks_window_truncated(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            event = json.dumps({
                "time": "2026-11-04T12:00:00+08:00", "event": "popup_requested",
                "app": "QQ", "process": "QQ.exe", "pid": 1,
            }, separators=(",", ":")).encode("utf-8")
            Path(tmp, "audio_diagnostics.jsonl").write_bytes(
                b"x" * (_MAX_AUDIO_LOG_BYTES + 1) + b"\n" + event + b"\n"
            )
            bundle = create_diagnostic_bundle(
                tmp, version="1.5.2", monitoring=True, update_status="no_update",
                targets=[], output_dir=out,
            )
            with zipfile.ZipFile(bundle) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                report = archive.read("diagnostics.txt").decode("utf-8")
                self.assertTrue(manifest["event_window_may_be_truncated"])
                self.assertIn("截断", report)

    def test_bundle_manifest_is_content_verified(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            log = AppLog(tmp)
            log.record_diagnostic("popup_result", app="QQ", process="QQ.exe", result="native_accepted")
            bundle = create_diagnostic_bundle(
                tmp, version="1.5.2", monitoring=True, update_status="no_update",
                targets=[], output_dir=out,
            )
            with zipfile.ZipFile(bundle) as archive:
                rows = archive.read("SHA256SUMS.txt").decode("utf-8").splitlines()
                for row in rows:
                    h, filename, size = row.split("  ", 2)
                    actual = archive.read(filename)
                    self.assertEqual(hashlib.sha256(actual).hexdigest(), h)
                    self.assertEqual(len(actual), int(size.split()[0]))

    def test_bad_and_unrecognized_audio_log_lines_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "audio_diagnostics.jsonl")
            path.write_text(
                "not json\n" +
                json.dumps({"time":"2026-11-04T12:00:00+08:00","event":"audio_rising_edge",
                            "app":"QQ","process":"QQ.exe","peak":0.8}) + "\n" +
                json.dumps({"time":"2026-11-04T12:00:01+08:00","event":"secret_dump",
                            "token":"secret"}) + "\n" +
                json.dumps({"time":r"C:\Users\Alice\secret.txt","event":"audio_rising_edge",
                            "app":"QQ","process":"QQ.exe","peak":0.8}) + "\n",
                encoding="utf-8",
            )
            events = _read_audio_events(Path(tmp))
            self.assertEqual(1, len(events))
            self.assertEqual("audio_rising_edge", events[0]["event"])
            self.assertNotIn("token", events[0])

    def test_chinese_app_names_and_manifest_targets_preserved_without_process_confusion(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            log = AppLog(tmp)
            log.record_diagnostic("audio_rising_edge", app="钉钉", process="dingtalk.exe", pid=101, peak=0.8, meter_ok=True)
            log.record_diagnostic("audio_rising_edge", app="微信", process="weixin.exe", pid=102, peak=0.7, meter_ok=True)
            log.record_diagnostic("audio_rising_edge", app="企业微信", process="wxwork.exe", pid=103, peak=0.6, meter_ok=True)
            log.record_diagnostic("audio_rising_edge", app="QQ", process="QQ.exe", pid=104, peak=0.5, meter_ok=True)
            log.record_diagnostic("audio_rising_edge", app="DingTalk-Lite", process="DingTalkLite.exe", pid=105, peak=0.5, meter_ok=True)
            log.record_diagnostic("audio_enumeration_failed", reason="audio_enumeration_failed")
            log.record_diagnostic("audio_rising_edge", app="../bad/path", process="bad.exe", pid=106, peak=0.5, meter_ok=True)
            log.record_diagnostic("audio_rising_edge", app="   ", process="empty.exe", pid=107, peak=0.5, meter_ok=True)
            log.record_diagnostic("audio_rising_edge", app="Bad\nApp", process="ctrl.exe", pid=108, peak=0.5, meter_ok=True)
            log.record_diagnostic("audio_rising_edge", app="Null\x00Byte", process="null.exe", pid=109, peak=0.5, meter_ok=True)
            log.record_diagnostic("audio_rising_edge", app="A" * 65, process="long.exe", pid=110, peak=0.5, meter_ok=True)

            targets = [
                {"display_name": "钉钉", "process_name": "DingtalkLauncher.exe", "enabled": True},
                {"display_name": "微信", "process_name": "Weixin.exe", "enabled": True},
                {"display_name": "企业微信", "process_name": "WXWork.exe", "enabled": True},
                {"display_name": "QQ", "process_name": "QQ.exe", "enabled": True},
                {"display_name": "DingTalk-Lite", "process_name": "DingTalkLite.exe", "enabled": True},
                {"display_name": "../bad/path", "process_name": "evil.exe", "enabled": True},
                {"display_name": "   ", "process_name": "blank.exe", "enabled": True},
                {"display_name": "Bad\nApp", "process_name": "ctrl_t.exe", "enabled": True},
                {"display_name": "Null\x00Byte", "process_name": "null_t.exe", "enabled": True},
                {"display_name": "A" * 65, "process_name": "long_t.exe", "enabled": True},
            ]

            bundle = create_diagnostic_bundle(
                tmp, version="1.5.2", monitoring=True, update_status="no_update",
                targets=targets, output_dir=out,
            )

            with zipfile.ZipFile(bundle) as archive:
                self.assertIsNone(archive.testzip())
                manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
                target_by_proc = {t["process_name"]: t for t in manifest["targets"]}
                self.assertEqual("钉钉", target_by_proc["DingtalkLauncher.exe"].get("name"))
                self.assertEqual("微信", target_by_proc["Weixin.exe"].get("name"))
                self.assertEqual("企业微信", target_by_proc["WXWork.exe"].get("name"))
                self.assertEqual("QQ", target_by_proc["QQ.exe"].get("name"))
                self.assertEqual("DingTalk-Lite", target_by_proc["DingTalkLite.exe"].get("name"))
                self.assertNotIn("name", target_by_proc["evil.exe"])
                self.assertNotIn("name", target_by_proc["blank.exe"])
                self.assertNotIn("name", target_by_proc["ctrl_t.exe"])
                self.assertNotIn("name", target_by_proc["null_t.exe"])
                self.assertNotIn("name", target_by_proc["long_t.exe"])

                events = [json.loads(x) for x in archive.read("events/audio_diagnostics.jsonl").decode("utf-8").splitlines()]
                self.assertEqual(11, len(events))
                # Verify app and process semantics are distinct and preserved
                dingtalk_ev = next(e for e in events if e.get("process") == "dingtalk.exe")
                self.assertEqual("钉钉", dingtalk_ev.get("app"))
                self.assertEqual("dingtalk.exe", dingtalk_ev.get("process"))

                weixin_ev = next(e for e in events if e.get("process") == "weixin.exe")
                self.assertEqual("微信", weixin_ev.get("app"))

                wxwork_ev = next(e for e in events if e.get("process") == "wxwork.exe")
                self.assertEqual("企业微信", wxwork_ev.get("app"))

                qq_ev = next(e for e in events if e.get("process") == "QQ.exe")
                self.assertEqual("QQ", qq_ev.get("app"))

                hyphen_ev = next(e for e in events if e.get("process") == "DingTalkLite.exe")
                self.assertEqual("DingTalk-Lite", hyphen_ev.get("app"))

                enum_ev = next(e for e in events if e.get("event") == "audio_enumeration_failed")
                self.assertNotIn("app", enum_ev)

                bad_ev = next(e for e in events if e.get("process") == "bad.exe")
                self.assertNotIn("app", bad_ev)

                empty_ev = next(e for e in events if e.get("process") == "empty.exe")
                self.assertNotIn("app", empty_ev)

                ctrl_ev = next(e for e in events if e.get("process") == "ctrl.exe")
                self.assertNotIn("app", ctrl_ev)

                null_ev = next(e for e in events if e.get("process") == "null.exe")
                self.assertNotIn("app", null_ev)

                long_ev = next(e for e in events if e.get("process") == "long.exe")
                self.assertNotIn("app", long_ev)

    def test_v170_fullscreen_reason_render_telemetry_and_manifest_sections(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            log = AppLog(tmp)
            log.record_diagnostic(
                "notification_suppressed", app="微信", process="Weixin.exe",
                reason="fullscreen_active", trigger="flash",
            )
            log.record_diagnostic(
                "window_flash_trigger", app="微信", process="Weixin.exe",
                trigger="flash",
            )
            log.record_diagnostic(
                "notification_suppressed", app="微信", process="Weixin.exe",
                reason="cross_signal_dedup", trigger="audio",
            )
            log.record_diagnostic(
                "popup_gpu_blur_fallback", app="微信", process="Weixin.exe",
            )
            log.record_diagnostic(
                "popup_result", app="微信", process="Weixin.exe",
                result="native_accepted", trigger="flash", template="macos", blur_mode="gpu",
                blur_opacity=30, dark_glass=True, animation="pop",
                stack_mode="list", dpi_scale=1.5, popup_scale=1.0,
                window_title="SECRET_CHAT",
            )
            bundle = create_diagnostic_bundle(
                tmp, version="1.7.0", monitoring=True, update_status="no_update",
                targets=[{"display_name": "微信", "process_name": "Weixin.exe", "enabled": True}],
                output_dir=out,
                appearance={
                    "template": "macos", "banner_style": "auto", "effective_theme": "light",
                    "translucent": True, "blur_opacity": 30, "position": "右上",
                    "has_custom_anchor": False, "popup_scale": 1.0, "stack_mode": "list",
                    "enter_animation": "pop", "slide_direction": "auto",
                    "custom_message": "SECRET_MSG",
                },
                render_state={
                    "native_enabled": True, "backend_alive": True,
                    "gpu_blur_available": True, "flash_hook_available": True,
                    "last_render": {
                        "template": "macos", "theme": "light", "translucent": True,
                        "blur_mode": "gpu", "blur_opacity": 30, "dark_glass": False,
                        "animation": "pop", "dpi_scale": 1.5, "popup_scale": 1.0,
                        "card_w": 660, "card_h": 144,
                    },
                },
            )
            with zipfile.ZipFile(bundle) as archive:
                manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
                self.assertEqual(manifest["appearance"]["template"], "macos")
                self.assertEqual(manifest["appearance"]["blur_opacity"], 30)
                self.assertNotIn("custom_message", manifest["appearance"])
                self.assertTrue(manifest["render_state"]["gpu_blur_available"])
                self.assertTrue(manifest["render_state"]["flash_hook_available"])
                self.assertEqual(manifest["render_state"]["last_render"]["blur_mode"], "gpu")

                events = [json.loads(x) for x in archive.read("events/audio_diagnostics.jsonl").decode("utf-8").splitlines()]
                self.assertEqual(
                    ["notification_suppressed", "window_flash_trigger", "notification_suppressed", "popup_gpu_blur_fallback", "popup_result"],
                    [e["event"] for e in events],
                )
                self.assertEqual(events[0].get("reason"), "fullscreen_active")
                self.assertEqual(events[0].get("trigger"), "flash")
                self.assertEqual(events[1].get("trigger"), "flash")
                self.assertEqual(events[2].get("reason"), "cross_signal_dedup")
                self.assertEqual(events[2].get("trigger"), "audio")
                self.assertEqual(events[4].get("trigger"), "flash")
                self.assertEqual(events[4].get("blur_mode"), "gpu")
                self.assertEqual(events[4].get("blur_opacity"), 30)
                self.assertTrue(events[4].get("dark_glass"))
                self.assertEqual(events[4].get("animation"), "pop")
                self.assertEqual(events[4].get("dpi_scale"), 1.5)
                self.assertNotIn("window_title", events[4])

                report = archive.read("diagnostics.txt").decode("utf-8")
                self.assertIn("外观配置：", report)
                self.assertIn("渲染状态：", report)
                self.assertNotIn("SECRET_MSG", report)
                self.assertNotIn("SECRET_CHAT", report)

    def test_click_activation_telemetry_is_exported_with_allowlisted_reasons_only(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            log = AppLog(tmp)
            log.record_diagnostic("popup_click_received", app="微信", process="Weixin.exe")
            log.record_diagnostic("popup_click_close", app="钉钉", process="DingTalk.exe")
            log.record_diagnostic(
                "popup_click_activate_ok", app="微信", process="Weixin.exe",
                reason="wechat_uia", window_title="PRIVATE_CHAT_TITLE",
            )
            log.record_diagnostic(
                "popup_click_activate_ok", app="钉钉", process="DingTalk.exe",
                reason="foreground_attach",
            )
            log.record_diagnostic(
                "popup_click_activate_failed", app="微信", process="Weixin.exe",
                reason="wechat_uia_not_visible",
            )
            log.record_diagnostic(
                "popup_click_activate_failed", app="邮件", process="xiezuo.exe",
                reason="not_allowlisted_secret_reason",
            )
            bundle = create_diagnostic_bundle(
                tmp, version="1.7.3", monitoring=True, update_status="no_update",
                targets=[{"display_name": "微信", "process_name": "Weixin.exe", "enabled": True}],
                output_dir=out,
            )
            with zipfile.ZipFile(bundle) as archive:
                events = [json.loads(x) for x in archive.read("events/audio_diagnostics.jsonl").decode("utf-8").splitlines()]
                self.assertEqual(
                    [
                        "popup_click_received",
                        "popup_click_close",
                        "popup_click_activate_ok",
                        "popup_click_activate_ok",
                        "popup_click_activate_failed",
                        "popup_click_activate_failed",
                    ],
                    [e["event"] for e in events],
                )
                self.assertEqual(events[2].get("reason"), "wechat_uia")
                self.assertNotIn("window_title", events[2])
                self.assertEqual(events[3].get("reason"), "foreground_attach")
                self.assertEqual(events[4].get("reason"), "wechat_uia_not_visible")
                self.assertNotIn("reason", events[5])
                report = archive.read("diagnostics.txt").decode("utf-8")
                self.assertNotIn("PRIVATE_CHAT_TITLE", report)
                self.assertNotIn("not_allowlisted_secret_reason", report)


if __name__ == "__main__":
    unittest.main()
