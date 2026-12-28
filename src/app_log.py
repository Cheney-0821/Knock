# app_log.py
"""Lightweight application and privacy-filtered diagnostic event logs."""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime

MAX_LOG_BYTES = 512 * 1024
MAX_AUDIO_DIAGNOSTIC_BYTES = 512 * 1024

_DIAG_TEXT = re.compile(r"^(?=.*\S)[A-Za-z0-9_.\u4e00-\u9fff -]{1,64}$")
_DIAG_ERROR = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_DIAG_FINGERPRINT = re.compile(r"^[0-9a-f]{16}$")
_DIAG_FIELDS = {
    "app", "process", "pid", "state", "iid_fp", "peak", "prev_peak",
    "meter_ok", "reason", "threshold", "cooldown_s", "result",
    "error_type", "session_count", "is_foreground", "duration_ms", "code",
    "monitoring", "target_enabled",
    "trigger",
    "template", "blur_mode", "blur_opacity", "dark_glass",
    "animation", "stack_mode", "dpi_scale", "popup_scale",
}
_DIAG_REASONS = {
    "no_matching_session", "iid_unavailable", "meter_read_failed",
    "cooldown", "cross_signal_dedup", "do_not_disturb", "fullscreen_active", "target_foreground",
    "popup_submission_failed", "audio_enumeration_failed",
    "first_sample_baseline", "session_discovered",
    "wechat_uia", "wechat_uia_failed", "wechat_uia_not_visible",
    "foreground", "foreground_attach", "foreground_alt",
    "set_foreground_zero", "no_window", "activate_exception",
}
_DIAG_RESULTS = {
    "native_accepted", "legacy_queued", "failed", "played",
    "disabled", "deferred", "not_attempted",
}
_DIAG_TRIGGERS = {"audio", "flash"}
_DIAG_TEMPLATES = {"macos", "win11"}
_DIAG_BLUR_MODES = {"gpu", "cpu_fallback", "solid"}
_DIAG_ANIMATIONS = {"pop", "slide", "fade"}
_DIAG_STACK_MODES = {"list", "stack"}


def _now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class AppLog:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.path = os.path.join(data_dir, "app.log")
        self.old_path = os.path.join(data_dir, "app.log.1")
        self.audio_path = os.path.join(data_dir, "audio_diagnostics.jsonl")
        self.audio_old_path = os.path.join(data_dir, "audio_diagnostics.jsonl.1")
        self._lock = threading.RLock()

    def _ensure_dir(self):
        os.makedirs(self.data_dir, exist_ok=True)

    def _rotate_if_needed(self):
        try:
            if os.path.exists(self.path) and os.path.getsize(self.path) > MAX_LOG_BYTES:
                try:
                    if os.path.exists(self.old_path):
                        os.remove(self.old_path)
                except OSError:
                    pass
                try:
                    os.replace(self.path, self.old_path)
                except OSError:
                    pass
        except OSError:
            pass

    def record(self, event, **fields):
        try:
            self._ensure_dir()
            item = {"time": _now_text(), "event": event, **fields}
            with self._lock:
                self._rotate_if_needed()
                with open(self.path, "a", encoding="utf-8") as stream:
                    stream.write(json.dumps(item, ensure_ascii=False) + "\n")
        except Exception:
            # Logging must never crash the application.
            pass

    @staticmethod
    def _safe_diagnostic_fields(fields):
        safe = {}
        for key, value in fields.items():
            if key not in _DIAG_FIELDS:
                continue
            if key in ("app", "process"):
                if isinstance(value, str) and _DIAG_TEXT.fullmatch(value):
                    safe[key] = value
            elif key == "error_type":
                if isinstance(value, str) and _DIAG_ERROR.fullmatch(value):
                    safe[key] = value
            elif key == "iid_fp":
                if isinstance(value, str) and _DIAG_FINGERPRINT.fullmatch(value):
                    safe[key] = value
            elif key == "reason":
                if isinstance(value, str) and value in _DIAG_REASONS:
                    safe[key] = value
            elif key == "result":
                if isinstance(value, str) and value in _DIAG_RESULTS:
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
                if isinstance(value, str) and value in _DIAG_TRIGGERS:
                    safe[key] = value
            elif key == "template":
                if isinstance(value, str) and value in _DIAG_TEMPLATES:
                    safe[key] = value
            elif key == "blur_mode":
                if isinstance(value, str) and value in _DIAG_BLUR_MODES:
                    safe[key] = value
            elif key == "blur_opacity":
                if type(value) is int and 0 <= value <= 100:
                    safe[key] = value
            elif key == "animation":
                if isinstance(value, str) and value in _DIAG_ANIMATIONS:
                    safe[key] = value
            elif key == "stack_mode":
                if isinstance(value, str) and value in _DIAG_STACK_MODES:
                    safe[key] = value
            elif key in ("dpi_scale", "popup_scale"):
                if type(value) in (int, float) and 0.5 <= float(value) <= 5.0:
                    safe[key] = round(float(value), 2)
        return safe

    def record_diagnostic(self, event, **fields):
        """Append a bounded, strictly allowlisted audio pipeline event."""
        try:
            if not isinstance(event, str) or not _DIAG_ERROR.fullmatch(event):
                return
            item = {
                "time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                "event": event,
                **self._safe_diagnostic_fields(fields),
            }
            encoded = (json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
            self._ensure_dir()
            with self._lock:
                try:
                    if (os.path.exists(self.audio_path)
                            and os.path.getsize(self.audio_path) + len(encoded)
                            > MAX_AUDIO_DIAGNOSTIC_BYTES):
                        try:
                            if os.path.exists(self.audio_old_path):
                                os.remove(self.audio_old_path)
                        except OSError:
                            pass
                        try:
                            os.replace(self.audio_path, self.audio_old_path)
                        except OSError:
                            pass
                except OSError:
                    pass
                with open(self.audio_path, "ab") as stream:
                    stream.write(encoded)
        except Exception:
            # Diagnostics must never interfere with notification delivery.
            pass
