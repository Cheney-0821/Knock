"""Tests for running-app discovery, visual Edit App RPC enhancements, and UI polish."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app_registration import list_running_desktop_apps
from ui_bridge_adapter import SettingsBridgeAdapter

ROOT = Path(__file__).resolve().parents[1]


class UxPolishTests(unittest.TestCase):
    def test_running_apps_prioritizes_audio_sessions_and_excludes_system_procs(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            wechat = base / "Weixin.exe"
            edge = base / "msedge.exe"
            notepad = base / "notepad.exe"
            for f in (wechat, edge, notepad):
                f.write_bytes(b"MZ")

            fake_procs = [
                {"pid": 10, "name": "explorer.exe", "exe": r"C:\Windows\explorer.exe"},
                {"pid": 11, "name": "Knock.exe", "exe": str(base / "Knock.exe")},
                {"pid": 12, "name": "notepad.exe", "exe": str(notepad)},
                {"pid": 13, "name": "msedge.exe", "exe": str(edge)},
                {"pid": 14, "name": "Weixin.exe", "exe": str(wechat)},
                {"pid": 15, "name": "bg_daemon.exe", "exe": ""},
            ]
            items = list_running_desktop_apps(
                monitored_processes={"msedge.exe"},
                language="en-US",
                process_iter=lambda: fake_procs,
                visible_pids={10, 11, 12, 13, 14},
                audio_processes={"weixin.exe"},
            )
            names = [x["process_name"] for x in items]
            self.assertEqual(names, ["Weixin.exe", "msedge.exe", "notepad.exe"])
            self.assertEqual(items[0]["display_name"], "WeChat")
            self.assertTrue(items[0]["has_audio_session"])
            self.assertFalse(items[0]["already_monitored"])
            self.assertTrue(items[1]["already_monitored"])

    def test_edit_app_supports_clear_icon_and_executable_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "ChatApp.exe"
            exe.write_bytes(b"MZ")
            saved = []

            class FakeApp:
                cfg = {
                    "targets": {"Chat": "OldChat.exe"},
                    "icons": {"Chat": str(Path(tmp) / "old.png")},
                    "icon_chars": {},
                    "icon_colors": {},
                    "app_paths": {},
                }
                monitoring = False

            adapter = SettingsBridgeAdapter(FakeApp(), lambda cfg: saved.append(dict(cfg)))
            adapter.handle({
                "action": "edit_app",
                "old_process_name": "OldChat.exe",
                "display_name": "Chat",
                "process_name": "ChatApp.exe",
                "icon_char": "CH",
                "icon_color": "#07C160",
                "clear_icon": True,
                "executable_path": str(exe),
            })
            self.assertNotIn("Chat", FakeApp.cfg["icons"])
            self.assertEqual(FakeApp.cfg["icon_chars"]["Chat"], "CH")
            self.assertEqual(FakeApp.cfg["icon_colors"]["Chat"], "#07C160")
            self.assertEqual(
                Path(FakeApp.cfg["app_paths"]["Chat"]["executable_path"]).resolve(),
                exe.resolve(),
            )

    def test_resolve_app_preview_does_not_mutate_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "Weixin.exe"
            exe.write_bytes(b"MZ")

            class FakeApp:
                cfg = {"targets": {}}
                monitoring = False

            adapter = SettingsBridgeAdapter(FakeApp(), lambda cfg: None)
            snap = adapter.handle({"action": "resolve_app_preview", "path": str(exe)})
            self.assertEqual(snap["resolved_candidate"]["process_name"], "Weixin.exe")
            self.assertEqual(FakeApp.cfg["targets"], {})

    def test_ui_removed_manual_add_and_test_notification_buttons(self):
        overview = (ROOT / "ui_winui" / "Knock.UI" / "Pages" / "OverviewPage.xaml").read_text(encoding="utf-8")
        appearance = (ROOT / "ui_winui" / "Knock.UI" / "Pages" / "AppearancePage.xaml").read_text(encoding="utf-8")
        self.assertNotIn("AddManualButton", overview)
        self.assertNotIn("ChangeIcon_Click", overview)
        self.assertIn("MenuFlyout", overview)
        self.assertNotIn("TestNotificationButton", appearance)
        self.assertNotIn("TestNotification_Click", appearance)

    def test_about_page_has_curtain_style_github_links_and_update_expander(self):
        about = (ROOT / "ui_winui" / "Knock.UI" / "Pages" / "AboutPage.xaml").read_text(encoding="utf-8")
        quiet = (ROOT / "ui_winui" / "Knock.UI" / "Pages" / "QuietPage.xaml").read_text(encoding="utf-8")
        appearance = (ROOT / "ui_winui" / "Knock.UI" / "Pages" / "AppearancePage.xaml").read_text(encoding="utf-8")
        overview = (ROOT / "ui_winui" / "Knock.UI" / "Pages" / "OverviewPage.xaml").read_text(encoding="utf-8")
        uploader = (ROOT / "ui_winui" / "Knock.UI" / "Services" / "DiagnosticFeedbackUploader.cs").read_text(encoding="utf-8")
        worker = (ROOT / "infra" / "feedback-worker" / "src" / "worker.mjs").read_text(encoding="utf-8")
        self.assertIn("https://github.com/Cheney-0821/Knock", about)
        self.assertIn("https://knock.cheneylab.cn/", about)
        self.assertIn("WebsiteLinkButton", about)
        self.assertNotIn("ReleasesLinkButton", about)
        self.assertIn("UpdateExpander", about)
        self.assertNotIn("UpdateActionsPanel", about)
        update_tag = about.split('x:Name="UpdateExpander"', 1)[1].split(">", 1)[0]
        self.assertIn('IsExpanded="False"', update_tag)
        glass_tag = appearance.split('x:Name="GlassExpander"', 1)[1].split(">", 1)[0]
        self.assertIn('IsExpanded="False"', glass_tag)
        header_section = about.split("<Expander.Header>", 1)[1].split("</Expander.Header>", 1)[0]
        for btn in ("CheckUpdateButton", "DownloadUpdateButton", "CancelDownloadButton", "InstallUpdateButton"):
            self.assertIn(btn, header_section)
        self.assertIn("DiagnosticsExpander", about)
        self.assertIn("FeedbackCard", about)
        self.assertIn("AutoDownloadCheckBox", about)
        self.assertIn("QuietExpander", quiet)
        self.assertIn("HeaderIconGlyph=", overview)
        self.assertEqual(appearance.count("HeaderIconGlyph="), 7)
        for ctrl in ("PopupTemplateCombo", "GlassExpander", "TranslucentToggle", "BlurOpacityCombo", "CustomizeLayoutButton", "StackModeCombo", "EnterAnimationCombo", "SlideDirectionCombo", "PreviewPopupsButton"):
            self.assertIn(ctrl, appearance)
        self.assertNotIn("TemplateWin10Item", appearance)
        self.assertNotIn("GlassModeCombo", appearance)
        self.assertNotIn("BlurOpacitySlider", appearance)
        self.assertNotIn("SoundCard", appearance)
        self.assertNotIn("SoundToggle", appearance)
        about_cs = (ROOT / "ui_winui" / "Knock.UI" / "Pages" / "AboutPage.xaml.cs").read_text(encoding="utf-8")
        self.assertNotIn("DefaultButton = ContentDialogButton.Close", about_cs)
        self.assertIn("https://knock-feedback.cheneylab.cn/api/feedback", uploader)
        self.assertIn("X-Knock-Consent", uploader)
        self.assertIn("AllowAutoRedirect = false", uploader)
        self.assertIn("knock-feedback-upload", worker)
        self.assertIn("X-Knock-Consent", worker)


if __name__ == "__main__":
    unittest.main()
