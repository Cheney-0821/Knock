"""Shared business/runtime functionality for legacy Tk and headless WinUI host.

Extracted from SettingsApp. No import of Tk/UI modules.
"""
from __future__ import annotations
import os
import json
import threading
import time as _time_mod
import sys as _sys
import popup
from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
from core_settings import STATS_FILE, DEFAULTS, load_settings, get_equivalent_process_names
from window_flash_monitor import CrossSignalDeduplicator, FlashBurstDetector, WindowFlashListener

_ORIG_TIME_SLEEP = _time_mod.sleep

# Windows SHQueryUserNotificationState constants
QUNS_NOT_PRESENT = 1
QUNS_BUSY = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3
QUNS_PRESENTATION_MODE = 4
QUNS_ACCEPTS_NOTIFICATIONS = 5
QUNS_QUIET_TIME = 6
QUNS_APP = 7

_FULLSCREEN_QUNS_STATES = frozenset({
    QUNS_BUSY,
    QUNS_RUNNING_D3D_FULL_SCREEN,
    QUNS_PRESENTATION_MODE,
})

_EXCLUDED_FULLSCREEN_CLASSES = frozenset({
    "progman",
    "workerw",
    "shell_traywnd",
    "shell_secondarytraywnd",
    "notifyiconoverflowwindow",
    "tasklistthumbnailwnd",
    "multitaskingviewframe",
    "dv2controlhost",
    "lockscreenbackstopframe",
})

_SHELL_HOST_CLASSES = frozenset({
    "windows.ui.core.corewindow",
    "xaml_windowedpopupclass",
})

_SHELL_HOST_PROCESSES = frozenset({
    "explorer.exe",
    "searchhost.exe",
    "searchapp.exe",
    "startmenuexperiencehost.exe",
    "shellexperiencehost.exe",
    "textinputhost.exe",
    "lockapp.exe",
})


def evaluate_fullscreen_state(
    *,
    quns_state: int | None = None,
    fg_hwnd: int = 0,
    fg_visible: bool = False,
    fg_iconic: bool = False,
    fg_is_desktop_or_shell: bool = False,
    fg_class: str = "",
    fg_proc: str = "",
    fg_rect: tuple[int, int, int, int] | None = None,
    monitor_rect: tuple[int, int, int, int] | None = None,
    work_rect: tuple[int, int, int, int] | None = None,
    fg_is_zoomed: bool = False,
    fg_has_caption: bool = False,
    tolerance: int = 2,
) -> bool:
    """Pure decision helper distinguishing true fullscreen from normal maximized windows.

    Layer 1: Windows Shell SHQueryUserNotificationState (exclusive D3D fullscreen,
    OS-recognized fullscreen/video/F11, presentation mode). Deliberately excludes
    QUNS_NOT_PRESENT (lock screen) so pin-until-click notifications still appear
    while away from the desk.

    Layer 2: Foreground DWM visible bounds vs monitor rcMonitor (catches DX12/Vulkan
    borderless fullscreen and secondary-monitor fullscreen when QUNS lags as 5),
    while strictly excluding desktop/shell windows and maximized framed/frameless windows.
    """
    if quns_state in _FULLSCREEN_QUNS_STATES:
        return True

    if not fg_hwnd or not fg_visible or fg_iconic or fg_is_desktop_or_shell:
        return False

    cls_norm = (fg_class or "").strip().casefold()
    proc_norm = (fg_proc or "").strip().casefold()
    if cls_norm in _EXCLUDED_FULLSCREEN_CLASSES:
        return False
    if cls_norm in _SHELL_HOST_CLASSES and proc_norm in _SHELL_HOST_PROCESSES:
        return False
    if proc_norm == "lockapp.exe":
        return False

    if not fg_rect or not monitor_rect:
        return False
    fl, ft, fr, fb = fg_rect
    ml, mt, mr, mb = monitor_rect
    if mr <= ml or mb <= mt or fr <= fl or fb <= ft:
        return False

    covers_monitor = (
        fl <= ml + tolerance
        and ft <= mt + tolerance
        and fr >= mr - tolerance
        and fb >= mb - tolerance
    )
    if not covers_monitor:
        return False

    has_visible_taskbar = False
    if work_rect is not None:
        wl, wt, wr, wb = work_rect
        has_visible_taskbar = (wl > ml or wt > mt or wr < mr or wb < mb)

    if has_visible_taskbar:
        # On a monitor with a visible taskbar, maximized windows stop at rcWork;
        # covering rcMonitor (over the taskbar) means genuine fullscreen.
        return True

    # On monitors with auto-hide taskbar or no taskbar (rcWork == rcMonitor),
    # exclude both normal maximized windows (is_zoomed) and titled windows (has_caption).
    return (not fg_is_zoomed) and (not fg_has_caption)

class MonitorCoreMixin:
    def _clear_app_session_state(self, app: str, lv: dict | None = None) -> None:
        """Drop all per-app WASAPI identity/history state when a target is removed."""
        if isinstance(lv, dict):
            lv.pop(app, None)
        state = getattr(self, "_unreadable_groups", None)
        if isinstance(state, dict):
            state.pop(app, None)

    def _log_app_event_throttled(self, event, cooldown=60, key=None, **fields):
        """低频记录 app.log，避免高频循环刷爆日志。"""
        try:
            import time as _tm
            now = _tm.time()
            throttle = getattr(self, "_app_log_throttle", None)
            if throttle is None:
                throttle = {}
                self._app_log_throttle = throttle
            throttle_key = (event, key or "")
            if now - throttle.get(throttle_key, 0) < cooldown:
                return
            throttle[throttle_key] = now
            if hasattr(self, "_app_log") and self._app_log:
                self._app_log.record(event, **fields)
        except Exception:
            pass


    def _record_diagnostic_event(self, event, *, cooldown=0.0, key=None, **fields):
        """Record privacy-filtered pipeline events without affecting monitoring."""
        try:
            log = getattr(self, "_app_log", None)
            if log is None or not hasattr(log, "record_diagnostic"):
                return
            import time as _tm
            now = _tm.monotonic()
            throttle = getattr(self, "_diagnostic_event_throttle", None)
            if throttle is None:
                throttle = {}
                self._diagnostic_event_throttle = throttle
            throttle_key = (event, str(key or ""))
            if cooldown and now - throttle.get(throttle_key, 0.0) < cooldown:
                return
            throttle[throttle_key] = now
            if len(throttle) > 512:
                # Hard cap the in-memory throttle index even under rapid PID churn.
                oldest = sorted(throttle.items(), key=lambda item: item[1])
                for stale_key, _ in oldest[:len(throttle) - 512]:
                    throttle.pop(stale_key, None)
            log.record_diagnostic(event, **fields)
        except Exception:
            pass

    def _sync_auto_start(self):
        """同步开机自启状态：仅打包版创建或删除 Startup 快捷方式。"""
        if not getattr(_sys, "frozen", False):
            return
        try:
            import pythoncom, win32com.client
            pythoncom.CoInitialize()
            startup_dir = os.path.join(os.environ["APPDATA"],
                r"Microsoft\Windows\Start Menu\Programs\Startup")
            startup = os.path.join(startup_dir, "Knock.lnk")
            legacy_startup = os.path.join(startup_dir, "消息通知助手.lnk")
            if os.path.exists(legacy_startup):
                try:
                    os.remove(legacy_startup)
                except Exception:
                    pass
            if self.cfg.get("auto_start", True):
                exe = _sys.executable
                if os.path.exists(exe):
                    try:
                        shell = win32com.client.Dispatch("WScript.Shell")
                        sc = shell.CreateShortcut(startup)
                        sc.TargetPath = exe
                        sc.Arguments = "--tray"
                        sc.WorkingDirectory = os.path.dirname(exe)
                        sc.Save()
                    except Exception:
                        pass
            else:
                try:
                    os.remove(startup)
                except Exception:
                    pass
        except Exception:
            pass


    def _set_monitoring_state(self, enabled, force=False):
        if not force and bool(enabled) == self.monitoring:
            return
        self._monitor_generation += 1
        self.monitoring = bool(enabled)
        if self.monitoring:
            token = self._monitor_generation
            threading.Thread(target=self._run_mon, args=(token,), daemon=True).start()


    def _auto_start(self):
        self._set_monitoring_state(True, force=True)


    def _log_stats(self, app_name):
        """记录一次弹窗到统计文件"""
        from datetime import datetime
        try:
            if os.path.exists(STATS_FILE):
                with open(STATS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
            else:
                data = []
            data.append({"app": app_name, "time": datetime.now().isoformat()})
            # 只保留 365 天
            cutoff = (datetime.now().replace(hour=0, minute=0, second=0)
                      - __import__('datetime').timedelta(days=365)).isoformat()
            data = [e for e in data if e["time"] >= cutoff]
            with open(STATS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except Exception:
            pass


    def _is_dnd_active(self, s=None):
        """检查当前是否在免打扰时段内"""
        if s is None:
            s = self.cfg if hasattr(self, 'cfg') else load_settings()
        if not s.get("dnd_enabled", False):
            return False
        from datetime import datetime
        now = datetime.now()
        weekday = now.weekday()  # 0=Mon, 6=Sun
        dnd_days = s.get("dnd_days", list(range(7)))
        if weekday not in dnd_days:
            return False
        try:
            sh, sm = map(int, s.get("dnd_start", "22:00").split(":"))
            eh, em = map(int, s.get("dnd_end", "08:00").split(":"))
            start = sh * 60 + sm
            end = eh * 60 + em
            cur = now.hour * 60 + now.minute
            if start <= end:
                return start <= cur < end
            else:
                # 跨午夜（如 22:00-08:00）
                return cur >= start or cur < end
        except Exception:
            return False

    def _app_is_foreground(self, proc_name):
        """检查指定进程或其等价进程的窗口是否正在前台（被用户看着）"""
        import win32gui as w32g, win32process as w32p
        try:
            fg = w32g.GetForegroundWindow()
            _, fg_pid = w32p.GetWindowThreadProcessId(fg)
            import psutil
            try:
                fg_proc = psutil.Process(fg_pid).name().lower()
                return fg_proc in get_equivalent_process_names(proc_name)
            except:
                pass
        except:
            pass
        return False

    @staticmethod
    def _is_fullscreen_app_active() -> bool:
        """检查当前是否有应用处于真全屏状态（游戏/全屏视频/F11/演示），排除普通最大化与锁屏。"""
        if _sys.platform != "win32":
            return False
        try:
            import ctypes
            import ctypes.wintypes as wt
            import psutil
            import win32con
            import win32gui
            import win32process

            quns_state = None
            try:
                shell32 = ctypes.WinDLL("shell32")
                st = ctypes.c_int(0)
                if shell32.SHQueryUserNotificationState(ctypes.byref(st)) == 0:
                    quns_state = int(st.value)
            except Exception:
                quns_state = None

            if quns_state in _FULLSCREEN_QUNS_STATES:
                return True

            user32 = ctypes.windll.user32
            fg = win32gui.GetForegroundWindow()
            if not fg:
                return False

            fg_visible = bool(win32gui.IsWindowVisible(fg))
            fg_iconic = bool(win32gui.IsIconic(fg))
            desktop_hwnd = user32.GetDesktopWindow()
            shell_hwnd = user32.GetShellWindow()
            fg_is_desktop_or_shell = fg in (desktop_hwnd, shell_hwnd)

            try:
                fg_class = win32gui.GetClassName(fg) or ""
            except Exception:
                fg_class = ""

            fg_proc = ""
            try:
                _, fg_pid = win32process.GetWindowThreadProcessId(fg)
                if fg_pid:
                    fg_proc = psutil.Process(fg_pid).name() or ""
            except Exception:
                fg_proc = ""

            fg_rect = None
            try:
                dwmapi = ctypes.WinDLL("dwmapi")
                dr = wt.RECT()
                # DWMWA_EXTENDED_FRAME_BOUNDS = 9
                if dwmapi.DwmGetWindowAttribute(fg, 9, ctypes.byref(dr), ctypes.sizeof(dr)) == 0:
                    if dr.right > dr.left and dr.bottom > dr.top:
                        fg_rect = (int(dr.left), int(dr.top), int(dr.right), int(dr.bottom))
            except Exception:
                fg_rect = None
            if fg_rect is None:
                try:
                    fg_rect = tuple(int(v) for v in win32gui.GetWindowRect(fg))
                except Exception:
                    fg_rect = None

            monitor_rect = None
            work_rect = None
            try:
                hmon = user32.MonitorFromWindow(fg, 2)  # MONITOR_DEFAULTTONEAREST
                if hmon:
                    class _MONITORINFO(ctypes.Structure):
                        _fields_ = [
                            ("cbSize", wt.DWORD),
                            ("rcMonitor", wt.RECT),
                            ("rcWork", wt.RECT),
                            ("dwFlags", wt.DWORD),
                        ]
                    mi = _MONITORINFO()
                    mi.cbSize = ctypes.sizeof(_MONITORINFO)
                    if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                        monitor_rect = (
                            int(mi.rcMonitor.left), int(mi.rcMonitor.top),
                            int(mi.rcMonitor.right), int(mi.rcMonitor.bottom),
                        )
                        work_rect = (
                            int(mi.rcWork.left), int(mi.rcWork.top),
                            int(mi.rcWork.right), int(mi.rcWork.bottom),
                        )
            except Exception:
                monitor_rect = None
                work_rect = None

            try:
                style = win32gui.GetWindowLong(fg, win32con.GWL_STYLE)
                fg_has_caption = (style & win32con.WS_CAPTION) == win32con.WS_CAPTION
            except Exception:
                fg_has_caption = False
            fg_is_zoomed = bool(user32.IsZoomed(fg))

            return evaluate_fullscreen_state(
                quns_state=quns_state,
                fg_hwnd=int(fg),
                fg_visible=fg_visible,
                fg_iconic=fg_iconic,
                fg_is_desktop_or_shell=fg_is_desktop_or_shell,
                fg_class=fg_class,
                fg_proc=fg_proc,
                fg_rect=fg_rect,
                monitor_rect=monitor_rect,
                work_rect=work_rect,
                fg_is_zoomed=fg_is_zoomed,
                fg_has_caption=fg_has_caption,
            )
        except Exception:
            return False

    @staticmethod
    def _get_session_identity(ses, proc_name_lower: str) -> tuple[tuple | None, tuple]:
        """提取单个 WASAPI AudioSession 的主标识 (primary_key) 与回退标识 (fallback_key)。

        - primary_key: 优先使用 Windows IAudioSessionControl2::GetSessionInstanceIdentifier
          （pycaw AudioSession.InstanceIdentifier）。若不可用或抛异常则为 None。
        - fallback_key: 提取 (进程名, PID, SessionIdentifier, GroupingParam)，
          保证任何会话均能计算出一组基础回退标识。
        - fallback_key 仅用于当前轮次及前后轮次的安全分组，不参与身份推断。
        """
        inst_id = None
        try:
            val = getattr(ses, "InstanceIdentifier", None)
            if isinstance(val, str) and val.strip():
                inst_id = val.strip()
            else:
                ctl = getattr(ses, "_ctl", None)
                if ctl is not None and hasattr(ctl, "GetSessionInstanceIdentifier"):
                    val2 = ctl.GetSessionInstanceIdentifier()
                    if isinstance(val2, str) and val2.strip():
                        inst_id = val2.strip()
        except Exception:
            inst_id = None

        pid = None
        try:
            raw_pid = getattr(ses, "ProcessId", None)
            if type(raw_pid) is int:
                pid = raw_pid
            else:
                proc_obj = getattr(ses, "Process", None)
                raw_pid2 = getattr(proc_obj, "pid", None) if proc_obj is not None else None
                if type(raw_pid2) is int:
                    pid = raw_pid2
        except Exception:
            pid = None

        ident = None
        try:
            raw_ident = getattr(ses, "Identifier", None)
            if isinstance(raw_ident, str) and raw_ident.strip():
                ident = raw_ident.strip()
        except Exception:
            ident = None

        grouping = None
        try:
            raw_grp = getattr(ses, "GroupingParam", None)
            if isinstance(raw_grp, str) and raw_grp.strip():
                grouping = raw_grp.strip()
            elif raw_grp is not None and type(raw_grp).__name__ == "GUID":
                grouping = str(raw_grp)
        except Exception:
            grouping = None

        fallback_base = ("fallback", proc_name_lower, pid, ident, grouping)
        if inst_id is not None:
            primary_key = ("iid", proc_name_lower, inst_id, 0)
        else:
            primary_key = None

        return (primary_key, fallback_base)

    @staticmethod
    def _get_session_key(ses, proc_name_lower: str) -> tuple:
        """提取单个 WASAPI AudioSession 的稳定身份标识。

        优先返回 primary_key (IID)；若不可用则返回 fallback_base 分组键。
        """
        primary_key, fallback_key = MonitorCoreMixin._get_session_identity(ses, proc_name_lower)
        return primary_key if primary_key is not None else fallback_key

    @staticmethod
    def _collect_audio_sessions(sessions) -> dict[str, list]:
        """按进程名（casefold）归集当前非过期的 WASAPI 会话列表。

        State == 2 (AudioSessionStateExpired) 的过期会话直接忽略，
        确保其历史状态在本轮结束后被清理。
        """
        smap: dict[str, list] = {}
        for ses in sessions:
            try:
                st = getattr(ses, "State", None)
                if type(st) is int and st == 2:
                    continue
                if ses.Process and ses.Process.name():
                    pn = ses.Process.name()
                    if isinstance(pn, str) and pn:
                        smap.setdefault(pn.casefold(), []).append(ses)
            except Exception:
                pass
        return smap

    def _sample_app_sessions(self, app: str, proc: str, smap: dict[str, list],
                             lv: dict, th: float = 0.01) -> bool:
        """Detect per-session rising edges with a minimal unreadable-IID guard.

        IID is the only identity used for peak history. A fallback tuple is used
        only to group sessions in the current/prior poll when IID is unavailable;
        it never becomes a peak key and never assigns one session to another.

        If a group contains any unreadable IID, that group is silent for this
        poll and its known members are re-baselined. When the group becomes fully
        identifiable again, its first valid sample is a baseline boundary.
        Other independent groups continue normal detection.
        """
        eq = get_equivalent_process_names(proc)
        prev_map = lv.get(app)
        if not isinstance(prev_map, dict):
            prev_map = {}

        matched_sessions = []
        for name in sorted(eq):
            for ses in smap.get(name, ()):
                matched_sessions.append((name, ses))

        if not matched_sessions:
            self._record_diagnostic_event(
                "audio_target_no_session", cooldown=10.0, key=app,
                app=app, process=proc, reason="no_matching_session",
            )
            self._clear_app_session_state(app)
            lv[app] = {}
            return False

        groups: dict[tuple, list[dict]] = {}
        for name, ses in matched_sessions:
            primary_key, fallback_base = self._get_session_identity(ses, name)
            raw_pid = fallback_base[2] if isinstance(fallback_base, tuple) and len(fallback_base) > 2 else None
            pid = raw_pid if type(raw_pid) is int else None
            state = getattr(ses, "State", None)
            state = state if type(state) is int else None
            iid_fp = None
            if primary_key is not None:
                import hashlib
                iid_fp = hashlib.sha256(str(primary_key[2]).encode("utf-8")).hexdigest()[:16]

            meter_ok = False
            peak = None
            try:
                meter = ses._ctl.QueryInterface(IAudioMeterInformation)
                peak = float(meter.GetPeakValue())
                if not (0.0 <= peak <= 1.0):
                    raise ValueError("invalid_peak_range")
                meter_ok = True
            except Exception as exc:
                self._record_diagnostic_event(
                    "audio_meter_read_failed", cooldown=30.0,
                    key=f"{name}:{pid}:{iid_fp or 'unknown'}",
                    app=app, process=name, pid=pid, state=state,
                    iid_fp=iid_fp, meter_ok=False, reason="meter_read_failed",
                    error_type=type(exc).__name__,
                )
                self._log_app_event_throttled(
                    "audio_session_meter_failed", cooldown=120,
                    key=f"{name}:{pid}", process_name=name,
                    error_type=type(exc).__name__,
                )

            groups.setdefault(fallback_base, []).append({
                "name": name, "ses": ses, "primary_key": primary_key,
                "pid": pid, "state": state, "iid_fp": iid_fp,
                "meter_ok": meter_ok, "peak": peak,
            })

        previous_unreadable = getattr(self, "_unreadable_groups", {}).get(app, set())
        next_unreadable: set[tuple] = set()
        curr_map: dict[tuple, float | None] = {}
        triggered = False

        for fallback_base, items in groups.items():
            group_has_unknown = any(item["primary_key"] is None for item in items)
            group_was_unreadable = fallback_base in previous_unreadable

            if group_has_unknown:
                next_unreadable.add(fallback_base)

            for item in items:
                skey = item["primary_key"]
                if skey is None:
                    self._record_diagnostic_event(
                        "audio_session_identity_unavailable", cooldown=30.0,
                        key=f"{item['name']}:{item['pid']}",
                        app=app, process=item["name"], pid=item["pid"],
                        state=item["state"], meter_ok=item["meter_ok"],
                        peak=item["peak"], reason="iid_unavailable",
                    )
                    continue

                if skey not in prev_map:
                    self._record_diagnostic_event(
                        "audio_session_discovered", app=app,
                        process=item["name"], pid=item["pid"], state=item["state"],
                        iid_fp=item["iid_fp"], peak=item["peak"],
                        meter_ok=item["meter_ok"], reason="session_discovered",
                    )

                if item["meter_ok"]:
                    self._record_diagnostic_event(
                        "audio_peak_sample", cooldown=1.0,
                        key=f"{item['name']}:{item['pid']}:{item['iid_fp'] or ''}",
                        app=app, process=item["name"], pid=item["pid"],
                        state=item["state"], iid_fp=item["iid_fp"],
                        peak=item["peak"], meter_ok=True,
                    )

                # Unknown identity anywhere in this fallback group makes the
                # entire group conservative for this cycle. No candidate,
                # alias, occurrence or cross-session inference is performed.
                if group_has_unknown:
                    if item["meter_ok"]:
                        curr_map[skey] = None
                    else:
                        curr_map[skey] = None
                    continue

                # A group returning from an unreadable-IID interval gets one
                # clean baseline poll. This is the only cross-cycle guard.
                if group_was_unreadable:
                    curr_map[skey] = item["peak"] if item["meter_ok"] else None
                    continue

                has_prev = skey in prev_map
                prev_peak = prev_map.get(skey)
                if not item["meter_ok"]:
                    curr_map[skey] = prev_peak if has_prev else None
                    continue

                peak = item["peak"]
                curr_map[skey] = peak
                if has_prev:
                    edge = prev_peak is not None and prev_peak < th <= peak
                else:
                    # A genuinely new, identifiable session may be created
                    # by the first notification sound. Preserve this behavior.
                    edge = peak >= th

                if edge:
                    triggered = True
                    self._record_diagnostic_event(
                        "audio_rising_edge", app=app, process=item["name"],
                        pid=item["pid"], state=item["state"],
                        iid_fp=item["iid_fp"], peak=peak,
                        prev_peak=prev_peak, threshold=th, meter_ok=True,
                    )

        self._unreadable_groups = getattr(self, "_unreadable_groups", {})
        if next_unreadable:
            self._unreadable_groups[app] = next_unreadable
        else:
            self._unreadable_groups.pop(app, None)

        lv[app] = curr_map
        return triggered

    def _start_flash_listener(self, wake_event):
        """Start event-driven Win32 HSHELL_FLASH listener (overrideable in tests)."""
        listener = WindowFlashListener(wake_event=wake_event)
        listener.start()
        return listener

    def _dispatch_notification_trigger(
        self,
        app: str,
        proc: str,
        trigger: str,
        *,
        token,
        now: float,
        now_mono: float,
        s: dict,
        la: dict,
        dedup: CrossSignalDeduplicator,
        msg: str,
        pos: str,
        dur: int,
        cd: float,
        pin: bool,
        style: str,
        rounded: bool,
        icons: dict,
        ico_chars: dict,
        ico_colors: dict,
    ) -> None:
        if dedup.should_suppress(app, trigger, now_mono):
            self._record_diagnostic_event(
                "notification_suppressed", app=app, process=proc,
                reason="cross_signal_dedup", trigger=trigger,
            )
            return
        if now - la[app] < cd:
            self._record_diagnostic_event(
                "notification_suppressed", app=app, process=proc,
                reason="cooldown", cooldown_s=cd, trigger=trigger,
            )
            return
        if self._is_dnd_active(s):
            self._record_diagnostic_event(
                "notification_suppressed", app=app, process=proc,
                reason="do_not_disturb", trigger=trigger,
            )
            la[app] = now
            return
        if self._is_fullscreen_app_active():
            self._record_diagnostic_event(
                "notification_suppressed", app=app, process=proc,
                reason="fullscreen_active", trigger=trigger,
            )
            la[app] = now
            return
        if not self.monitoring or token != self._monitor_generation:
            return
        is_foreground = self._app_is_foreground(proc)
        if is_foreground:
            self._record_diagnostic_event(
                "notification_suppressed", app=app, process=proc,
                reason="target_foreground", is_foreground=True, trigger=trigger,
            )
            return
        self._record_diagnostic_event(
            "popup_requested", app=app, process=proc,
            is_foreground=False, trigger=trigger,
        )
        def _popup_diag(event, code=None, _app=app, _proc=proc):
            extra = {}
            if isinstance(code, str):
                extra["reason"] = code
            elif type(code) is int:
                extra["code"] = code
            self._record_diagnostic_event(event, app=_app, process=_proc, **extra)

        try:
            popup_result = popup.show_popup(
                app, msg, pos, dur if not pin else -1, False,
                style=style, rounded=rounded,
                icon_char=ico_chars.get(app, ""),
                icon_path=icons.get(app),
                icon_color=ico_colors.get(app),
                proc_name=proc,
                popup_scale=s.get("popup_scale", 1.0),
                custom_anchor=s.get("custom_anchor"),
                stack_mode=s.get("stack_mode", "list"),
                enter_animation=s.get("enter_animation", "pop"),
                slide_direction=s.get("slide_direction", "auto"),
                template=s.get("popup_template", "macos"),
                translucent=s.get("popup_translucent", True),
                blur_opacity=s.get("popup_blur_opacity", 30),
                diagnostic_callback=_popup_diag,
            )
            render_meta = {}
            if isinstance(popup_result, dict):
                submission = popup_result.get("submission", "failed")
                sound_result = popup_result.get("sound", "deferred")
                raw_render = popup_result.get("render")
                if isinstance(raw_render, dict):
                    for rkey in (
                        "template", "blur_mode", "blur_opacity",
                        "dark_glass", "animation", "stack_mode",
                        "dpi_scale", "popup_scale",
                    ):
                        if rkey in raw_render:
                            render_meta[rkey] = raw_render[rkey]
            else:
                submission = "legacy_queued" if popup_result is not False else "failed"
                sound_result = "deferred"
            self._record_diagnostic_event(
                "popup_result", app=app, process=proc,
                result=submission, trigger=trigger, **render_meta,
            )
            self._record_diagnostic_event(
                "popup_sound_result", app=app, process=proc,
                result=sound_result,
            )
            if submission != "failed":
                dedup.record_fired(app, trigger, now_mono)
                self._log_stats(app)
                la[app] = now
        except Exception as popup_exc:
            self._record_diagnostic_event(
                "popup_result", app=app, process=proc,
                result="failed", reason="popup_submission_failed",
                error_type=type(popup_exc).__name__, trigger=trigger,
            )
            self._log_app_event_throttled(
                "popup_submission_failed", cooldown=30,
                key=proc, process_name=proc,
                error_type=type(popup_exc).__name__,
            )

    def _drain_flash_triggers(
        self,
        flash_listener,
        flash_detector: FlashBurstDetector,
        tgt: dict[str, str],
        **dispatch_kw,
    ) -> None:
        if flash_listener is None or not tgt:
            return
        events = flash_listener.drain()
        if not events:
            return
        # Map every equivalent process name (lowercase) -> (app_name, configured_proc)
        proc_to_app: dict[str, tuple[str, str]] = {}
        for app, proc in tgt.items():
            for eq in get_equivalent_process_names(proc):
                proc_to_app[eq] = (app, proc)
        import time as _tm
        for pname, hwnd, kind, ev_mono in events:
            match = proc_to_app.get(pname)
            if match is None:
                continue
            app, proc = match
            if not self.monitoring or dispatch_kw["token"] != self._monitor_generation:
                break
            if flash_detector.record_event(app, hwnd, kind, ev_mono):
                self._record_diagnostic_event(
                    "window_flash_trigger", app=app, process=proc, trigger="flash",
                )
                self._dispatch_notification_trigger(
                    app, proc, "flash",
                    now=_tm.time(),
                    now_mono=ev_mono,
                    **dispatch_kw,
                )

    def _run_mon(self, token):
        import comtypes.client, time as _tm
        comtypes.CoInitialize()
        la = {}; lv = {}; th = 0.01  # 冷却/每会话音量记录（跨循环保持）
        flash_detector = FlashBurstDetector()
        dedup = CrossSignalDeduplicator()
        wake_ev = threading.Event()
        flash_listener = None
        try:
            flash_listener = self._start_flash_listener(wake_ev)
        except Exception:
            flash_listener = None
        self._flash_hook_available = bool(flash_listener is not None and flash_listener.available)
        try:
            while self.monitoring and token == self._monitor_generation:
                s = load_settings()
                pos = s.get("position", "右上"); dur = s.get("duration", 5)
                cd = s.get("cooldown", 3)
                from i18n import resolve_popup_message
                pin = s.get("pin_until_click", False)
                msg = resolve_popup_message(s.get("custom_message"), lang=s.get("language", "auto"))
                style = s.get("banner_style", "auto"); rounded = s.get("banner_rounded", True)
                icons = s.get("icons", {}); ico_chars = s.get("icon_chars", {})
                ico_colors = s.get("icon_colors", {})
                raw = s.get("targets", DEFAULTS["targets"])
                disabled = {p.casefold() for p in s.get("disabled_targets", []) if isinstance(p, str)}
                tgt = {name: proc for name, proc in raw.items()
                       if not (get_equivalent_process_names(proc) & disabled)}
                for stale_app in list(lv):
                    if stale_app not in tgt:
                        self._clear_app_session_state(stale_app, lv)
                        flash_detector.clear_app(stale_app)
                        dedup.clear_app(stale_app)
                # 补充新增的 app
                for n in tgt:
                    if not isinstance(lv.get(n), dict): lv[n] = {}
                    if n not in la: la[n] = 0

                dispatch_kw = dict(
                    token=token, s=s, la=la, dedup=dedup, msg=msg, pos=pos,
                    dur=dur, cd=cd, pin=pin, style=style, rounded=rounded,
                    icons=icons, ico_chars=ico_chars, ico_colors=ico_colors,
                )

                for _ in range(20):  # 每 ~2 秒重读一次设置（100ms 采样更快捕获连发静音谷底）
                    if not self.monitoring or token != self._monitor_generation: break
                    try:
                        self._drain_flash_triggers(flash_listener, flash_detector, tgt, **dispatch_kw)
                        try:
                            sessions = AudioUtilities.GetAllSessions()
                        except Exception as e:
                            self._log_app_event_throttled(
                                "audio_get_sessions_failed",
                                cooldown=180,
                                error_type=type(e).__name__,
                            )
                            self._record_diagnostic_event(
                                "audio_enumeration_failed", cooldown=30.0,
                                reason="audio_enumeration_failed",
                                error_type=type(e).__name__,
                            )
                            self._wait_monitor_tick(wake_ev, flash_listener, flash_detector, tgt, dispatch_kw)
                            continue
                        smap = self._collect_audio_sessions(sessions)
                        self._audio_session_processes = set(smap)
                        for app, proc in tgt.items():
                            if not self.monitoring or token != self._monitor_generation:
                                break
                            if self._sample_app_sessions(app, proc, smap, lv, th):
                                self._dispatch_notification_trigger(
                                    app, proc, "audio",
                                    now=_tm.time(),
                                    now_mono=_tm.monotonic(),
                                    **dispatch_kw,
                                )
                    except Exception as e:
                        self._log_app_event_throttled(
                            "audio_monitor_loop_error",
                            cooldown=180,
                            error_type=type(e).__name__,
                            error_message=str(e),
                        )
                    self._wait_monitor_tick(wake_ev, flash_listener, flash_detector, tgt, dispatch_kw)
        finally:
            self._flash_hook_available = False
            if flash_listener is not None:
                try:
                    flash_listener.stop()
                except Exception:
                    pass

    def _wait_monitor_tick(self, wake_ev, flash_listener, flash_detector, tgt, dispatch_kw):
        """Wait ~100ms between audio polls while waking instantly (<5ms) on HSHELL_FLASH."""
        import time as _tm
        # Preserve mocked time.sleep stepping in deterministic unit tests.
        if _tm.sleep is not _ORIG_TIME_SLEEP or flash_listener is None or not flash_listener.available:
            _tm.sleep(0.1)
            return
        deadline = _tm.monotonic() + 0.1
        while self.monitoring and dispatch_kw["token"] == self._monitor_generation:
            rem = deadline - _tm.monotonic()
            if rem <= 0:
                break
            if wake_ev.wait(rem):
                wake_ev.clear()
                self._drain_flash_triggers(flash_listener, flash_detector, tgt, **dispatch_kw)
