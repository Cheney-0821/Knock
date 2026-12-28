# -*- coding: utf-8 -*-
"""Parse bundled CHANGELOG.md into localized, UI-ready release entries.

Follows Knock's bilingual CHANGELOG format:
  ## [x.y.z] - YYYY-MM-DD
  <Chinese body>
  <details><summary>English</summary>
  <English body>
  </details>
"""
from __future__ import annotations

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


def load_changelog_entries(
    *,
    lang: str = "zh-CN",
    limit: int = 12,
    path: Path | None = None,
) -> list[dict[str, Any]]:
    """Read and parse CHANGELOG.md safely; returns [] if unavailable."""
    target = path if path is not None else find_changelog_path()
    if target is None:
        return []
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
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
