"""Unit tests for Knock v1.6.0 legacy data migration and upgrade cleanup."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core_settings import migrate_legacy_data_dir

ROOT = Path(__file__).resolve().parents[1]


class KnockLegacyMigrationTests(unittest.TestCase):
    def test_migrates_settings_icons_and_rewrites_icon_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            legacy = base / "消息通知助手"
            target = base / "Knock"
            legacy_icons = legacy / "icons"
            legacy_icons.mkdir(parents=True)
            avatar = legacy_icons / "app_wechat.png"
            avatar.write_bytes(b"PNG-DATA")
            external = base / "custom_avatar.png"
            external.write_bytes(b"EXT-DATA")

            (legacy / "stats.json").write_text('[{"app": "微信"}]', encoding="utf-8")
            (legacy / "update_state.json").write_text('{"current_version": "1.5.4"}', encoding="utf-8")
            (legacy / "settings.json").write_text(
                json.dumps(
                    {
                        "targets": {"微信": "Weixin.exe", "QQ": "QQ.exe"},
                        "icons": {
                            "微信": str(avatar),
                            "QQ": str(external),
                        },
                        "duration": 7,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            migrated = migrate_legacy_data_dir(legacy, target)
            self.assertTrue(migrated)

            # Target received settings, stats, update_state, and icons.
            self.assertTrue((target / "settings.json").is_file())
            self.assertTrue((target / "stats.json").is_file())
            self.assertTrue((target / "update_state.json").is_file())
            migrated_avatar = target / "icons" / "app_wechat.png"
            self.assertEqual(migrated_avatar.read_bytes(), b"PNG-DATA")

            data = json.loads((target / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(data["duration"], 7)
            self.assertEqual(data["icons"]["微信"], str(migrated_avatar))
            # Custom icon path outside legacy icons dir stays untouched.
            self.assertEqual(data["icons"]["QQ"], str(external))

            # Non-destructive: legacy folder remains intact for safe rollback.
            self.assertTrue((legacy / "settings.json").is_file())
            self.assertTrue(avatar.is_file())

    def test_does_not_overwrite_existing_knock_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            legacy = base / "消息通知助手"
            target = base / "Knock"
            legacy.mkdir()
            target.mkdir()
            (legacy / "settings.json").write_text('{"duration": 9}', encoding="utf-8")
            (target / "settings.json").write_text('{"duration": 3}', encoding="utf-8")

            migrated = migrate_legacy_data_dir(legacy, target)
            self.assertFalse(migrated)
            data = json.loads((target / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(data["duration"], 3)

    def test_setup_cleans_legacy_binaries_shortcuts_and_signals_both_owners(self):
        setup = (ROOT / "packaging" / "setup.iss").read_text(encoding="utf-8-sig")
        for marker in (
            'AppId=CheneyMsgNotifier',
            'Type: files; Name: "{app}\\消息通知助手.exe"',
            'Type: filesandordirs; Name: "{app}\\_internal\\ui_winui\\MsgNotifier.UI0"',
            'Type: files; Name: "{autodesktop}\\消息通知助手.lnk"',
            'Type: files; Name: "{autoprograms}\\消息通知助手.lnk"',
            'Type: files; Name: "{userappdata}\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\\消息通知助手.lnk"',
            "Local\\Knock_SingleInstance",
            "Local\\MsgNotifier_SingleInstance",
            "Local\\Knock_InstallShutdown",
            "Local\\MsgNotifier_InstallShutdown",
        ):
            self.assertIn(marker, setup)


if __name__ == "__main__":
    unittest.main()
