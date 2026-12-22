"""Privacy-aware, user-initiated support report for Knock.

Only a small allowlist of recent *event metadata* is copied. No raw log lines,
settings contents, device IDs, usernames, paths, URLs, or API credentials.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import re
import sys
from datetime import datetime

_SAFE_EVENT = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,79}$")
_SAFE_META = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
_TIME = re.compile(r"^\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d$")


def _bios_value(name: str) -> str:
    if os.name != "nt":
        return ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\BIOS") as key:
            value, _ = winreg.QueryValueEx(key, name)
        value = str(value).strip()
        # Model/manufacturer name only. Never gather serial, user, or hostname.
        return value[:96] if re.fullmatch(r"[\w .()\-+/]{1,96}", value) else ""
    except (OSError, ValueError):
        return ""


def _recent_events(path: Path, *, limit: int) -> list[str]:
    """Read a bounded log tail and emit only allowlisted, safe metadata."""
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            start = max(0, f.tell() - 64 * 1024)
            f.seek(start)
            raw = f.read(64 * 1024)
        lines = raw.decode("utf-8", errors="replace").splitlines()
        if start:
            lines = lines[1:]  # Drop first partial JSON line.
    except OSError:
        return []
    safe = []
    for line in lines[-max(limit * 5, 50):]:
        try:
            item = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(item, dict):
            continue
        stamp, event = item.get("time"), item.get("event")
        if not isinstance(stamp, str) or not _TIME.fullmatch(stamp):
            continue
        if not isinstance(event, str) or not _SAFE_EVENT.fullmatch(event):
            continue
        props = []
        # Do not serialize raw exception details or arbitrary JSON fields.
        for key in ("version", "current_version", "latest_version",
                    "result", "status", "error_type", "code", "host"):
            value = item.get(key)
            if isinstance(value, str) and _SAFE_META.fullmatch(value):
                props.append(f"{key}={value}")
            elif type(value) is int and key == "code":
                props.append(f"code={value}")
        safe.append(f"{stamp}  {event}" + ("  " + " ".join(props) if props else ""))
    return safe[-limit:]


def build_diagnostic_report(data_dir: str | Path, *, version: str,
                            monitoring: bool, total_apps: int,
                            enabled_apps: int, update_status: str) -> str:
    """Build clipboard text. Does not write to disk or upload telemetry."""
    data_dir = Path(data_dir)
    if os.name == "nt":
        win = sys.getwindowsversion()
        os_text = f"Windows {win.major}.{win.minor} (Build {win.build})"
    else:
        os_text = f"{platform.system()} {platform.release()}"
    manufacturer = _bios_value("SystemManufacturer")
    model = _bios_value("SystemProductName")
    model_text = " / ".join(t for t in (manufacturer, model) if t) or "未获取"
    app_events = _recent_events(data_dir / "app.log", limit=40)
    update_events = _recent_events(data_dir / "update.log", limit=20)
    lines = [
        "Knock - 诊断信息",
        "（仅供用户主动提交给开发者；发送前请自行检查内容）",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"软件版本：{version}",
        f"Windows 系统：{os_text}",
        f"设备型号：{model_text}",
        f"系统架构：{platform.machine()}",
        f"运行方式：{'安装版' if getattr(sys, 'frozen', False) else '开发版'}",
        f"监控状态：{'开启' if monitoring else '关闭'}",
        f"监控应用：已登记 {total_apps} / 已启用 {enabled_apps}",
        f"更新状态：{update_status if _SAFE_META.fullmatch(str(update_status)) else '未知'}",
        "",
        "最近运行事件（仅记录事件概要，已省略原始日志中的私人路径及错误详情）",
        *(app_events or ["（无近期记录）"]),
        "",
        "最近更新事件（仅记录事件概要）",
        *(update_events or ["（无近期记录）"]),
    ]
    return "\n".join(lines)[:24_000]
