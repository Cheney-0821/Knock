# -*- coding: utf-8 -*-
"""Knock — 单实例启动入口。

UI-2B1: HeadlessCore is the default. Use --legacy-tk only for rollback.
The prior --winui-preview flag remains an accepted headless-mode alias.
"""
from __future__ import annotations

import sys

_SINGLE_INSTANCE_MUTEX = None
_SHOW_REQUEST_EVENT = None
_INSTALL_SHUTDOWN_EVENT = None
_SHOW_EVENT_PREEXISTED = False
_SHOW_EVENT_NAME = r"Local\Knock_ShowSettings"
_INSTALL_SHUTDOWN_EVENT_NAME = r"Local\Knock_InstallShutdown"
_MUTEX_NAME = r"Local\Knock_SingleInstance"


def _args():
    return {arg.lower() for arg in sys.argv[1:]}


def _legacy_requested():
    return "--legacy-tk" in _args()


def _is_tray_like_startup():
    args = _args()
    return "--tray" in args or "--minimized" in args


def _acquire_single_instance():
    """Acquire the owner mutex; publish the headless wake event *before* it.

    Creating the named event first closes the short second-launch race that
    existed while the prior owner held the mutex but had not created its event.
    Only a headless process publishes this event. The legacy Tk owner does not.
    """
    global _SINGLE_INSTANCE_MUTEX, _SHOW_REQUEST_EVENT, _SHOW_EVENT_PREEXISTED, _INSTALL_SHUTDOWN_EVENT
    try:
        import win32api
        import win32event
        import winerror
        if not _legacy_requested():
            _SHOW_REQUEST_EVENT = win32event.CreateEvent(
                None, False, False, _SHOW_EVENT_NAME)
            # Read immediately: following Win32 operations overwrite LastError.
            _SHOW_EVENT_PREEXISTED = (
                win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS)
            # External Inno Setup signal for graceful manual over-installs.
            _INSTALL_SHUTDOWN_EVENT = win32event.CreateEvent(
                None, False, False, _INSTALL_SHUTDOWN_EVENT_NAME)
        _SINGLE_INSTANCE_MUTEX = win32event.CreateMutex(None, False, _MUTEX_NAME)
        already_exists = win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS
        return not already_exists
    except Exception:
        # Keep the previous product's tolerance of missing/broken Win32 APIs.
        # An integration test must still verify one real instance on Windows.
        return True


def _request_existing_winui():
    """Signal an existing headless owner, never creating a Tk window.

    Return whether a known *pre-existing* activation event was signalled. A
    second default-mode process may have created a new named event while the
    only running owner is in --legacy-tk mode; that event has no listener.
    """
    if _is_tray_like_startup():
        return True
    if _SHOW_REQUEST_EVENT is not None and not _SHOW_EVENT_PREEXISTED:
        return False
    try:
        import win32api
        import win32event
        handle = win32event.OpenEvent(0x0002, False, _SHOW_EVENT_NAME)
        try:
            win32event.SetEvent(handle)
        finally:
            win32api.CloseHandle(handle)
        return True
    except Exception:
        return False


def _notify_already_running():
    """Native Windows message for legacy owners; no Tk import in default mode."""
    if _is_tray_like_startup():
        return
    try:
        import ctypes
        from i18n import t
        ctypes.windll.user32.MessageBoxW(
            None,
            t("dialog.already_running_body"),
            "Knock",
            0x40,
        )
    except Exception:
        pass


def _enable_dpi_awareness():
    """Opt into Per-Monitor V2 DPI awareness before creating any Win32 window or tray menu."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = ctypes.c_int
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return True
    except Exception:
        pass
    try:
        import ctypes
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        # PROCESS_PER_MONITOR_DPI_AWARE = 2
        if shcore.SetProcessDpiAwareness(2) == 0:
            return True
    except Exception:
        pass
    return False


def run_application():
    _enable_dpi_awareness()
    args = _args()
    if "--legacy-tk" in args and "--winui-preview" in args:
        print("Cannot combine --legacy-tk and --winui-preview", file=sys.stderr)
        return 2

    if not _acquire_single_instance():
        if not _is_tray_like_startup() and not _request_existing_winui():
            _notify_already_running()
        return 0

    start_minimized = _is_tray_like_startup()
    if _legacy_requested():
        import settings_app
        app = settings_app.SettingsApp(start_minimized=start_minimized)
        app.run()
    else:
        from headless_core import HeadlessCore
        HeadlessCore(
            launch_initial=not start_minimized,
            show_request_event=_SHOW_REQUEST_EVENT,
            install_shutdown_event=_INSTALL_SHUTDOWN_EVENT,
        ).run()
    return 0


if __name__ == "__main__":
    sys.exit(run_application())
