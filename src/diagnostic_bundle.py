"""Create a user-requested, privacy-filtered diagnostic ZIP.

The bundle contains only allowlisted event metadata. It never copies settings.json,
raw process command lines, window titles, user paths, credentials, cookies or chat data.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import sys
import zipfile
from datetime import datetime

from diagnostics_report import (
    build_diagnostic_report,
    sanitize_appearance_summary,
    sanitize_render_state,
    _recent_events,
)

_MAX_AUDIO_LOG_BYTES = 512 * 1024
_MAX_AUDIO_EVENTS = 1200
_SAFE_NAME = re.compile(r"^(?=.*\S)[A-Za-z0-9_.\u4e00-\u9fff -]{1,64}$")
_SAFE_EVENT = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_SAFE_FP = re.compile(r"^[0-9a-f]{16}$")
_ALLOWED_EVENTS = {
    "audio_target_no_session", "audio_session_identity_unavailable",
    "audio_meter_read_failed", "audio_session_discovered",
    "audio_peak_sample", "audio_rising_edge", "window_flash_trigger", "notification_suppressed",
    "popup_requested", "popup_result", "popup_sound_result",
    "popup_native_window_shown", "popup_native_window_failed",
    "popup_native_backend_failed", "popup_gpu_blur_fallback",
    "popup_click_received", "popup_click_close",
    "popup_click_activate_ok", "popup_click_activate_failed",
    "audio_enumeration_failed",
}
_ALLOWED_FIELDS = {
    "app", "process", "pid", "state", "iid_fp", "peak", "prev_peak",
    "meter_ok", "reason", "threshold", "cooldown_s", "result",
    "error_type", "session_count", "is_foreground", "duration_ms", "code",
    "monitoring", "target_enabled",
    "trigger",
    "template", "blur_mode", "blur_opacity", "dark_glass",
    "animation", "stack_mode", "dpi_scale", "popup_scale",
}
_ALLOWED_REASONS = {
    "no_matching_session", "iid_unavailable", "meter_read_failed",
    "cooldown", "cross_signal_dedup", "do_not_disturb", "fullscreen_active", "target_foreground",
    "popup_submission_failed", "audio_enumeration_failed",
    "first_sample_baseline", "session_discovered",
    "wechat_uia", "wechat_uia_failed", "wechat_uia_not_visible",
    "foreground", "foreground_attach", "foreground_alt",
    "set_foreground_zero", "no_window", "activate_exception",
}
_ALLOWED_RESULTS = {
    "native_accepted", "legacy_queued", "failed", "played",
    "disabled", "deferred", "not_attempted",
}
_ALLOWED_TRIGGERS = {"audio", "flash"}
_ALLOWED_TEMPLATES = {"macos", "win11"}
_ALLOWED_BLUR_MODES = {"gpu", "cpu_fallback", "solid"}
_ALLOWED_ANIMATIONS = {"pop", "slide", "fade"}
_ALLOWED_STACK_MODES = {"list", "stack"}


def _safe_event(item: object) -> dict | None:
    if not isinstance(item, dict):
        return None
    event = item.get("event")
    stamp = item.get("time")
    if not isinstance(event, str) or event not in _ALLOWED_EVENTS:
        return None
    if not isinstance(stamp, str) or len(stamp) > 40:
        return None
    # The timestamp is part of the export allowlist too. Validate its structure
    # so a malformed/tampered JSONL record cannot smuggle arbitrary text into
    # the exported diagnostics or manifest window markers.
    try:
        parsed_stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed_stamp.tzinfo is None:
        return None
    safe = {"time": stamp, "event": event}
    for key, value in item.items():
        if key not in _ALLOWED_FIELDS:
            continue
        if key in ("app", "process"):
            if isinstance(value, str) and _SAFE_NAME.fullmatch(value):
                safe[key] = value
        elif key == "iid_fp":
            if isinstance(value, str) and _SAFE_FP.fullmatch(value):
                safe[key] = value
        elif key == "reason":
            if isinstance(value, str) and value in _ALLOWED_REASONS:
                safe[key] = value
        elif key == "result":
            if isinstance(value, str) and value in _ALLOWED_RESULTS:
                safe[key] = value
        elif key == "error_type":
            if isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", value):
                safe[key] = value
        elif key in ("pid", "state", "session_count", "duration_ms", "code"):
            if type(value) is int and 0 <= value <= 2_147_483_647:
                safe[key] = value
        elif key in ("peak", "prev_peak", "threshold", "cooldown_s"):
            if type(value) in (int, float) and 0.0 <= float(value) <= 3600.0:
                safe[key] = round(float(value), 5)
        elif key in ("meter_ok", "is_foreground", "monitoring", "target_enabled", "dark_glass"):
            if type(value) is bool:
                safe[key] = value
        elif key == "trigger":
            if isinstance(value, str) and value in _ALLOWED_TRIGGERS:
                safe[key] = value
        elif key == "template":
            if isinstance(value, str) and value in _ALLOWED_TEMPLATES:
                safe[key] = value
        elif key == "blur_mode":
            if isinstance(value, str) and value in _ALLOWED_BLUR_MODES:
                safe[key] = value
        elif key == "blur_opacity":
            if type(value) is int and 0 <= value <= 100:
                safe[key] = value
        elif key == "animation":
            if isinstance(value, str) and value in _ALLOWED_ANIMATIONS:
                safe[key] = value
        elif key == "stack_mode":
            if isinstance(value, str) and value in _ALLOWED_STACK_MODES:
                safe[key] = value
        elif key in ("dpi_scale", "popup_scale"):
            if type(value) in (int, float) and 0.5 <= float(value) <= 5.0:
                safe[key] = round(float(value), 2)
    return safe


def _read_audio_events(data_dir: Path) -> list[dict]:
    paths = [data_dir / "audio_diagnostics.jsonl.1",
             data_dir / "audio_diagnostics.jsonl"]
    events: list[dict] = []
    for path in paths:
        try:
            with path.open("rb") as stream:
                stream.seek(0, os.SEEK_END)
                size = stream.tell()
                stream.seek(max(0, size - _MAX_AUDIO_LOG_BYTES))
                raw = stream.read(_MAX_AUDIO_LOG_BYTES)
            lines = raw.decode("utf-8", errors="replace").splitlines()
            if size > _MAX_AUDIO_LOG_BYTES and lines:
                lines = lines[1:]
        except OSError:
            continue
        for line in lines:
            try:
                safe = _safe_event(json.loads(line))
            except (ValueError, TypeError):
                continue
            if safe:
                events.append(safe)
    return events[-_MAX_AUDIO_EVENTS:]


def _safe_targets(targets) -> list[dict]:
    safe = []
    if not isinstance(targets, list):
        return safe
    for item in targets[:32]:
        if not isinstance(item, dict):
            continue
        name = item.get("name", item.get("display_name"))
        process = item.get("process_name")
        enabled = item.get("enabled")
        row = {}
        if isinstance(name, str) and _SAFE_NAME.fullmatch(name):
            row["name"] = name
        if isinstance(process, str) and _SAFE_NAME.fullmatch(process):
            row["process_name"] = process
        if type(enabled) is bool:
            row["enabled"] = enabled
        if row:
            safe.append(row)
    return safe


def create_diagnostic_bundle(data_dir: str | Path, *, version: str,
                             monitoring: bool, update_status: str,
                             targets: list, output_dir: str | Path | None = None,
                             appearance: dict | None = None,
                             render_state: dict | None = None) -> Path:
    """Write a diagnostic ZIP to Downloads and return its absolute path."""
    data_dir = Path(data_dir)
    if output_dir is None:
        home = Path.home()
        candidate = home / "Downloads"
        output_dir = candidate if candidate.is_dir() else data_dir / "diagnostic_exports"
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    events = _read_audio_events(data_dir)
    # Event retention is bounded by log rotation, per-file read limits and the
    # export limit. Use one shared flag for the text report and JSON manifest.
    event_limit_reached = len(events) >= _MAX_AUDIO_EVENTS
    rotated_log_exists = (data_dir / "audio_diagnostics.jsonl.1").is_file()
    oversized_log_exists = False
    for filename in ("audio_diagnostics.jsonl.1", "audio_diagnostics.jsonl"):
        try:
            if (data_dir / filename).stat().st_size > _MAX_AUDIO_LOG_BYTES:
                oversized_log_exists = True
                break
        except FileNotFoundError:
            continue
        except OSError:
            # If the size cannot be inspected, report the export window as
            # uncertain instead of implying that the available history is full.
            oversized_log_exists = True
            break
    event_window_may_be_truncated = (
        event_limit_reached or rotated_log_exists or oversized_log_exists
    )
    safe_appearance = sanitize_appearance_summary(appearance)
    safe_render = sanitize_render_state(render_state)
    enabled_count = sum(bool(x.get("enabled")) for x in targets if isinstance(x, dict))
    report = build_diagnostic_report(
        data_dir, version=version, monitoring=monitoring,
        total_apps=len(targets), enabled_apps=enabled_count,
        update_status=update_status,
        appearance=safe_appearance or None,
        render_state=safe_render or None,
    )
    report += "\n\n音频检测与通知决策事件（已脱敏）\n"
    if event_window_may_be_truncated:
        report += "注意：日志采用有界保留策略，较早的音频事件可能已被截断。\n"
    report += "\n".join(
        json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        for item in events
    ) if events else "（暂无音频诊断事件；请在复现问题后重新生成诊断包）"

    metadata = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "product": "Knock",
        "version": version if isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+", version) else "unknown",
        "platform": platform.system(),
        "platform_release": platform.release(),
        "architecture": platform.machine(),
        "runtime": "frozen" if getattr(sys, "frozen", False) else "source",
        "monitoring": bool(monitoring),
        "update_status": update_status if isinstance(update_status, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", update_status) else "unknown",
        "appearance": safe_appearance,
        "render_state": safe_render,
        "targets": _safe_targets(targets),
        "audio_event_count": len(events),
        "audio_event_limit": _MAX_AUDIO_EVENTS,
        "event_limit_reached": event_limit_reached,
        "event_window_may_be_truncated": event_window_may_be_truncated,
        "audio_event_window_start": events[0]["time"] if events else None,
        "audio_event_window_end": events[-1]["time"] if events else None,
        "privacy": {
            "raw_settings_included": False,
            "raw_process_command_lines_included": False,
            "window_titles_included": False,
            "chat_or_contact_content_included": False,
            "credentials_or_cookies_included": False,
            "full_audio_session_identifiers_included": False,
        },
    }

    files: dict[str, bytes] = {
        "README.txt": (
            "Knock diagnostic bundle\n"
            "This archive was generated by an explicit user action.\n"
            "It contains allowlisted diagnostic metadata only.\n"
            "It does not include settings.json, chat content, contact names, "
            "window titles, command lines, cookies, credentials or raw session IDs.\n"
            "Review the files before sharing this archive.\n"
        ).encode("utf-8"),
        "diagnostics.txt": report.encode("utf-8"),
        "manifest.json": json.dumps(metadata, ensure_ascii=False, indent=2).encode("utf-8"),
        "events/audio_diagnostics.jsonl": (
            ("\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in events) + "\n")
            if events else ""
        ).encode("utf-8"),
        "logs/app_events.txt": ("\n".join(_recent_events(data_dir / "app.log", limit=80)) or "（无记录）").encode("utf-8"),
        "logs/update_events.txt": ("\n".join(_recent_events(data_dir / "update.log", limit=40)) or "（无记录）").encode("utf-8"),
    }
    sums = []
    for name, payload in sorted(files.items()):
        sums.append(f"{hashlib.sha256(payload).hexdigest()}  {name}  {len(payload)} bytes")
    files["SHA256SUMS.txt"] = ("\n".join(sums) + "\n").encode("utf-8")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    destination = output_dir / f"Knock-Diagnostics-{stamp}.zip"
    suffix = 1
    while destination.exists():
        destination = output_dir / f"Knock-Diagnostics-{stamp}-{suffix}.zip"
        suffix += 1

    temp = destination.with_suffix(".zip.tmp")
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name, payload in files.items():
                archive.writestr(name, payload)
        with zipfile.ZipFile(temp, "r") as archive:
            bad = archive.testzip()
            if bad is not None:
                raise RuntimeError("diagnostic_bundle_crc_failed")
            # Verify payload integrity, not merely the ZIP container CRC.
            for name, payload in files.items():
                if archive.read(name) != payload:
                    raise RuntimeError("diagnostic_bundle_payload_mismatch")
            for line in archive.read("SHA256SUMS.txt").decode("utf-8").splitlines():
                expected_sha, filename, size_text = line.split("  ", 2)
                actual = archive.read(filename)
                if (hashlib.sha256(actual).hexdigest() != expected_sha
                        or len(actual) != int(size_text.split()[0])):
                    raise RuntimeError("diagnostic_bundle_hash_failed")
        os.replace(temp, destination)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
    return destination
