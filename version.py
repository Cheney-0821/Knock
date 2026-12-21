# version.py
"""
Application version metadata.

This file is the single source of truth for Python-side version information.
The installer version in setup.iss must match APP_VERSION and is checked by
scripts/check_version.py before release.
"""

import re

APP_NAME = "Knock"
APP_TAGLINE = "A lightweight notification companion for Windows."
APP_VERSION = "1.6.0"

# Public update repo — used by auto-update check and download
UPDATE_REPO = "Cheney-0821/msg-notifier-site"
UPDATE_RELEASES_URL = f"https://github.com/{UPDATE_REPO}/releases"
UPDATE_LATEST_RELEASE_API = f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"
UPDATE_LATEST_INSTALLER_URL = (
    f"https://github.com/{UPDATE_REPO}/releases/latest/download/MsgNotifierSetup.exe"
)

# Public site — manual download fallback
PUBLIC_SITE_URL = "https://cheney-0821.github.io/msg-notifier-site/"
PUBLIC_RELEASES_URL = f"https://github.com/{UPDATE_REPO}/releases"
PUBLIC_LATEST_INSTALLER_URL = UPDATE_LATEST_INSTALLER_URL

# R2 update distribution channel (v1.4.7+)
UPDATE_MANIFEST_URL = "https://dl.cheneylab.cn/stable/latest.json"
UPDATE_DOWNLOAD_HOST = "dl.cheneylab.cn"


def get_version() -> str:
    return APP_VERSION


def get_app_name() -> str:
    return APP_NAME


def get_app_title() -> str:
    return f"{APP_NAME} v{APP_VERSION}"


# ---- version comparison ----

def normalize_version_text(value: str) -> str:
    """Normalize version text: 'v1.2.3', '1.2.3', '消息通知助手 v1.2.3' -> '1.2.3'."""
    if not value:
        return ""
    match = re.search(r"(\d+(?:\.\d+){1,3})", str(value))
    if not match:
        return str(value).strip().lstrip("vV")
    return match.group(1)


def version_tuple(value: str) -> tuple[int, ...]:
    """Convert a version string to a comparable tuple. '1.2.3' -> (1, 2, 3)."""
    normalized = normalize_version_text(value)
    parts = normalized.split(".")
    result: list[int] = []
    for part in parts:
        match = re.match(r"(\d+)", part)
        if not match:
            break
        result.append(int(match.group(1)))
    if not result:
        raise ValueError(f"Invalid version string: {value!r}")
    return tuple(result)


def compare_versions(left: str, right: str) -> int:
    """Compare two version strings. Returns 1 if left > right, 0 if equal, -1 if left < right."""
    lt = version_tuple(left)
    rt = version_tuple(right)
    max_len = max(len(lt), len(rt))
    lt = lt + (0,) * (max_len - len(lt))
    rt = rt + (0,) * (max_len - len(rt))
    if lt > rt: return 1
    if lt < rt: return -1
    return 0
