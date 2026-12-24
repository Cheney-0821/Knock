"""Application paths and settings store shared by legacy Tk and headless core.

No imports of tkinter/settings_app; preserve v1.4.7 settings.json schema.
"""
from __future__ import annotations
import json
import os
import shutil
import threading
import sys as _sys
from pathlib import Path

KNOWN_EXE = {
    "微信": "Weixin.exe", "企业微信": "WXWork.exe", "钉钉": "DingTalk.exe",
    "QQ": "QQ.exe", "TIM": "TIM.exe", "飞书": "Feishu.exe",
    "Telegram": "Telegram.exe", "WhatsApp": "WhatsApp.exe",
    "Discord": "Discord.exe", "Slack": "Slack.exe",
    "Teams": "Teams.exe", "Skype": "Skype.exe", "千牛": "AliIM.exe",
}
EXE_TO_NAME = {v: k for k, v in KNOWN_EXE.items()}
EXE_TO_NAME["DingtalkLauncher.exe"] = "钉钉"
EXE_TO_NAME["DingTalkLite.exe"] = "钉钉"

# Process alias mapping: for applications where shortcuts or user registration point
# to a launcher or helper binary, while the runtime audio session and main windows
# belong to another executable name.
PROCESS_ALIASES: dict[str, tuple[str, ...]] = {
    "dingtalklauncher.exe": ("dingtalk.exe", "dingtalklite.exe"),
    "dingtalk.exe": ("dingtalklauncher.exe", "dingtalklite.exe"),
    "dingtalklite.exe": ("dingtalk.exe", "dingtalklauncher.exe"),
}


def get_equivalent_process_names(proc_name: str | None) -> set[str]:
    """Return all equivalent process names (casefolded) for audio, window, and status matching."""
    if not proc_name or not isinstance(proc_name, str):
        return set()
    base = proc_name.casefold()
    names = {base}
    aliases = PROCESS_ALIASES.get(base)
    if aliases:
        names.update(a.casefold() for a in aliases)
    return names


_APP_DATA_NAME = "Knock"
_LEGACY_APP_DATA_NAME = "消息通知助手"


def _rewrite_migrated_icon_path(icon_path: str, legacy_icons: Path, target_icons: Path) -> str:
    """Repoint cached avatars copied from the legacy AppData icons folder."""
    if not isinstance(icon_path, str) or not icon_path.strip():
        return icon_path
    try:
        src = Path(icon_path)
        norm_src = os.path.normcase(os.path.abspath(str(src)))
        norm_legacy = os.path.normcase(os.path.abspath(str(legacy_icons)))
        prefix = norm_legacy.rstrip("\\/") + os.sep
        if norm_src.startswith(prefix):
            rel = os.path.relpath(os.path.abspath(str(src)), os.path.abspath(str(legacy_icons)))
            migrated = target_icons / rel
            if migrated.is_file():
                return str(migrated)
    except Exception:
        pass
    return icon_path


def migrate_legacy_data_dir(legacy_dir: str | os.PathLike, target_dir: str | os.PathLike) -> bool:
    """Non-destructively migrate legacy %APPDATA%\\消息通知助手 settings/icons to Knock.

    Runs only when legacy_dir exists and target_dir does not yet contain
    settings.json. Legacy files are copied (never deleted) for safe rollback.
    """
    try:
        legacy = Path(legacy_dir)
        target = Path(target_dir)
        if not legacy.is_dir():
            return False
        if os.path.normcase(os.path.abspath(str(legacy))) == os.path.normcase(os.path.abspath(str(target))):
            return False
        target_settings = target / "settings.json"
        if target_settings.is_file():
            return False

        target.mkdir(parents=True, exist_ok=True)
        legacy_icons = legacy / "icons"
        target_icons = target / "icons"
        if legacy_icons.is_dir():
            target_icons.mkdir(parents=True, exist_ok=True)
            for item in legacy_icons.rglob("*"):
                if not item.is_file():
                    continue
                rel = item.relative_to(legacy_icons)
                dest = target_icons / rel
                if not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, dest)

        for filename in ("stats.json", "update_state.json"):
            src_file = legacy / filename
            dst_file = target / filename
            if src_file.is_file() and not dst_file.exists():
                shutil.copy2(src_file, dst_file)

        legacy_settings = legacy / "settings.json"
        if legacy_settings.is_file():
            try:
                data = json.loads(legacy_settings.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("icons"), dict):
                    data["icons"] = {
                        k: _rewrite_migrated_icon_path(v, legacy_icons, target_icons)
                        for k, v in data["icons"].items()
                    }
                tmp = target / f"settings_migrate_{os.getpid()}.tmp"
                tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp, target_settings)
            except Exception:
                shutil.copy2(legacy_settings, target_settings)
            return True
        return False
    except Exception:
        return False


if getattr(_sys, 'frozen', False):
    _EXE_DIR = os.path.dirname(_sys.executable)
    _BASE = os.path.join(_EXE_DIR, "_internal")
    if not os.path.isdir(_BASE):
        _BASE = _EXE_DIR
    # 运行时数据放 %APPDATA%，避免 Program Files 写入权限问题
    _DATA_DIR = os.path.join(os.environ["APPDATA"], _APP_DATA_NAME)
    _LEGACY_DATA_DIR = os.path.join(os.environ["APPDATA"], _LEGACY_APP_DATA_NAME)
    migrate_legacy_data_dir(_LEGACY_DATA_DIR, _DATA_DIR)
else:
    _BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    _dev_data = os.environ.get("KNOCK_DEV_DATA_DIR") or os.environ.get("MSGNOTIFIER_DEV_DATA_DIR")
    if _dev_data:
        _DATA_DIR = os.path.abspath(_dev_data)
        os.makedirs(_DATA_DIR, exist_ok=True)
    else:
        _DATA_DIR = _BASE
SETTINGS_FILE = os.path.join(_DATA_DIR, "settings.json")
ICONS_DIR = os.path.join(_DATA_DIR, "icons")
DEFAULT_ICONS_DIR = os.path.join(_BASE, "default_icons")
STATS_FILE = os.path.join(_DATA_DIR, "stats.json")

DEFAULTS = {
    "targets": {},
    "position": "右上", "duration": 5, "cooldown": 0.1,
    "popup_scale": 1.0,
    "custom_anchor": None,
    "stack_mode": "stack",
    "enter_animation": "slide",
    "slide_direction": "auto",
    "popup_template": "macos",
    "popup_translucent": True,
    "popup_blur_opacity": 50,
    "sound_enabled": False, "pin_until_click": False,
    "custom_message": "可能有新的消息！",
    "banner_style": "auto", "banner_rounded": True,
    "icons": {}, "icon_chars": {}, "icon_colors": {}, "app_paths": {},
    "dnd_enabled": False, "dnd_start": "09:00", "dnd_end": "18:00",
    "dnd_days": [0, 1, 2, 3, 4, 5, 6],
    "auto_start": True,
    "language": "auto",
}

def load_settings():
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                s = json.load(f)
            t = {}; [t.__setitem__(dn, v if v.endswith(".exe") else KNOWN_EXE.get(dn, v + ".exe"))
                     for dn, v in s.get("targets", {}).items()]; s["targets"] = t
            import copy
            [s.setdefault(k, copy.deepcopy(v)) for k, v in DEFAULTS.items()]
            return s
        except: pass
    import copy
    return copy.deepcopy(DEFAULTS)

def save(s):
    os.makedirs(_DATA_DIR, exist_ok=True)
    temp_path = os.path.join(_DATA_DIR, f"settings_{os.getpid()}_{threading.get_ident()}.tmp")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, SETTINGS_FILE)
    except Exception:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass
        raise


def ensure_default_icons(cfg):
    """Keep cached user avatars untouched; no third-party icons ship in v1.5.1.

    Historically this populated missing icons from packaged default_icons/. New
    installations use empty targets and resolve icons from locally selected apps.
    Existing icons mappings (including previously copied brand icons) remain.
    """
    return None
