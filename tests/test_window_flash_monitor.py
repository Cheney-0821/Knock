# -*- coding: utf-8 -*-
"""Regression & real-log replay tests for dual-signal (audio + HSHELL_FLASH) detection."""
from __future__ import annotations

import json
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from app_log import AppLog
from monitor_core import MonitorCoreMixin
from window_flash_monitor import (
    CrossSignalDeduplicator,
    FlashBurstDetector,
    WindowFlashListener,
)


class _DummyFlashListener:
    def __init__(self, batches):
        self._batches = list(batches)
        self.available = True
        self.stopped = False

    def drain(self):
        return self._batches.pop(0) if self._batches else []

    def stop(self):
        self.stopped = True


class _MonitorHost(MonitorCoreMixin):
    def __init__(self, log_dir: str, batches=None):
        self.monitoring = True
        self._monitor_generation = 1
        self._app_log = AppLog(log_dir)
        self._app_log_throttle = {}
        self._stats = []
        self._fake_listener = _DummyFlashListener(batches or [])

    def _start_flash_listener(self, wake_event):
        return self._fake_listener

    def _log_stats(self, app):
        self._stats.append(app)


class TestFlashBurstDetectorReplay(unittest.TestCase):
    def test_replay_real_wechat_4x_silent_tray_log(self):
        """Replay actual WeChat 4.x (vis=False tray) 11-message rapid burst timeline."""
        det = FlashBurstDetector()
        # Real timestamps from Windows 11 Build 26200 live probe (Weixin.exe)
        events = [
            # Burst 1 (normal undisturbed 3-cycle burst ending with R->F 0.09s)
            (8.53, "flash"), (8.83, "redraw"), (9.16, "flash"), (9.47, "redraw"),
            (9.78, "flash"), (10.09, "redraw"), (10.18, "flash"),
            # Burst 2 (separated unread msg after 3.00s quiet, ends with R->F 0.01s)
            (13.18, "flash"), (13.48, "redraw"), (13.79, "flash"), (14.10, "redraw"),
            (14.43, "flash"), (14.74, "redraw"), (14.75, "flash"),
            # Burst 3 + rapid-fire flood
            (15.74, "flash"), (16.05, "redraw"), (16.38, "flash"), (16.50, "redraw"),
            (16.68, "flash"), (16.99, "redraw"), (17.32, "flash"), (17.62, "redraw"),
            (17.93, "flash"), (17.97, "flash"), (18.27, "redraw"), (18.59, "flash"),
            (18.90, "redraw"), (19.21, "flash"), (19.42, "redraw"), (19.52, "flash"),
            (19.85, "redraw"), (20.16, "flash"), (20.47, "redraw"), (20.78, "flash"),
            (21.22, "flash"), (21.53, "redraw"), (21.84, "flash"), (22.15, "redraw"),
            (22.46, "flash"), (22.76, "redraw"), (22.78, "flash"), (23.09, "redraw"),
            (23.41, "flash"), (23.72, "redraw"), (24.03, "flash"),
        ]
        triggers = [t for t, k in events if det.record_event("微信", 0x16A1E3A, k, t)]
        # Burst 1 (8.53) and Burst 2 (13.18) each trigger EXACTLY once (immune to R->F 0.09/0.01s!)
        self.assertEqual(triggers[:3], [8.53, 13.18, 15.74])
        # Improved mid-burst confirmation catches all 8 distinct resets in the rapid-fire flood
        self.assertEqual(len(triggers), 8)

    def test_replay_real_wxwork_silent_and_audible_logs_zero_double_popups(self):
        """Replay actual WXWork (vis=False tray) silent 8-msg & audible 9-msg logs."""
        det = FlashBurstDetector()
        dedup = CrossSignalDeduplicator()

        # Part 1: WXWork sound OFF (0.53s half-cycle cadence)
        silent_events = [
            (5.07, "flash"), (5.60, "redraw"), (6.14, "flash"), (6.67, "redraw"),
            (7.19, "flash"), (7.73, "redraw"), (8.14, "flash"),
            # 1.17s quiet -> Msg 2 + rapid flood
            (9.31, "flash"), (9.84, "redraw"), (10.37, "flash"), (10.58, "redraw"),
            (10.90, "flash"), (11.44, "redraw"), (11.80, "flash"), (11.97, "redraw"),
            (12.49, "flash"), (13.02, "redraw"), (13.06, "flash"), (13.56, "redraw"),
            (14.09, "flash"), (14.62, "redraw"), (14.69, "flash"), (15.15, "redraw"),
            (15.68, "flash"), (15.95, "redraw"), (16.21, "flash"), (16.74, "redraw"),
            (17.29, "flash"), (17.80, "redraw"), (18.34, "flash"),
        ]
        silent_triggers = [t for t, k in silent_events if det.record_event("企业微信", 0x37038F8, k, t)]
        # Msg 1 (5.07) fires once (immune to 0.53s cadence); Msg 2 (9.31) fires after 1.17s quiet;
        # adaptive per-app cadence (0.53s -> early_cut 0.46s) catches 7 distinct resets across the flood
        self.assertEqual(silent_triggers[:2], [5.07, 9.31])
        self.assertEqual(len(silent_triggers), 7)

        # User focuses WXWork at +19.36s -> resets per-window state while keeping learned cadence
        det.record_event("企业微信", 0x37038F8, "activated", 19.36)

        # Part 2: WXWork sound ON — 9 real messages (8 distinct WASAPI peaks; Msg 3 audio merged at ~36.1s)
        # Includes Msg #1 (audio 34.04 -> flash 34.55, 510ms gap!) & end-of-burst F->F (46.25 -> 46.77, 0.52s)
        combined = [
            (34.02, "shell", "redraw"), (34.04, "audio", "peak"), (34.55, "shell", "flash"),
            (35.09, "shell", "redraw"), (35.43, "shell", "flash"), (35.47, "audio", "peak"),
            (35.62, "shell", "redraw"), (36.09, "shell", "flash"), (36.18, "shell", "redraw"),
            (36.69, "shell", "flash"), (37.22, "shell", "redraw"), (37.47, "shell", "flash"),
            (37.52, "audio", "peak"), (37.75, "shell", "redraw"), (38.28, "shell", "flash"),
            (38.46, "shell", "redraw"), (38.56, "audio", "peak"), (38.81, "shell", "flash"),
            (39.33, "shell", "redraw"), (39.87, "shell", "flash"), (40.40, "shell", "redraw"),
            (40.54, "shell", "flash"), (40.78, "audio", "peak"), (40.95, "shell", "redraw"),
            (41.46, "shell", "flash"), (41.55, "shell", "redraw"), (41.60, "audio", "peak"),
            (41.99, "shell", "flash"), (42.52, "shell", "redraw"), (42.94, "shell", "flash"),
            (42.97, "audio", "peak"), (43.06, "shell", "redraw"), (43.59, "shell", "flash"),
            (43.99, "shell", "redraw"), (44.09, "audio", "peak"), (44.12, "shell", "flash"),
            (44.65, "shell", "redraw"), (45.18, "shell", "flash"), (45.71, "shell", "redraw"),
            (46.25, "shell", "flash"), (46.77, "shell", "flash"),
        ]
        popups: list[tuple[float, str]] = []
        for t, src, kind in combined:
            if src == "shell":
                if det.record_event("企业微信", 0x37038F8, kind, t):
                    if not dedup.should_suppress("企业微信", "flash", t):
                        dedup.record_fired("企业微信", "flash", t)
                        popups.append((t, "flash"))
            else:
                if not dedup.should_suppress("企业微信", "audio", t):
                    dedup.record_fired("企业微信", "audio", t)
                    popups.append((t, "audio"))

        # All 9 real messages caught (including Msg 3 at 36.18s where audio overlapped),
        # with ZERO double-popups and ZERO end-of-burst false triggers!
        self.assertEqual(len(popups), 9)
        self.assertTrue(all(t <= 44.15 for t, _ in popups))

    def test_rapid_four_message_silent_and_audible_bursts_exact_recall(self):
        """Four rapid consecutive messages (0.65-1.25s apart) pop 4/4 in both silent & audible modes."""
        def sim_win32_flash(msg_times, half_cycle, end_tail, rng, prime=True, with_audio=False):
            events = []
            all_msgs = ([0.0] if prime else []) + [10.0 + m for m in msg_times]
            if with_audio:
                for mt in all_msgs:
                    events.append((mt + rng.uniform(0.02, 0.14), "audio", "peak"))
            t = 0.0
            state = False
            timer_due = None
            rem = 0
            idx = 0
            while idx < len(all_msgs) or timer_due is not None:
                next_msg = all_msgs[idx] if idx < len(all_msgs) else 1e9
                next_tmr = timer_due if timer_due is not None else 1e9
                if next_msg <= next_tmr:
                    t = next_msg
                    idx += 1
                    state = not state
                    events.append((t, "shell", "flash" if state else "redraw"))
                    rem = 5
                    if timer_due is None:
                        timer_due = t + half_cycle + rng.uniform(-0.02, 0.02)
                else:
                    t = next_tmr
                    state = not state
                    events.append((t, "shell", "flash" if state else "redraw"))
                    rem -= 1
                    if rem > 0:
                        timer_due = t + half_cycle + rng.uniform(-0.02, 0.02)
                    else:
                        timer_due = None
                        if not state:
                            events.append((t + end_tail, "shell", "flash"))
                            state = True
            events.sort(key=lambda x: x[0])
            return events

        rng = random.Random(2026)
        for app_name, half_cycle, end_tail in [("微信", 0.31, 0.05), ("企业微信", 0.53, 0.41)]:
            for prime in (False, True):
                for _ in range(50):
                    msgs = [0.0]
                    for _k in range(3):
                        msgs.append(msgs[-1] + rng.uniform(0.65, 1.25))
                    evs = sim_win32_flash(msgs, half_cycle, end_tail, rng, prime=prime)
                    det = FlashBurstDetector()
                    trigs = [t for t, _, k in evs if det.record_event(app_name, 1, k, t) and t >= 9.5]
                    self.assertEqual(len(trigs), 4, f"{app_name} silent prime={prime} msgs={msgs} -> {trigs}")

            # Audible rapid 4-msg bursts must produce exact 4 popups (zero double-popups)
            for _ in range(50):
                msgs = [0.0]
                for _k in range(3):
                    msgs.append(msgs[-1] + rng.uniform(0.65, 1.25))
                evs = sim_win32_flash(msgs, half_cycle, end_tail, rng, prime=True, with_audio=True)
                det = FlashBurstDetector()
                dedup = CrossSignalDeduplicator()
                pops = []
                for t, src, k in evs:
                    if src == "shell":
                        if det.record_event(app_name, 1, k, t):
                            if not dedup.should_suppress(app_name, "flash", t):
                                dedup.record_fired(app_name, "flash", t)
                                if t >= 9.5:
                                    pops.append((t, "flash"))
                    else:
                        if not dedup.should_suppress(app_name, "audio", t):
                            dedup.record_fired(app_name, "audio", t)
                            if t >= 9.5:
                                pops.append((t, "audio"))
                self.assertEqual(len(pops), 4, f"{app_name} audible msgs={msgs} -> {pops}")

    def test_lone_background_redraws_never_trigger(self):
        det = FlashBurstDetector()
        fired = [t for t in (1.0, 2.5, 4.0, 4.25, 10.0) if det.record_event("Browser", 0x99, "redraw", t)]
        self.assertEqual(fired, [])

    def test_same_millisecond_confirm_dt_triggers_cleanly(self):
        """Even a 0ms-5ms FlashWindowEx collision right on a timer tick triggers cleanly."""
        det = FlashBurstDetector()
        # Prime WeChat cadence (~0.31s)
        for i, k in enumerate(("flash", "redraw", "flash", "redraw", "flash", "redraw", "flash")):
            det.record_event("微信", 1, k, i * 0.31)
        # Msg 2 lands within 0ms-5ms of a timer tick -> (flash, redraw) at same timestamp
        evs = [
            (10.000, "flash"), (10.310, "redraw"),
            (10.315, "flash"), (10.315, "redraw"),
            (10.625, "flash"), (10.935, "redraw"), (11.245, "flash"),
        ]
        trigs = [t for t, k in evs if det.record_event("微信", 1, k, t)]
        self.assertEqual(len(trigs), 2)

    def test_replay_live_four_message_rapid_groups_16_of_16(self):
        """Replay actual Windows 11 rapid 4-msg silent bursts (including 0.20s cold WeChat & 0.54s WXWork)."""
        det = FlashBurstDetector()
        # WXWork Group 1 (4 msgs) & Group 2 (4 msgs, incl. Msg 4 arriving 0.540s after Msg 3)
        wx_g1 = [
            (0.000, "flash"), (0.536, "redraw"), (1.051, "flash"), (1.093, "redraw"),
            (1.586, "flash"), (1.783, "redraw"), (2.117, "flash"), (2.648, "redraw"),
            (2.851, "flash"), (3.187, "redraw"), (3.710, "flash"), (4.243, "redraw"),
            (4.771, "flash"), (5.313, "redraw"), (5.840, "flash"),
        ]
        wx_g2 = [
            (11.996, "flash"), (12.524, "redraw"), (12.959, "flash"), (13.061, "redraw"),
            (13.408, "flash"), (13.598, "redraw"), (14.075, "flash"), (14.138, "redraw"),
            (14.646, "flash"), (15.176, "redraw"), (15.715, "flash"), (16.240, "redraw"),
            (16.780, "flash"),
        ]
        self.assertEqual(len([t for t, k in wx_g1 if det.record_event("企业微信", 1, k, t)]), 4)
        self.assertEqual(len([t for t, k in wx_g2 if det.record_event("企业微信", 1, k, t)]), 4)

        # WeChat Group 1 (cold start, Msg 2 arriving 0.202s after Msg 1!) & Group 2 (4 msgs)
        wc_g1 = [
            (100.000, "flash"), (100.202, "redraw"), (100.308, "flash"), (100.632, "redraw"),
            (100.935, "flash"), (101.121, "redraw"), (101.250, "flash"), (101.567, "redraw"),
            (101.765, "flash"), (101.873, "redraw"), (102.183, "flash"), (102.503, "redraw"),
            (102.814, "flash"), (103.120, "redraw"), (103.442, "flash"),
        ]
        wc_g2 = [
            (110.380, "flash"), (110.697, "redraw"), (110.995, "flash"), (111.227, "redraw"),
            (111.309, "flash"), (111.621, "redraw"), (111.669, "flash"), (111.947, "redraw"),
            (112.248, "flash"), (112.379, "redraw"), (112.560, "flash"), (112.872, "redraw"),
            (113.191, "flash"), (113.499, "redraw"), (113.809, "flash"),
        ]
        self.assertEqual(len([t for t, k in wc_g1 if det.record_event("微信", 2, k, t)]), 4)
        self.assertEqual(len([t for t, k in wc_g2 if det.record_event("微信", 2, k, t)]), 4)

    def test_infinite_flashing_app_triggers_once_without_spam(self):
        det = FlashBurstDetector()
        triggers = []
        t = 10.0
        for i in range(40):
            kind = "flash" if i % 2 == 0 else "redraw"
            if det.record_event("OldApp", 0x100, kind, t):
                triggers.append(t)
            t += 0.50
        self.assertEqual(triggers, [10.0])

    def test_consumed_pairing_allows_fast_second_message(self):
        dedup = CrossSignalDeduplicator(pair_window_s=0.95)
        # Msg 1: flash fires at t=1.00, audio arrives at t=1.08 -> consumed!
        self.assertFalse(dedup.should_suppress("微信", "flash", 1.00))
        dedup.record_fired("微信", "flash", 1.00)
        self.assertTrue(dedup.should_suppress("微信", "audio", 1.08))
        # Msg 2: fast audio arrives at t=1.60 -> token already consumed, so Msg 2 fires!
        self.assertFalse(dedup.should_suppress("微信", "audio", 1.60))

    def test_fifo_pairing_handles_overlapping_audio_and_deferred_flash(self):
        dedup = CrossSignalDeduplicator(pair_window_s=0.95)
        # Msg 1 audio fires at 0.00, Msg 2 audio fires at 0.50 before Msg 1 flash confirms at 0.55
        self.assertFalse(dedup.should_suppress("企业微信", "audio", 0.00))
        dedup.record_fired("企业微信", "audio", 0.00)
        self.assertFalse(dedup.should_suppress("企业微信", "audio", 0.50))
        dedup.record_fired("企业微信", "audio", 0.50)
        # Both Msg 1 flash (0.55) and Msg 2 flash (0.80) consume one token each -> zero double-popups!
        self.assertTrue(dedup.should_suppress("企业微信", "flash", 0.55))
        self.assertTrue(dedup.should_suppress("企业微信", "flash", 0.80))
        # Queue is now empty -> Msg 3 flash fires cleanly
        self.assertFalse(dedup.should_suppress("企业微信", "flash", 1.10))


class TestMonitorCoreDualSignalIntegration(unittest.TestCase):
    def test_silent_flash_triggers_popup_with_sound_false_and_respects_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = {
                "targets": {"微信": "Weixin.exe"}, "disabled_targets": [],
                "cooldown": 0.0, "dnd_enabled": False,
                "position": "右上", "duration": 5, "sound_enabled": True,
                "pin_until_click": False, "custom_message": "可能有新的消息！",
                "banner_style": "auto", "banner_rounded": True,
                "icons": {}, "icon_chars": {}, "icon_colors": {},
            }
            # Batch 1: silent flash while background -> triggers popup
            # Batch 2: silent flash while fullscreen -> suppressed with reason=fullscreen_active
            host = _MonitorHost(tmp, batches=[
                [("weixin.exe", 0x1234, "flash", 100.0)],
                [("weixin.exe", 0x1234, "flash", 105.0)],
            ])
            shown = []
            step = {"i": 0}
            fullscreen_states = [False, True]

            def fake_popup(*args, **kwargs):
                shown.append((args, kwargs))
                return {"submission": "native_accepted", "sound": "disabled", "render": {"template": "macos", "blur_mode": "gpu", "blur_opacity": 30}}

            def fake_sleep(_):
                step["i"] += 1
                if step["i"] >= 2:
                    host.monitoring = False

            with patch("comtypes.CoInitialize"), \
                 patch("monitor_core.load_settings", return_value=cfg), \
                 patch("monitor_core.AudioUtilities.GetAllSessions", return_value=[]), \
                 patch("popup.show_popup", side_effect=fake_popup), \
                 patch.object(host, "_is_fullscreen_app_active", side_effect=lambda: fullscreen_states[min(step["i"], 1)]), \
                 patch.object(host, "_app_is_foreground", return_value=False), \
                 patch("time.sleep", side_effect=fake_sleep):
                host._run_mon(1)

            self.assertTrue(host._fake_listener.stopped)
            self.assertEqual(len(shown), 1)
            # Knock's redundant extra beep is always disabled (5th positional arg = sound=False)
            self.assertIs(shown[0][0][4], False)
            self.assertEqual(host._stats, ["微信"])

            events = [json.loads(line) for line in (Path(tmp) / "audio_diagnostics.jsonl").read_text(encoding="utf-8").splitlines()]
            names = [e["event"] for e in events]
            self.assertIn("window_flash_trigger", names)
            res_ev = next(e for e in events if e["event"] == "popup_result")
            self.assertEqual(res_ev.get("trigger"), "flash")
            sup_ev = next(e for e in events if e["event"] == "notification_suppressed")
            self.assertEqual(sup_ev.get("reason"), "fullscreen_active")
            self.assertEqual(sup_ev.get("trigger"), "flash")

    @unittest.skipUnless(sys.platform == "win32", "RegisterShellHookWindow requires Windows")
    def test_win32_flash_listener_starts_and_stops_cleanly(self):
        listener = WindowFlashListener()
        try:
            ok = listener.start()
            self.assertTrue(ok)
            self.assertTrue(listener.available)
        finally:
            listener.stop()
            self.assertFalse(listener.available)


if __name__ == "__main__":
    unittest.main()
