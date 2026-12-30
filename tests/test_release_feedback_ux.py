# -*- coding: utf-8 -*-
"""Regression tests for built-in changelog, post-upgrade What's New,
local feedback receipt history / read-only status polling, optional update
notice banner, and worker privacy boundaries.
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import changelog_reader
import feedback_history
import update_client
from ui_bridge_adapter import SettingsBridgeAdapter
from update_check_service import UpdateCheckService
from update_state import UpdateStateStore

SAMPLE_UUID = "11111111-2222-4333-8444-555555555555"
SAMPLE_UUID_2 = "aaaaaaaa-bbbb-4ccc-9ddd-eeeeeeeeeeee"


class TestChangelogReader(unittest.TestCase):
    def test_parses_bilingual_changelog_zh_and_en(self):
        sample = (
            "# Changelog\n\n"
            "## [1.8.0] - 2026-12-28\n\n"
            "### 新增\n"
            "- **更新日志**：支持内置查看更新内容。\n\n"
            "### 修复\n"
            "- 修复 `Weixin.exe` 点击跳转。\n\n"
            "<details>\n<summary>English</summary>\n\n"
            "### Added\n"
            "- **Release notes**: Built-in changelog viewer.\n\n"
            "### Fixed\n"
            "- Fixed `Weixin.exe` click activation.\n\n"
            "</details>\n"
        )
        zh = changelog_reader.parse_changelog_markdown(sample, lang="zh-CN")
        self.assertEqual(len(zh), 1)
        self.assertEqual(zh[0]["version"], "1.8.0")
        self.assertEqual(zh[0]["date"], "2026-12-28")
        self.assertEqual([s["heading"] for s in zh[0]["sections"]], ["新增", "修复"])
        self.assertIn("更新日志：支持内置查看更新内容。", zh[0]["sections"][0]["items"][0])
        self.assertNotIn("**", zh[0]["sections"][0]["items"][0])
        self.assertIn("Weixin.exe", zh[0]["sections"][1]["items"][0])
        self.assertNotIn("`", zh[0]["sections"][1]["items"][0])

        en = changelog_reader.parse_changelog_markdown(sample, lang="en-US")
        self.assertEqual([s["heading"] for s in en[0]["sections"]], ["Added", "Fixed"])
        self.assertIn("Release notes: Built-in changelog viewer.", en[0]["sections"][0]["items"][0])

    def test_real_workspace_release_notes_are_curated_and_bilingual(self):
        zh_entries = changelog_reader.load_changelog_entries(lang="zh-CN", limit=20)
        en_entries = changelog_reader.load_changelog_entries(lang="en-US", limit=20)
        self.assertGreaterEqual(len(zh_entries), 6)
        self.assertEqual([e["version"] for e in zh_entries], [e["version"] for e in en_entries])
        self.assertEqual(zh_entries[0]["version"], "1.8.0")
        # Every Chinese entry is curated Chinese-only (no legacy English fallback mixed in)
        for zh_e, en_e in zip(zh_entries, en_entries):
            zh_items = [it for sec in zh_e["sections"] for it in sec["items"]]
            en_items = [it for sec in en_e["sections"] for it in sec["items"]]
            self.assertGreater(len(zh_items), 0)
            self.assertEqual(len(zh_items), len(en_items))
            self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in "".join(zh_items)))
            # Consumer release notes stay flat (no verbose subheadings)
            self.assertEqual(zh_e["sections"][0]["heading"], "")

        en_172 = changelog_reader.get_release_changelog("1.7.2", lang="en-US")
        self.assertIsNotNone(en_172)
        self.assertEqual(en_172["sections"][0]["items"], ["Improved notification popup animation smoothness"])


class TestFeedbackHistoryAndStatus(unittest.TestCase):
    def test_store_records_caps_and_updates_status_safely(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = feedback_history.FeedbackHistoryStore(tmp)
            with self.assertRaises(ValueError):
                store.record_submission("not-a-uuid", version="1.7.2", summary="bad")

            entry = store.record_submission(SAMPLE_UUID.upper(), version="1.7.2", summary="点击弹窗没反应")
            self.assertEqual(entry["feedback_id"], SAMPLE_UUID)
            self.assertEqual(entry["status"], "unreplied")
            self.assertEqual(entry["summary"], "点击弹窗没反应")
            # Legacy status aliases normalize cleanly into the 5 canonical states
            self.assertEqual(feedback_history.normalize_feedback_status("received"), "unreplied")
            self.assertEqual(feedback_history.normalize_feedback_status("investigating"), "fixing")
            self.assertEqual(feedback_history.normalize_feedback_status("replied"), "accepted")
            self.assertEqual(feedback_history.normalize_feedback_status("declined"), "declined")

            updated = store.apply_status(
                SAMPLE_UUID,
                {
                    "status": "fixed",
                    "fixed_in_version": "1.7.3",
                    "reply": "已修复点击跳转问题，感谢反馈！",
                    "updated_at": "2026-12-28T18:00:00Z",
                },
            )
            self.assertIsNotNone(updated)
            self.assertEqual(updated["status"], "fixed")
            self.assertEqual(updated["fixed_in_version"], "1.7.3")
            self.assertEqual(updated["reply"], "已修复点击跳转问题，感谢反馈！")
            self.assertFalse(updated["resolved_notified"])

            changed = store.mark_resolved_notified([SAMPLE_UUID])
            self.assertEqual(changed, 1)
            reloaded = store.list_items()
            self.assertEqual(len(reloaded), 1)
            self.assertTrue(reloaded[0]["resolved_notified"])

    def test_parse_status_payload_strict_validation(self):
        raw = json.dumps({
            "feedbackId": SAMPLE_UUID,
            "status": "fixed",
            "fixedInVersion": "1.8.0",
            "reply": "Fixed in 1.8.0\x00!",
            "updatedAt": "2026-12-28T18:00:00Z",
        }).encode("utf-8")
        parsed = feedback_history.parse_feedback_status_payload(raw, SAMPLE_UUID)
        self.assertEqual(parsed["status"], "fixed")
        self.assertEqual(parsed["fixed_in_version"], "1.8.0")
        self.assertEqual(parsed["reply"], "Fixed in 1.8.0!")

        with self.assertRaises(ValueError):
            feedback_history.parse_feedback_status_payload(
                json.dumps({"feedbackId": SAMPLE_UUID_2, "status": "fixed"}).encode("utf-8"),
                SAMPLE_UUID,
            )

        with self.assertRaises(ValueError):
            feedback_history.fetch_feedback_status(SAMPLE_UUID, base_url="https://evil.example/api")

    def test_service_refresh_skips_when_empty_and_triggers_on_newly_resolved(self):
        with tempfile.TemporaryDirectory() as tmp:
            fetched = []
            resolved_cb = []

            def fake_fetch(fid):
                fetched.append(fid)
                return {
                    "feedback_id": fid,
                    "status": "fixed",
                    "fixed_in_version": "1.7.3",
                    "reply": "已修复",
                    "updated_at": "2026-12-28T18:00:00Z",
                }

            svc = feedback_history.FeedbackStatusService(
                tmp,
                fetch=fake_fetch,
                current_version="1.7.3",
                on_newly_resolved=lambda items: resolved_cb.extend(items),
            )
            # Empty store must make zero network calls
            self.assertFalse(svc.start_refresh(force=True))
            self.assertEqual(fetched, [])

            svc.record_submission(SAMPLE_UUID, version="1.7.2", summary="test")
            svc._run_refresh(svc.store.list_items())
            self.assertEqual(fetched, [SAMPLE_UUID])
            self.assertEqual(len(resolved_cb), 1)
            self.assertEqual(len(svc.unnotified_resolved_items()), 1)

            svc.mark_resolved_notified([SAMPLE_UUID])
            self.assertEqual(svc.unnotified_resolved_items(), [])


class TestNoticeAndWhatsNewAndRpc(unittest.TestCase):
    def _manifest_bytes(self, extra: dict | None = None) -> bytes:
        base = {
            "version": "1.8.0",
            "url": "https://dl.cheneylab.cn/releases/v1.8.0/KnockSetup.exe",
            "sha256": "a" * 64,
            "size": 10_000_000,
            "notes": "Release notes",
        }
        if extra:
            base.update(extra)
        return json.dumps(base).encode("utf-8")

    def test_manifest_parses_optional_notice_and_ignores_malformed_safely(self):
        info_plain = update_client.parse_manifest(self._manifest_bytes())
        self.assertIsNone(info_plain.notice)

        info_with_notice = update_client.parse_manifest(self._manifest_bytes({
            "notice": {
                "id": "notice-2026-12",
                "title": "重要说明",
                "body": "请升级到最新版。",
                "title_en": "Important notice",
                "body_en": "Please upgrade.",
                "level": "warning",
                "url": "https://knock.cheneylab.cn/",
                "min_version": "1.7.0",
                "max_version": "1.7.3",
            }
        }))
        self.assertIsNotNone(info_with_notice.notice)
        self.assertEqual(info_with_notice.notice.id, "notice-2026-12")
        self.assertEqual(info_with_notice.notice.level, "warning")
        self.assertEqual(info_with_notice.notice.url, "https://knock.cheneylab.cn/")

        # Untrusted URL is dropped, while malformed notice never fails update parsing
        info_bad_url = update_client.parse_manifest(self._manifest_bytes({
            "notice": {"id": "n2", "title": "Hi", "url": "https://phishing.example/"}
        }))
        self.assertEqual(info_bad_url.notice.url, "")

        info_malformed = update_client.parse_manifest(self._manifest_bytes({
            "notice": {"id": "bad id with spaces", "title": "x"}
        }))
        self.assertIsNone(info_malformed.notice)

    def test_update_state_whats_new_and_notice_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = UpdateStateStore(pathlib.Path(tmp))
            st = store.load()
            st["current_version"] = "1.7.0"
            store.state_path.write_text(json.dumps(st), encoding="utf-8")

            upgraded = store.reconcile_for_version("1.7.2")
            self.assertTrue(upgraded)
            self.assertEqual(store.pending_whats_new_version("1.7.2"), "1.7.2")

            store.mark_whats_new_seen("1.7.2")
            self.assertIsNone(store.pending_whats_new_version("1.7.2"))

            store.record_notice({
                "id": "n-1",
                "title": "中文标题",
                "body": "中文内容",
                "title_en": "English title",
                "body_en": "English body",
                "level": "info",
                "url": "",
                "min_version": "1.7.0",
                "max_version": "1.7.2",
            })
            zh_n = store.visible_notice("1.7.2", lang="zh-CN")
            en_n = store.visible_notice("1.7.2", lang="en-US")
            self.assertEqual(zh_n["title"], "中文标题")
            self.assertEqual(en_n["title"], "English title")
            self.assertIsNone(store.visible_notice("1.8.0", lang="zh-CN"))

            store.dismiss_notice("n-1")
            self.assertIsNone(store.visible_notice("1.7.2", lang="zh-CN"))

    def test_bridge_rpc_actions_for_changelog_whats_new_feedback_and_notice(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = UpdateStateStore(pathlib.Path(tmp))
            st = store.load()
            st["current_version"] = "1.0.0"
            store.state_path.write_text(json.dumps(st), encoding="utf-8")
            checker = UpdateCheckService(tmp, store=store, current_version=update_client.APP_VERSION)
            store.record_notice({
                "id": "n-rpc",
                "title": "测试公告",
                "body": "内容",
                "level": "info",
                "url": "",
                "min_version": "",
                "max_version": "",
            })
            fb_svc = feedback_history.FeedbackStatusService(
                tmp,
                fetch=lambda fid: {
                    "feedback_id": fid,
                    "status": "fixed",
                    "fixed_in_version": update_client.APP_VERSION,
                    "reply": "已修复",
                    "updated_at": "2026-12-28T18:00:00Z",
                },
                current_version=update_client.APP_VERSION,
            )

            class FakeApp:
                cfg = {"targets": {}, "language": "zh-CN"}
                monitoring = True
                _update_checker = checker
                _feedback_service = fb_svc

            adapter = SettingsBridgeAdapter(FakeApp(), lambda _c: None)

            # Record a feedback item and resolve it
            snap = adapter.handle({
                "action": "record_feedback_submission",
                "feedback_id": SAMPLE_UUID,
                "version": "1.7.2",
                "summary": "点击弹窗不跳转",
            })
            self.assertEqual(len(snap["feedback_history"]), 1)
            fb_svc._run_refresh(fb_svc.store.list_items())

            # Snapshot exposes pending whats_new (with resolved feedback) and active_notice
            snap2 = adapter.handle({"action": "get_state"})
            self.assertIsNotNone(snap2["whats_new"])
            self.assertEqual(snap2["whats_new"]["version"], update_client.APP_VERSION)
            self.assertEqual(len(snap2["whats_new"]["resolved_feedback"]), 1)
            self.assertEqual(snap2["active_notice"]["id"], "n-rpc")

            # get_changelog returns parsed entries
            snap_cl = adapter.handle({"action": "get_changelog"})
            self.assertGreaterEqual(len(snap_cl["changelog"]), 3)

            # acknowledge_whats_new clears whats_new and marks resolved feedback notified
            snap3 = adapter.handle({"action": "acknowledge_whats_new", "feedback_ids": [SAMPLE_UUID]})
            self.assertIsNone(snap3["whats_new"])
            self.assertTrue(snap3["feedback_history"][0]["resolved_notified"])

            # dismiss_notice hides active_notice persistently
            snap4 = adapter.handle({"action": "dismiss_notice", "notice_id": "n-rpc"})
            self.assertIsNone(snap4["active_notice"])

    def test_worker_status_route_has_no_private_cf_ids_and_no_incoming_oracle(self):
        worker_src = (ROOT / "infra" / "feedback-worker" / "src" / "worker.mjs").read_text(encoding="utf-8")
        wrangler_src = (ROOT / "infra" / "feedback-worker" / "wrangler.jsonc").read_text(encoding="utf-8")
        self.assertIn("STATUS_PATH_RE", worker_src)
        self.assertIn("replies/${normalizedId}.json", worker_src)
        # Ensure GET status handler executable code never probes incoming/ ZIPs and no private bucket/account leaked
        status_fn = worker_src[worker_src.index("async function handleStatus"):worker_src.index("export default")]
        status_code_only = "\n".join(
            line for line in status_fn.splitlines() if not line.lstrip().startswith("//")
        )
        self.assertNotIn("incoming/", status_code_only)
        self.assertIn("YOUR_PRIVATE_DIAGNOSTICS_BUCKET", wrangler_src)
        self.assertIn("YOUR_STATUS_RATE_LIMIT_NAMESPACE_ID", wrangler_src)
        # Ensure no raw 32-hex account/namespace IDs are ever committed in wrangler.jsonc
        import re as _re
        self.assertIsNone(_re.search(r'"[0-9a-f]{32}"', wrangler_src))


if __name__ == "__main__":
    unittest.main()
