"""Regression tests for popup click-to-activate and WeChat UIA tray/taskbar restore."""
from __future__ import annotations

import pathlib
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "src" if (ROOT / "src").is_dir() else ROOT
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import popup
import win_tray_uia


def _make_fake_button(name: str, right: int = 100, *, invoke_supported: bool = True, legacy_supported: bool = False):
    btn = MagicMock()
    btn.CurrentControlType = win_tray_uia.UIA_BUTTON_CONTROL_TYPE
    btn.CurrentName = name
    btn.CurrentBoundingRectangle = SimpleNamespace(right=right)

    inv = MagicMock()
    leg = MagicMock()

    def _get_pattern(pat_id):
        if pat_id == _FakeUiaModule.UIA_InvokePatternId and invoke_supported:
            p = MagicMock()
            p.QueryInterface.return_value = inv
            return p
        if pat_id == _FakeUiaModule.UIA_LegacyIAccessiblePatternId and legacy_supported:
            p = MagicMock()
            p.QueryInterface.return_value = leg
            return p
        return None

    btn.GetCurrentPattern.side_effect = _get_pattern
    btn._invoke_mock = inv
    btn._legacy_mock = leg
    return btn


class _FakeElementArray:
    def __init__(self, items):
        self._items = list(items)
        self.Length = len(self._items)

    def GetElement(self, idx):
        return self._items[idx]


class _FakeUiaModule:
    UIA_ControlTypePropertyId = 30003
    TreeScope_Descendants = 4
    UIA_InvokePatternId = 10000
    UIA_LegacyIAccessiblePatternId = 10018
    IUIAutomation = object
    IUIAutomationInvokePattern = object
    IUIAutomationLegacyIAccessiblePattern = object


class TestWinTrayUia(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows COM/UIA required")
    def test_real_worker_thread_mta_com_init_and_shell_tray_element(self):
        """Fresh daemon thread (like popup-click) must initialize MTA COM and locate Shell_TrayWnd via ElementFromHandle."""
        outcome = {}

        def worker():
            entered, hr = win_tray_uia._com_enter(win_tray_uia.COINIT_MULTITHREADED)
            outcome["entered"] = entered
            outcome["hr"] = hr
            try:
                uia = win_tray_uia._load_uia()
                outcome["has_uia"] = hasattr(uia, "IUIAutomation")
                auto = win_tray_uia.CoCreateInstance(
                    win_tray_uia.CLSID_CUIAutomation,
                    interface=uia.IUIAutomation,
                )
                tray = win_tray_uia._element_from_window_class(auto, "Shell_TrayWnd")
                outcome["has_tray"] = bool(tray)
                btns = win_tray_uia._scan_buttons(auto, tray, uia)
                outcome["button_count"] = len(btns)
            except Exception as exc:
                outcome["error"] = repr(exc)
            finally:
                if entered:
                    win_tray_uia._com_leave()

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=10.0)
        self.assertFalse(t.is_alive())
        self.assertNotIn("error", outcome)
        self.assertTrue(outcome.get("entered"), f"ole32.CoInitializeEx(MTA) failed: hr={outcome.get('hr')}")
        self.assertTrue(outcome.get("has_uia"))
        self.assertTrue(outcome.get("has_tray"))
        self.assertGreater(outcome.get("button_count", 0), 0)

    def _run_invoke_with_trees(self, tray_buttons, overflow_buttons_after_chevron=None, **kwargs):
        overflow_open = {"open": False}
        fake_uia = _FakeUiaModule()

        tray_container = MagicMock()
        tray_container.FindAll.return_value = _FakeElementArray(tray_buttons)

        overflow_container = MagicMock()
        overflow_container.FindAll.side_effect = lambda *a: _FakeElementArray(
            overflow_buttons_after_chevron if overflow_open["open"] and overflow_buttons_after_chevron else []
        )

        # Hook chevron invoke to toggle overflow_open
        for btn in tray_buttons:
            if btn.CurrentName in win_tray_uia._OVERFLOW_CHEVRON_NAMES:
                btn._invoke_mock.Invoke.side_effect = lambda: overflow_open.__setitem__(
                    "open", not overflow_open["open"]
                )

        def fake_elem_from_cls(_auto, cls_name):
            if cls_name == "Shell_TrayWnd":
                return tray_container
            if cls_name == "TopLevelWindowForOverflowXamlIsland" and overflow_open["open"]:
                return overflow_container
            return None

        automation = MagicMock()
        automation.CreatePropertyCondition.side_effect = lambda prop, val: (prop, val)

        with patch.object(win_tray_uia, "_com_enter", return_value=(True, 0)), \
             patch.object(win_tray_uia, "_com_leave"), \
             patch.object(win_tray_uia, "_load_uia", return_value=fake_uia), \
             patch.object(win_tray_uia, "CoCreateInstance", return_value=automation), \
             patch.object(win_tray_uia, "_element_from_window_class", side_effect=fake_elem_from_cls), \
             patch.object(win_tray_uia.time, "sleep"):
            ok = win_tray_uia.invoke_tray_icon(("微信", "WeChat"), **kwargs)
        return ok, overflow_open["open"]

    def test_tier1_exact_tray_match_ignores_wxwork(self):
        wxwork = _make_fake_button("企业微信: 张三", right=1550)
        wechat = _make_fake_button("微信", right=1515)
        ok, _ = self._run_invoke_with_trees([wxwork, wechat])
        self.assertTrue(ok)
        wechat._invoke_mock.Invoke.assert_called_once()
        wxwork._invoke_mock.Invoke.assert_not_called()

    def test_tier2_minimized_taskbar_button_uses_legacy_iaccessible_fallback(self):
        wxwork_tb = _make_fake_button(
            "企业微信 - 1 个运行窗口 已固定", right=800, invoke_supported=False, legacy_supported=True
        )
        wechat_tb = _make_fake_button(
            "微信 - 1 个运行窗口 已固定", right=960, invoke_supported=False, legacy_supported=True
        )
        ok, _ = self._run_invoke_with_trees(
            [wxwork_tb, wechat_tb],
            allow_taskbar_button=True,
            allow_overflow=False,
        )
        self.assertTrue(ok)
        wechat_tb._legacy_mock.DoDefaultAction.assert_called_once()
        wxwork_tb._legacy_mock.DoDefaultAction.assert_not_called()

    def test_tier3_overflow_tray_invokes_hidden_wechat_icon(self):
        chevron = _make_fake_button("显示隐藏的图标", right=1480)
        hidden_wechat = _make_fake_button("微信", right=1500)
        ok, _ = self._run_invoke_with_trees(
            [chevron],
            overflow_buttons_after_chevron=[hidden_wechat],
            allow_taskbar_button=False,
            allow_overflow=True,
        )
        self.assertTrue(ok)
        chevron._invoke_mock.Invoke.assert_called_once()
        hidden_wechat._invoke_mock.Invoke.assert_called_once()

    def test_tier3_overflow_closes_chevron_when_target_missing(self):
        chevron = _make_fake_button("显示隐藏的图标", right=1480)
        other = _make_fake_button("企业微信", right=1500)
        ok, still_open = self._run_invoke_with_trees(
            [chevron],
            overflow_buttons_after_chevron=[other],
            allow_taskbar_button=False,
            allow_overflow=True,
        )
        self.assertFalse(ok)
        self.assertFalse(still_open, "Chevron must be invoked again to close empty overflow flyout")
        self.assertEqual(chevron._invoke_mock.Invoke.call_count, 2)

    def test_sta_caller_falls_back_to_mta_helper_thread(self):
        calls = []

        def fake_com_enter(flag=win_tray_uia.COINIT_MULTITHREADED):
            calls.append(threading.current_thread().name)
            if len(calls) == 1:
                return False, win_tray_uia.RPC_E_CHANGED_MODE
            return True, win_tray_uia.S_OK

        with patch.object(win_tray_uia, "_com_enter", side_effect=fake_com_enter), \
             patch.object(win_tray_uia, "_com_leave"), \
             patch.object(win_tray_uia, "_invoke_tray_icon_in_current_thread", return_value=True) as mock_inner:
            ok = win_tray_uia.invoke_tray_icon(("微信", "WeChat"))

        self.assertTrue(ok)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1], "tray-uia-mta")
        mock_inner.assert_called_once()

    def test_tier1_prefix_match_handles_tray_suffix_while_excluding_wxwork_and_pinned_taskbar(self):
        wxwork = _make_fake_button("企业微信: 程意", right=1560)
        pinned_tb = _make_fake_button("微信 已固定", right=935)
        wechat_with_tip = _make_fake_button("微信\r\n有新消息", right=1520)
        ok, _ = self._run_invoke_with_trees(
            [wxwork, pinned_tb, wechat_with_tip],
            allow_taskbar_button=False,
            allow_overflow=False,
        )
        self.assertTrue(ok)
        wechat_with_tip._invoke_mock.Invoke.assert_called_once()
        pinned_tb._invoke_mock.Invoke.assert_not_called()
        wxwork._invoke_mock.Invoke.assert_not_called()

    def test_tier1_retries_once_on_transient_invoke_exception(self):
        stale_btn = _make_fake_button("微信", right=1520)
        stale_btn._invoke_mock.Invoke.side_effect = OSError("UIA_E_ELEMENTNOTAVAILABLE")
        fresh_btn = _make_fake_button("微信", right=1520)

        fake_uia = _FakeUiaModule()
        tray_container = MagicMock()
        tray_container.FindAll.side_effect = [
            _FakeElementArray([stale_btn]),
            _FakeElementArray([fresh_btn]),
        ]
        automation = MagicMock()
        automation.CreatePropertyCondition.side_effect = lambda prop, val: (prop, val)

        with patch.object(win_tray_uia, "_com_enter", return_value=(True, 0)), \
             patch.object(win_tray_uia, "_com_leave"), \
             patch.object(win_tray_uia, "_load_uia", return_value=fake_uia), \
             patch.object(win_tray_uia, "CoCreateInstance", return_value=automation), \
             patch.object(win_tray_uia, "_element_from_window_class", side_effect=lambda _a, c: tray_container if c == "Shell_TrayWnd" else None), \
             patch.object(win_tray_uia.time, "sleep"):
            ok = win_tray_uia.invoke_tray_icon(("微信", "WeChat"), allow_overflow=False)

        self.assertTrue(ok)
        stale_btn._invoke_mock.Invoke.assert_called_once()
        fresh_btn._invoke_mock.Invoke.assert_called_once()

    def test_tier2_scans_secondary_monitor_taskbar(self):
        sec_wechat_tb = _make_fake_button(
            "微信 - 1 个运行窗口", right=2400, invoke_supported=False, legacy_supported=True
        )
        fake_uia = _FakeUiaModule()
        primary_tray = MagicMock()
        primary_tray.FindAll.return_value = _FakeElementArray([])
        secondary_tray = MagicMock()
        secondary_tray.FindAll.return_value = _FakeElementArray([sec_wechat_tb])
        automation = MagicMock()
        automation.CreatePropertyCondition.side_effect = lambda prop, val: (prop, val)

        with patch.object(win_tray_uia, "_com_enter", return_value=(True, 0)), \
             patch.object(win_tray_uia, "_com_leave"), \
             patch.object(win_tray_uia, "_load_uia", return_value=fake_uia), \
             patch.object(win_tray_uia, "CoCreateInstance", return_value=automation), \
             patch.object(win_tray_uia, "_element_from_window_class", side_effect=lambda _a, c: primary_tray if c == "Shell_TrayWnd" else None), \
             patch.object(win_tray_uia, "_elements_from_window_class", return_value=[secondary_tray]), \
             patch.object(win_tray_uia.time, "sleep"):
            ok = win_tray_uia.invoke_tray_icon(("微信", "WeChat"), allow_taskbar_button=True, allow_overflow=False)

        self.assertTrue(ok)
        sec_wechat_tb._legacy_mock.DoDefaultAction.assert_called_once()


class TestOpenImForActivation(unittest.TestCase):
    def test_wechat_minimized_uses_uia_with_taskbar_fallback_and_never_force_shows_on_failure(self):
        diag = []

        class FakeProc:
            def __init__(self, pid):
                self._pid = pid

            def name(self):
                return "Weixin.exe"

        with patch("win32process.GetWindowThreadProcessId", return_value=(0, 100)), \
             patch("psutil.Process", side_effect=FakeProc), \
             patch("win32gui.EnumWindows", side_effect=lambda cb, extra: cb(0x1001, extra)), \
             patch("win32gui.GetWindowText", return_value="微信"), \
             patch("win32gui.IsWindowVisible", return_value=True), \
             patch("win32gui.IsIconic", return_value=True), \
             patch("win32gui.GetWindowRect", return_value=(-32000, -32000, -31840, -31972)), \
             patch("win32gui.ShowWindow") as mock_show, \
             patch("win_tray_uia.invoke_tray_icon", return_value=False) as mock_uia:
            popup._open_im_for("微信", "Weixin.exe", diagnostic_callback=lambda e, c=None: diag.append((e, c)))

        mock_uia.assert_called_once_with(("微信", "WeChat"), allow_taskbar_button=True)
        mock_show.assert_not_called()
        self.assertEqual(diag, [("popup_click_activate_failed", "wechat_uia_failed")])

    def test_non_wechat_minimized_uses_sw_restore_and_skips_1x1_helper(self):
        import win32con

        class FakeProc:
            def __init__(self, pid):
                self._pid = pid

            def name(self):
                return "WXWork.exe"

        def fake_enum(cb, extra):
            cb(0x2001, extra)  # 1x1 helper
            cb(0x2002, extra)  # real minimized window

        rects = {
            0x2001: (0, 0, 1, 1),
            0x2002: (-32000, -32000, -30764, -31210),
        }
        diag = []

        with patch("win32process.GetWindowThreadProcessId", return_value=(0, 200)), \
             patch("psutil.Process", side_effect=FakeProc), \
             patch("win32gui.EnumWindows", side_effect=fake_enum), \
             patch("win32gui.GetWindowText", side_effect=lambda h: "" if h == 0x2001 else "企业微信"), \
             patch("win32gui.IsWindowVisible", return_value=True), \
             patch("win32gui.IsIconic", side_effect=lambda h: h == 0x2002), \
             patch("win32gui.GetWindowRect", side_effect=lambda h: rects[h]), \
             patch("win32gui.ShowWindow") as mock_show, \
             patch("ctypes.windll.user32.keybd_event"), \
             patch("ctypes.windll.user32.AllowSetForegroundWindow"), \
             patch("ctypes.windll.user32.SetForegroundWindow", return_value=1), \
             patch("ctypes.windll.user32.BringWindowToTop"), \
             patch("ctypes.windll.user32.SwitchToThisWindow"), \
             patch("ctypes.windll.user32.GetForegroundWindow", return_value=0x2002):
            popup._open_im_for("企微", "WXWork.exe", diagnostic_callback=lambda e, c=None: diag.append((e, c)))

        mock_show.assert_called_once_with(0x2002, win32con.SW_RESTORE)
        self.assertEqual(diag, [("popup_click_activate_ok", "foreground")])

    def test_foreground_lock_uses_attach_thread_input_and_always_detaches(self):
        class FakeProc:
            def __init__(self, pid):
                self._pid = pid

            def name(self):
                return "DingTalk.exe"

        diag = []
        fg_calls = iter([0x9999, 0x3001])  # initial blocked fg -> target after AttachThreadInput

        with patch("win32process.GetWindowThreadProcessId", side_effect=lambda h: (777, 10) if h == 0x9999 else (888, 300)), \
             patch("psutil.Process", side_effect=FakeProc), \
             patch("win32gui.EnumWindows", side_effect=lambda cb, extra: cb(0x3001, extra)), \
             patch("win32gui.GetWindowText", return_value="钉钉"), \
             patch("win32gui.GetClassName", return_value="StandardFrame"), \
             patch("win32gui.IsWindowVisible", return_value=True), \
             patch("win32gui.IsIconic", return_value=False), \
             patch("win32gui.GetWindowRect", return_value=(100, 100, 1100, 800)), \
             patch("win32gui.ShowWindow") as mock_show, \
             patch("ctypes.windll.kernel32.GetCurrentThreadId", return_value=555), \
             patch("ctypes.windll.user32.AllowSetForegroundWindow"), \
             patch("ctypes.windll.user32.SetForegroundWindow", side_effect=[0, 1]), \
             patch("ctypes.windll.user32.BringWindowToTop"), \
             patch("ctypes.windll.user32.AttachThreadInput", return_value=1) as mock_attach, \
             patch("ctypes.windll.user32.GetForegroundWindow", side_effect=lambda: next(fg_calls)), \
             patch("ctypes.windll.user32.keybd_event") as mock_alt:
            popup._open_im_for("钉钉", "DingTalk.exe", diagnostic_callback=lambda e, c=None: diag.append((e, c)))

        mock_show.assert_not_called()
        mock_alt.assert_not_called()
        self.assertEqual(diag, [("popup_click_activate_ok", "foreground_attach")])
        # Verify both attach (True) and matching detach (False) calls happened
        attach_calls = [c.args for c in mock_attach.call_args_list]
        self.assertIn((555, 777, True), attach_calls)
        self.assertIn((555, 777, False), attach_calls)
        self.assertIn((555, 888, True), attach_calls)
        self.assertIn((555, 888, False), attach_calls)

    def test_hidden_aliased_app_skips_ime_and_tooltip_helpers_to_open_real_window(self):
        import win32con

        class FakeProc:
            def __init__(self, pid):
                self._pid = pid

            def name(self):
                return "xiezuo.exe"

        def fake_enum(cb, extra):
            cb(0x4001, extra)  # hidden IME helper (first in enum!)
            cb(0x4002, extra)  # hidden real mail window with non-matching title

        titles = {0x4001: "Default IME", 0x4002: "WPS 协作"}
        classes = {0x4001: "IME", 0x4002: "Chrome_WidgetWin_1"}
        rects = {0x4001: (0, 0, 0, 0), 0x4002: (100, 80, 1300, 880)}
        diag = []

        with patch("win32process.GetWindowThreadProcessId", return_value=(400, 400)), \
             patch("psutil.Process", side_effect=FakeProc), \
             patch("win32gui.EnumWindows", side_effect=fake_enum), \
             patch("win32gui.GetWindowText", side_effect=lambda h: titles[h]), \
             patch("win32gui.GetClassName", side_effect=lambda h: classes[h]), \
             patch("win32gui.IsWindowVisible", return_value=False), \
             patch("win32gui.IsIconic", return_value=False), \
             patch("win32gui.GetWindowRect", side_effect=lambda h: rects[h]), \
             patch("win32gui.ShowWindow") as mock_show, \
             patch("ctypes.windll.user32.AllowSetForegroundWindow"), \
             patch("ctypes.windll.user32.SetForegroundWindow", return_value=1), \
             patch("ctypes.windll.user32.BringWindowToTop"), \
             patch("ctypes.windll.user32.GetForegroundWindow", return_value=0x4002):
            popup._open_im_for("邮件", "xiezuo.exe", diagnostic_callback=lambda e, c=None: diag.append((e, c)))

        mock_show.assert_called_once_with(0x4002, win32con.SW_SHOWNORMAL)
        self.assertEqual(diag, [("popup_click_activate_ok", "foreground")])

    def test_wechat_uia_restore_retries_once_and_promotes_foreground_without_showwindow(self):
        class FakeProc:
            def __init__(self, pid):
                self._pid = pid

            def name(self):
                return "Weixin.exe"

        # Hidden during initial check + all 4 poll steps, becomes visible only on the retry
        diag = []
        uia_calls = {"n": 0}

        def _fake_uia(*_a, **_kw):
            uia_calls["n"] += 1
            return True

        with patch("win32process.GetWindowThreadProcessId", return_value=(500, 500)), \
             patch("psutil.Process", side_effect=FakeProc), \
             patch("win32gui.EnumWindows", side_effect=lambda cb, extra: cb(0x5001, extra)), \
             patch("win32gui.GetWindowText", return_value="微信"), \
             patch("win32gui.GetClassName", return_value="Qt51514QWindowIcon"), \
             patch("win32gui.IsWindow", return_value=True), \
             patch("win32gui.IsWindowVisible", side_effect=lambda _h: uia_calls["n"] >= 2), \
             patch("win32gui.IsIconic", return_value=False), \
             patch("win32gui.GetWindowRect", return_value=(200, 120, 1200, 900)), \
             patch("win32gui.ShowWindow") as mock_show, \
             patch("win_tray_uia.invoke_tray_icon", side_effect=_fake_uia) as mock_uia, \
             patch("ctypes.windll.user32.AllowSetForegroundWindow"), \
             patch("ctypes.windll.user32.GetForegroundWindow", side_effect=[0x9999, 0x5001]), \
             patch("ctypes.windll.user32.SetForegroundWindow", return_value=1) as mock_setfg, \
             patch("ctypes.windll.user32.BringWindowToTop"), \
             patch("time.sleep"):
            popup._open_im_for("微信", "Weixin.exe", diagnostic_callback=lambda e, c=None: diag.append((e, c)))

        self.assertEqual(mock_uia.call_count, 2)
        mock_show.assert_not_called()
        mock_setfg.assert_called_once()
        self.assertEqual(diag, [("popup_click_activate_ok", "wechat_uia")])

    def test_wechat_uia_still_hidden_after_retry_reports_not_visible_without_showwindow(self):
        class FakeProc:
            def __init__(self, pid):
                self._pid = pid

            def name(self):
                return "Weixin.exe"

        diag = []
        with patch("win32process.GetWindowThreadProcessId", return_value=(500, 500)), \
             patch("psutil.Process", side_effect=FakeProc), \
             patch("win32gui.EnumWindows", side_effect=lambda cb, extra: cb(0x5001, extra)), \
             patch("win32gui.GetWindowText", return_value="微信"), \
             patch("win32gui.GetClassName", return_value="Qt51514QWindowIcon"), \
             patch("win32gui.IsWindow", return_value=True), \
             patch("win32gui.IsWindowVisible", return_value=False), \
             patch("win32gui.IsIconic", return_value=False), \
             patch("win32gui.GetWindowRect", return_value=(200, 120, 1200, 900)), \
             patch("win32gui.ShowWindow") as mock_show, \
             patch("win_tray_uia.invoke_tray_icon", return_value=True) as mock_uia, \
             patch("ctypes.windll.user32.AllowSetForegroundWindow"), \
             patch("time.sleep"):
            popup._open_im_for("微信", "Weixin.exe", diagnostic_callback=lambda e, c=None: diag.append((e, c)))

        self.assertEqual(mock_uia.call_count, 2)
        mock_show.assert_not_called()
        self.assertEqual(diag, [("popup_click_activate_failed", "wechat_uia_not_visible")])

    def test_packaging_spec_and_dist_audit_enforce_uia_bundling(self):
        spec_text = (ROOT / "packaging" / "Knock.spec").read_text(encoding="utf-8")
        self.assertIn("GetModule('UIAutomationCore.dll')", spec_text)
        self.assertIn("comtypes.gen.UIAutomationClient", spec_text)
        audit_text = (ROOT / "scripts" / "generate_r2_manifest.py").read_text(encoding="utf-8")
        self.assertIn("comtypes.gen.UIAutomationClient", audit_text)
        self.assertIn("comtypes.gen._944DE083_", audit_text)


if __name__ == "__main__":
    unittest.main()
