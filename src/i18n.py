"""Lightweight JSON-backed localization for Knock (Python backend).

Shares the exact same locales/<lang>.json files as Knock.UI so adding a new
language only requires adding a single JSON file under locales/.
"""
from __future__ import annotations

import json
import locale
import os
import sys
from pathlib import Path

SUPPORTED_LANGUAGES: tuple[str, ...] = ("zh-CN", "en-US")
DEFAULT_FALLBACK = "en-US"
ALLOWED_PREFERENCES: frozenset[str] = frozenset({"auto", *SUPPORTED_LANGUAGES})
_DEFAULT_POPUP_MESSAGES: frozenset[str] = frozenset({
    "",
    "可能有新的消息！",
    "可能有新消息！",
    "这是一条测试通知",
    "You may have a new message!",
})

_CACHE: dict[str, dict[str, str]] = {}
_ACTIVE_PREFERENCE = "auto"


def _locales_dir() -> Path:
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        internal = exe_dir / "_internal" / "locales"
        if internal.is_dir():
            return internal
        return exe_dir / "locales"
    return Path(__file__).resolve().parents[1] / "locales"


def detect_system_language() -> str:
    """Detect Windows UI display language (fallback to en-US for other locales)."""
    if os.name == "nt":
        try:
            import ctypes
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            # Primary language ID 0x04 = Chinese (Simplified/Traditional/etc.)
            if (lang_id & 0x3FF) == 0x04:
                return "zh-CN"
            return "en-US"
        except Exception:
            pass
    try:
        loc = locale.getlocale()[0] or ""
        if loc.lower().startswith("zh"):
            return "zh-CN"
    except Exception:
        pass
    return DEFAULT_FALLBACK


def normalize_preference(pref: object) -> str:
    if isinstance(pref, str):
        cleaned = pref.strip()
        if cleaned in ALLOWED_PREFERENCES:
            return cleaned
    return "auto"


def resolve_language(pref: object = None) -> str:
    chosen = normalize_preference(_ACTIVE_PREFERENCE if pref is None else pref)
    if chosen == "auto":
        return detect_system_language()
    return chosen


def set_language_preference(pref: object) -> str:
    global _ACTIVE_PREFERENCE
    _ACTIVE_PREFERENCE = normalize_preference(pref)
    return resolve_language(_ACTIVE_PREFERENCE)


def _load_catalog(lang: str) -> dict[str, str]:
    if lang in _CACHE:
        return _CACHE[lang]
    path = _locales_dir() / f"{lang}.json"
    data: dict[str, str] = {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = {str(k): str(v) for k, v in loaded.items()}
    except Exception:
        data = {}
    _CACHE[lang] = data
    return data


def t(key: str, *args: object, lang: str | None = None) -> str:
    resolved = resolve_language(lang) if lang is not None else resolve_language()
    template = _load_catalog(resolved).get(key)
    if template is None and resolved != DEFAULT_FALLBACK:
        template = _load_catalog(DEFAULT_FALLBACK).get(key)
    if template is None:
        template = key
    if args:
        try:
            return template.format(*args)
        except Exception:
            return template
    return template


def resolve_popup_message(custom_message: object, *, lang: str | None = None) -> str:
    """Return user's custom popup text, or localized default if untouched."""
    if isinstance(custom_message, str):
        stripped = custom_message.strip()
        if stripped and stripped not in _DEFAULT_POPUP_MESSAGES:
            return custom_message
    return t("popup.default_message", lang=lang)
