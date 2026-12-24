# -*- coding: utf-8 -*-
"""Shared translucent frosted-glass configuration, adaptive contrast, and fallback helpers.

All popup styles (macOS & Windows 11) share one unified frosted-glass pipeline:
  - Primary path on Windows 10 1803+ / Windows 11: real-time 60-144fps GPU Gaussian
    blur via Windows.UI.Composition (src/popup_gpu_blur.py) sitting behind the
    semi-transparent tinted foreground card HWND.
  - Adaptive text/glass contrast: samples the real desktop luminance beneath the card
    so dark windows/wallpapers automatically render smoked frosted glass + crisp white
    text (Apple Vibrancy style), while bright windows render light frosted glass + crisp
    dark text.
  - Graceful fallback: if GPU Composition is unavailable, falls back seamlessly to
    static CPU Gaussian blur using Win32 BitBlt.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import time

from PIL import Image, ImageEnhance, ImageFilter

VALID_POPUP_TEMPLATES = ("macos", "win11")
VALID_BANNER_STYLES = ("auto", "light", "dark")
VALID_BLUR_OPACITIES = (0, 30, 60)
DEFAULT_BLUR_OPACITY = 30

# Calibrated frosted glass presets (verified on live Windows 11 desktop):
#   0  -> 通透 (Light): pure crystal real-time blur (tint_alpha=1 preserves hit-test)
#   30 -> 适中 (Balanced, default): clean native Win11/macOS sweet spot
#   60 -> 柔和 (Soft): rich, calm opaque-leaning frost
FROST_PRESETS: dict[int, dict[str, float | int]] = {
    0: {"gpu_blur": 10.0, "cpu_blur": 8.0, "tint_alpha": 1},
    30: {"gpu_blur": 16.0, "cpu_blur": 12.2, "tint_alpha": 76},
    60: {"gpu_blur": 22.0, "cpu_blur": 16.4, "tint_alpha": 153},
}

_BI_RGB = 0
_DIB_RGB_COLORS = 0
_SRCCOPY = 0x00CC0020
_WDA_NONE = 0x00000000
_WDA_EXCLUDEFROMCAPTURE = 0x00000011


def normalize_popup_template(value, default: str = "macos") -> str:
    if isinstance(value, str) and value in VALID_POPUP_TEMPLATES:
        return value
    return default


def normalize_banner_style(value, default: str = "auto") -> str:
    if isinstance(value, str) and value in VALID_BANNER_STYLES:
        return value
    return default


def normalize_blur_opacity(value, default: int = DEFAULT_BLUR_OPACITY) -> int:
    """Snap any numeric value to the nearest official frosted preset (0 / 30 / 60)."""
    if isinstance(value, bool):
        return default
    try:
        iv = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return min(VALID_BLUR_OPACITIES, key=lambda preset: abs(preset - iv))


def get_frost_params(opacity_pct: int, dpi_scale: float = 1.0) -> dict[str, float | int]:
    preset = normalize_blur_opacity(opacity_pct)
    base = FROST_PRESETS[preset]
    dpi = max(1.0, float(dpi_scale or 1.0))
    return {
        "preset": preset,
        "gpu_blur": float(base["gpu_blur"]) * dpi,
        "cpu_blur": float(base["cpu_blur"]) * dpi,
        "tint_alpha": int(base["tint_alpha"]),
    }


def resolve_effective_theme(banner_style: str | None = "auto") -> str:
    """Resolve 'auto' / 'light' / 'dark' into concrete 'light' or 'dark'."""
    norm = normalize_banner_style(banner_style, default="auto")
    if norm in ("light", "dark"):
        return norm
    if sys.platform == "win32":
        try:
            import winreg
            key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return "light" if int(val) != 0 else "dark"
        except Exception:
            pass
    return "light"


def compute_image_luminance(img: Image.Image | None) -> float | None:
    """Fast perceived BT.709 luminance (0..255) over an image patch."""
    if img is None:
        return None
    tiny = img.convert("RGB").resize((8, 4), Image.Resampling.BILINEAR)
    pixels = list(tiny.getdata())
    if not pixels:
        return None
    total = sum(0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in pixels)
    return total / len(pixels)


def should_use_dark_glass(
    eff_theme: str,
    backdrop_luma: float | None,
    *,
    translucent: bool,
    blur_opacity: int = DEFAULT_BLUR_OPACITY,
) -> bool:
    """Decide whether a translucent card should render smoked dark glass + white text.

    - Solid mode (translucent=False): strictly follows user theme (light/dark).
    - Dark theme: always dark glass + white text.
    - Light theme + translucent ON:
        * When backdrop is dark (e.g. black IDE / dark wallpaper, luma < 128),
          automatically switch to smoked dark glass + pure white text so text
          never washes out into low-contrast gray-on-gray.
        * At higher opacity (80% 柔和), still adapt when backdrop is very dark (< 95)
          so the card harmonizes naturally; otherwise stay light frosted + dark text.
    """
    if eff_theme == "dark":
        return True
    if not translucent or backdrop_luma is None:
        return False
    pct = normalize_blur_opacity(blur_opacity)
    threshold = max(72.0, 148.0 - 0.65 * pct)
    return float(backdrop_luma) < threshold


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", wt.LONG),
        ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER)]


def capture_desktop_backdrop(
    x: int,
    y: int,
    w: int,
    h: int,
    *,
    exclude_hwnds=(),
) -> Image.Image | None:
    """Capture a clean virtual-desktop patch (x, y, w, h) via Win32 BitBlt."""
    if sys.platform != "win32" or w <= 0 or h <= 0:
        return None

    rect = (int(x), int(y), int(w), int(h))
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    hdc_scr = None
    hdc_mem = None
    hbmp = None
    old = None
    excluded: list[int] = []
    try:
        if exclude_hwnds:
            for h_win in exclude_hwnds:
                if not h_win:
                    continue
                try:
                    if user32.SetWindowDisplayAffinity(ctypes.c_void_p(int(h_win)), _WDA_EXCLUDEFROMCAPTURE):
                        excluded.append(int(h_win))
                except Exception:
                    pass
            if excluded:
                flushed = False
                try:
                    dwmapi = ctypes.WinDLL("dwmapi")
                    flushed = (dwmapi.DwmFlush() == 0)
                except Exception:
                    flushed = False
                if not flushed:
                    time.sleep(0.02)

        hdc_scr = user32.GetDC(None)
        if not hdc_scr:
            return None
        hdc_mem = gdi32.CreateCompatibleDC(hdc_scr)
        if not hdc_mem:
            return None

        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = _BI_RGB

        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(
            hdc_mem, ctypes.byref(bmi), _DIB_RGB_COLORS, ctypes.byref(bits), None, 0
        )
        if not hbmp or not bits.value:
            return None
        old = gdi32.SelectObject(hdc_mem, hbmp)
        if not gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_scr, rect[0], rect[1], _SRCCOPY):
            return None

        raw = ctypes.string_at(bits, w * h * 4)
        return Image.frombuffer("RGB", (w, h), raw, "raw", "BGRX", 0, 1).copy()
    except Exception:
        return None
    finally:
        for h_win in excluded:
            try:
                user32.SetWindowDisplayAffinity(ctypes.c_void_p(h_win), _WDA_NONE)
            except Exception:
                pass
        try:
            if old and hdc_mem:
                gdi32.SelectObject(hdc_mem, old)
            if hbmp:
                gdi32.DeleteObject(hbmp)
            if hdc_mem:
                gdi32.DeleteDC(hdc_mem)
            if hdc_scr:
                user32.ReleaseDC(None, hdc_scr)
        except Exception:
            pass


def sample_backdrop_luminance(x: int, y: int, w: int, h: int, *, exclude_hwnds=()) -> float | None:
    """Fast desktop luminance probe for adaptive white/dark glass contrast."""
    patch = capture_desktop_backdrop(x, y, w, h, exclude_hwnds=exclude_hwnds)
    return compute_image_luminance(patch)


def render_frosted_fallback_surface(
    bg_crop: Image.Image | None,
    cw: int,
    ch: int,
    pad_px: int,
    *,
    dark_glass: bool,
    opacity_pct: int = DEFAULT_BLUR_OPACITY,
    dpi_scale: float = 1.0,
) -> Image.Image:
    """Static CPU frosted surface fallback when GPU Composition is unavailable."""
    params = get_frost_params(opacity_pct, dpi_scale=dpi_scale)
    tint_rgb = (26, 28, 34) if dark_glass else (246, 248, 252)
    tint_alpha = int(params["tint_alpha"])
    if bg_crop is None:
        base_col = (34, 36, 42) if dark_glass else (232, 238, 246)
        cropped = Image.new("RGBA", (cw, ch), (*base_col, 255))
    else:
        rgb = bg_crop.convert("RGB")
        expected = (cw + pad_px * 2, ch + pad_px * 2)
        if rgb.size != expected:
            rgb = rgb.resize(expected, Image.Resampling.BILINEAR)
        blurred = ImageEnhance.Color(
            rgb.filter(ImageFilter.GaussianBlur(float(params["cpu_blur"])))
        ).enhance(1.12)
        cropped = blurred.crop((pad_px, pad_px, pad_px + cw, pad_px + ch)).convert("RGBA")
    return Image.alpha_composite(cropped, Image.new("RGBA", (cw, ch), (*tint_rgb, tint_alpha)))
