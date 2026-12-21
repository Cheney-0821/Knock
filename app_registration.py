"""Resolve user-selected Windows executables and shortcuts for audio-session monitoring.

Only the process *name* is used by the current audio monitor. A shortcut's target
may be a launcher; its target path is not a guarantee of the audio-session owner.
No code in this module executes the selected file.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os
import re

from core_settings import KNOWN_EXE

_NAME_TO_PROCESS = {name.casefold(): exe for name, exe in KNOWN_EXE.items()}
_PROCESS_TO_NAME = {exe.casefold(): name for name, exe in KNOWN_EXE.items()}
_PROCESS_TO_EN_NAME = {
    "weixin.exe": "WeChat",
    "wxwork.exe": "WeCom",
    "dingtalk.exe": "DingTalk",
    "dingtalklauncher.exe": "DingTalk",
    "dingtalklite.exe": "DingTalk",
    "feishu.exe": "Feishu",
    "aliim.exe": "AliWangWang",
}
_SYSTEM_EXCLUDED_PROCESSES = {
    "explorer.exe", "searchhost.exe", "searchapp.exe", "shellexperiencehost.exe",
    "startmenuexperiencehost.exe", "applicationframehost.exe", "systemsettings.exe",
    "textinputhost.exe", "lockapp.exe", "dwm.exe", "svchost.exe", "csrss.exe",
    "winlogon.exe", "taskhostw.exe", "sihost.exe", "ctfmon.exe", "runtimebroker.exe",
    "shellhost.exe", "widgets.exe", "widgetservice.exe", "smartscreen.exe",
    "securityhealthsystray.exe", "msedgewebview2.exe", "webviewhost.exe",
    "knock.exe", "knock.ui.exe", "msgnotifier.ui0.exe",
    "python.exe", "pythonw.exe", "conhost.exe",
}
_LAUNCHER_NAMES = {"update.exe", "launcher.exe", "launch.exe", "explorer.exe",
                   "cmd.exe", "powershell.exe", "rundll32.exe", "steam.exe",
                   "dingtalklauncher.exe"}
_LAUNCHER_PROCESS_HINTS = {
    "dingtalklauncher.exe": "DingTalk.exe",
}
_INVALID_EXE = re.compile(r"[\\/:*?\"<>|\x00-\x1f]")


@dataclass(frozen=True)
class AppCandidate:
    display_name: str
    process_name: str
    executable_path: str
    source_path: str
    icon_location: str = ""
    resolution: str = "direct"  # direct | known_launcher (must be verified by user)


def validate_process_name(name: str) -> str:
    """Bare filename only; never accept executable paths in a monitoring rule."""
    if not isinstance(name, str):
        raise ValueError("invalid_process_name")
    name = name.strip()
    if (not name or len(name) > 128 or not name.lower().endswith('.exe')
            or name in {'.exe', '..exe'} or _INVALID_EXE.search(name)):
        raise ValueError("invalid_process_name")
    return name


def _read_shortcut(path: str) -> tuple[str, str]:
    """Use Windows' shortcut COM contract rather than scanning binary bytes."""
    co_init = False
    try:
        import pythoncom
        pythoncom.CoInitialize()
        co_init = True
    except Exception:
        pass
    try:
        import win32com.client
        shell = win32com.client.Dispatch('WScript.Shell')
        link = shell.CreateShortcut(path)
        target = str(link.TargetPath or '')
        icon = str(link.IconLocation or '')
        del link
        del shell
        return target, icon
    except Exception as exc:
        raise ValueError('shortcut_not_resolved') from exc
    finally:
        if co_init:
            try:
                import pythoncom
                pythoncom.CoUninitialize()
            except Exception:
                pass


def resolve_app_file(path: str, *, read_shortcut=None, exists=os.path.isfile) -> AppCandidate:
    if not isinstance(path, str) or len(path) > 32767:
        raise ValueError('invalid_application_file')
    selected = os.path.abspath(path)
    suffix = Path(selected).suffix.lower()
    if suffix not in ('.lnk', '.exe') or not exists(selected):
        raise ValueError('select_shortcut_or_exe')
    shortcut_name = Path(selected).stem
    icon_location = ''
    target = selected
    if suffix == '.lnk':
        reader = read_shortcut or _read_shortcut
        target, icon_location = reader(selected)
        target = os.path.expandvars(target)
        # Shell AppsFolder / Store shortcuts have no filesystem EXE target:
        # do not pretend that explorer.exe is the actual audio process.
        if not target or Path(target).suffix.lower() != '.exe' or not exists(target):
            raise ValueError('shortcut_requires_process_selection')
    process = validate_process_name(Path(target).name)
    resolution = 'direct'
    name = _PROCESS_TO_NAME.get(process.casefold(), shortcut_name if suffix == '.lnk' else Path(target).stem)
    if process.casefold() in _LAUNCHER_NAMES:
        # A small, explicit hint table is less error-prone than guessing from paths.
        hint = _LAUNCHER_PROCESS_HINTS.get(process.casefold()) or _NAME_TO_PROCESS.get(shortcut_name.casefold())
        if not hint:
            raise ValueError('shortcut_requires_process_selection')
        process = hint
        name = _PROCESS_TO_NAME.get(process.casefold(), shortcut_name)
        resolution = 'known_launcher'
    return AppCandidate(name, process, os.path.abspath(target), selected,
                        icon_location, resolution)


def _visible_window_pids() -> set[int]:
    """Return PIDs owning at least one visible top-level window (never reads window titles)."""
    pids: set[int] = set()
    if os.name != "nt":
        return pids
    try:
        import win32gui
        import win32process

        def _enum_cb(hwnd, _):
            try:
                if win32gui.IsWindowVisible(hwnd):
                    _, pid = win32process.GetWindowThreadProcessId(hwnd)
                    if pid:
                        pids.add(int(pid))
            except Exception:
                pass
            return True

        win32gui.EnumWindows(_enum_cb, None)
    except Exception:
        pass
    return pids


def _audio_session_process_names() -> set[str]:
    """Return lowercase process names that currently have a WASAPI audio session."""
    names: set[str] = set()
    if os.name != "nt":
        return names
    co_init = False
    try:
        import comtypes
        from pycaw.pycaw import AudioUtilities
        try:
            comtypes.CoInitialize()
            co_init = True
        except Exception:
            pass
        for session in AudioUtilities.GetAllSessions():
            try:
                proc = getattr(session, "Process", None)
                if proc is not None:
                    pname = proc.name()
                    if pname:
                        names.add(pname.casefold())
            except Exception:
                continue
    except Exception:
        pass
    finally:
        if co_init:
            try:
                import comtypes
                comtypes.CoUninitialize()
            except Exception:
                pass
    return names


def list_running_desktop_apps(
    *,
    monitored_processes: set[str] | None = None,
    extra_audio_processes: set[str] | None = None,
    language: str = "zh-CN",
    process_iter=None,
    visible_pids: set[int] | None = None,
    audio_processes: set[str] | None = None,
) -> list[dict[str, object]]:
    """Enumerate running desktop/audio apps without reading window titles.

    Prioritizes processes with active WASAPI audio sessions, then known chat
    apps, then alphabetical display name.
    """
    from core_settings import get_equivalent_process_names

    monitored_norm: set[str] = set()
    for p in (monitored_processes or set()):
        if isinstance(p, str) and p.strip():
            monitored_norm.update(get_equivalent_process_names(p.strip()))

    audio_norm = set(audio_processes) if audio_processes is not None else _audio_session_process_names()
    if extra_audio_processes:
        audio_norm.update(p.casefold() for p in extra_audio_processes if isinstance(p, str))

    vis_pids = visible_pids if visible_pids is not None else _visible_window_pids()

    if process_iter is None:
        import psutil
        procs = psutil.process_iter(["pid", "name", "exe"])
    else:
        procs = process_iter()

    is_english = isinstance(language, str) and language.lower().startswith("en")
    by_proc: dict[str, dict[str, object]] = {}

    for proc in procs:
        try:
            info = proc.info if hasattr(proc, "info") else proc
            raw_name = info.get("name")
            if not isinstance(raw_name, str) or not raw_name.lower().endswith(".exe"):
                continue
            low = raw_name.casefold()
            if low in _SYSTEM_EXCLUDED_PROCESSES:
                continue
            pid = info.get("pid")
            has_audio = low in audio_norm
            has_window = isinstance(pid, int) and pid in vis_pids
            if not (has_audio or has_window):
                continue

            exe_path = info.get("exe") or ""
            if not isinstance(exe_path, str):
                exe_path = ""
            # Skip Windows system directory helpers unless they have an audio session.
            if exe_path and not has_audio:
                norm_exe = exe_path.casefold()
                if "\\windows\\system32\\" in norm_exe or "\\windows\\systemapps\\" in norm_exe:
                    continue

            existing = by_proc.get(low)
            if existing is not None:
                if has_audio:
                    existing["has_audio_session"] = True
                if not existing["executable_path"] and exe_path:
                    existing["executable_path"] = exe_path
                continue

            if is_english and low in _PROCESS_TO_EN_NAME:
                display = _PROCESS_TO_EN_NAME[low]
            else:
                display = _PROCESS_TO_NAME.get(low, Path(raw_name).stem)

            eq = get_equivalent_process_names(low)
            by_proc[low] = {
                "display_name": display,
                "process_name": raw_name,
                "executable_path": exe_path if exe_path and os.path.isfile(exe_path) else "",
                "has_audio_session": has_audio,
                "already_monitored": bool(eq & monitored_norm),
            }
        except Exception:
            continue

    items = list(by_proc.values())
    items.sort(
        key=lambda item: (
            not bool(item["has_audio_session"]),
            str(item["process_name"]).casefold() not in _PROCESS_TO_NAME,
            str(item["display_name"]).casefold(),
        )
    )
    return items
