"""Unit and production-loop regression tests for DingTalk process aliases and per-session rising-edge detection.

Verifies:
1. Bidirectional process alias mapping (DingtalkLauncher.exe <-> DingTalk.exe <-> DingTalkLite.exe)
2. Desktop shortcut resolution of DingtalkLauncher.exe to DingTalk.exe
3. SettingsBridgeAdapter snapshot() target status recognizing DingTalk.exe audio sessions and running processes
4. Duplicate target protection, enable/disable, and remove operations across process aliases
5. Window enumeration in popup activation and MonitorCore foreground check across aliases
6. Production MonitorCoreMixin per-AudioSession rising-edge detection and R2.1.8 simplified unreadable-IID guard:
   - P0: Session A continuous audio (0.4 across cycles) does NOT mask Session B rising edge (0.0 -> 0.7)
   - Session B repeated rising edges (0.0 -> 0.7 -> 0.0 -> 0.8) with cooldown enforcement
   - Same-cycle multi-session simultaneous rising edges deduplicated to a single popup/stats event
   - DingtalkLauncher.exe silent session (0.0) + DingTalk.exe audible session (0.42) triggers
   - Multi-PID / multi-session under same process image (DingTalk.exe) tracked independently
   - Re-enumerated wrapper objects (new id(ses) & shuffled list order) matched via stable InstanceIdentifier and fallback key
   - Disappeared or Expired (State == 2) sessions pruned from lv[app] and do not leak stale peak
   - Single-session COM exceptions (QueryInterface / GetPeakValue / InstanceIdentifier) isolated + throttled log recorded
   - Unrelated process (QQ.exe) strictly isolated from DingTalk targets
   - Non-aliased apps (Weixin.exe, WXWork.exe) single & multi-session rising-edge compatibility
   - Disabled target (via configured name or alias), DND active, and foreground window suppression
   - Full _run_mon loop test driving multi-cycle continuous Session A + rising-edge Session B popup trigger
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app_registration import resolve_app_file
from core_settings import PROCESS_ALIASES, get_equivalent_process_names
from monitor_core import MonitorCoreMixin
from ui_bridge_adapter import SettingsBridgeAdapter


class FakeApp:
    def __init__(self, cfg):
        self.cfg = cfg
        self.monitoring = True
        self._audio_session_processes = set()


class MonitorHost(MonitorCoreMixin):
    def __init__(self, cfg=None):
        self.cfg = cfg or {}
        self.monitoring = True
        self._monitor_generation = 1
        self._audio_session_processes = set()


def _make_audio_session(
    proc_name: str,
    peak: float = 0.0,
    *,
    pid: int = 1000,
    state: int = 1,
    instance_id: str | None = None,
    identifier: str | None = "session-ident",
    grouping_param: str | None = "{00000000-0000-0000-0000-000000000001}",
    qi_error: Exception | None = None,
    peak_error: Exception | None = None,
) -> MagicMock:
    """Create a fresh pycaw AudioSession mock with a distinct Python object id()."""
    ses = MagicMock()
    ses.Process = MagicMock()
    ses.Process.name.return_value = proc_name
    ses.Process.pid = pid
    ses.ProcessId = pid
    ses.State = state
    ses.InstanceIdentifier = instance_id
    ses.Identifier = identifier
    ses.GroupingParam = grouping_param

    meter = MagicMock()
    if peak_error is not None:
        meter.GetPeakValue.side_effect = peak_error
    else:
        meter.GetPeakValue.return_value = peak

    if qi_error is not None:
        ses._ctl.QueryInterface.side_effect = qi_error
    else:
        ses._ctl.QueryInterface.return_value = meter
    return ses


class DingTalkProcessAliasTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    # ------------------------------------------------------------------
    # Alias & Registration & UI Bridge Tests
    # ------------------------------------------------------------------

    def test_bidirectional_alias_resolution(self):
        launcher_eq = get_equivalent_process_names("DingtalkLauncher.exe")
        dingtalk_eq = get_equivalent_process_names("DingTalk.exe")
        lite_eq = get_equivalent_process_names("DINGTALKLITE.EXE")

        expected = {"dingtalklauncher.exe", "dingtalk.exe", "dingtalklite.exe"}
        self.assertEqual(expected, launcher_eq)
        self.assertEqual(expected, dingtalk_eq)
        self.assertEqual(expected, lite_eq)

        self.assertEqual(
            {"weixin.exe"},
            get_equivalent_process_names("WeChat.exe" if "wechat.exe" in PROCESS_ALIASES else "weixin.exe"),
        )
        self.assertEqual({"qq.exe"}, get_equivalent_process_names("QQ.exe"))
        self.assertEqual(set(), get_equivalent_process_names(None))
        self.assertEqual(set(), get_equivalent_process_names(""))

    def test_shortcut_resolution_launcher_to_main_with_sibling(self):
        launcher = self.dir / "DingtalkLauncher.exe"
        launcher.write_bytes(b"MZ launcher")
        fake_lnk = self.dir / "钉钉.lnk"
        fake_lnk.write_bytes(b"fake shortcut")

        with patch("app_registration._read_shortcut", return_value=(str(launcher), "")):
            candidate = resolve_app_file(str(fake_lnk))

        self.assertEqual("DingTalk.exe", candidate.process_name)
        self.assertEqual("钉钉", candidate.display_name)
        self.assertEqual(str(launcher.resolve()), str(Path(candidate.executable_path).resolve()))
        self.assertEqual("known_launcher", candidate.resolution)

    def test_shortcut_resolution_launcher_fallback_without_sibling(self):
        launcher = self.dir / "DingtalkLauncher.exe"
        launcher.write_bytes(b"MZ launcher")
        fake_lnk = self.dir / "钉钉.lnk"
        fake_lnk.write_bytes(b"fake shortcut")

        with patch("app_registration._read_shortcut", return_value=(str(launcher), "")):
            candidate = resolve_app_file(str(fake_lnk))

        self.assertEqual("DingTalk.exe", candidate.process_name)
        self.assertEqual(str(launcher.resolve()), str(Path(candidate.executable_path).resolve()))

    def test_snapshot_status_recognizes_audio_session_under_alias(self):
        cfg = {
            "targets": {"钉钉": "DingtalkLauncher.exe"},
            "disabled_targets": [],
        }
        app = FakeApp(cfg)
        adapter = SettingsBridgeAdapter(app, lambda c: None)

        running_names = set()
        adapter._running_process_names = lambda: running_names

        snap = adapter.snapshot()
        self.assertEqual("not_running", snap["targets"][0]["status"])

        running_names = {"dingtalk.exe"}
        snap = adapter.snapshot()
        self.assertEqual("running", snap["targets"][0]["status"])

        app._audio_session_processes = {"dingtalk.exe"}
        snap = adapter.snapshot()
        self.assertEqual("audio_session", snap["targets"][0]["status"])

        cfg["disabled_targets"] = ["dingtalklauncher.exe"]
        snap = adapter.snapshot()
        self.assertEqual("paused", snap["targets"][0]["status"])

        cfg["disabled_targets"] = ["dingtalk.exe"]
        snap = adapter.snapshot()
        self.assertEqual("paused", snap["targets"][0]["status"])

    def test_duplicate_checks_prevent_alias_collision(self):
        cfg = {"targets": {"钉钉": "DingtalkLauncher.exe"}}
        app = FakeApp(cfg)
        adapter = SettingsBridgeAdapter(app, lambda c: None)

        with self.assertRaises(ValueError) as ctx:
            adapter.handle({"action": "add_app_process", "display_name": "钉钉2", "process_name": "DingTalk.exe"})
        self.assertEqual("already_monitored", str(ctx.exception))

        with self.assertRaises(ValueError) as ctx:
            adapter.handle({"action": "add_app_process", "display_name": "钉钉精简版", "process_name": "DingTalkLite.exe"})
        self.assertEqual("already_monitored", str(ctx.exception))

    def test_remove_and_toggle_via_alias_name(self):
        cfg = {"targets": {"钉钉": "DingtalkLauncher.exe"}, "disabled_targets": []}
        app = FakeApp(cfg)
        saved = []
        adapter = SettingsBridgeAdapter(app, lambda c: saved.append(json.loads(json.dumps(c))))

        adapter.handle({"action": "set_app_enabled", "process_name": "DingTalk.exe", "enabled": False})
        self.assertIn("dingtalklauncher.exe", app.cfg["disabled_targets"])

        adapter.handle({"action": "set_app_enabled", "process_name": "DingTalk.exe", "enabled": True})
        self.assertNotIn("dingtalklauncher.exe", app.cfg["disabled_targets"])

        adapter.handle({"action": "remove_app", "process_name": "DingTalk.exe"})
        self.assertNotIn("钉钉", app.cfg["targets"])

    def test_monitor_core_foreground_alias_check(self):
        host = MonitorHost()

        with patch("win32process.GetWindowThreadProcessId", return_value=(0, 1234)), \
             patch("psutil.Process") as mock_proc:
            mock_proc.return_value.name.return_value = "DingTalk.exe"
            self.assertTrue(host._app_is_foreground("DingtalkLauncher.exe"))

            mock_proc.return_value.name.return_value = "notepad.exe"
            self.assertFalse(host._app_is_foreground("DingtalkLauncher.exe"))

    def test_popup_open_im_window_enumeration_alias(self):
        import popup

        class FakeProcess:
            def __init__(self, pid):
                self._pid = pid

            def name(self):
                return "DingTalk.exe" if self._pid == 100 else "explorer.exe"

        def fake_enum_windows(callback, extra):
            callback(1001, extra)
            callback(1002, extra)

        with patch("win32process.GetWindowThreadProcessId", side_effect=lambda h: (0, 100 if h == 1001 else 200)), \
             patch("psutil.Process", side_effect=FakeProcess), \
             patch("win32gui.GetWindowText", return_value="钉钉"), \
             patch("win32gui.EnumWindows", side_effect=fake_enum_windows), \
             patch("win32gui.IsWindowVisible", return_value=True), \
             patch("win32gui.GetWindowRect", return_value=(0, 0, 800, 600)), \
             patch("ctypes.windll.user32.keybd_event"), \
             patch("ctypes.windll.user32.AllowSetForegroundWindow"), \
             patch("win32gui.ShowWindow"), \
             patch("ctypes.windll.user32.SetForegroundWindow", return_value=1), \
             patch("ctypes.windll.user32.BringWindowToTop"), \
             patch("ctypes.windll.user32.SwitchToThisWindow"), \
             patch("ctypes.windll.user32.GetForegroundWindow", return_value=1001):
            popup._open_im_for("钉钉", "DingtalkLauncher.exe")

    # ------------------------------------------------------------------
    # R2 Production Per-Session Rising-Edge Detection Tests (12 Scenarios)
    # ------------------------------------------------------------------

    def test_01_continuous_session_does_not_mask_second_session_rising_edge(self):
        """Scenario 1 (P0 Core): Session A stays at 0.4 while Session B jumps 0.0 -> 0.7."""
        host = MonitorHost()
        lv = {}

        # Cycle 1: Session A (meeting call) starts at 0.4, Session B (notification channel) is 0.0
        smap_1 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.4, pid=2001, instance_id="iid-meeting-A"),
            _make_audio_session("DingTalk.exe", 0.0, pid=2001, instance_id="iid-notify-B"),
        ])
        trig_1 = host._sample_app_sessions("钉钉", "DingtalkLauncher.exe", smap_1, lv, th=0.01)
        self.assertTrue(trig_1, "Cycle 1 should trigger when Session A rises 0.0 -> 0.4")

        # Cycle 2: Session A remains 0.4, Session B remains 0.0 -> no rising edge
        smap_2 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.4, pid=2001, instance_id="iid-meeting-A"),
            _make_audio_session("DingTalk.exe", 0.0, pid=2001, instance_id="iid-notify-B"),
        ])
        trig_2 = host._sample_app_sessions("钉钉", "DingtalkLauncher.exe", smap_2, lv, th=0.01)
        self.assertFalse(trig_2, "Cycle 2 should not re-trigger while Session A stays 0.4 and B stays 0.0")

        # Cycle 3: Session A still 0.4, Session B jumps 0.0 -> 0.7 -> MUST trigger rising edge!
        smap_3 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.4, pid=2001, instance_id="iid-meeting-A"),
            _make_audio_session("DingTalk.exe", 0.7, pid=2001, instance_id="iid-notify-B"),
        ])
        trig_3 = host._sample_app_sessions("钉钉", "DingtalkLauncher.exe", smap_3, lv, th=0.01)
        self.assertTrue(trig_3, "Cycle 3 MUST trigger when Session B rises 0.0 -> 0.7 even while Session A is 0.4")

    def test_02_session_b_repeated_rising_edges_and_cooldown_constraint(self):
        """Scenario 2: Session A stays 0.4; Session B goes 0.0 -> 0.7 -> 0.0 -> 0.8 with cooldown enforcement."""
        host = MonitorHost()
        fake_cfg = {
            "targets": {"钉钉": "DingtalkLauncher.exe"},
            "disabled_targets": [],
            "cooldown": 3.0,
            "dnd_enabled": False,
        }

        # Five polling cycles:
        # Cycle 0 (t=10.0): A=0.4, B=0.0 -> A rises -> popup #1 (la=10.0)
        # Cycle 1 (t=14.0): A=0.4, B=0.7 -> B rises, t-la=4.0 >= 3.0 -> popup #2 (la=14.0)
        # Cycle 2 (t=15.0): A=0.4, B=0.0 -> B falls -> no popup
        # Cycle 3 (t=15.5): A=0.4, B=0.8 -> B rises, but t-la=1.5 < 3.0 (in cooldown) -> suppressed!
        # Cycle 4 (t=16.0): A=0.4, B=0.0 -> B falls -> no popup
        # Cycle 5 (t=18.0): A=0.4, B=0.8 -> B rises, t-la=4.0 >= 3.0 (cooldown expired) -> popup #3 (la=18.0)
        cycle_data = [
            (10.0, 0.4, 0.0),
            (14.0, 0.4, 0.7),
            (15.0, 0.4, 0.0),
            (15.5, 0.4, 0.8),
            (16.0, 0.4, 0.0),
            (18.0, 0.4, 0.8),
        ]
        idx = {"i": 0}
        popups = []

        def fake_get_all_sessions():
            i = idx["i"]
            _, peak_a, peak_b = cycle_data[i]
            return [
                _make_audio_session("DingTalk.exe", peak_a, pid=3001, instance_id="iid-A"),
                _make_audio_session("DingTalk.exe", peak_b, pid=3001, instance_id="iid-B"),
            ]

        def fake_time():
            return cycle_data[idx["i"]][0]

        def fake_sleep(_):
            idx["i"] += 1
            if idx["i"] >= len(cycle_data):
                host.monitoring = False

        with patch("comtypes.CoInitialize"), \
             patch("monitor_core.load_settings", return_value=fake_cfg), \
             patch("monitor_core.AudioUtilities.GetAllSessions", side_effect=fake_get_all_sessions), \
             patch("popup.show_popup", side_effect=lambda *a, **kw: popups.append(fake_time())), \
             patch.object(host, "_app_is_foreground", return_value=False), \
             patch.object(host, "_log_stats"), \
             patch("time.time", side_effect=fake_time), \
             patch("time.sleep", side_effect=fake_sleep):
            host._run_mon(1)

        self.assertEqual([10.0, 14.0, 18.0], popups)

    def test_03_same_cycle_multi_session_rising_edges_deduplicated(self):
        """Scenario 3: Session A and Session B both jump 0.0 -> >=th in the same cycle; only ONE popup & stats logged."""
        host = MonitorHost()
        fake_cfg = {
            "targets": {"钉钉": "DingtalkLauncher.exe"},
            "disabled_targets": [],
            "cooldown": 0,
            "dnd_enabled": False,
        }
        popups = []
        stats = []

        def fake_get_all_sessions():
            return [
                _make_audio_session("DingTalk.exe", 0.55, pid=3001, instance_id="iid-1"),
                _make_audio_session("DingTalk.exe", 0.85, pid=3002, instance_id="iid-2"),
            ]

        def fake_sleep(_):
            host.monitoring = False

        with patch("comtypes.CoInitialize"), \
             patch("monitor_core.load_settings", return_value=fake_cfg), \
             patch("monitor_core.AudioUtilities.GetAllSessions", side_effect=fake_get_all_sessions), \
             patch("popup.show_popup", side_effect=lambda *a, **kw: popups.append((a, kw))), \
             patch.object(host, "_app_is_foreground", return_value=False), \
             patch.object(host, "_log_stats", side_effect=lambda app: stats.append(app)), \
             patch("time.sleep", side_effect=fake_sleep):
            host._run_mon(1)

        self.assertEqual(1, len(popups), "Simultaneous rising edges in one cycle must only trigger 1 popup")
        self.assertEqual(["钉钉"], stats, "Simultaneous rising edges in one cycle must only log stats once")

    def test_04_launcher_silent_session_plus_main_audible_session(self):
        """Scenario 4: DingtalkLauncher.exe session (0.0) + DingTalk.exe session (0.42) triggers target DingtalkLauncher.exe."""
        host = MonitorHost()
        lv = {}
        smap = host._collect_audio_sessions([
            _make_audio_session("DingtalkLauncher.exe", 0.0, pid=1100, instance_id="iid-launcher"),
            _make_audio_session("DingTalk.exe", 0.42, pid=2200, instance_id="iid-main"),
        ])
        triggered = host._sample_app_sessions("钉钉", "DingtalkLauncher.exe", smap, lv, th=0.01)
        self.assertTrue(triggered)
        self.assertEqual(2, len(lv["钉钉"]))

    def test_05_multi_pid_or_multi_session_same_process_image(self):
        """Scenario 5: Multiple DingTalk.exe sessions (different PIDs and same PID different InstanceIdentifier) judged independently."""
        host = MonitorHost()
        lv = {}

        # Poll 1: PID 4001 is continuous at 0.35, PID 4002 is silent at 0.0
        smap_1 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.35, pid=4001, instance_id="iid-pid4001"),
            _make_audio_session("DingTalk.exe", 0.0, pid=4002, instance_id="iid-pid4002"),
        ])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_1, lv))

        # Poll 2: PID 4001 stays 0.35, PID 4002 rises to 0.37 -> independent trigger
        smap_2 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.35, pid=4001, instance_id="iid-pid4001"),
            _make_audio_session("DingTalk.exe", 0.37, pid=4002, instance_id="iid-pid4002"),
        ])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_2, lv))

    def test_06_wrapper_reenumeration_and_shuffled_order_preserve_session_history(self):
        """Scenario 6: IID-backed session history persists; unknown-IID fallback stays conservative."""
        host = MonitorHost()
        lv = {}

        ses_a_poll1 = _make_audio_session("DingTalk.exe", 0.5, pid=5001, instance_id="iid-stable-A")
        ses_b_poll1 = _make_audio_session("DingTalk.exe", 0.0, pid=5002, instance_id=None, identifier="fallback-B", grouping_param="{GUID-B}")
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", host._collect_audio_sessions([ses_a_poll1, ses_b_poll1]), lv))

        ses_b_poll2 = _make_audio_session("DingTalk.exe", 0.0, pid=5002, instance_id=None, identifier="fallback-B", grouping_param="{GUID-B}")
        ses_a_poll2 = _make_audio_session("DingTalk.exe", 0.5, pid=5001, instance_id="iid-stable-A")
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", host._collect_audio_sessions([ses_b_poll2, ses_a_poll2]), lv))

        ses_b_poll3 = _make_audio_session("DingTalk.exe", 0.6, pid=5002, instance_id=None, identifier="fallback-B", grouping_param="{GUID-B}")
        ses_a_poll3 = _make_audio_session("DingTalk.exe", 0.5, pid=5001, instance_id="iid-stable-A")
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", host._collect_audio_sessions([ses_b_poll3, ses_a_poll3]), lv))

        ses_b_poll4 = _make_audio_session("DingTalk.exe", 0.6, pid=5002, instance_id="iid-fallback-B", identifier="fallback-B", grouping_param="{GUID-B}")
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", host._collect_audio_sessions([ses_b_poll4, ses_a_poll3]), lv))
        ses_b_silent = _make_audio_session("DingTalk.exe", 0.0, pid=5002, instance_id="iid-fallback-B", identifier="fallback-B", grouping_param="{GUID-B}")
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", host._collect_audio_sessions([ses_b_silent, ses_a_poll3]), lv))
        ses_b_rise = _make_audio_session("DingTalk.exe", 0.6, pid=5002, instance_id="iid-fallback-B", identifier="fallback-B", grouping_param="{GUID-B}")
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", host._collect_audio_sessions([ses_b_rise, ses_a_poll3]), lv))

    def test_07_disappeared_and_expired_sessions_cleaned_up(self):
        """Scenario 7: Disappeared or State==2 (Expired) sessions are pruned from lv[app] so subsequent sessions trigger cleanly."""
        host = MonitorHost()
        lv = {}

        # Poll 1: Session A at 0.5, Session B at 0.6
        smap_1 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.5, pid=6001, instance_id="iid-gone"),
            _make_audio_session("DingTalk.exe", 0.6, pid=6002, instance_id="iid-expired"),
        ])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_1, lv))
        self.assertEqual(2, len(lv["钉钉"]))

        # Poll 2: Session A disappeared completely; Session B has State == 2 (Expired)
        smap_2 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.6, pid=6002, state=2, instance_id="iid-expired"),
        ])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_2, lv))
        self.assertEqual({}, lv["钉钉"], "Disappeared and State==2 expired sessions must be pruned from lv[app]")

        # Poll 3: Session B becomes active again (State == 1) with peak 0.6 -> treated as fresh rising edge!
        smap_3 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.6, pid=6002, state=1, instance_id="iid-expired"),
        ])
        self.assertTrue(
            host._sample_app_sessions("钉钉", "DingTalk.exe", smap_3, lv),
            "Re-activated session after expiration cleanup must trigger as a fresh rising edge",
        )

    def test_08_single_session_com_exception_isolation_and_throttled_logging(self):
        """Scenario 8: Bad session throwing in QueryInterface or GetPeakValue does not block good session rising edge."""
        host = MonitorHost()
        lv = {}
        logged_events = []
        host._log_app_event_throttled = MagicMock(
            side_effect=lambda event, **kw: logged_events.append((event, kw))
        )

        ses_bad_qi = _make_audio_session(
            "DingTalk.exe", 0.0, pid=7001, instance_id="iid-bad-qi", qi_error=RuntimeError("COM QI failed")
        )
        ses_bad_peak = _make_audio_session(
            "DingTalk.exe", 0.0, pid=7002, instance_id="iid-bad-peak", peak_error=OSError("Device invalidated")
        )
        ses_good = _make_audio_session("DingTalk.exe", 0.61, pid=7003, instance_id="iid-good")

        smap = host._collect_audio_sessions([ses_bad_qi, ses_bad_peak, ses_good])
        triggered = host._sample_app_sessions("钉钉", "DingtalkLauncher.exe", smap, lv)

        self.assertTrue(triggered, "Good session must still trigger when sibling sessions fail")
        self.assertEqual(2, len(logged_events))
        self.assertEqual("audio_session_meter_failed", logged_events[0][0])
        self.assertEqual("audio_session_meter_failed", logged_events[1][0])
        # R2.1: Bad sessions remain in lv state dictionary (with None) so they are not treated as disappeared
        self.assertEqual(3, len(lv["钉钉"]))
        key_good = host._get_session_key(ses_good, "dingtalk.exe")
        key_bad_qi = host._get_session_key(ses_bad_qi, "dingtalk.exe")
        key_bad_peak = host._get_session_key(ses_bad_peak, "dingtalk.exe")
        self.assertEqual(0.61, lv["钉钉"][key_good])
        self.assertIsNone(lv["钉钉"][key_bad_qi])
        self.assertIsNone(lv["钉钉"][key_bad_peak])

    def test_09_unrelated_process_isolated(self):
        """Scenario 9: High volume on QQ.exe never triggers DingTalk.exe / DingtalkLauncher.exe."""
        host = MonitorHost()
        lv = {}
        smap = host._collect_audio_sessions([
            _make_audio_session("QQ.exe", 0.95, pid=8001, instance_id="iid-qq"),
        ])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingtalkLauncher.exe", smap, lv))
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap, lv))
        self.assertEqual({}, lv["钉钉"])

    def test_10_legacy_non_aliased_apps_compatibility(self):
        """Scenario 10: Weixin.exe and WXWork.exe single-session and multi-session rising-edge detection works cleanly."""
        host = MonitorHost()
        lv = {}

        # Cycle 1: Weixin session 1 at 0.3, session 2 at 0.0; WXWork single session at 0.0
        smap_1 = host._collect_audio_sessions([
            _make_audio_session("Weixin.exe", 0.3, pid=9001, instance_id="wx-1"),
            _make_audio_session("Weixin.exe", 0.0, pid=9001, instance_id="wx-2"),
            _make_audio_session("WXWork.exe", 0.0, pid=9002, instance_id="wxwork-1"),
        ])
        self.assertTrue(host._sample_app_sessions("微信", "Weixin.exe", smap_1, lv))
        self.assertFalse(host._sample_app_sessions("企业微信", "WXWork.exe", smap_1, lv))

        # Cycle 2: Weixin session 1 stays 0.3 while session 2 rises to 0.55; WXWork rises to 0.45
        smap_2 = host._collect_audio_sessions([
            _make_audio_session("Weixin.exe", 0.3, pid=9001, instance_id="wx-1"),
            _make_audio_session("Weixin.exe", 0.55, pid=9001, instance_id="wx-2"),
            _make_audio_session("WXWork.exe", 0.45, pid=9002, instance_id="wxwork-1"),
        ])
        self.assertTrue(host._sample_app_sessions("微信", "Weixin.exe", smap_2, lv))
        self.assertTrue(host._sample_app_sessions("企业微信", "WXWork.exe", smap_2, lv))

    def test_11_disabled_target_dnd_and_foreground_suppression(self):
        """Scenario 11: Disabled target (by configured name or alias), DND active, or foreground active suppresses popup."""
        for subcase, cfg_override, is_dnd, is_fg in [
            ("disabled_by_configured_name", {"disabled_targets": ["DingtalkLauncher.exe"]}, False, False),
            ("disabled_by_alias_name", {"disabled_targets": ["DingTalk.exe"]}, False, False),
            ("dnd_active", {"disabled_targets": [], "dnd_enabled": True}, True, False),
            ("foreground_active", {"disabled_targets": []}, False, True),
        ]:
            with self.subTest(subcase=subcase):
                host = MonitorHost()
                fake_cfg = {
                    "targets": {"钉钉": "DingtalkLauncher.exe"},
                    "disabled_targets": [],
                    "cooldown": 0,
                    "dnd_enabled": False,
                }
                fake_cfg.update(cfg_override)
                popups = []

                def fake_get_all_sessions():
                    return [_make_audio_session("DingTalk.exe", 0.75, pid=27760, instance_id="iid-dt")]

                def fake_sleep(_):
                    host.monitoring = False

                with patch("comtypes.CoInitialize"), \
                     patch("monitor_core.load_settings", return_value=fake_cfg), \
                     patch("monitor_core.AudioUtilities.GetAllSessions", side_effect=fake_get_all_sessions), \
                     patch("popup.show_popup", side_effect=lambda *a, **kw: popups.append((a, kw))), \
                     patch.object(host, "_is_dnd_active", return_value=is_dnd), \
                     patch.object(host, "_app_is_foreground", return_value=is_fg), \
                     patch.object(host, "_log_stats"), \
                     patch("time.sleep", side_effect=fake_sleep):
                    host._run_mon(1)

                self.assertEqual([], popups, f"Subcase {subcase} must not trigger popup")

    def test_12_run_mon_full_loop_continuous_session_a_and_rising_edge_session_b(self):
        """Scenario 12: Full _run_mon loop where Session A stays at 0.4 across cycles and Session B rises 0.0 -> 0.7 in a later cycle."""
        host = MonitorHost()
        fake_cfg = {
            "targets": {"钉钉": "DingtalkLauncher.exe"},
            "disabled_targets": [],
            "cooldown": 0,
            "dnd_enabled": False,
        }

        # Cycle 0: Launcher=0.0, Session A=0.4, Session B=0.0 -> Popup #1 (from Session A rising 0.0 -> 0.4)
        # Cycle 1: Launcher=0.0, Session A=0.4, Session B=0.0 -> No popup (A steady at 0.4, B steady at 0.0)
        # Cycle 2: Launcher=0.0, Session A=0.4, Session B=0.7 -> Popup #2 (from Session B rising 0.0 -> 0.7 while A is 0.4)
        cycles = [
            (0.0, 0.4, 0.0),
            (0.0, 0.4, 0.0),
            (0.0, 0.4, 0.7),
        ]
        step = {"i": 0}
        popups_by_cycle = []

        def fake_get_all_sessions():
            p_launcher, p_a, p_b = cycles[step["i"]]
            # Return brand new wrapper instances each cycle in varying order
            sessions = [
                _make_audio_session("DingtalkLauncher.exe", p_launcher, pid=1100, instance_id="iid-launcher"),
                _make_audio_session("DingTalk.exe", p_a, pid=27760, instance_id="iid-call-A"),
                _make_audio_session("DingTalk.exe", p_b, pid=27760, instance_id="iid-msg-B"),
            ]
            if step["i"] % 2 == 1:
                sessions.reverse()
            return sessions

        def fake_show_popup(*args, **kwargs):
            popups_by_cycle.append((step["i"], args[0], kwargs["proc_name"]))

        def fake_sleep(_):
            step["i"] += 1
            if step["i"] >= len(cycles):
                host.monitoring = False

        with patch("comtypes.CoInitialize"), \
             patch("monitor_core.load_settings", return_value=fake_cfg), \
             patch("monitor_core.AudioUtilities.GetAllSessions", side_effect=fake_get_all_sessions), \
             patch("popup.show_popup", side_effect=fake_show_popup), \
             patch.object(host, "_app_is_foreground", return_value=False), \
             patch.object(host, "_log_stats"), \
             patch("time.sleep", side_effect=fake_sleep):
            host._run_mon(1)

        self.assertEqual(
            [
                (0, "钉钉", "DingtalkLauncher.exe"),
                (2, "钉钉", "DingtalkLauncher.exe"),
            ],
            popups_by_cycle,
            "Popup must fire on Cycle 0 (Session A rising edge) and Cycle 2 (Session B rising edge while A stays 0.4)",
        )

    # ------------------------------------------------------------------
    # R2.1 Session State Continuity & Exception Handling Tests (Scenarios 1-10)
    # ------------------------------------------------------------------

    def test_21_meter_qi_failure_maintains_last_known_peak_no_false_edge(self):
        """R2.1 Scenario 1: Session stays at 0.4; QueryInterface temporarily fails in middle cycle; no false rising edge on recovery."""
        host = MonitorHost()
        lv = {}

        # Cycle 1: Session starts at 0.4 (rising edge 0.0 -> 0.4)
        smap_1 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.4, pid=2101, instance_id="iid-qi-cont"),
        ])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_1, lv))
        skey = host._get_session_key(smap_1["dingtalk.exe"][0], "dingtalk.exe")
        self.assertEqual(0.4, lv["钉钉"][skey])

        # Cycle 2: Session still exists, but QueryInterface throws COM exception
        smap_2 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.4, pid=2101, instance_id="iid-qi-cont", qi_error=RuntimeError("COM QI transient error")),
        ])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_2, lv))
        # Session state must NOT be wiped; last known peak 0.4 must be preserved
        self.assertEqual(0.4, lv["钉钉"][skey])

        # Cycle 3: QueryInterface recovers, peak is still 0.4
        smap_3 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.4, pid=2101, instance_id="iid-qi-cont"),
        ])
        # MUST NOT produce a false rising edge!
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_3, lv))
        self.assertEqual(0.4, lv["钉钉"][skey])

    def test_22_meter_peak_failure_maintains_last_known_peak_no_false_edge(self):
        """R2.1 Scenario 2: Session stays at 0.4; GetPeakValue temporarily fails; no false rising edge on recovery."""
        host = MonitorHost()
        lv = {}

        # Cycle 1: Session starts at 0.4
        smap_1 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.4, pid=2201, instance_id="iid-peak-cont"),
        ])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_1, lv))
        skey = host._get_session_key(smap_1["dingtalk.exe"][0], "dingtalk.exe")

        # Cycle 2: GetPeakValue throws exception
        smap_2 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.0, pid=2201, instance_id="iid-peak-cont", peak_error=OSError("Device query failed")),
        ])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_2, lv))
        self.assertEqual(0.4, lv["钉钉"][skey])

        # Cycle 3: GetPeakValue recovers at 0.4 -> no false rising edge
        smap_3 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.4, pid=2201, instance_id="iid-peak-cont"),
        ])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_3, lv))
        self.assertEqual(0.4, lv["钉钉"][skey])

    def test_23_meter_failure_preserves_silent_baseline_for_subsequent_rising_edge(self):
        """R2.1 Scenario 3: Session at 0.0; Meter temporarily fails; next cycle jumps to 0.7; must trigger rising edge based on last-known 0.0 sample."""
        host = MonitorHost()
        lv = {}

        # Cycle 1: Session is silent at 0.0
        smap_1 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.0, pid=2301, instance_id="iid-silent-edge"),
        ])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_1, lv))
        skey = host._get_session_key(smap_1["dingtalk.exe"][0], "dingtalk.exe")
        self.assertEqual(0.0, lv["钉钉"][skey])

        # Cycle 2: Meter fails
        smap_2 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.0, pid=2301, instance_id="iid-silent-edge", qi_error=RuntimeError("Transient error")),
        ])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_2, lv))
        self.assertEqual(0.0, lv["钉钉"][skey])

        # Cycle 3: Meter recovers, peak jumps to 0.7 -> MUST trigger rising edge!
        smap_3 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.7, pid=2301, instance_id="iid-silent-edge"),
        ])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_3, lv))
        self.assertEqual(0.7, lv["钉钉"][skey])

    def test_24_session_a_meter_failure_does_not_block_session_b_rising_edge(self):
        """R2.1 Scenario 4: Session A Meter fails while Session B rises 0.0 -> 0.7; Session B triggers normally."""
        host = MonitorHost()
        lv = {}

        # Cycle 1: Session A = 0.4, Session B = 0.0
        smap_1 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.4, pid=2401, instance_id="iid-A"),
            _make_audio_session("DingTalk.exe", 0.0, pid=2402, instance_id="iid-B"),
        ])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_1, lv))

        # Cycle 2: Session A Meter fails; Session B rises 0.0 -> 0.7
        smap_2 = host._collect_audio_sessions([
            _make_audio_session("DingTalk.exe", 0.4, pid=2401, instance_id="iid-A", qi_error=RuntimeError("QI error")),
            _make_audio_session("DingTalk.exe", 0.7, pid=2402, instance_id="iid-B"),
        ])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_2, lv), "Session B rising edge must trigger even when Session A Meter fails")

    def test_25_iid_getter_transient_failure_maintains_continuity_no_duplicate_trigger(self):
        """R2.1 Scenario 5: Session steady at 0.4; IID getter temporarily fails, then recovers; must not re-trigger."""
        host = MonitorHost()
        lv = {}

        # Cycle 1: IID normal, peak = 0.4
        ses_c1 = _make_audio_session("DingTalk.exe", 0.4, pid=2501, instance_id="iid-steady", identifier="ident-25", grouping_param="{GUID-25}")
        smap_1 = host._collect_audio_sessions([ses_c1])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_1, lv))

        # Cycle 2: IID getter fails (None), fallback fields available; peak still 0.4
        ses_c2 = _make_audio_session("DingTalk.exe", 0.4, pid=2501, instance_id=None, identifier="ident-25", grouping_param="{GUID-25}")
        smap_2 = host._collect_audio_sessions([ses_c2])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_2, lv), "IID failure on steady session must not re-trigger")

        # Cycle 3: IID getter recovers; peak still 0.4
        ses_c3 = _make_audio_session("DingTalk.exe", 0.4, pid=2501, instance_id="iid-steady", identifier="ident-25", grouping_param="{GUID-25}")
        smap_3 = host._collect_audio_sessions([ses_c3])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_3, lv), "IID recovery on steady session must not re-trigger")

    def test_26_iid_getter_failure_suppresses_unknown_session_edge_until_identity_recovers(self):
        """R2.1.4: Unknown IID session edges are suppressed; detection resumes after identity recovery."""
        host = MonitorHost()
        lv = {}

        ses_c1 = _make_audio_session("DingTalk.exe", 0.0, pid=2601, instance_id="iid-edge", identifier="ident-26", grouping_param="{GUID-26}")
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", host._collect_audio_sessions([ses_c1]), lv))

        ses_c2 = _make_audio_session("DingTalk.exe", 0.7, pid=2601, instance_id=None, identifier="ident-26", grouping_param="{GUID-26}")
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", host._collect_audio_sessions([ses_c2]), lv))
        old_key = ("iid", "dingtalk.exe", "iid-edge", 0)
        self.assertNotIn(old_key, lv["钉钉"])
        self.assertTrue(host._unreadable_groups.get("钉钉"))

        ses_c3 = _make_audio_session("DingTalk.exe", 0.7, pid=2601, instance_id="iid-edge", identifier="ident-26", grouping_param="{GUID-26}")
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", host._collect_audio_sessions([ses_c3]), lv))
        ses_c4 = _make_audio_session("DingTalk.exe", 0.0, pid=2601, instance_id="iid-edge", identifier="ident-26", grouping_param="{GUID-26}")
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", host._collect_audio_sessions([ses_c4]), lv))
        ses_c5 = _make_audio_session("DingTalk.exe", 0.7, pid=2601, instance_id="iid-edge", identifier="ident-26", grouping_param="{GUID-26}")
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", host._collect_audio_sessions([ses_c5]), lv))

    def test_27_same_pid_different_iids_isolate_when_one_iid_fails(self):
        """R2.1 Scenario 7: Same PID has Session 1 (0.4) and Session 2 (0.0). When Session 1 IID fails, it does not contaminate Session 2."""
        host = MonitorHost()
        lv = {}

        # Cycle 1: Both sessions have valid IIDs
        ses1_c1 = _make_audio_session("DingTalk.exe", 0.4, pid=2701, instance_id="iid-s1", identifier="id-1", grouping_param="{G-1}")
        ses2_c1 = _make_audio_session("DingTalk.exe", 0.0, pid=2701, instance_id="iid-s2", identifier="id-2", grouping_param="{G-2}")
        smap_1 = host._collect_audio_sessions([ses1_c1, ses2_c1])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_1, lv))

        # Cycle 2: Session 1's IID getter fails (None); Session 2's IID is normal; peaks unchanged
        ses1_c2 = _make_audio_session("DingTalk.exe", 0.4, pid=2701, instance_id=None, identifier="id-1", grouping_param="{G-1}")
        ses2_c2 = _make_audio_session("DingTalk.exe", 0.0, pid=2701, instance_id="iid-s2", identifier="id-2", grouping_param="{G-2}")
        smap_2 = host._collect_audio_sessions([ses1_c2, ses2_c2])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_2, lv))

        # Cycle 3: Session 2 rises to 0.8 -> Session 2 must trigger cleanly!
        ses1_c3 = _make_audio_session("DingTalk.exe", 0.4, pid=2701, instance_id="iid-s1", identifier="id-1", grouping_param="{G-1}")
        ses2_c3 = _make_audio_session("DingTalk.exe", 0.8, pid=2701, instance_id="iid-s2", identifier="id-2", grouping_param="{G-2}")
        smap_3 = host._collect_audio_sessions([ses1_c3, ses2_c3])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_3, lv))

    def test_28_expired_or_disappeared_session_cleans_primary_and_unreadable_group_state(self):
        """R2.1.8: Disappeared/expired sessions prune IID history and the minimal unreadable-group guard."""
        host = MonitorHost()
        lv = {}

        # Cycle 1: Session exists
        ses = _make_audio_session("DingTalk.exe", 0.5, pid=2801, instance_id="iid-cleanup", identifier="id-clean", grouping_param="{G-clean}")
        smap_1 = host._collect_audio_sessions([ses])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_1, lv))
        self.assertEqual(1, len(lv["钉钉"]))
        self.assertNotIn("钉钉", getattr(host, "_unreadable_groups", {}))

        # Cycle 2: Session disappears completely
        smap_2 = host._collect_audio_sessions([])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_2, lv))
        self.assertEqual({}, lv["钉钉"], "lv[app] must be empty after session disappears")
        self.assertNotIn("钉钉", getattr(host, "_unreadable_groups", {}))

        # Cycle 3: Session is recreated as Expired (State == 2) -> ignored by _collect_audio_sessions
        ses_exp = _make_audio_session("DingTalk.exe", 0.5, pid=2801, state=2, instance_id="iid-cleanup", identifier="id-clean", grouping_param="{G-clean}")
        smap_3 = host._collect_audio_sessions([ses_exp])
        self.assertEqual({}, smap_3)
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_3, lv))
        self.assertEqual({}, lv["钉钉"])
        self.assertNotIn("钉钉", getattr(host, "_unreadable_groups", {}))

    def test_29_session_unbaselined_meter_failure_on_first_poll_establishes_baseline_without_false_edge(self):
        """R2.1 Scenario 9: Session discovered when Meter query fails; subsequent recovery establishes baseline without false edge."""
        host = MonitorHost()
        lv = {}

        # Cycle 1: Session is discovered for the first time, but QueryInterface throws exception
        ses_c1 = _make_audio_session("DingTalk.exe", 0.0, pid=2901, instance_id="iid-unbaselined", qi_error=RuntimeError("Initial QI fail"))
        smap_1 = host._collect_audio_sessions([ses_c1])
        # Must NOT trigger
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_1, lv))
        skey = host._get_session_key(ses_c1, "dingtalk.exe")
        # Kept in lv with None baseline
        self.assertIn(skey, lv["钉钉"])
        self.assertIsNone(lv["钉钉"][skey])

        # Cycle 2: Meter recovers, peak is 0.4
        # Since previous state was un-baselined (None), establish baseline at 0.4 without false rising edge
        ses_c2 = _make_audio_session("DingTalk.exe", 0.4, pid=2901, instance_id="iid-unbaselined")
        smap_2 = host._collect_audio_sessions([ses_c2])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_2, lv), "Recovering from un-baselined state must establish baseline, not trigger false edge")
        self.assertEqual(0.4, lv["钉钉"][skey])

        # Cycle 3: Drops to 0.0
        ses_c3 = _make_audio_session("DingTalk.exe", 0.0, pid=2901, instance_id="iid-unbaselined")
        smap_3 = host._collect_audio_sessions([ses_c3])
        self.assertFalse(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_3, lv))
        self.assertEqual(0.0, lv["钉钉"][skey])

        # Cycle 4: Rises to 0.65 -> MUST trigger rising edge!
        ses_c4 = _make_audio_session("DingTalk.exe", 0.65, pid=2901, instance_id="iid-unbaselined")
        smap_4 = host._collect_audio_sessions([ses_c4])
        self.assertTrue(host._sample_app_sessions("钉钉", "DingTalk.exe", smap_4, lv))
        self.assertEqual(0.65, lv["钉钉"][skey])

    def test_30_run_mon_meter_transient_failure_and_recovery_cooldown(self):
        """R2.1 Scenario 10: Full _run_mon loop test driving multi-cycle with meter transient failure and recovery with cooldown."""
        host = MonitorHost()
        fake_cfg = {
            "targets": {"钉钉": "DingtalkLauncher.exe"},
            "disabled_targets": [],
            "cooldown": 3.0,
            "dnd_enabled": False,
        }

        # Timeline:
        # Cycle 0 (t=10.0): Session A = 0.4 -> Popup #1 (rising edge 0.0 -> 0.4)
        # Cycle 1 (t=10.5): Session A meter throws QI error -> no popup, state preserved
        # Cycle 2 (t=11.0): Session A meter recovers at 0.4 -> steady, no popup
        # Cycle 3 (t=12.0): Session A drops to 0.0 -> no popup
        # Cycle 4 (t=12.5): Session A rises to 0.8 -> within cooldown window (t-la=2.5 < 3.0) -> suppressed!
        # Cycle 5 (t=14.0): Session A drops to 0.0 -> no popup
        # Cycle 6 (t=15.0): Session A rises to 0.8 -> cooldown elapsed (t-la=5.0 >= 3.0) -> Popup #2!
        cycle_defs = [
            (10.0, 0.4, None),
            (10.5, 0.0, RuntimeError("Transient meter error")),
            (11.0, 0.4, None),
            (12.0, 0.0, None),
            (12.5, 0.8, None),
            (14.0, 0.0, None),
            (15.0, 0.8, None),
        ]
        curr = {"idx": 0}
        popups = []

        def fake_get_all_sessions():
            _, peak, err = cycle_defs[curr["idx"]]
            return [
                _make_audio_session("DingTalk.exe", peak, pid=3001, instance_id="iid-loop-meter", qi_error=err)
            ]

        def fake_time():
            return cycle_defs[curr["idx"]][0]

        def fake_sleep(_):
            curr["idx"] += 1
            if curr["idx"] >= len(cycle_defs):
                host.monitoring = False

        with patch("comtypes.CoInitialize"), \
             patch("monitor_core.load_settings", return_value=fake_cfg), \
             patch("monitor_core.AudioUtilities.GetAllSessions", side_effect=fake_get_all_sessions), \
             patch("popup.show_popup", side_effect=lambda *a, **kw: popups.append(fake_time())), \
             patch.object(host, "_app_is_foreground", return_value=False), \
             patch.object(host, "_log_stats"), \
             patch("time.time", side_effect=fake_time), \
             patch("time.sleep", side_effect=fake_sleep):
            host._run_mon(1)

        self.assertEqual([10.0, 15.0], popups, "Must only trigger at t=10.0 and t=15.0 (cooldown enforced and no false trigger during meter recovery)")

    # ------------------------------------------------------------------
    # R2.1.1 Ambiguous Fallback Identity Resolution Tests (Scenarios 1-11)
    # ------------------------------------------------------------------


    def test_31_unknown_iid_group_is_silent_and_recovery_rebaselines(self):
        host = MonitorHost()
        lv = {}
        first = _make_audio_session("DingTalk.exe", 0.0, pid=3101,
                                    instance_id="iid-old", identifier="same",
                                    grouping_param="{G}")
        self.assertFalse(host._sample_app_sessions(
            "钉钉", "DingTalk.exe", host._collect_audio_sessions([first]), lv))

        unknown = _make_audio_session("DingTalk.exe", 0.8, pid=3101,
                                      instance_id=None, identifier="same",
                                      grouping_param="{G}")
        self.assertFalse(host._sample_app_sessions(
            "钉钉", "DingTalk.exe", host._collect_audio_sessions([unknown]), lv))
        self.assertTrue(host._unreadable_groups["钉钉"])

        recovered = _make_audio_session("DingTalk.exe", 0.8, pid=3101,
                                        instance_id="iid-new", identifier="same",
                                        grouping_param="{G}")
        self.assertFalse(host._sample_app_sessions(
            "钉钉", "DingTalk.exe", host._collect_audio_sessions([recovered]), lv))
        self.assertNotIn("钉钉", host._unreadable_groups)

        silent = _make_audio_session("DingTalk.exe", 0.0, pid=3101,
                                     instance_id="iid-new", identifier="same",
                                     grouping_param="{G}")
        self.assertFalse(host._sample_app_sessions(
            "钉钉", "DingTalk.exe", host._collect_audio_sessions([silent]), lv))
        rising = _make_audio_session("DingTalk.exe", 0.7, pid=3101,
                                     instance_id="iid-new", identifier="same",
                                     grouping_param="{G}")
        self.assertTrue(host._sample_app_sessions(
            "钉钉", "DingTalk.exe", host._collect_audio_sessions([rising]), lv))

    def test_32_unreadable_group_does_not_block_independent_group(self):
        host = MonitorHost()
        lv = {}
        a0 = _make_audio_session("DingTalk.exe", 0.0, pid=3201,
                                 instance_id="iid-a", identifier="id-a",
                                 grouping_param="{A}")
        b0 = _make_audio_session("DingTalk.exe", 0.0, pid=3202,
                                 instance_id="iid-b", identifier="id-b",
                                 grouping_param="{B}")
        host._sample_app_sessions(
            "钉钉", "DingTalk.exe", host._collect_audio_sessions([a0, b0]), lv)

        a_unknown = _make_audio_session("DingTalk.exe", 0.8, pid=3201,
                                        instance_id=None, identifier="id-a",
                                        grouping_param="{A}")
        b_rise = _make_audio_session("DingTalk.exe", 0.8, pid=3202,
                                     instance_id="iid-b", identifier="id-b",
                                     grouping_param="{B}")
        self.assertTrue(host._sample_app_sessions(
            "钉钉", "DingTalk.exe",
            host._collect_audio_sessions([a_unknown, b_rise]), lv))

    def test_33_new_identifiable_active_session_can_trigger_first_sound(self):
        host = MonitorHost()
        lv = {}
        session = _make_audio_session("DingTalk.exe", 0.65, pid=3301,
                                      instance_id="iid-first-message")
        self.assertTrue(host._sample_app_sessions(
            "钉钉", "DingTalk.exe", host._collect_audio_sessions([session]), lv))

    def test_34_removed_app_clears_only_remaining_session_state(self):
        host = MonitorHost()
        lv = {"钉钉": {("iid", "dingtalk.exe", "iid-a", 0): 0.4}}
        host._unreadable_groups = {"钉钉": {("fallback", "dingtalk.exe", 3401, "id", "{G}")}}
        host._clear_app_session_state("钉钉", lv)
        self.assertNotIn("钉钉", lv)
        self.assertNotIn("钉钉", host._unreadable_groups)




    def test_35_mixed_known_and_unknown_members_suppress_only_their_group(self):
        host = MonitorHost()
        lv = {}
        known = _make_audio_session("DingTalk.exe", 0.0, pid=3450,
                                    instance_id="iid-known", identifier="shared",
                                    grouping_param="{SHARED}")
        unknown = _make_audio_session("DingTalk.exe", 0.0, pid=3450,
                                      instance_id=None, identifier="shared",
                                      grouping_param="{SHARED}")
        self.assertFalse(host._sample_app_sessions(
            "钉钉", "DingTalk.exe",
            host._collect_audio_sessions([known, unknown]), lv))
        known_rise = _make_audio_session("DingTalk.exe", 0.8, pid=3450,
                                         instance_id="iid-known", identifier="shared",
                                         grouping_param="{SHARED}")
        unknown_still = _make_audio_session("DingTalk.exe", 0.0, pid=3450,
                                            instance_id=None, identifier="shared",
                                            grouping_param="{SHARED}")
        self.assertFalse(host._sample_app_sessions(
            "钉钉", "DingTalk.exe",
            host._collect_audio_sessions([known_rise, unknown_still]), lv))
        self.assertIsNone(lv["钉钉"][host._get_session_key(known_rise, "dingtalk.exe")])

    def test_36_meter_failure_during_unreadable_group_recovery_stays_unbaselined(self):
        host = MonitorHost()
        lv = {}
        old = _make_audio_session("DingTalk.exe", 0.0, pid=3460,
                                  instance_id="iid-old", identifier="same",
                                  grouping_param="{G}")
        host._sample_app_sessions(
            "钉钉", "DingTalk.exe", host._collect_audio_sessions([old]), lv)
        unknown = _make_audio_session("DingTalk.exe", 0.7, pid=3460,
                                      instance_id=None, identifier="same",
                                      grouping_param="{G}")
        host._sample_app_sessions(
            "钉钉", "DingTalk.exe", host._collect_audio_sessions([unknown]), lv)
        recovered_fail = _make_audio_session(
            "DingTalk.exe", 0.0, pid=3460, instance_id="iid-new",
            identifier="same", grouping_param="{G}",
            qi_error=RuntimeError("meter unavailable"),
        )
        self.assertFalse(host._sample_app_sessions(
            "钉钉", "DingTalk.exe",
            host._collect_audio_sessions([recovered_fail]), lv))
        recovered_active = _make_audio_session(
            "DingTalk.exe", 0.8, pid=3460, instance_id="iid-new",
            identifier="same", grouping_param="{G}",
        )
        self.assertFalse(host._sample_app_sessions(
            "钉钉", "DingTalk.exe",
            host._collect_audio_sessions([recovered_active]), lv))
        self.assertEqual(0.8, lv["钉钉"][host._get_session_key(recovered_active, "dingtalk.exe")])

    def test_37_fixed_group_churn_keeps_only_live_iid_state(self):
        host = MonitorHost()
        lv = {}
        for cycle in range(1000):
            session = _make_audio_session(
                "DingTalk.exe", 0.0, pid=3501,
                instance_id=f"iid-{cycle}", identifier="fixed",
                grouping_param="{FIXED}",
            )
            host._sample_app_sessions(
                "钉钉", "DingTalk.exe",
                host._collect_audio_sessions([session]), lv,
            )
            self.assertLessEqual(len(lv["钉钉"]), 1)
            self.assertLessEqual(len(getattr(host, "_unreadable_groups", {}).get("钉钉", set())), 1)
        self.assertEqual(1, len(lv["钉钉"]))

    def test_38_run_mon_records_audio_to_popup_decision_chain(self):
        from app_log import AppLog
        host = MonitorHost()
        host._app_log = AppLog(self.dir)
        host._app_log_throttle = {}
        fake_cfg = {
            "targets": {"QQ": "QQ.exe"}, "disabled_targets": [],
            "cooldown": 0.1, "dnd_enabled": False,
            "position": "右下", "duration": 5, "sound_enabled": True,
            "pin_until_click": False, "custom_message": "可能有新消息！",
            "banner_style": "light", "banner_rounded": True,
            "icons": {}, "icon_chars": {}, "icon_colors": {},
        }
        cycle = {"idx": 0}
        peaks = [0.0, 0.75]
        def get_sessions():
            return [_make_audio_session("QQ.exe", peaks[cycle["idx"]],
                                         pid=3601, instance_id="qq-session")]
        def sleep(_):
            cycle["idx"] += 1
            if cycle["idx"] >= len(peaks):
                host.monitoring = False

        with patch("comtypes.CoInitialize"), \
             patch("monitor_core.load_settings", return_value=fake_cfg), \
             patch("monitor_core.AudioUtilities.GetAllSessions", side_effect=get_sessions), \
             patch("popup.show_popup", return_value={"submission":"native_accepted","sound":"played"}), \
             patch.object(host, "_app_is_foreground", return_value=False), \
             patch.object(host, "_log_stats"), \
             patch("time.sleep", side_effect=sleep):
            host._run_mon(1)

        events = [json.loads(line) for line in
                  (self.dir / "audio_diagnostics.jsonl").read_text(encoding="utf-8").splitlines()]
        names = [event["event"] for event in events]
        self.assertIn("audio_session_discovered", names)
        self.assertIn("audio_peak_sample", names)
        self.assertIn("audio_rising_edge", names)
        self.assertIn("popup_requested", names)
        popup_result = next(x for x in events if x["event"] == "popup_result")
        self.assertEqual("native_accepted", popup_result["result"])
        edge = next(x for x in events if x["event"] == "audio_rising_edge")
        self.assertEqual("qq.exe", edge["process"])
        self.assertEqual(3601, edge["pid"])
        self.assertNotIn("qq-session", json.dumps(events))

    def test_39_deferred_native_callback_keeps_original_app_after_loop_changes(self):
        from app_log import AppLog
        host = MonitorHost()
        host._app_log = AppLog(self.dir)
        host._app_log_throttle = {}
        cfg = {
            "targets": {"QQ": "QQ.exe", "微信": "Weixin.exe"},
            "disabled_targets": [], "cooldown": 0.1, "dnd_enabled": False,
            "position": "右下", "duration": 5, "sound_enabled": False,
            "pin_until_click": False, "custom_message": "可能有新消息！",
            "banner_style": "light", "banner_rounded": True,
            "icons": {}, "icon_chars": {}, "icon_colors": {},
        }
        captured = []
        cycle = {"idx": 0}
        def sessions():
            peak = 0.0 if cycle["idx"] == 0 else 0.7
            return [
                _make_audio_session("QQ.exe", peak, pid=3901, instance_id="qq-3901"),
                _make_audio_session("Weixin.exe", peak, pid=3902, instance_id="weixin-3902"),
            ]
        def fake_popup(*args, **kwargs):
            captured.append((args[0], kwargs["diagnostic_callback"]))
            return {"submission": "native_accepted", "sound": "disabled"}
        def sleep(_):
            cycle["idx"] += 1
            if cycle["idx"] >= 2:
                host.monitoring = False

        with patch("comtypes.CoInitialize"), \
             patch("monitor_core.load_settings", return_value=cfg), \
             patch("monitor_core.AudioUtilities.GetAllSessions", side_effect=sessions), \
             patch("popup.show_popup", side_effect=fake_popup), \
             patch.object(host, "_app_is_foreground", return_value=False), \
             patch.object(host, "_log_stats"), \
             patch("time.sleep", side_effect=sleep):
            host._run_mon(1)

        self.assertEqual({"QQ", "微信"}, {a for a, _ in captured})
        for expected_app, callback in reversed(captured):
            callback("popup_native_window_shown")
        events = [json.loads(line) for line in
                  (self.dir / "audio_diagnostics.jsonl").read_text(encoding="utf-8").splitlines()]
        shown = [e for e in events if e["event"] == "popup_native_window_shown"]
        self.assertEqual({"QQ", "微信"}, {e["app"] for e in shown})
        self.assertEqual({"QQ.exe", "Weixin.exe"}, {e["process"] for e in shown})
        self.assertEqual(len(captured), len(shown))


if __name__ == "__main__":
    unittest.main()