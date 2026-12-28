# -*- coding: utf-8 -*-
"""
update_client.py — Pure, UI-independent update client for Knock.

Handles R2 manifest fetching, URL validation, manifest parsing,
version-specific cache management, streaming verification, and atomic downloads.

No Tkinter, audio, or GUI dependencies.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from version import (
    APP_NAME,
    APP_VERSION,
    UPDATE_DOWNLOAD_HOST,
    UPDATE_MANIFEST_URL,
)

MAX_MANIFEST_BYTES = 64 * 1024  # 64 KiB
MIN_INSTALLER_SIZE = 1_000_000   # 1 MB minimum for Inno Setup installer
MAX_INSTALLER_SIZE = 250 * 1024 * 1024  # 250 MB sanity ceiling
DOWNLOAD_CHUNK_SIZE = 128 * 1024  # 128 KiB
DEFAULT_TIMEOUT = 15

VERSION_RE = re.compile(r"^\d+(?:\.\d+){1,3}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class UpdateError(Exception):
    """Base exception for all update client errors."""


class UpdateManifestError(UpdateError):
    """Raised when manifest fetching, formatting, or validation fails."""


class UpdateDownloadError(UpdateError):
    """Raised when installer download or network transfer fails."""


class UpdateChecksumError(UpdateDownloadError):
    """Raised when installer size, SHA-256 digest, or MZ header fails verification."""


class UpdateCancelledError(UpdateError):
    """Raised when an in-progress download is cancelled by the caller."""


@dataclasses.dataclass(frozen=True)
class ReleaseNotice:
    """Optional lightweight announcement attached to latest.json (hidden when omitted)."""
    id: str
    title: str
    body: str = ""
    title_en: str = ""
    body_en: str = ""
    level: str = "info"  # "info" | "warning"
    url: str = ""
    min_version: str = ""
    max_version: str = ""


@dataclasses.dataclass(frozen=True)
class ReleaseInfo:
    """Immutable representation of a validated release candidate."""
    version: str
    url: str
    sha256: str
    size: int
    notes: str = ""
    notes_url: str = ""
    notice: ReleaseNotice | None = None


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Prohibits automatic HTTP redirects to prevent origin escape."""

    def http_error_302(self, req: Any, fp: Any, code: int, msg: Any, headers: Any) -> Any:
        location = headers.get("Location") if headers else "unknown"
        raise urllib.error.HTTPError(
            req.full_url,
            code,
            f"Redirect not permitted for update endpoints: -> {location}",
            headers,
            fp,
        )

    http_error_301 = http_error_302
    http_error_303 = http_error_302
    http_error_307 = http_error_302
    http_error_308 = http_error_302


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(NoRedirectHandler())


def validate_manifest_url(url: str) -> None:
    """Validate that the manifest URL strictly targets the approved HTTPS endpoint."""
    if not isinstance(url, str) or not url.strip():
        raise UpdateManifestError("Manifest URL must be a non-empty string")

    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https":
        raise UpdateManifestError(f"Manifest URL scheme must be 'https', got {parsed.scheme!r}")

    if parsed.hostname != UPDATE_DOWNLOAD_HOST:
        raise UpdateManifestError(
            f"Manifest URL host must be strictly {UPDATE_DOWNLOAD_HOST!r}, got {parsed.hostname!r}"
        )

    if parsed.username or parsed.password:
        raise UpdateManifestError("Manifest URL must not contain user credentials")

    if parsed.port not in (None, 443):
        raise UpdateManifestError(f"Manifest URL must use standard HTTPS port (443), got {parsed.port}")

    if parsed.fragment:
        raise UpdateManifestError("Manifest URL must not contain a fragment")

    if parsed.query:
        raise UpdateManifestError("Manifest URL must not contain a query string")


def validate_installer_url(url: str, expected_version: str) -> None:
    """Validate that the installer URL strictly targets the versioned path on the approved host."""
    if not isinstance(url, str) or not url.strip():
        raise UpdateManifestError("Installer URL must be a non-empty string")

    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https":
        raise UpdateManifestError(f"Installer URL scheme must be 'https', got {parsed.scheme!r}")

    if parsed.hostname != UPDATE_DOWNLOAD_HOST:
        raise UpdateManifestError(
            f"Installer URL host must be strictly {UPDATE_DOWNLOAD_HOST!r}, got {parsed.hostname!r}"
        )

    if parsed.username or parsed.password:
        raise UpdateManifestError("Installer URL must not contain user credentials")

    if parsed.port not in (None, 443):
        raise UpdateManifestError(f"Installer URL must use standard HTTPS port (443), got {parsed.port}")

    if parsed.fragment:
        raise UpdateManifestError("Installer URL must not contain a fragment")

    if parsed.query:
        raise UpdateManifestError("Installer URL must not contain a query string")

    allowed_paths = (
        f"/releases/v{expected_version}/KnockSetup.exe",
        f"/releases/v{expected_version}/MsgNotifierSetup.exe",
    )
    if parsed.path not in allowed_paths:
        raise UpdateManifestError(
            f"Installer URL path must strictly match one of {allowed_paths!r}, got {parsed.path!r}"
        )


_NOTICE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_NOTICE_ALLOWED_HOSTS = frozenset({"knock.cheneylab.cn", "github.com", "msg.cheneylab.cn"})


def _parse_optional_notice(raw_notice: Any) -> ReleaseNotice | None:
    """Parse optional announcement payload defensively — malformed notice never blocks updates."""
    if not isinstance(raw_notice, dict):
        return None
    nid = raw_notice.get("id")
    title = raw_notice.get("title")
    if not isinstance(nid, str) or not _NOTICE_ID_RE.fullmatch(nid.strip()):
        return None
    if not isinstance(title, str) or not title.strip():
        return None
    body = raw_notice.get("body", "")
    body = body.strip()[:600] if isinstance(body, str) else ""
    title_en = raw_notice.get("title_en", "")
    title_en = title_en.strip()[:160] if isinstance(title_en, str) else ""
    body_en = raw_notice.get("body_en", "")
    body_en = body_en.strip()[:600] if isinstance(body_en, str) else ""
    level = raw_notice.get("level", "info")
    level = level.strip().lower() if isinstance(level, str) else "info"
    if level not in ("info", "warning"):
        level = "info"
    url = ""
    raw_url = raw_notice.get("url", "")
    if isinstance(raw_url, str) and raw_url.strip():
        parsed = urllib.parse.urlsplit(raw_url.strip())
        if parsed.scheme == "https" and (parsed.hostname or "").lower() in _NOTICE_ALLOWED_HOSTS:
            url = raw_url.strip()
    min_ver = raw_notice.get("min_version", "")
    min_ver = min_ver.strip() if isinstance(min_ver, str) and VERSION_RE.fullmatch(min_ver.strip()) else ""
    max_ver = raw_notice.get("max_version", "")
    max_ver = max_ver.strip() if isinstance(max_ver, str) and VERSION_RE.fullmatch(max_ver.strip()) else ""
    return ReleaseNotice(
        id=nid.strip(),
        title=title.strip()[:160],
        body=body,
        title_en=title_en,
        body_en=body_en,
        level=level,
        url=url,
        min_version=min_ver,
        max_version=max_ver,
    )


def parse_manifest(raw: bytes) -> ReleaseInfo:
    """
    Parse and strictly validate raw JSON manifest bytes into ReleaseInfo.
    Fails closed on any unexpected field type, size violation, or invalid URL.
    """
    if not isinstance(raw, (bytes, bytearray)):
        raise UpdateManifestError("Manifest payload must be bytes")

    if len(raw) > MAX_MANIFEST_BYTES:
        raise UpdateManifestError(
            f"Manifest response size ({len(raw)} bytes) exceeds maximum limit ({MAX_MANIFEST_BYTES} bytes)"
        )

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UpdateManifestError(f"Manifest payload is not valid UTF-8: {exc}") from exc

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise UpdateManifestError(f"Manifest payload is not valid JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise UpdateManifestError("Manifest root must be a JSON object")

    # 1. version
    version_val = data.get("version")
    if not isinstance(version_val, str) or not VERSION_RE.match(version_val.strip()):
        raise UpdateManifestError(
            f"Manifest 'version' must be a canonical numeric version string, got {version_val!r}"
        )
    version = version_val.strip()

    # 2. url
    url_val = data.get("url")
    if not isinstance(url_val, str):
        raise UpdateManifestError(f"Manifest 'url' must be a string, got {type(url_val).__name__}")
    validate_installer_url(url_val.strip(), version)
    url = url_val.strip()

    # 3. sha256
    sha256_val = data.get("sha256")
    if not isinstance(sha256_val, str) or not SHA256_RE.match(sha256_val.strip().lower()):
        raise UpdateManifestError(
            f"Manifest 'sha256' must be 64 hexadecimal characters, got {sha256_val!r}"
        )
    sha256 = sha256_val.strip().lower()

    # 4. size
    size_val = data.get("size")
    if isinstance(size_val, bool) or not isinstance(size_val, int):
        raise UpdateManifestError(
            f"Manifest 'size' must be an integer, got {type(size_val).__name__}"
        )
    if not (MIN_INSTALLER_SIZE < size_val <= MAX_INSTALLER_SIZE):
        raise UpdateManifestError(
            f"Manifest 'size' ({size_val}) is outside expected range ({MIN_INSTALLER_SIZE} - {MAX_INSTALLER_SIZE})"
        )
    size = size_val

    # 5. notes (optional)
    notes_val = data.get("notes", "")
    if not isinstance(notes_val, str):
        raise UpdateManifestError(f"Manifest 'notes' must be a string, got {type(notes_val).__name__}")
    notes = notes_val[:4000]

    # 6. notes_url (optional)
    notes_url_val = data.get("notes_url", "")
    if not isinstance(notes_url_val, str):
        raise UpdateManifestError(f"Manifest 'notes_url' must be a string, got {type(notes_url_val).__name__}")
    notes_url = notes_url_val.strip()
    if notes_url:
        parsed_notes = urllib.parse.urlsplit(notes_url)
        if parsed_notes.scheme != "https":
            raise UpdateManifestError(f"Manifest 'notes_url' must use https, got {parsed_notes.scheme!r}")
        if parsed_notes.hostname not in ("msg.cheneylab.cn", "cheney-0821.github.io"):
            raise UpdateManifestError(f"Manifest 'notes_url' host unrecognized: {parsed_notes.hostname!r}")

    # 7. notice (optional lightweight announcement)
    notice = _parse_optional_notice(data.get("notice"))

    return ReleaseInfo(
        version=version,
        url=url,
        sha256=sha256,
        size=size,
        notes=notes,
        notes_url=notes_url,
        notice=notice,
    )


def fetch_latest_release(
    manifest_url: str = UPDATE_MANIFEST_URL,
    timeout: int = DEFAULT_TIMEOUT,
) -> ReleaseInfo:
    """
    Fetch and parse the latest release manifest from R2.
    Enforces strict HTTPS URL validation, 64 KiB read bound, and redirect prohibition.
    """
    validate_manifest_url(manifest_url)

    req = urllib.request.Request(
        manifest_url,
        headers={
            "User-Agent": f"Knock/{APP_VERSION}",
            "Accept": "application/json",
        },
    )

    opener = _build_opener()
    try:
        with opener.open(req, timeout=timeout) as resp:
            # Read at most MAX_MANIFEST_BYTES + 1 to detect oversize
            raw = resp.read(MAX_MANIFEST_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise UpdateManifestError(f"HTTP error fetching update manifest: {exc.code} {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise UpdateManifestError(f"Network error fetching update manifest: {exc.reason}") from exc
    except Exception as exc:
        raise UpdateManifestError(f"Unexpected error fetching update manifest: {exc}") from exc

    return parse_manifest(raw)


def get_default_cache_dir() -> Path:
    """Return default cache directory in %TEMP%."""
    return Path(tempfile.gettempdir())


def verified_installer_path(release: ReleaseInfo, base_dir: Path | None = None) -> Path:
    """Return the version-specific verified cache file path."""
    folder = base_dir or get_default_cache_dir()
    return folder / f"Knock_Update-v{release.version}.exe"


def verify_installer(path: Path | str, release: ReleaseInfo) -> bool:
    """
    Verify that an installer file on disk matches the release specification:
    - File exists and is a regular file
    - Exact file size match
    - Minimum size >= 1 MB
    - Starts with MZ header
    - Exact streaming SHA-256 match
    """
    file_path = Path(path)
    try:
        if not file_path.is_file():
            return False

        stat = file_path.stat()
        if stat.st_size != release.size:
            return False

        if stat.st_size < MIN_INSTALLER_SIZE:
            return False

        hasher = hashlib.sha256()
        with file_path.open("rb") as f:
            header = f.read(2)
            if header != b"MZ":
                return False
            hasher.update(header)

            while True:
                chunk = f.read(DOWNLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                hasher.update(chunk)

        return hasher.hexdigest().lower() == release.sha256.lower()
    except Exception:
        return False


def _is_cancelled(cancel: Any) -> bool:
    if cancel is None:
        return False
    if callable(cancel):
        return bool(cancel())
    if isinstance(cancel, (list, tuple)) and len(cancel) > 0:
        return bool(cancel[0])
    return bool(cancel)


def download_installer(
    release: ReleaseInfo,
    *,
    base_dir: Path | None = None,
    cancel: Any = None,
    progress: Callable[[int, int], None] | None = None,
    timeout: int = 120,
) -> Path:
    """
    Stream download the installer binary into a temporary .part file,
    verifying byte count, MZ header, and SHA-256 digest on the fly.
    Atomically renames the completed file to the version-specific cache path.
    """
    validate_installer_url(release.url, release.version)

    final_path = verified_installer_path(release, base_dir)

    # Cache hit check
    if verify_installer(final_path, release):
        return final_path

    target_dir = final_path.parent
    target_dir.mkdir(parents=True, exist_ok=True)

    part_name = f"{final_path.name}.{os.getpid()}_{int(time.time() * 1000)}.part"
    part_path = target_dir / part_name

    req = urllib.request.Request(
        release.url,
        headers={
            "User-Agent": f"Knock/{APP_VERSION}",
            "Accept": "application/octet-stream",
        },
    )

    opener = _build_opener()
    downloaded = 0
    hasher = hashlib.sha256()

    try:
        with opener.open(req, timeout=timeout) as resp:
            content_length_header = resp.headers.get("Content-Length")
            if content_length_header:
                try:
                    content_len = int(content_length_header)
                    if content_len != release.size:
                        raise UpdateDownloadError(
                            f"Server Content-Length ({content_len}) does not match manifest size ({release.size})"
                        )
                except ValueError:
                    pass

            with part_path.open("wb") as f:
                while True:
                    if _is_cancelled(cancel):
                        raise UpdateCancelledError("Download cancelled by user")

                    chunk = resp.read(DOWNLOAD_CHUNK_SIZE)
                    if not chunk:
                        break

                    downloaded += len(chunk)
                    if downloaded > release.size:
                        raise UpdateDownloadError(
                            f"Downloaded bytes ({downloaded}) exceeded expected manifest size ({release.size})"
                        )

                    f.write(chunk)
                    hasher.update(chunk)

                    if progress is not None:
                        try:
                            progress(downloaded, release.size)
                        except Exception:
                            pass

        if downloaded != release.size:
            raise UpdateChecksumError(
                f"Incomplete download: received {downloaded} bytes, expected {release.size} bytes"
            )

        digest = hasher.hexdigest().lower()
        if digest != release.sha256.lower():
            raise UpdateChecksumError(
                f"SHA-256 mismatch: calculated {digest}, expected {release.sha256.lower()}"
            )

        # Check MZ header
        with part_path.open("rb") as f:
            header = f.read(2)
            if header != b"MZ":
                raise UpdateChecksumError("Downloaded file failed MZ PE executable header validation")

        # Atomic commit
        part_path.replace(final_path)
        return final_path

    except Exception:
        # Clean up only our own .part file on failure
        try:
            if part_path.exists():
                part_path.unlink()
        except Exception:
            pass
        raise
