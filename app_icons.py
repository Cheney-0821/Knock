"""Locally sourced application avatars (no bundled or downloaded third-party brands).

IconLocation on a .lnk may identify a resource such as "App.dll,-101".
Keep the original icon index, prefer that resource, then the target EXE.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import tempfile
import uuid

from PIL import Image, ImageOps, UnidentifiedImageError

from core_settings import ICONS_DIR

MAX_IMAGE_BYTES = 16 * 1024 * 1024
MAX_IMAGE_EDGE = 4096
AVATAR_EDGE = 256


def cache_path(display_name: str, *, unique: bool = False) -> Path:
    token = hashlib.sha256(display_name.casefold().encode('utf-8')).hexdigest()[:20]
    name = 'app_' + token + ('_' + uuid.uuid4().hex[:8] if unique else '') + '.png'
    return Path(ICONS_DIR) / name


def _avatar_content(image: Image.Image, *, crop_transparency: bool = False) -> Image.Image:
    """Fill the avatar canvas instead of centering a small icon within a 256px tile.

    For system icons, trim large fully transparent margins (including legacy
    128-in-256 padding) without adding a painted background. Custom user images
    preserve their composition and margins.
    """
    img = ImageOps.exif_transpose(image).convert('RGBA')
    if not (0 < img.width <= MAX_IMAGE_EDGE and 0 < img.height <= MAX_IMAGE_EDGE):
        raise ValueError('avatar_image_too_large')
    if crop_transparency:
        bbox = img.getchannel('A').point(lambda a: 255 if a > 3 else 0).getbbox()
        if bbox is not None:
            img = img.crop(bbox)
    # This resizes BOTH up and down. PIL.thumbnail() never enlarges a 128px
    # icon; the previous code left it at half size inside a 256px tile.
    inner = AVATAR_EDGE - 8
    factor = min(inner / img.width, inner / img.height)
    dimensions = (max(1, round(img.width * factor)), max(1, round(img.height * factor)))
    if img.size != dimensions:
        img = img.resize(dimensions, Image.Resampling.LANCZOS)
    out = Image.new('RGBA', (AVATAR_EDGE, AVATAR_EDGE), (0, 0, 0, 0))
    out.alpha_composite(img, ((AVATAR_EDGE - img.width) // 2,
                              (AVATAR_EDGE - img.height) // 2))
    return out


def _save_resized_png(img: Image.Image, output: Path, *, crop_transparency=False) -> str:
    tile = _avatar_content(img, crop_transparency=crop_transparency)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='avatar_', suffix='.png', dir=output.parent)
    os.close(fd)
    try:
        tile.save(tmp, 'PNG')
        os.replace(tmp, output)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return str(output)


def import_avatar(display_name: str, source_file: str) -> str:
    """Import a user-selected image; never depend on its original location."""
    source = Path(source_file)
    if source.suffix.casefold() not in {'.png', '.jpg', '.jpeg', '.ico', '.webp'}:
        raise ValueError('invalid_avatar_format')
    if not source.is_file() or source.stat().st_size > MAX_IMAGE_BYTES:
        raise ValueError('invalid_avatar_file')
    try:
        with Image.open(source) as img:
            snapshot = img.copy()
        return _save_resized_png(snapshot, cache_path(display_name, unique=True))
    except (OSError, UnidentifiedImageError) as exc:
        raise ValueError('invalid_avatar_image') from exc


def _icon_resource(icon_location: str) -> tuple[str, int]:
    """Parse Shell Link IconLocation: file.ico or app.dll,-101 or app.exe,0."""
    if not isinstance(icon_location, str) or not icon_location.strip():
        return '', 0
    location = icon_location.strip()
    path, comma, tail = location.rpartition(',')
    if comma and tail.strip().lstrip('-+').isdigit():
        return os.path.expandvars(path.strip().strip('"')), int(tail.strip())
    return os.path.expandvars(location.strip('"')), 0


def extract_local_avatar(display_name: str, exe_path: str, icon_location: str = '') -> str | None:
    """Extract the highest available local icon without downloading any logos.

    Prefer the shortcut's explicit icon file AND icon resource index, then EXE.
    SHDefExtractIcon (Win32 Shell) can select a 256px resource where available;
    the extractor falls back to standard ExtractIconEx for older programs.
    """
    from win_utils import extract_icon
    specified, icon_index = _icon_resource(icon_location)
    sources = ([(specified, icon_index)] if specified else []) + [(exe_path, 0)]
    out = cache_path(display_name, unique=True)
    for file_path, index in sources:
        if not file_path or not os.path.isfile(file_path):
            continue
        extension = Path(file_path).suffix.casefold()
        if extension in {'.ico', '.png'}:
            try:
                # This is an application-owned file, not a custom avatar.
                with Image.open(file_path) as img:
                    return _save_resized_png(img.copy(), out, crop_transparency=True)
            except (OSError, UnidentifiedImageError, ValueError):
                continue
        if extension not in {'.exe', '.dll'}:
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        if extract_icon(file_path, str(out), size=AVATAR_EDGE, index=index):
            try:
                with Image.open(out) as raw:
                    snapshot = raw.copy()
                return _save_resized_png(snapshot, out, crop_transparency=True)
            except (OSError, UnidentifiedImageError, ValueError):
                pass
    return None
