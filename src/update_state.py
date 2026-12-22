# update_state.py
"""
Update state and logging helpers.

Stores lightweight update-check metadata for UI display and writes
diagnostic logs for update-related operations.

Never blocks app startup or crashes the UI if logging/state writing fails.
"""

from __future__ import annotations

import json
import os
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

from version import APP_NAME, APP_VERSION, UPDATE_RELEASES_URL


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_app_data_dir() -> Path:
    """Return app data directory, matching settings_app._DATA_DIR convention."""
    try:
        base = os.environ["APPDATA"]
    except KeyError:
        base = os.path.expanduser("~")
    return Path(base) / APP_NAME


def _safe_mkdir(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass


def _safe_read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    try:
        if not path.exists():
            return dict(default)
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return dict(default)


def _safe_write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    """Best-effort atomic JSON write. Failure must not crash the app."""
    try:
        _safe_mkdir(path.parent)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(path)
    except Exception:
        pass


class UpdateStateStore:
    def __init__(self, app_data_dir: Path | None = None) -> None:
        self.app_data_dir = app_data_dir or get_app_data_dir()
        self.state_path = self.app_data_dir / "update_state.json"
        self.log_path = self.app_data_dir / "update.log"

    def default_state(self) -> dict[str, Any]:
        return {
            "current_version": APP_VERSION,
            "last_check_at": None,
            "last_check_result": "never_checked",
            "latest_version": None,
            "release_url": UPDATE_RELEASES_URL,
            "error": None,
        }

    def load(self) -> dict[str, Any]:
        state = _safe_read_json(self.state_path, self.default_state())
        state.setdefault("current_version", APP_VERSION)
        state.setdefault("last_check_at", None)
        state.setdefault("last_check_result", "never_checked")
        state.setdefault("latest_version", None)
        state.setdefault("release_url", UPDATE_RELEASES_URL)
        state.setdefault("error", None)
        return state

    def reconcile_for_version(self, running_version: str) -> bool:
        """Retire a previous binary's stale update discovery after an upgrade.

        Keep settings and event logs intact. This metadata is only valid for the
        version that performed the check; it is never an installer authority.
        """
        state = self.load()
        previous = state.get("current_version")
        invalid = previous != running_version
        if not invalid and state.get("last_check_result") == "update_available":
            latest = state.get("latest_version")
            try:
                from version import compare_versions
                invalid = not isinstance(latest, str) or compare_versions(latest, running_version) <= 0
            except (ValueError, TypeError):
                invalid = True
        if not invalid:
            return False
        upgraded = False
        if isinstance(previous, str) and previous != running_version:
            try:
                from version import compare_versions
                upgraded = compare_versions(running_version, previous) > 0
            except (ValueError, TypeError):
                pass
        state.update({
            "current_version": running_version,
            "last_check_at": None,
            "last_check_result": "never_checked",
            "latest_version": None,
            "release_url": UPDATE_RELEASES_URL,
            "error": None,
        })
        self.save(state)
        self.append_log("update_check_cache_invalidated", previous_version=previous)
        return upgraded

    def save(self, state: dict[str, Any]) -> None:
        state["current_version"] = APP_VERSION
        _safe_write_json_atomic(self.state_path, state)

    def append_log(self, event: str, **fields: Any) -> None:
        """Append one update log line. Best-effort, never throws."""
        try:
            _safe_mkdir(self.log_path.parent)
            line_obj = {
                "time": _now_iso(),
                "event": event,
                "current_version": APP_VERSION,
                **fields,
            }
            line = json.dumps(line_obj, ensure_ascii=False)
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
            self._rotate_log_if_needed(max_bytes=512 * 1024)
        except Exception:
            pass

    def _rotate_log_if_needed(self, max_bytes: int) -> None:
        try:
            if not self.log_path.exists():
                return
            if self.log_path.stat().st_size <= max_bytes:
                return
            old_path = self.log_path.with_suffix(".log.1")
            if old_path.exists():
                old_path.unlink()
            self.log_path.replace(old_path)
        except Exception:
            pass

    def record_check_started(self) -> None:
        state = self.load()
        state.update({
            "last_check_at": _now_iso(),
            "last_check_result": "checking",
            "error": None,
        })
        self.save(state)
        self.append_log("check_started")

    def record_check_success(
        self,
        *,
        latest_version: str | None,
        result: str,
        release_url: str | None = None,
    ) -> None:
        state = self.load()
        state.update({
            "last_check_at": _now_iso(),
            "last_check_result": result,
            "latest_version": latest_version,
            "release_url": release_url or UPDATE_RELEASES_URL,
            "error": None,
        })
        self.save(state)
        self.append_log(
            "check_success",
            result=result,
            latest_version=latest_version,
            release_url=release_url,
        )

    def record_check_failed(self, error: BaseException | str) -> None:
        if isinstance(error, BaseException):
            error_text = f"{type(error).__name__}: {error}"
            traceback_text = traceback.format_exc()
        else:
            error_text = str(error)
            traceback_text = None
        state = self.load()
        state.update({
            "last_check_at": _now_iso(),
            "last_check_result": "check_failed",
            "error": error_text,
        })
        self.save(state)
        self.append_log(
            "check_failed",
            error=error_text,
            traceback=traceback_text,
        )


def format_update_state_for_ui(state: dict[str, Any]) -> str:
    """Return a short user-facing status text."""
    result = state.get("last_check_result") or "never_checked"
    last_check_at = state.get("last_check_at")

    if result == "never_checked":
        return "最近检查：从未检查"
    if result == "checking":
        return f"最近检查：{last_check_at or '-'}，正在检查..."
    if result == "no_update":
        return f"最近检查：{last_check_at or '-'}，已是最新版本"
    if result == "update_available":
        latest = state.get("latest_version") or "新版本"
        return f"最近检查：{last_check_at or '-'}，发现 {latest}"
    if result == "current_newer_than_latest":
        latest = state.get("latest_version") or "-"
        return f"最近检查：{last_check_at or '-'}，当前版本高于线上（线上 {latest}）"
    if result == "check_failed":
        return f"最近检查：{last_check_at or '-'}，暂时无法检查更新"

    return f"最近检查：{last_check_at or '-'}"
