# -*- coding: utf-8 -*-
"""Load localized, consumer-friendly in-app release notes.

Prefers bundled `assets/release_notes.json` (curated bilingual highlights for
end users, decoupled from developer-oriented GitHub `CHANGELOG.md`). Falls back
to `CHANGELOG.md` parsing only when explicitly passed or if the JSON file is
absent.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from core_settings import _BASE

_HEADER_RE = re.compile(r"^##\s+\[(\d+\.\d+\.\d+)\](?:\s*-\s*(\d{4}-\d{2}-\d{2}))?\s*$")
_SUBHEADING_RE = re.compile(r"^###\s+(.+?)\s*$")
_BULLET_RE = re.compile(r"^[-*]\s+(.+?)\s*$")
_DETAILS_RE = re.compile(
    r"<details>\s*<summary>\s*English\s*</summary>(.*?)</details>",
    re.IGNORECASE | re.DOTALL,
)
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_CODE_RE = re.compile(r"`([^`]+)`")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def find_release_notes_path() -> Path | None:
    """Locate bundled or workspace consumer release_notes.json."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([
            Path(_BASE) / "release_notes.json",
            exe_dir / "release_notes.json",
            exe_dir / "_internal" / "release_notes.json",
            Path(_BASE) / "assets" / "release_notes.json",
        ])
    else:
        candidates.extend([
            Path(_BASE) / "assets" / "release_notes.json",
            Path(__file__).resolve().parents[1] / "assets" / "release_notes.json",
        ])
    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def find_changelog_path() -> Path | None:
    """Locate bundled or workspace CHANGELOG.md."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([
            Path(_BASE) / "CHANGELOG.md",
            exe_dir / "CHANGELOG.md",
            exe_dir / "_internal" / "CHANGELOG.md",
        ])
    else:
        candidates.extend([
            Path(_BASE) / "CHANGELOG.md",
            Path(__file__).resolve().parents[1] / "CHANGELOG.md",
        ])
    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def _clean_inline_markdown(text: str) -> str:
    cleaned = _LINK_RE.sub(r"\1", text.strip())
    cleaned = _BOLD_RE.sub(r"\1", cleaned)
    cleaned = _CODE_RE.sub(r"\1", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _parse_sections(body: str) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    current_heading = ""
    current_items: list[str] = []

    def _flush() -> None:
        if current_items:
            sections.append({"heading": current_heading, "items": list(current_items)})

    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("<!--"):
            continue
        m_sub = _SUBHEADING_RE.match(line)
        if m_sub:
            _flush()
            current_heading = _clean_inline_markdown(m_sub.group(1))
            current_items = []
            continue
        m_bul = _BULLET_RE.match(line)
        if m_bul:
            item = _clean_inline_markdown(m_bul.group(1))
            if item:
                current_items.append(item)
            continue
        if current_items and not line.startswith("<"):
            # Continuation line for previous bullet
            cont = _clean_inline_markdown(line)
            if cont:
                current_items[-1] = f"{current_items[-1]} {cont}"

    _flush()
    return sections


def parse_changelog_markdown(
    markdown_text: str,
    *,
    lang: str = "zh-CN",
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Parse CHANGELOG.md text into structured localized release entries."""
    if not isinstance(markdown_text, str) or not markdown_text.strip():
        return []
    want_en = isinstance(lang, str) and lang.strip().lower().startswith("en")
    lines = markdown_text.splitlines()
    blocks: list[tuple[str, str, list[str]]] = []
    cur_ver: str | None = None
    cur_date = ""
    cur_lines: list[str] = []

    for line in lines:
        m = _HEADER_RE.match(line.strip())
        if m:
            if cur_ver is not None:
                blocks.append((cur_ver, cur_date, cur_lines))
            cur_ver = m.group(1)
            cur_date = m.group(2) or ""
            cur_lines = []
        elif cur_ver is not None:
            cur_lines.append(line)
    if cur_ver is not None:
        blocks.append((cur_ver, cur_date, cur_lines))

    entries: list[dict[str, Any]] = []
    for ver, date_str, body_lines in blocks[: max(1, int(limit))]:
        raw_body = "\n".join(body_lines).strip()
        m_det = _DETAILS_RE.search(raw_body)
        if want_en and m_det:
            selected = m_det.group(1).strip()
        elif m_det:
            selected = raw_body[: m_det.start()].strip()
        else:
            selected = raw_body
        sections = _parse_sections(selected)
        if not sections and m_det:
            # Fallback to the other language block if selected block was empty
            alt = m_det.group(1).strip() if not want_en else raw_body[: m_det.start()].strip()
            sections = _parse_sections(alt)
        entries.append({
            "version": ver,
            "date": date_str,
            "sections": sections,
        })
    return entries


def parse_release_notes_json(
    json_text: str,
    *,
    lang: str = "zh-CN",
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Parse structured consumer release_notes.json into UI-ready entries."""
    if not isinstance(json_text, str) or not json_text.strip():
        return []
    try:
        data = json.loads(json_text)
    except (ValueError, TypeError):
        return []
    raw_list = data.get("releases") if isinstance(data, dict) else None
    if not isinstance(raw_list, list):
        return []
    want_en = isinstance(lang, str) and lang.strip().lower().startswith("en")
    primary_key = "en-US" if want_en else "zh-CN"
    fallback_key = "zh-CN" if want_en else "en-US"

    entries: list[dict[str, Any]] = []
    for row in raw_list[: max(1, int(limit))]:
        if not isinstance(row, dict):
            continue
        ver = str(row.get("version") or "").strip().lstrip("vV")
        if not ver:
            continue
        date_str = str(row.get("date") or "").strip()
        raw_items = row.get(primary_key)
        if not isinstance(raw_items, list) or not raw_items:
            raw_items = row.get(fallback_key)
        items = [
            str(x).strip()
            for x in (raw_items if isinstance(raw_items, list) else [])
            if isinstance(x, str) and x.strip()
        ]
        if not items:
            continue
        entries.append({
            "version": ver,
            "date": date_str,
            "sections": [{"heading": "", "items": items}],
        })
    return entries


def load_changelog_entries(
    *,
    lang: str = "zh-CN",
    limit: int = 12,
    path: Path | None = None,
) -> list[dict[str, Any]]:
    """Read in-app release notes safely (prefers release_notes.json)."""
    target = path
    if target is None:
        target = find_release_notes_path() or find_changelog_path()
    if target is None:
        return []
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    if target.suffix.lower() == ".json":
        return parse_release_notes_json(text, lang=lang, limit=limit)
    return parse_changelog_markdown(text, lang=lang, limit=limit)


def get_release_changelog(
    version: str,
    *,
    lang: str = "zh-CN",
    path: Path | None = None,
) -> dict[str, Any] | None:
    """Return the parsed changelog entry for one specific version, or None."""
    if not isinstance(version, str) or not version.strip():
        return None
    want = version.strip().lstrip("vV")
    for entry in load_changelog_entries(lang=lang, limit=30, path=path):
        if entry.get("version") == want:
            return entry
    return None
