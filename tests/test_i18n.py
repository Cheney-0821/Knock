"""Localization parity, resolution, RPC switching, and installer i18n tests."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from unittest import mock

import i18n
from ui_bridge_adapter import SettingsBridgeAdapter

ROOT = Path(__file__).resolve().parents[1]
LOCALES_DIR = ROOT / "locales"
PLACEHOLDER_RE = re.compile(r"\{\d+\}")


class I18nCatalogTests(unittest.TestCase):
    def test_all_locale_files_have_identical_keys_and_placeholders(self):
        files = sorted(LOCALES_DIR.glob("*.json"))
        names = {p.stem for p in files}
        self.assertIn("zh-CN", names)
        self.assertIn("en-US", names)

        catalogs = {}
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict)
            for k, v in data.items():
                self.assertIsInstance(k, str)
                self.assertIsInstance(v, str)
                self.assertTrue(v.strip(), f"Empty translation for {path.name}:{k}")
            catalogs[path.stem] = data

        base_keys = set(catalogs["zh-CN"])
        for lang, data in catalogs.items():
            self.assertEqual(
                set(data),
                base_keys,
                f"Locale {lang} key mismatch: missing={sorted(base_keys - set(data))}, extra={sorted(set(data) - base_keys)}",
            )
            for key in base_keys:
                self.assertEqual(
                    sorted(PLACEHOLDER_RE.findall(catalogs["zh-CN"][key])),
                    sorted(PLACEHOLDER_RE.findall(data[key])),
                    f"Placeholder mismatch for {lang}:{key}",
                )

    def test_every_loc_key_referenced_in_ui_and_python_exists_in_catalogs(self):
        zh = json.loads((LOCALES_DIR / "zh-CN.json").read_text(encoding="utf-8"))
        en = json.loads((LOCALES_DIR / "en-US.json").read_text(encoding="utf-8"))

        referenced: set[str] = set()
        for cs in (ROOT / "ui_winui" / "Knock.UI").rglob("*.cs"):
            txt = cs.read_text(encoding="utf-8")
            referenced.update(re.findall(r'Loc\.[TF]\("([a-z0-9_.]+)"', txt))
        for py_name in ("main.py", "headless_core.py", "update_handoff.py", "i18n.py"):
            txt = (ROOT / "src" / py_name).read_text(encoding="utf-8")
            referenced.update(re.findall(r'\bt\(["\']([a-z0-9_.]+)["\']', txt))

        self.assertTrue(referenced)
        for key in sorted(referenced):
            self.assertIn(key, zh, f"Missing zh-CN key: {key}")
            self.assertIn(key, en, f"Missing en-US key: {key}")

    def test_resolve_language_and_popup_message(self):
        self.assertEqual(i18n.normalize_preference("en-US"), "en-US")
        self.assertEqual(i18n.normalize_preference("zh-CN"), "zh-CN")
        self.assertEqual(i18n.normalize_preference("invalid"), "auto")

        self.assertEqual(i18n.t("app.tagline", lang="zh-CN"), "轻量级 Windows 消息提醒助手")
        self.assertEqual(i18n.t("app.tagline", lang="en-US"), "A lightweight notification companion for Windows.")

        # Untouched defaults localize automatically; custom user text is preserved verbatim.
        self.assertEqual(i18n.resolve_popup_message("可能有新的消息！", lang="en-US"), "You may have a new message!")
        self.assertEqual(i18n.resolve_popup_message("You may have a new message!", lang="zh-CN"), "可能有新的消息！")
        self.assertEqual(i18n.resolve_popup_message("Custom ping!", lang="zh-CN"), "Custom ping!")

    def test_rpc_set_language_persists_and_rejects_invalid(self):
        saved = []

        class FakeApp:
            cfg = {"targets": {}, "language": "auto"}
            monitoring = False

        app = FakeApp()
        adapter = SettingsBridgeAdapter(app, lambda cfg: saved.append(dict(cfg)))

        snap = adapter.handle({"action": "set_language", "language": "en-US"})
        self.assertEqual(snap["language"], "en-US")
        self.assertEqual(snap["resolved_language"], "en-US")
        self.assertEqual(saved[-1]["language"], "en-US")

        snap2 = adapter.handle({"action": "set_language", "language": "zh-CN"})
        self.assertEqual(snap2["language"], "zh-CN")
        self.assertEqual(snap2["resolved_language"], "zh-CN")

        with self.assertRaises(ValueError):
            adapter.handle({"action": "set_language", "language": "fr-FR"})

    def test_setup_iss_has_bilingual_auto_detection(self):
        setup = (ROOT / "packaging" / "setup.iss").read_text(encoding="utf-8-sig")
        self.assertIn("ShowLanguageDialog=no", setup)
        self.assertIn("LanguageDetectionMethod=uilanguage", setup)
        self.assertIn('Name: "en"; MessagesFile: "compiler:Default.isl"', setup)
        self.assertIn('Name: "zh"; MessagesFile: "compiler:Default.isl,packaging\\setup_zh_cn.isl"', setup)
        self.assertTrue((ROOT / "packaging" / "setup_zh_cn.isl").is_file())
        zh_isl = (ROOT / "packaging" / "setup_zh_cn.isl").read_text(encoding="utf-8-sig")
        self.assertIn("LanguageID=$0804", zh_isl)


if __name__ == "__main__":
    unittest.main()
