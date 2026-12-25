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
_SAFE_TEMPLATES = {"macos", "win11"}
_SAFE_THEMES = {"auto", "light", "dark"}
_SAFE_POSITIONS = {"左上", "顶部", "右上", "左下", "底部", "右下", "自定义"}
_SAFE_STACK_MODES = {"list", "stack"}
_SAFE_ANIMATIONS = {"pop", "slide", "fade"}
_SAFE_SLIDE_DIRS = {"auto", "top", "bottom", "left", "right"}
_SAFE_BLUR_MODES = {"gpu", "cpu_fallback", "solid"}
_SAFE_LANGS = {"auto", "zh-CN", "en-US"}


def sanitize_appearance_summary(appearance: object) -> dict:
    """Strictly allowlist non-PII appearance/display settings for diagnostics."""
    if not isinstance(appearance, dict):
        return {}
    out: dict = {}
    if appearance.get("template") in _SAFE_TEMPLATES:
        out["template"] = appearance["template"]
    if appearance.get("banner_style") in _SAFE_THEMES:
        out["banner_style"] = appearance["banner_style"]
    if appearance.get("effective_theme") in ("light", "dark"):
        out["effective_theme"] = appearance["effective_theme"]
    if type(appearance.get("translucent")) is bool:
        out["translucent"] = appearance["translucent"]
    if type(appearance.get("blur_opacity")) is int and 0 <= appearance["blur_opacity"] <= 100:
        out["blur_opacity"] = appearance["blur_opacity"]
    if appearance.get("position") in _SAFE_POSITIONS:
        out["position"] = appearance["position"]
    if type(appearance.get("has_custom_anchor")) is bool:
        out["has_custom_anchor"] = appearance["has_custom_anchor"]
    sc = appearance.get("popup_scale")
    if type(sc) in (int, float) and 0.5 <= float(sc) <= 3.0:
        out["popup_scale"] = round(float(sc), 2)
    if appearance.get("stack_mode") in _SAFE_STACK_MODES:
        out["stack_mode"] = appearance["stack_mode"]
    if appearance.get("enter_animation") in _SAFE_ANIMATIONS:
        out["enter_animation"] = appearance["enter_animation"]
    if appearance.get("slide_direction") in _SAFE_SLIDE_DIRS:
        out["slide_direction"] = appearance["slide_direction"]
    dur = appearance.get("duration")
    if type(dur) is int and 1 <= dur <= 60:
        out["duration"] = dur
    for bkey in ("pin_until_click", "dnd_enabled"):
        if type(appearance.get(bkey)) is bool:
            out[bkey] = appearance[bkey]
    if appearance.get("language") in _SAFE_LANGS:
        out["language"] = appearance["language"]
    if appearance.get("resolved_language") in ("zh-CN", "en-US"):
        out["resolved_language"] = appearance["resolved_language"]
    return out


def sanitize_render_state(render_state: object) -> dict:
    """Strictly allowlist runtime popup rendering diagnostics (no PII/paths)."""
    if not isinstance(render_state, dict):
        return {}
    out: dict = {}
    for bkey in ("native_enabled", "backend_alive"):
        if type(render_state.get(bkey)) is bool:
            out[bkey] = render_state[bkey]
    gpu_val = render_state.get("gpu_blur_available")
    if gpu_val is None or type(gpu_val) is bool:
        out["gpu_blur_available"] = gpu_val
    flash_val = render_state.get("flash_hook_available")
    if flash_val is None or type(flash_val) is bool:
        out["flash_hook_available"] = flash_val
    raw_last = render_state.get("last_render")
    if isinstance(raw_last, dict):
        lr: dict = {}
        if raw_last.get("template") in _SAFE_TEMPLATES:
            lr["template"] = raw_last["template"]
        if raw_last.get("theme") in ("light", "dark"):
            lr["theme"] = raw_last["theme"]
        if type(raw_last.get("translucent")) is bool:
            lr["translucent"] = raw_last["translucent"]
        if raw_last.get("blur_mode") in _SAFE_BLUR_MODES:
            lr["blur_mode"] = raw_last["blur_mode"]
        if type(raw_last.get("blur_opacity")) is int and 0 <= raw_last["blur_opacity"] <= 100:
            lr["blur_opacity"] = raw_last["blur_opacity"]
        if type(raw_last.get("dark_glass")) is bool:
            lr["dark_glass"] = raw_last["dark_glass"]
        if raw_last.get("position") in _SAFE_POSITIONS:
            lr["position"] = raw_last["position"]
        if raw_last.get("stack_mode") in _SAFE_STACK_MODES:
            lr["stack_mode"] = raw_last["stack_mode"]
        if raw_last.get("animation") in _SAFE_ANIMATIONS:
            lr["animation"] = raw_last["animation"]
        if raw_last.get("slide_direction") in _SAFE_SLIDE_DIRS:
            lr["slide_direction"] = raw_last["slide_direction"]
        for fkey in ("dpi_scale", "popup_scale"):
            fv = raw_last.get(fkey)
            if type(fv) in (int, float) and 0.5 <= float(fv) <= 5.0:
                lr[fkey] = round(float(fv), 2)
        for ikey in ("card_w", "card_h"):
            iv = raw_last.get(ikey)
            if type(iv) is int and 1 <= iv <= 8192:
                lr[ikey] = iv
        if lr:
            out["last_render"] = lr
    return out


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
                            enabled_apps: int, update_status: str,
                            appearance: dict | None = None,
                            render_state: dict | None = None) -> str:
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
    safe_app = sanitize_appearance_summary(appearance)
    safe_ren = sanitize_render_state(render_state)
    extra_lines: list[str] = []
    if safe_app:
        parts = []
        if "template" in safe_app:
            parts.append(f"样式={safe_app['template']}")
        if "banner_style" in safe_app:
            eff = f"({safe_app['effective_theme']})" if "effective_theme" in safe_app else ""
            parts.append(f"主题={safe_app['banner_style']}{eff}")
        if "translucent" in safe_app:
            op = f"({safe_app['blur_opacity']}%)" if "blur_opacity" in safe_app else ""
            parts.append(f"磨砂={'开' if safe_app['translucent'] else '关'}{op}")
        if "position" in safe_app:
            anchor_tag = "(已自定义)" if safe_app.get("has_custom_anchor") else ""
            parts.append(f"位置={safe_app['position']}{anchor_tag}")
        if "popup_scale" in safe_app:
            parts.append(f"缩放={int(round(safe_app['popup_scale'] * 100))}%")
        if "stack_mode" in safe_app:
            parts.append(f"排布={safe_app['stack_mode']}")
        if "enter_animation" in safe_app:
            sdir = f"({safe_app['slide_direction']})" if safe_app["enter_animation"] == "slide" and "slide_direction" in safe_app else ""
            parts.append(f"动画={safe_app['enter_animation']}{sdir}")
        if "duration" in safe_app:
            parts.append(f"停留={safe_app['duration']}s")
        if "pin_until_click" in safe_app:
            parts.append(f"保持显示={'开' if safe_app['pin_until_click'] else '关'}")
        if "dnd_enabled" in safe_app:
            parts.append(f"免打扰={'开' if safe_app['dnd_enabled'] else '关'}")
        if parts:
            extra_lines.append("外观配置：" + " ".join(parts))
    if safe_ren:
        rparts = []
        if "native_enabled" in safe_ren:
            rparts.append(f"原生弹窗={'开' if safe_ren['native_enabled'] else '关'}")
        gpu_v = safe_ren.get("gpu_blur_available")
        if gpu_v is True:
            rparts.append("GPU实时模糊=可用")
        elif gpu_v is False:
            rparts.append("GPU实时模糊=回退CPU")
        else:
            rparts.append("GPU实时模糊=尚未初始化")
        flash_v = safe_ren.get("flash_hook_available")
        if flash_v is True:
            rparts.append("窗口闪烁监听=可用")
        elif flash_v is False:
            rparts.append("窗口闪烁监听=不可用")
        elif "flash_hook_available" in safe_ren:
            rparts.append("窗口闪烁监听=未启动")
        lr = safe_ren.get("last_render")
        if isinstance(lr, dict):
            size_txt = f"{lr['card_w']}x{lr['card_h']}" if "card_w" in lr and "card_h" in lr else ""
            rparts.append(
                f"最近渲染={lr.get('template', '?')}/{lr.get('blur_mode', '?')}/"
                f"{lr.get('blur_opacity', '?')}%/dark_glass={'是' if lr.get('dark_glass') else '否'}/"
                f"anim={lr.get('animation', '?')}/dpi={lr.get('dpi_scale', '?')}"
                + (f"/{size_txt}" if size_txt else "")
            )
        if rparts:
            extra_lines.append("渲染状态：" + " ".join(rparts))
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
        *extra_lines,
        "",
        "最近运行事件（仅记录事件概要，已省略原始日志中的私人路径及错误详情）",
        *(app_events or ["（无近期记录）"]),
        "",
        "最近更新事件（仅记录事件概要）",
        *(update_events or ["（无近期记录）"]),
    ]
    return "\n".join(lines)[:24_000]
