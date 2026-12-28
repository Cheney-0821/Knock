# -*- coding: utf-8 -*-
"""Local feedback receipt history and read-only anonymous status polling.

Stores only user-initiated feedback receipts (random UUIDv4 feedbackId + user's
own short summary) in %APPDATA%\\Knock\\feedback_history.json. Uses the random
feedbackId as a one-way anonymous lookup token against the read-only status
endpoint — zero user accounts, zero device identifiers, zero automatic uploads.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from update_client import NoRedirectHandler, VERSION_RE
from version import APP_VERSION, compare_versions

FEEDBACK_STATUS_HOST = "knock-feedback.cheneylab.cn"
FEEDBACK_STATUS_BASE_URL = f"https://{FEEDBACK_STATUS_HOST}/api/feedback"
MAX_HISTORY_ITEMS = 10
MAX_SUMMARY_CHARS = 120
MAX_REPLY_CHARS = 500
MAX_STATUS_RESPONSE_BYTES = 8 * 1024
STATUS_TIMEOUT_S = 8

_UUID_V4_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
VALID_FEEDBACK_STATUSES = frozenset({"unreplied", "fixing", "fixed", "accepted", "declined"})
_STATUS_ALIASES = {
    "received": "unreplied",
    "investigating": "fixing",
    "replied": "accepted",
}


def normalize_feedback_status(value: Any) -> str:
    if not isinstance(value, str):
        return "unreplied"
    low = value.strip().lower()
    mapped = _STATUS_ALIASES.get(low, low)
    return mapped if mapped in VALID_FEEDBACK_STATUSES else "unreplied"


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def normalize_feedback_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    return cleaned if _UUID_V4_RE.fullmatch(cleaned) else None


def _clean_text(value: Any, max_chars: int) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = _CTRL_RE.sub("", value).replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "…"
    return cleaned


def parse_feedback_status_payload(raw: bytes, expected_id: str) -> dict[str, Any]:
    """Strictly validate a read-only status JSON response from the feedback endpoint."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_STATUS_RESPONSE_BYTES:
        raise ValueError("status_payload_too_large")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("status_payload_not_object")
    fid = normalize_feedback_id(data.get("feedbackId"))
    if fid and fid != expected_id:
        raise ValueError("status_feedback_id_mismatch")
    status = normalize_feedback_status(data.get("status", "unreplied"))
    fixed_ver = data.get("fixedInVersion")
    if isinstance(fixed_ver, str) and VERSION_RE.fullmatch(fixed_ver.strip()):
        fixed_ver = fixed_ver.strip()
    else:
        fixed_ver = None
    reply = _clean_text(data.get("reply", ""), MAX_REPLY_CHARS)
    updated_at = data.get("updatedAt")
    if not isinstance(updated_at, str) or len(updated_at) > 40:
        updated_at = None
    return {
        "feedback_id": expected_id,
        "status": status,
        "fixed_in_version": fixed_ver,
        "reply": reply,
        "updated_at": updated_at,
    }


def fetch_feedback_status(
    feedback_id: str,
    *,
    base_url: str = FEEDBACK_STATUS_BASE_URL,
    timeout: int = STATUS_TIMEOUT_S,
) -> dict[str, Any]:
    """Read-only HTTPS GET for one random UUIDv4 feedback receipt (no redirects)."""
    fid = normalize_feedback_id(feedback_id)
    if not fid:
        raise ValueError("invalid_feedback_id")
    url = f"{base_url.rstrip('/')}/{fid}/status"
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != FEEDBACK_STATUS_HOST:
        raise ValueError("untrusted_feedback_status_url")
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "User-Agent": f"Knock/{APP_VERSION}",
            "Accept": "application/json",
        },
    )
    opener = urllib.request.build_opener(NoRedirectHandler())
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read(MAX_STATUS_RESPONSE_BYTES + 1)
    return parse_feedback_status_payload(raw, fid)


class FeedbackHistoryStore:
    """Thread-safe local JSON store of recent user-submitted feedback receipts."""

    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "feedback_history.json"
        self._lock = threading.RLock()

    def _read_unlocked(self) -> list[dict[str, Any]]:
        try:
            if not self.path.is_file():
                return []
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return []
            valid: list[dict[str, Any]] = []
            for item in raw:
                if not isinstance(item, dict):
                    continue
                fid = normalize_feedback_id(item.get("feedback_id"))
                if not fid:
                    continue
                status = normalize_feedback_status(item.get("status", "unreplied"))
                fixed_ver = item.get("fixed_in_version")
                if not (isinstance(fixed_ver, str) and VERSION_RE.fullmatch(fixed_ver.strip())):
                    fixed_ver = None
                valid.append({
                    "feedback_id": fid,
                    "submitted_at": str(item.get("submitted_at") or "")[:40],
                    "version": str(item.get("version") or "")[:24],
                    "summary": _clean_text(item.get("summary", ""), MAX_SUMMARY_CHARS),
                    "status": status,
                    "fixed_in_version": fixed_ver,
                    "reply": _clean_text(item.get("reply", ""), MAX_REPLY_CHARS),
                    "updated_at": str(item["updated_at"])[:40] if isinstance(item.get("updated_at"), str) else None,
                    "last_checked_at": str(item["last_checked_at"])[:40] if isinstance(item.get("last_checked_at"), str) else None,
                    "resolved_notified": bool(item.get("resolved_notified", False)),
                })
            return valid[:MAX_HISTORY_ITEMS]
        except Exception:
            return []

    def _write_unlocked(self, items: list[dict[str, Any]]) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(items[:MAX_HISTORY_ITEMS], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(self.path)
        except Exception:
            pass

    def list_items(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(x) for x in self._read_unlocked()]

    def record_submission(
        self,
        feedback_id: str,
        *,
        version: str = APP_VERSION,
        summary: str = "",
        submitted_at: str | None = None,
    ) -> dict[str, Any]:
        fid = normalize_feedback_id(feedback_id)
        if not fid:
            raise ValueError("invalid_feedback_id")
        ver = str(version or APP_VERSION).strip()[:24]
        clean_summary = _clean_text(summary, MAX_SUMMARY_CHARS)
        entry = {
            "feedback_id": fid,
            "submitted_at": (submitted_at or _now_iso())[:40],
            "version": ver,
            "summary": clean_summary,
            "status": "unreplied",
            "fixed_in_version": None,
            "reply": "",
            "updated_at": None,
            "last_checked_at": None,
            "resolved_notified": False,
        }
        with self._lock:
            items = [x for x in self._read_unlocked() if x["feedback_id"] != fid]
            items.insert(0, entry)
            self._write_unlocked(items[:MAX_HISTORY_ITEMS])
        return dict(entry)

    def apply_status(self, feedback_id: str, status_data: dict[str, Any]) -> dict[str, Any] | None:
        fid = normalize_feedback_id(feedback_id)
        if not fid:
            return None
        with self._lock:
            items = self._read_unlocked()
            updated = None
            for item in items:
                if item["feedback_id"] == fid:
                    if "status" in status_data:
                        item["status"] = normalize_feedback_status(status_data.get("status"))
                    fixed_ver = status_data.get("fixed_in_version")
                    if isinstance(fixed_ver, str) and VERSION_RE.fullmatch(fixed_ver.strip()):
                        item["fixed_in_version"] = fixed_ver.strip()
                    reply = status_data.get("reply")
                    if isinstance(reply, str) and reply.strip():
                        item["reply"] = _clean_text(reply, MAX_REPLY_CHARS)
                    upd_at = status_data.get("updated_at")
                    if isinstance(upd_at, str) and upd_at.strip():
                        item["updated_at"] = upd_at.strip()[:40]
                    item["last_checked_at"] = _now_iso()
                    updated = dict(item)
                    break
            if updated is not None:
                self._write_unlocked(items)
            return updated

    def mark_resolved_notified(self, feedback_ids: list[str] | tuple[str, ...]) -> int:
        targets = {fid for raw in feedback_ids if (fid := normalize_feedback_id(raw))}
        if not targets:
            return 0
        with self._lock:
            items = self._read_unlocked()
            changed = 0
            for item in items:
                if item["feedback_id"] in targets and not item.get("resolved_notified"):
                    item["resolved_notified"] = True
                    changed += 1
            if changed:
                self._write_unlocked(items)
            return changed


def is_fixed_for_version(item: dict[str, Any], current_version: str) -> bool:
    if item.get("status") != "fixed":
        return False
    fixed_ver = item.get("fixed_in_version")
    if not isinstance(fixed_ver, str) or not fixed_ver.strip():
        return True
    try:
        return compare_versions(current_version, fixed_ver.strip()) >= 0
    except (ValueError, TypeError):
        return False


class FeedbackStatusService:
    """Non-blocking background status checker for local feedback receipts."""

    def __init__(
        self,
        data_dir: str | Path,
        *,
        fetch: Callable[[str], dict[str, Any]] = fetch_feedback_status,
        current_version: str = APP_VERSION,
        on_newly_resolved: Callable[[list[dict[str, Any]]], None] | None = None,
    ) -> None:
        self.store = FeedbackHistoryStore(data_dir)
        self._fetch = fetch
        self._version = current_version
        self._on_newly_resolved = on_newly_resolved
        self._lock = threading.Lock()
        self._running = False
        self._last_refresh_mono = 0.0

    @property
    def refreshing(self) -> bool:
        with self._lock:
            return self._running

    def record_submission(self, feedback_id: str, *, version: str | None = None, summary: str = "") -> dict[str, Any]:
        return self.store.record_submission(
            feedback_id,
            version=version or self._version,
            summary=summary,
        )

    def snapshot_items(self) -> list[dict[str, Any]]:
        out = []
        for item in self.store.list_items():
            row = dict(item)
            row["resolved_for_current"] = is_fixed_for_version(item, self._version)
            out.append(row)
        return out

    def unnotified_resolved_items(self) -> list[dict[str, Any]]:
        return [
            item for item in self.snapshot_items()
            if item.get("resolved_for_current") and not item.get("resolved_notified")
        ]

    def mark_resolved_notified(self, feedback_ids: list[str] | tuple[str, ...]) -> int:
        return self.store.mark_resolved_notified(feedback_ids)

    def start_refresh(self, *, force: bool = False) -> bool:
        """Start at most one async refresh pass; skips network when no open items exist."""
        items = self.store.list_items()
        candidates = [
            item for item in items
            if force or not (is_fixed_for_version(item, self._version) and item.get("resolved_notified"))
        ]
        if not candidates:
            return False
        now = time.monotonic()
        with self._lock:
            if self._running:
                return False
            if not force and self._last_refresh_mono > 0 and (now - self._last_refresh_mono) < 30.0:
                return False
            self._running = True
            self._last_refresh_mono = now
        threading.Thread(
            target=self._run_refresh,
            args=(candidates,),
            name="KnockFeedbackStatus",
            daemon=True,
        ).start()
        return True

    def _run_refresh(self, candidates: list[dict[str, Any]]) -> None:
        newly_resolved: list[dict[str, Any]] = []
        try:
            for item in candidates:
                fid = item["feedback_id"]
                was_resolved_before = is_fixed_for_version(item, self._version) and bool(item.get("resolved_notified"))
                try:
                    status_data = self._fetch(fid)
                    updated = self.store.apply_status(fid, status_data)
                    if (
                        updated is not None
                        and is_fixed_for_version(updated, self._version)
                        and not updated.get("resolved_notified")
                        and not was_resolved_before
                    ):
                        newly_resolved.append(updated)
                except Exception:
                    continue
        finally:
            with self._lock:
                self._running = False
        if newly_resolved and self._on_newly_resolved is not None:
            try:
                self._on_newly_resolved(newly_resolved)
            except Exception:
                pass
