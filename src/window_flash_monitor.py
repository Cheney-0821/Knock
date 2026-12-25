# -*- coding: utf-8 -*-
"""Event-driven Win32 window-flash (HSHELL_FLASH) detector and cross-signal dedup.

Privacy & reliability design:
  - Uses only official Win32 RegisterShellHookWindow(hwnd) -> WM_SHELLHOOKMESSAGE.
  - Resolves HWND -> PID -> executable name ONLY (never reads window titles,
    chat content, UIA trees, pixels, or process memory; zero DLL injection).
  - Runs at 0% CPU while idle (blocking GetMessageW on a lightweight daemon thread).
  - Empirically calibrated against both WeChat 4.x (0.31s half-cycle) and WXWork
    (0.53s half-cycle), including windows hidden to the system tray (vis=False).
"""
from __future__ import annotations

import collections
import ctypes
import ctypes.wintypes as wt
import os
import sys
import threading
import time

# Shell hook notification codes
HSHELL_WINDOWACTIVATED = 0x0004
HSHELL_REDRAW = 0x0006
HSHELL_RUDEAPPACTIVATED = 0x8004
HSHELL_FLASH = 0x8006

# Empirically calibrated timing constants (seconds):
#   - WeChat 4.x flash half-cycle: ~0.31s (burst ~1.65-1.88s, ends with R->F 0.01-0.09s)
#   - WXWork flash half-cycle:     ~0.53s (burst ~3.07s, ends with R->F 0.41s or F->F 0.52s)
#   - Mid-burst Win32 FlashWindowEx behavior: a new message arriving mid-burst toggles
#     immediately without cancelling the pending timer tick, splitting one natural half-cycle
#     C into two sub-intervals dt1 + dt2 ~= C (so at least one is <= C/2).
#   - Audio-vs-Flash delta:        ~0.03-0.51s (+0.20s audio poll margin -> 0.95s pair window)
FLASH_BURST_GAP_S = 0.90
FALLBACK_EARLY_CUT_S = 0.23
FALLBACK_CONFIRM_MAX_S = 0.65
MIN_BOUNCE_GUARD_S = 0.12
CROSS_SIGNAL_PAIR_WINDOW_S = 0.95


class FlashBurstDetector:
    """Adaptive split-pair state machine turning raw HSHELL_FLASH/REDRAW ticks into triggers.

    Handles three distinct real-world app behaviors cleanly:
      1. Finite per-message FlashWindowEx bursts (WeChat 4.x, WXWork, Slack, etc.):
         learns each app's natural half-cycle cadence (e.g. 0.31s WeChat, 0.53s WXWork)
         from undisturbed alternating ticks and single-burst length, firing 1 trigger
         per separated burst — including bursts that open with HSHELL_REDRAW followed
         by HSHELL_FLASH.
      2. Rapid-fire messages arriving mid-burst (even < 0.25s apart): detects adaptive
         half-cycle splits (dt < cadence - 0.065s) and suppresses ONLY the single exact
         companion echo tick dt2 where dt1 + dt2 ~= cadence (instead of a blind multi-
         hundred-millisecond lockout), plus deferred R->F/F->F confirmation via next
         REDRAW (immune to burst-end signatures) and finite-burst cycle overflow.
      3. Continuous infinite flashing (FLASHW_TIMERNOFG): never learns a finite burst
         length; fires once on message #1 and never spams while alternating steadily.
    """

    def __init__(self, *, burst_gap_s: float = FLASH_BURST_GAP_S):
        self.burst_gap_s = float(burst_gap_s)
        # key=(app_name, hwnd) -> per-window state dict
        self._state: dict[tuple[str, int], dict] = {}
        # app_name -> learned natural half-cycle cadence (seconds)
        self._cadence: dict[str, float] = {}
        # app_name -> learned undisturbed single-burst tick count (5..9; None for infinite apps)
        self._finite_burst_len: dict[str, int] = {}

    def record_event(self, app: str, hwnd: int, kind: str, now: float) -> bool:
        """Process one shell event ('flash' | 'redraw' | 'activated').

        Returns True iff this event represents a new notification trigger.
        """
        key = (app, int(hwnd))
        if kind == "activated":
            self._state.pop(key, None)
            return False
        if kind not in ("flash", "redraw"):
            return False

        st = self._state.get(key)
        if st is None:
            trig = kind == "flash"
            self._state[key] = {
                "last_ts": now,
                "last_kind": kind,
                "last_trig": now if trig else -1e9,
                "had_flash": trig,
                "pending": None,
                "gap_redraw": now if kind == "redraw" else None,
                "echo_dt1": None,
                "ticks_since_trig": 1 if trig else 0,
                "burst_single_clean": trig,
                "prev_alt_dt": None,
                "streak_dt": None,
                "streak_count": 0,
            }
            return trig

        dt = max(0.0, now - st["last_ts"])
        last_kind = st["last_kind"]
        cad = self._cadence.get(app)

        early_cut = max(FALLBACK_EARLY_CUT_S, cad - 0.065) if cad is not None else FALLBACK_EARLY_CUT_S
        ff_fast = min(0.25, early_cut)
        confirm_max = (cad + 0.14) if cad is not None else FALLBACK_CONFIRM_MAX_S
        # Any gap > cadence + 0.14s (>= 0.40s) exceeds one normal half-cycle -> inter-burst gap.
        eff_gap = min(self.burst_gap_s, max(0.40, cad + 0.14)) if cad is not None else self.burst_gap_s

        is_gap = dt >= eff_gap
        if is_gap:
            if st["burst_single_clean"] and 5 <= st["ticks_since_trig"] <= 9:
                prev_len = self._finite_burst_len.get(app, 0)
                self._finite_burst_len[app] = max(prev_len, st["ticks_since_trig"])
            st["pending"] = None
            st["echo_dt1"] = None
            st["ticks_since_trig"] = 0
            st["burst_single_clean"] = False

        triggered = False
        trig_anchor = now
        pending = st["pending"]
        gap_redraw = st["gap_redraw"]
        echo_dt1 = st["echo_dt1"]
        consumed_echo = False

        # Consume ONLY the single companion echo tick dt2 completing dt1 + dt2 ~= cadence
        # after an immediate dt1 split trigger (so rapid next messages are never swallowed).
        if echo_dt1 is not None:
            st["echo_dt1"] = None
            if kind != last_kind and not is_gap and dt < early_cut:
                pair_sum = echo_dt1 + dt
                if cad is not None:
                    if abs(pair_sum - cad) <= 0.095:
                        consumed_echo = True
                elif 0.24 <= pair_sum <= 0.65:
                    consumed_echo = True

        # 0) Confirm a fresh burst that opened with REDRAW after a quiet gap (e.g. WXWork).
        if not consumed_echo and gap_redraw is not None:
            if kind == "flash" and 0.0 <= (now - gap_redraw) <= max(0.85, confirm_max + 0.15):
                triggered = True
                trig_anchor = gap_redraw
                st["burst_single_clean"] = True
                st["ticks_since_trig"] = 1
            gap_redraw = None

        # 1) Confirm a deferred R->F or medium F->F reset ONLY when a subsequent REDRAW
        #    proves a new cycle is running (burst-end signatures never emit a following REDRAW).
        if not consumed_echo and not triggered and pending is not None:
            confirm_dt = now - pending
            if kind == "redraw" and 0.0 <= confirm_dt <= confirm_max:
                triggered = True
                trig_anchor = pending
            pending = None

        if not consumed_echo and not triggered:
            # 2) Fresh burst after quiet inter-burst gap.
            if is_gap:
                if kind == "flash":
                    if dt >= self.burst_gap_s:
                        triggered = True
                        trig_anchor = now
                        st["burst_single_clean"] = True
                    else:
                        # Short inter-burst gap (e.g. WeChat 0.44s F->F): confirm via next redraw.
                        pending = now
                else:
                    gap_redraw = now
            # 3) Mid-burst cadence reset (only while inside an active flash burst).
            elif st["had_flash"] and (now - st["last_trig"]) >= MIN_BOUNCE_GUARD_S:
                if kind == "flash" and last_kind == "flash":
                    if dt < ff_fast:
                        triggered = True
                        trig_anchor = now
                    elif dt < confirm_max:
                        pending = now
                elif kind == "redraw" and last_kind == "flash" and dt < early_cut:
                    triggered = True
                    trig_anchor = now
                    st["echo_dt1"] = dt
                elif kind == "redraw" and last_kind == "redraw" and dt < min(0.45, early_cut + 0.10):
                    triggered = True
                    trig_anchor = now
                elif kind == "flash" and last_kind == "redraw" and dt < early_cut:
                    pending = now

        # 4) Finite-burst cycle-count overflow safety net (catches exact-in-phase coalesced msgs).
        if not triggered:
            st["ticks_since_trig"] += 1
            fbl = self._finite_burst_len.get(app)
            if (
                st["had_flash"]
                and fbl is not None
                and st["ticks_since_trig"] > fbl
                and (now - st["last_trig"]) >= max(1.0, 2.0 * (cad or 0.4))
            ):
                triggered = True
                trig_anchor = now

        # Learn per-app natural half-cycle cadence ONLY from undisturbed steady alternating ticks
        # (never from split triggers, consumed echoes, or deferred pending candidates).
        if (
            not triggered
            and not consumed_echo
            and pending is None
            and gap_redraw is None
            and (st["had_flash"] or kind == "flash")
            and kind != last_kind
            and 0.25 <= dt <= 0.65
        ):
            if cad is None:
                if st["prev_alt_dt"] is not None and abs(dt - st["prev_alt_dt"]) <= 0.04:
                    cad = 0.5 * (dt + st["prev_alt_dt"])
                    self._cadence[app] = cad
                elif st["ticks_since_trig"] == 2 and 0.46 <= dt <= 0.65:
                    # Immediate cold-start bootstrap for slower-cadence apps (e.g. WXWork 0.53s).
                    cad = dt
                    self._cadence[app] = cad
                st["prev_alt_dt"] = dt
            else:
                if abs(dt - cad) <= 0.035:
                    cad = 0.85 * cad + 0.15 * dt
                    self._cadence[app] = cad
                    st["streak_count"] = 0
                    st["streak_dt"] = None
                else:
                    if st["streak_dt"] is not None and abs(dt - st["streak_dt"]) <= 0.035:
                        st["streak_count"] += 1
                        st["streak_dt"] = 0.5 * (st["streak_dt"] + dt)
                        if st["streak_count"] >= 4:
                            cad = st["streak_dt"]
                            self._cadence[app] = cad
                            st["streak_count"] = 0
                            st["streak_dt"] = None
                    else:
                        st["streak_dt"] = dt
                        st["streak_count"] = 1
        else:
            st["streak_count"] = 0
            st["streak_dt"] = None
            st["prev_alt_dt"] = None

        if kind == "flash":
            st["had_flash"] = True

        if triggered:
            if not is_gap and st["ticks_since_trig"] > 1:
                st["burst_single_clean"] = False
            st["ticks_since_trig"] = 2 if (trig_anchor < now and st["burst_single_clean"]) else 1
            st["last_trig"] = trig_anchor
            pending = None

        st["last_ts"] = now
        st["last_kind"] = kind
        st["pending"] = pending
        st["gap_redraw"] = gap_redraw
        return triggered

    def clear_app(self, app: str) -> None:
        stale = [k for k in self._state if k[0] == app]
        for k in stale:
            self._state.pop(k, None)
        self._cadence.pop(app, None)
        self._finite_burst_len.pop(app, None)

    def reset(self) -> None:
        self._state.clear()
        self._cadence.clear()
        self._finite_burst_len.clear()


class CrossSignalDeduplicator:
    """1-to-1 FIFO consumed pairing between 'audio' and 'flash' triggers per app.

    When an app has both notification sound and taskbar flash enabled, the same
    message emits both signals within ~30-550ms. Each fired trigger appends a
    single-use pairing token valid for `pair_window_s` (0.95s) into that
    source's FIFO queue. When the companion signal arrives within the window it
    pops one token and is suppressed; using a small FIFO queue prevents
    in-flight reordering between rapid audio peaks and deferred flash confirms
    from causing double-popups while still allowing rapid consecutive messages.
    """

    def __init__(self, *, pair_window_s: float = CROSS_SIGNAL_PAIR_WINDOW_S):
        self.pair_window_s = float(pair_window_s)
        # app -> {"audio": deque[expires_at], "flash": deque[expires_at]}
        self._pending: dict[str, dict[str, collections.deque[float]]] = {}

    @staticmethod
    def _prune(q: collections.deque[float], now: float) -> None:
        while q and q[0] < now:
            q.popleft()

    def should_suppress(self, app: str, source: str, now: float) -> bool:
        other = "flash" if source == "audio" else ("audio" if source == "flash" else None)
        if other is None:
            return False
        buckets = self._pending.get(app)
        if not buckets:
            return False
        q = buckets[other]
        self._prune(q, now)
        if q:
            q.popleft()
            return True
        return False

    def record_fired(self, app: str, source: str, now: float) -> None:
        if source not in ("audio", "flash"):
            return
        buckets = self._pending.get(app)
        if buckets is None:
            buckets = {
                "audio": collections.deque(maxlen=8),
                "flash": collections.deque(maxlen=8),
            }
            self._pending[app] = buckets
        q = buckets[source]
        self._prune(q, now)
        q.append(now + self.pair_window_s)

    def clear_app(self, app: str) -> None:
        self._pending.pop(app, None)

    def reset(self) -> None:
        self._pending.clear()


class WindowFlashListener:
    """Background Win32 RegisterShellHookWindow listener pushing events to a deque."""

    def __init__(self, wake_event: threading.Event | None = None):
        self._wake_event = wake_event
        self._queue: collections.deque[tuple[str, int, str, float]] = collections.deque(maxlen=256)
        self._q_lock = threading.Lock()
        self._ready = threading.Event()
        self._stop_req = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._available: bool = False
        self._pid_cache: dict[int, tuple[float, str]] = {}
        self._wndproc_ref = None

    @property
    def available(self) -> bool:
        return self._available

    def start(self) -> bool:
        if sys.platform != "win32":
            self._available = False
            return False
        if self._thread is not None and self._thread.is_alive():
            return self._available
        self._stop_req.clear()
        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run, name="window-flash-hook", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=2.0)
        return self._available

    def stop(self) -> None:
        self._stop_req.set()
        if sys.platform == "win32" and self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.0)
        self._thread = None
        self._thread_id = 0
        self._available = False

    def drain(self) -> list[tuple[str, int, str, float]]:
        with self._q_lock:
            if not self._queue:
                return []
            items = list(self._queue)
            self._queue.clear()
            return items

    def _resolve_proc_name(self, pid: int, now: float) -> str:
        cached = self._pid_cache.get(pid)
        if cached is not None and (now - cached[0]) < 15.0:
            return cached[1]
        name = ""
        try:
            import psutil
            name = (psutil.Process(pid).name() or "").casefold()
        except Exception:
            name = ""
        if len(self._pid_cache) > 256:
            self._pid_cache.clear()
        self._pid_cache[pid] = (now, name)
        return name

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        LRESULT = ctypes.c_ssize_t
        WPARAM = ctypes.c_size_t
        LPARAM = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, WPARAM, LPARAM)

        user32.DefWindowProcW.restype = LRESULT
        user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
        user32.CreateWindowExW.restype = wt.HWND
        user32.CreateWindowExW.argtypes = [
            wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
        ]
        user32.DestroyWindow.argtypes = [wt.HWND]
        user32.DestroyWindow.restype = wt.BOOL
        user32.UnregisterClassW.argtypes = [wt.LPCWSTR, wt.HINSTANCE]
        user32.UnregisterClassW.restype = wt.BOOL
        user32.RegisterShellHookWindow.argtypes = [wt.HWND]
        user32.RegisterShellHookWindow.restype = wt.BOOL
        user32.DeregisterShellHookWindow.argtypes = [wt.HWND]
        user32.DeregisterShellHookWindow.restype = wt.BOOL
        user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        user32.GetWindowThreadProcessId.restype = wt.DWORD
        user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
        user32.GetMessageW.restype = wt.BOOL
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
        user32.TranslateMessage.restype = wt.BOOL
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
        user32.DispatchMessageW.restype = LRESULT
        user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, WPARAM, LPARAM]
        user32.PostThreadMessageW.restype = wt.BOOL
        kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wt.HMODULE

        self._thread_id = int(kernel32.GetCurrentThreadId())
        shell_msg = int(user32.RegisterWindowMessageW("SHELLHOOK"))
        hinst = kernel32.GetModuleHandleW(None)
        hwnd = None
        hooked = False
        cls_name = f"KnockFlashHook_{os.getpid()}_{self._thread_id}"

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
                ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON),
            ]

        def wndproc(h, msg, wparam, lparam):
            try:
                if msg == shell_msg:
                    code = int(wparam)
                    if code == HSHELL_FLASH:
                        kind = "flash"
                    elif code == HSHELL_REDRAW:
                        kind = "redraw"
                    elif code in (HSHELL_WINDOWACTIVATED, HSHELL_RUDEAPPACTIVATED):
                        kind = "activated"
                    else:
                        return 0
                    target_hwnd = int(lparam)
                    if not target_hwnd:
                        return 0
                    pid = wt.DWORD()
                    user32.GetWindowThreadProcessId(wt.HWND(target_hwnd), ctypes.byref(pid))
                    if not pid.value:
                        return 0
                    now = time.monotonic()
                    pname = self._resolve_proc_name(int(pid.value), now)
                    if pname:
                        with self._q_lock:
                            self._queue.append((pname, target_hwnd, kind, now))
                        if self._wake_event is not None and kind in ("flash", "redraw"):
                            self._wake_event.set()
                    return 0
            except Exception:
                pass
            return user32.DefWindowProcW(h, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(wndproc)
        try:
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = self._wndproc_ref
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassExW(ctypes.byref(wc))

            hwnd = user32.CreateWindowExW(
                0, cls_name, "KnockFlashHook", 0,
                0, 0, 0, 0, None, None, hinst, None,
            )
            if hwnd and shell_msg:
                hooked = bool(user32.RegisterShellHookWindow(hwnd))
            self._available = hooked
            self._ready.set()
            if not hooked:
                return

            msg = wt.MSG()
            while not self._stop_req.is_set() and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            self._available = False
            self._ready.set()
        finally:
            if hooked and hwnd:
                try:
                    user32.DeregisterShellHookWindow(hwnd)
                except Exception:
                    pass
            if hwnd:
                try:
                    user32.DestroyWindow(hwnd)
                except Exception:
                    pass
            try:
                user32.UnregisterClassW(cls_name, hinst)
            except Exception:
                pass
            self._available = False
            self._wndproc_ref = None
