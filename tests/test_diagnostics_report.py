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


if __name__ == '__main__':
    unittest.main()
