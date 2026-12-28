"""UI-2A headless Python runtime for --winui-preview.

No Tk root, Tk mainloop, or hidden settings window is created here.
Legacy mode is still owned by SettingsApp in main.py.
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import random
from pathlib import Path

import pystray
from PIL import Image, ImageDraw

from app_log import AppLog
from version import APP_VERSION
from core_settings import _BASE, _DATA_DIR, ensure_default_icons, load_settings, save
from i18n import normalize_preference, set_language_preference, t
from monitor_core import MonitorCoreMixin
from ui_bridge import UiBridge
from ui_bridge_adapter import SettingsBridgeAdapter
from update_check_service import UpdateCheckService
from update_delivery_service import UpdateDeliveryService
from update_handoff import launch_update_handoff
from background_update import initial_delay, next_delay
from network_cost import allows_background_download
from feedback_history import FeedbackStatusService


class HeadlessCore(MonitorCoreMixin):
    def __init__(self, *, launch_initial: bool = True, show_request_event=None,
                 install_shutdown_event=None):
        self.cfg = load_settings()
        set_language_preference(self.cfg.get("language", "auto"))
        ensure_default_icons(self.cfg)
        self._app_log = AppLog(_DATA_DIR)
        self._app_log.record("app_started", version=APP_VERSION,
                             frozen=bool(getattr(sys, "frozen", False)),
                             executable=sys.executable, data_dir=_DATA_DIR,
                             host="headless")
        self._app_log_throttle = {}
        self._monitor_generation = 0
        self.monitoring = False
        self.tray = None
        self._ui_proc = None
        self._stop_event = threading.Event()
        self._commands = queue.SimpleQueue()
        self._launch_initial = bool(launch_initial)
        self._show_request_event = show_request_event
        self._install_shutdown_event = install_shutdown_event
        self._update_checker = UpdateCheckService(
            _DATA_DIR, on_completed=self._background_check_completed)
        self._update_downloader = UpdateDeliveryService(
            _DATA_DIR, on_ready=self._download_ready)
        self._feedback_service = FeedbackStatusService(
            _DATA_DIR,
            current_version=APP_VERSION,
            on_newly_resolved=self._on_feedback_resolved,
        )
        self._was_upgraded = self._update_checker.was_upgraded
        self._launch_initial = self._launch_initial or self._was_upgraded
        update_meta = self._update_checker.store.load()
        self._next_background_check = time.monotonic() + initial_delay(
            update_meta.get('last_check_at'),
            available=update_meta.get('last_check_result') == 'update_available',
            failed=update_meta.get('last_check_result') in ('check_failed', 'checking'))
        self._next_update_result_due = None
        self._ready_notification_version = None
        self._ui_adapter = SettingsBridgeAdapter(self, save)
        # No Tk .after() registration. Only run() pumps RPC on its owner thread.
        self._ui_bridge = UiBridge(None, self._ui_adapter.handle)

    def set_auto_download_updates(self, enabled: bool):
        self.cfg['auto_download_updates'] = enabled
        save(self.cfg)
        if enabled and self._update_checker.snapshot().get('last_check_result') == 'update_available':
            # Avoid a fresh worker when user toggles the option while an
            # installer is already cached, downloading or installing.
            self._commands.put('auto_download_after_toggle')

    def _background_check_completed(self, result, release):
        self._next_update_result_due = next_delay(
            failed=result == 'check_failed', jitter_seconds=random.uniform(0, 900))
        try:
            self._feedback_service.start_refresh()
        except Exception:
            pass
        if result != 'check_failed':
            self._update_downloader.align_checked_release(
                release if result == 'update_available' else None)
        if result != 'update_available' or release is None:
            return
        if not self.cfg.get('auto_download_updates', True):
            return
        if not getattr(sys, 'frozen', False):
            return
        if not allows_background_download():
            self._update_checker.store.append_log('auto_download_deferred_metered_or_unknown')
            return
        if self._update_downloader.start_background_download(release):
            self._update_checker.store.append_log('auto_download_started', version=release.version)

    def _download_ready(self, release):
        self._commands.put(('update_ready_notification', release.version))

    def _on_feedback_resolved(self, resolved_items):
        if resolved_items:
            self._commands.put(('feedback_resolved_notification', list(resolved_items)))

    def _notify_feedback_resolved(self, resolved_items):
        # If the What's New dialog is already queued for this version, show the
        # resolution highlight inside that dialog instead of popping twice.
        if self._update_checker.store.pending_whats_new_version(APP_VERSION) == APP_VERSION:
            return
        ids = [item.get('feedback_id') for item in resolved_items if item.get('feedback_id')]
        if not ids:
            return
        self._feedback_service.mark_resolved_notified(ids)
        try:
            import popup
            from popup_glass import DEFAULT_BLUR_OPACITY
            s = dict(self.cfg)
            icon_path = None
            for cand in (os.path.join(_BASE, 'app.ico'), os.path.join(_BASE, 'assets', 'app.ico')):
                if os.path.isfile(cand):
                    icon_path = cand
                    break
            body = t('popup.feedback_fixed_fmt', APP_VERSION)
            popup.show_popup(
                'Knock',
                body,
                position=s.get('position', '右上'),
                duration=8,
                sound=False,
                style=s.get('banner_style', 'auto'),
                rounded=s.get('banner_rounded', True),
                icon_char='K',
                icon_path=icon_path,
                icon_color='#0067C0',
                proc_name=None,
                popup_scale=s.get('popup_scale', 1.0),
                custom_anchor=s.get('custom_anchor'),
                stack_mode=s.get('stack_mode', 'list'),
                enter_animation=s.get('enter_animation', 'pop'),
                slide_direction=s.get('slide_direction', 'auto'),
                template=s.get('popup_template', 'macos'),
                translucent=s.get('popup_translucent', True),
                blur_opacity=s.get('popup_blur_opacity', DEFAULT_BLUR_OPACITY),
            )
        except Exception:
            pass

    def set_language(self, preference: str):
        pref = normalize_preference(preference)
        self.cfg['language'] = pref
        save(self.cfg)
        set_language_preference(pref)
        self._refresh_tray_menu()

    def _build_tray_menu(self):
        return pystray.Menu(
            pystray.MenuItem(t("tray.show_window"), self._show_win, default=True),
            pystray.MenuItem(t("tray.quit"), self._quit_app),
        )

    def _refresh_tray_menu(self):
        if not self.tray:
            return
        try:
            self.tray.menu = self._build_tray_menu()
            self.tray.update_menu()
        except Exception:
            pass

    def _notify_update_ready(self, version):
        if self._ready_notification_version == version:
            return
        self._ready_notification_version = version
        try:
            if self.tray:
                self.tray.notify(t("tray.update_ready_body_fmt", version),
                                 t("tray.update_ready_title"))
        except Exception as exc:
            self._app_log.record('update_ready_notice_failed', error_type=type(exc).__name__)


    def set_monitoring_from_ui(self, enabled: bool):
        self._set_monitoring_state(enabled)

    def _setup_tray(self):
        icon_path = os.path.join(_BASE, "app.ico")
        if not os.path.isfile(icon_path):
            icon_path = os.path.join(_BASE, "assets", "app.ico")
        if os.path.isfile(icon_path):
            img = Image.open(icon_path).convert("RGBA")
        else:
            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.rounded_rectangle([4, 4, 60, 60], radius=14, fill="#0066CC")
            draw.rectangle([26, 16, 38, 38], fill="white")
            draw.ellipse([24, 36, 40, 44], fill="white")
            draw.ellipse([28, 42, 36, 48], fill="white")
        menu = self._build_tray_menu()
        self.tray = pystray.Icon("Knock", img, "Knock", menu)
        threading.Thread(target=self.tray.run, daemon=True,
                         name="KnockTray").start()

    def _find_winui_exe(self):
        """Locate the WinUI frontend.

        Explicit KNOCK_WINUI_EXE (or legacy MSGNOTIFIER_WINUI_EXE) is
        authoritative, including an invalid path (avoid silently running a
        stale Debug binary). When frozen, look under the install root and
        PyInstaller's _internal folder.
        """
        env_exe = os.environ.get("KNOCK_WINUI_EXE")
        if env_exe is None:
            env_exe = os.environ.get("MSGNOTIFIER_WINUI_EXE")
        if env_exe is not None:
            candidate = Path(env_exe).expanduser()
            return str(candidate.resolve()) if candidate.is_file() else None

        if getattr(sys, "frozen", False):
            install_dir = Path(sys.executable).resolve().parent
            candidates = [
                install_dir / "ui_winui" / "Knock.UI" / "Knock.UI.exe",
                install_dir / "ui_winui" / "Knock.UI.exe",
                install_dir / "_internal" / "ui_winui" / "Knock.UI" / "Knock.UI.exe",
                install_dir / "_internal" / "ui_winui" / "Knock.UI.exe",
            ]
        else:
            project = Path(_BASE)
            winui = project / "ui_winui" / "Knock.UI"
            tfm = "net10.0-windows10.0.26100.0"
            candidates = [
                winui / "bin" / "x64" / "Debug" / tfm / "Knock.UI.exe",
                winui / "bin" / "x64" / "Release" / tfm / "Knock.UI.exe",
                winui / "bin" / "Debug" / tfm / "Knock.UI.exe",
                winui / "bin" / "Release" / tfm / "Knock.UI.exe",
            ]
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate.resolve())
        return None

    @staticmethod
    def _activate_winui_window(pid):
        import win32gui, win32process
        found = False
        def enum_cb(hwnd, _):
            nonlocal found
            if not win32gui.IsWindow(hwnd):
                return True
            try:
                _, window_pid = win32process.GetWindowThreadProcessId(hwnd)
                if window_pid == pid:
                    cls = win32gui.GetClassName(hwnd)
                    if ("WinUI" in cls or "DesktopChildSiteBridge" in cls or
                            cls == "WinUIDesktopWin32WindowClass"):
                        # Finding the HWND does not imply permission to focus it.
                        # Windows can deny SetForegroundWindow for background callers.
                        found = True
                        try:
                            win32gui.ShowWindow(hwnd, 9 if win32gui.IsIconic(hwnd) else 5)
                        except Exception:
                            pass
                        try:
                            win32gui.SetForegroundWindow(hwnd)
                        except Exception:
                            pass
                        return False
            except Exception:
                pass
            return True
        try:
            win32gui.EnumWindows(enum_cb, None)
        except Exception:
            pass
        return found

    @staticmethod
    def _warn_winui_unavailable():
        """Explain missing UI on an explicit open request without loading Tk."""
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None,
                t("dialog.winui_unavailable_body"),
                "Knock",
                0x30,
            )
        except Exception:
            pass

    def _launch_winui(self):
        if self._ui_proc is not None and self._ui_proc.poll() is None:
            if self._activate_winui_window(self._ui_proc.pid):
                return
            # Same process may not have created an HWND yet. Do not spawn another.
            return
        exe_path = self._find_winui_exe()
        if not exe_path:
            self._app_log.record("winui_exe_not_found")
            self._warn_winui_unavailable()
            return
        env = os.environ.copy()
        env["KNOCK_UI_API"] = self._ui_bridge.url
        env["KNOCK_UI_TOKEN"] = self._ui_bridge.token
        try:
            self._ui_proc = subprocess.Popen([exe_path], env=env)
        except Exception as exc:
            self._app_log.record("winui_launch_failed", error=str(exc))
            self._warn_winui_unavailable()

    def queue_update_install(self):
        """Called only on the RPC owner thread, after explicit WinUI consent."""
        if not getattr(sys, 'frozen', False):
            raise ValueError('installation_requires_installed_build')
        # Validate the cached installer before scheduling a handoff.
        path, release = self._update_downloader.verified_ready_installer()
        self._update_downloader.mark_installing()
        self._commands.put(('install_update', path, release.version))

    def _begin_update_handoff(self, path, release_version):
        """Start detached Windows helper, then exit Python and close WinUI."""
        try:
            log_path = Path(_DATA_DIR) / 'update_handoff.log'
            launch_update_handoff(
                owner_pid=os.getpid(), installer=Path(path),
                app_exe=Path(sys.executable), log_file=log_path,
                target_version=release_version)
            self._app_log.record('update_handoff_spawned', target=release_version)
            self._stop_event.set()
        except Exception as exc:
            self._app_log.record('update_handoff_failed',
                                 error_type=type(exc).__name__, error=str(exc))
            self._update_downloader.fail_install(str(exc))

    def _consume_install_shutdown(self):
        """Installer may request shutdown without Tk or an RPC credential.

        Only an event set by another local Windows process initiates this path.
        The normal run-loop finally block releases tray, IPC and WinUI.
        """
        if self._install_shutdown_event is None:
            return False
        try:
            import win32event
            if (win32event.WaitForSingleObject(self._install_shutdown_event, 0)
                    == win32event.WAIT_OBJECT_0):
                self._app_log.record('installer_shutdown_requested')
                self._stop_event.set()
                return True
        except Exception as exc:
            self._log_app_event_throttled(
                'installer_shutdown_poll_failed', cooldown=180,
                error_type=type(exc).__name__, error_message=str(exc))
        return False

    def _consume_show_request(self):
        """Poll the named Win32 auto-reset event from the owner thread only."""
        if self._show_request_event is None:
            return False
        try:
            import win32event
            return (win32event.WaitForSingleObject(self._show_request_event, 0)
                    == win32event.WAIT_OBJECT_0)
        except Exception as exc:
            self._log_app_event_throttled(
                "winui_wakeup_poll_failed", cooldown=180,
                error_type=type(exc).__name__, error_message=str(exc))
            return False

    def _show_win(self, *args):
        # pystray runs on another thread; only the owner thread starts UI children.
        self._commands.put("show")

    def _quit_app(self, *args):
        # The owner thread performs shutdown; do not destroy resources in tray thread.
        self._stop_event.set()

    def _shutdown(self):
        self.monitoring = False
        self._monitor_generation += 1
        self._update_downloader.cancel()
        if self._ui_proc and self._ui_proc.poll() is None:
            # Do not let the detached installer race with WinUI's DLL unload.
            # A bounded wait is necessary before our owner process exits.
            try:
                self._ui_proc.terminate()
                try:
                    self._ui_proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._app_log.record("winui_shutdown_timeout", pid=self._ui_proc.pid)
                    self._ui_proc.kill()
                    self._ui_proc.wait(timeout=3)
            except Exception as exc:
                self._app_log.record("winui_shutdown_failed", error=str(exc))
        try:
            self._ui_bridge.stop()
        except Exception:
            pass
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        try:
            import popup_layout_editor
            popup_layout_editor.get_layout_editor().close()
        except Exception:
            pass
        try:
            self._app_log.record("app_exiting", version=APP_VERSION)
        except Exception:
            pass

    def run(self):
        self._setup_tray()
        self._auto_start()
        self._sync_auto_start()
        if self._launch_initial:
            self._launch_winui()
        if self._was_upgraded:
            # The upgraded binary opens WinUI through _launch_initial above.
            # Do not show a separate OS success dialog over the new window.
            self._app_log.record('update_completed_after_version_change', version=APP_VERSION)
            try:
                self._feedback_service.start_refresh(force=True)
            except Exception:
                pass
        try:
            while not self._stop_event.wait(0.04):
                # Installer shutdown takes priority over UI activations and RPC writes.
                if self._consume_install_shutdown():
                    break
                # The existing owner loop is also the lightweight background
                # scheduler. Checks/downloads run in worker threads, not here.
                now = time.monotonic()
                if self._next_update_result_due is not None:
                    self._next_background_check = now + self._next_update_result_due
                    self._next_update_result_due = None
                if now >= self._next_background_check:
                    if self._update_checker.start_check():
                        self._next_background_check = now + 12 * 3600
                    else:
                        self._next_background_check = now + 60
                # No Tk: owner thread handles both pystray requests and RPC writes.
                if self._consume_show_request():
                    self._launch_winui()
                while True:
                    try:
                        command = self._commands.get_nowait()
                    except queue.Empty:
                        break
                    if command == "show":
                        self._launch_winui()
                    elif command == 'auto_download_after_toggle':
                        # Recheck safely; the checker callback controls download.
                        self._update_checker.start_check()
                    elif (isinstance(command, tuple) and len(command) == 2
                          and command[0] == 'update_ready_notification'):
                        self._notify_update_ready(command[1])
                    elif (isinstance(command, tuple) and len(command) == 2
                          and command[0] == 'feedback_resolved_notification'):
                        self._notify_feedback_resolved(command[1])
                    elif (isinstance(command, tuple) and len(command) == 3
                          and command[0] == 'install_update'):
                        self._begin_update_handoff(command[1], command[2])
                self._ui_bridge.pump_pending()
        except KeyboardInterrupt:
            pass
        finally:
            self._shutdown()
