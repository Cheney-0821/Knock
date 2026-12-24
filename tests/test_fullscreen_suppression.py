# -*- coding: utf-8 -*-
"""Regression tests for built-in true fullscreen notification suppression."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import monitor_core
from monitor_core import (
    MonitorCoreMixin,
    QUNS_ACCEPTS_NOTIFICATIONS,
    QUNS_BUSY,
    QUNS_NOT_PRESENT,
    QUNS_PRESENTATION_MODE,
    QUNS_RUNNING_D3D_FULL_SCREEN,
    evaluate_fullscreen_state,
)


class TestFullscreenDetectionHeuristics(unittest.TestCase):
    MON = (0, 0, 1920, 1080)
    WORK = (0, 0, 1920, 1032)  # 48px taskbar visible

    def test_quns_fullscreen_and_presentation_states_suppress(self):
        for state in (QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE):
            self.assertTrue(
                evaluate_fullscreen_state(quns_state=state),
                f"Expected QUNS state {state} to suppress notifications",
            )

    def test_lock_screen_quns_not_present_does_not_suppress(self):
        # Preserve pin-until-click reminders while away from desk / locked.
        self.assertFalse(
            evaluate_fullscreen_state(
                quns_state=QUNS_NOT_PRESENT,
                fg_hwnd=100,
                fg_visible=True,
                fg_class="Windows.UI.Core.CoreWindow",
                fg_proc="LockApp.exe",
                fg_rect=self.MON,
                monitor_rect=self.MON,
                work_rect=self.MON,
            )
        )

    def test_normal_maximized_windows_do_not_suppress(self):
        # Primary monitor with visible taskbar: maximized Chrome stops at rcWork (1032 < 1080).
        self.assertFalse(
            evaluate_fullscreen_state(
                quns_state=QUNS_ACCEPTS_NOTIFICATIONS,
                fg_hwnd=101,
                fg_visible=True,
                fg_class="Chrome_WidgetWin_1",
                fg_proc="chrome.exe",
                fg_rect=self.WORK,
                monitor_rect=self.MON,
                work_rect=self.WORK,
                fg_is_zoomed=True,
                fg_has_caption=True,
            )
        )

        # Auto-hide taskbar or secondary monitor without taskbar (rcWork == rcMonitor):
        # Maximized framed window (VS Code / Chrome / IDE) must NOT suppress.
        self.assertFalse(
            evaluate_fullscreen_state(
                quns_state=QUNS_ACCEPTS_NOTIFICATIONS,
                fg_hwnd=102,
                fg_visible=True,
                fg_class="Chrome_WidgetWin_1",
                fg_proc="Code.exe",
                fg_rect=self.MON,
                monitor_rect=self.MON,
                work_rect=self.MON,
                fg_is_zoomed=True,
                fg_has_caption=True,
            )
        )

        # Frameless custom-titlebar maximized app (e.g., ChatGPT / Electron with WS_CAPTION=0, zoomed=True)
        self.assertFalse(
            evaluate_fullscreen_state(
                quns_state=QUNS_ACCEPTS_NOTIFICATIONS,
                fg_hwnd=103,
                fg_visible=True,
                fg_class="Chrome_WidgetWin_1",
                fg_proc="ChatGPT.exe",
                fg_rect=self.MON,
                monitor_rect=self.MON,
                work_rect=self.MON,
                fg_is_zoomed=True,
                fg_has_caption=False,
            )
        )

        # Non-maximized titled window manually resized to cover monitor without taskbar
        self.assertFalse(
            evaluate_fullscreen_state(
                quns_state=QUNS_ACCEPTS_NOTIFICATIONS,
                fg_hwnd=104,
                fg_visible=True,
                fg_class="CabinetWClass",
                fg_proc="explorer.exe",
                fg_rect=self.MON,
                monitor_rect=self.MON,
                work_rect=self.MON,
                fg_is_zoomed=False,
                fg_has_caption=True,
            )
        )

    def test_desktop_and_shell_hosts_do_not_suppress(self):
        for cls, proc in (
            ("Progman", "explorer.exe"),
            ("WorkerW", "explorer.exe"),
            ("Shell_TrayWnd", "explorer.exe"),
            ("Windows.UI.Core.CoreWindow", "TextInputHost.exe"),
            ("Windows.UI.Core.CoreWindow", "SearchHost.exe"),
            ("Windows.UI.Core.CoreWindow", "StartMenuExperienceHost.exe"),
        ):
            self.assertFalse(
                evaluate_fullscreen_state(
                    quns_state=QUNS_ACCEPTS_NOTIFICATIONS,
                    fg_hwnd=200,
                    fg_visible=True,
                    fg_class=cls,
                    fg_proc=proc,
                    fg_rect=self.MON,
                    monitor_rect=self.MON,
                    work_rect=self.WORK,
                    fg_is_zoomed=False,
                    fg_has_caption=False,
                ),
                f"Shell window ({cls}, {proc}) must not trigger fullscreen suppression",
            )

    def test_borderless_fullscreen_games_and_f11_suppress_even_if_quns_lags(self):
        # Borderless fullscreen game covering monitor over visible taskbar
        self.assertTrue(
            evaluate_fullscreen_state(
                quns_state=QUNS_ACCEPTS_NOTIFICATIONS,
                fg_hwnd=301,
                fg_visible=True,
                fg_class="UnrealWindow",
                fg_proc="Game-Win64-Shipping.exe",
                fg_rect=(0, 0, 1920, 1080),
                monitor_rect=self.MON,
                work_rect=self.WORK,
                fg_is_zoomed=False,
                fg_has_caption=False,
            )
        )

        # Secondary monitor with no taskbar (rcWork == rcMonitor): borderless game
        sec_mon = (1920, 0, 3000, 1920)
        self.assertTrue(
            evaluate_fullscreen_state(
                quns_state=QUNS_ACCEPTS_NOTIFICATIONS,
                fg_hwnd=302,
                fg_visible=True,
                fg_class="UnityWndClass",
                fg_proc="GenshinImpact.exe",
                fg_rect=sec_mon,
                monitor_rect=sec_mon,
                work_rect=sec_mon,
                fg_is_zoomed=False,
                fg_has_caption=False,
            )
        )

        # F11 browser fullscreen covering visible taskbar (with 1px DPI rounding tolerance)
        self.assertTrue(
            evaluate_fullscreen_state(
                quns_state=QUNS_ACCEPTS_NOTIFICATIONS,
                fg_hwnd=303,
                fg_visible=True,
                fg_class="Chrome_WidgetWin_1",
                fg_proc="chrome.exe",
                fg_rect=(0, 0, 1919, 1080),
                monitor_rect=self.MON,
                work_rect=self.WORK,
                fg_is_zoomed=False,
                fg_has_caption=False,
            )
        )


class TestMonitorLoopFullscreenSuppression(unittest.TestCase):
    def _run_one_trigger(self, *, fullscreen_active: bool):
        events = []
        shown = []

        class Harness(MonitorCoreMixin):
            def __init__(self):
                self.monitoring = True
                self._monitor_generation = 1
                self._audio_session_processes = set()
                self._calls = 0

            def _record_diagnostic_event(self, event, **fields):
                events.append((event, fields))

            def _is_dnd_active(self, s=None):
                return False

            def _is_fullscreen_app_active(self):
                return fullscreen_active

            def _app_is_foreground(self, proc_name):
                return False

            def _log_stats(self, app_name):
                pass

            def _collect_audio_sessions(self, sessions):
                return {}

            def _sample_app_sessions(self, app, proc, smap, lv, th=0.01):
                self._calls += 1
                if self._calls > 1:
                    self.monitoring = False
                    return False
                return True

        h = Harness()
        fake_settings = {
            "targets": {"微信": "Weixin.exe"},
            "disabled_targets": [],
            "position": "右上",
            "duration": 5,
            "cooldown": 0.1,
            "sound_enabled": False,
            "pin_until_click": False,
            "custom_message": "可能有新的消息！",
            "banner_style": "light",
            "banner_rounded": True,
            "icons": {},
            "icon_chars": {},
            "icon_colors": {},
            "language": "zh-CN",
        }

        def fake_show(*args, **kwargs):
            shown.append((args, kwargs))
            h.monitoring = False
            return {"submission": "native_accepted", "sound": "disabled"}

        def fake_sleep(_):
            if h._calls >= 1:
                h.monitoring = False

        with patch.object(monitor_core, "load_settings", return_value=fake_settings), \
             patch.object(monitor_core.AudioUtilities, "GetAllSessions", return_value=[]), \
             patch.object(monitor_core.popup, "show_popup", side_effect=fake_show), \
             patch("comtypes.CoInitialize", return_value=None), \
             patch("time.sleep", side_effect=fake_sleep):
            h._run_mon(1)

        return shown, events

    def test_fullscreen_active_suppresses_popup_and_logs_reason(self):
        shown, events = self._run_one_trigger(fullscreen_active=True)
        self.assertEqual(shown, [])
        suppressed = [
            fields for name, fields in events
            if name == "notification_suppressed" and fields.get("reason") == "fullscreen_active"
        ]
        self.assertEqual(len(suppressed), 1)
        self.assertEqual(suppressed[0]["app"], "微信")

    def test_non_fullscreen_delivers_popup_normally(self):
        shown, events = self._run_one_trigger(fullscreen_active=False)
        self.assertEqual(len(shown), 1)
        self.assertFalse(
            any(
                name == "notification_suppressed" and fields.get("reason") == "fullscreen_active"
                for name, fields in events
            )
        )


if __name__ == "__main__":
    unittest.main()
