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
            "pending_whats_new_version": None,
            "last_seen_changelog_version": None,
            "active_notice": None,
            "dismissed_notice_ids": [],
        }

    def load(self) -> dict[str, Any]:
        state = _safe_read_json(self.state_path, self.default_state())
        state.setdefault("current_version", APP_VERSION)
        state.setdefault("last_check_at", None)
        state.setdefault("last_check_result", "never_checked")
        state.setdefault("latest_version", None)
        state.setdefault("release_url", UPDATE_RELEASES_URL)
        state.setdefault("error", None)
        state.setdefault("pending_whats_new_version", None)
        state.setdefault("last_seen_changelog_version", None)
        state.setdefault("active_notice", None)
        if not isinstance(state.get("dismissed_notice_ids"), list):
            state["dismissed_notice_ids"] = []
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
        if upgraded and state.get("last_seen_changelog_version") != running_version:
            state["pending_whats_new_version"] = running_version
        self.save(state)
        self.append_log("update_check_cache_invalidated", previous_version=previous)
        return upgraded

    def pending_whats_new_version(self, running_version: str = APP_VERSION) -> str | None:
        state = self.load()
        pending = state.get("pending_whats_new_version")
        if (
            isinstance(pending, str)
            and pending == running_version
            and state.get("last_seen_changelog_version") != running_version
        ):
            return pending
        return None

    def mark_whats_new_seen(self, running_version: str = APP_VERSION) -> None:
        state = self.load()
        state["last_seen_changelog_version"] = running_version
        if state.get("pending_whats_new_version") == running_version:
            state["pending_whats_new_version"] = None
        self.save(state)

    def record_notice(self, notice: dict[str, Any] | None) -> None:
        state = self.load()
        state["active_notice"] = dict(notice) if isinstance(notice, dict) else None
        self.save(state)

    def dismiss_notice(self, notice_id: str) -> None:
        if not isinstance(notice_id, str) or not notice_id.strip():
            return
        nid = notice_id.strip()
        state = self.load()
        dismissed = [x for x in state.get("dismissed_notice_ids", []) if isinstance(x, str)]
        if nid not in dismissed:
            dismissed.append(nid)
        state["dismissed_notice_ids"] = dismissed[-20:]
        self.save(state)

    def visible_notice(self, running_version: str = APP_VERSION, *, lang: str = "zh-CN") -> dict[str, Any] | None:
        state = self.load()
        notice = state.get("active_notice")
        if not isinstance(notice, dict):
            return None
        nid = notice.get("id")
        if not isinstance(nid, str) or not nid.strip():
            return None
        dismissed = set(state.get("dismissed_notice_ids", []))
        if nid in dismissed:
            return None
        from version import compare_versions
        min_v = notice.get("min_version") or ""
        max_v = notice.get("max_version") or ""
        try:
            if min_v and compare_versions(running_version, min_v) < 0:
                return None
            if max_v and compare_versions(running_version, max_v) > 0:
                return None
        except (ValueError, TypeError):
            return None
        want_en = isinstance(lang, str) and lang.strip().lower().startswith("en")
        title = (notice.get("title_en") or notice.get("title") or "") if want_en else (notice.get("title") or "")
        body = (notice.get("body_en") or notice.get("body") or "") if want_en else (notice.get("body") or "")
        if not title:
            return None
        return {
            "id": nid,
            "title": title,
            "body": body,
            "level": "warning" if notice.get("level") == "warning" else "info",
            "url": notice.get("url") or "",
        }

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
