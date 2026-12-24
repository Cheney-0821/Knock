# -*- coding: utf-8 -*-
"""Interactive Win32 layered desktop editor for custom popup position & scale.

Lets the user drag a live Knock notification card anywhere across monitors and
drag any of the four corner handles to resize proportionally (75% - 135%), with
a floating WinUI-styled Save / Reset / Cancel action pill attached cleanly.
"""
from __future__ import annotations

import ctypes
import os
import threading
import time

from PIL import Image, ImageDraw, ImageFilter

import popup
import popup_native
from core_settings import _BASE
from i18n import resolve_language
from popup_native import (
    HANDLE,
    HWND,
    LPARAM,
    LPVOID,
    LRESULT,
    MSG,
    POINT,
    UINT,
    WNDCLASSEXW,
    WNDPROC_TYPE,
    WPARAM,
    WS_EX_LAYERED,
    WS_EX_TOOLWINDOW,
    WS_EX_TOPMOST,
    WS_POPUP,
    get_monitor_info_at_point,
    get_target_monitor_geometry,
    kernel32,
    user32,
)
from popup_stack_layout import (
    MAX_POPUP_SCALE,
    MIN_POPUP_SCALE,
    anchor_position,
    clamp_popup_scale,
)
from win_utils import load_windows_font

WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_KEYDOWN = 0x0100
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_CAPTURECHANGED = 0x0215
WM_MOUSELEAVE = 0x02A3
WM_SETCURSOR = 0x0020
WM_NCHITTEST = 0x0084

TME_LEAVE = 0x00000002

VK_RETURN = 0x0D
VK_ESCAPE = 0x1B

HTCLIENT = 1
HTTRANSPARENT = -1

SW_SHOW = 5
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

IDC_ARROW = 32512
IDC_HAND = 32649
IDC_SIZEALL = 32646
IDC_SIZENWSE = 32642
IDC_SIZENESW = 32643

EDITOR_CLASS_NAME = "KnockPopupLayoutEditorClass"

class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("hwndTrack", HWND),
        ("dwHoverTime", ctypes.c_uint32),
    ]


user32.GetCursorPos.restype = ctypes.c_int
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.TrackMouseEvent.restype = ctypes.c_int
user32.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]
user32.SetCapture.restype = HWND
user32.SetCapture.argtypes = [HWND]
user32.ReleaseCapture.restype = ctypes.c_int
user32.ReleaseCapture.argtypes = []
user32.SetForegroundWindow.restype = ctypes.c_int
user32.SetForegroundWindow.argtypes = [HWND]
user32.PostMessageW.restype = ctypes.c_int
user32.PostMessageW.argtypes = [HWND, UINT, WPARAM, LPARAM]
user32.PostQuitMessage.restype = None
user32.PostQuitMessage.argtypes = [ctypes.c_int]

_CURSORS = {
    "arrow": user32.LoadCursorW(None, ctypes.cast(ctypes.c_void_p(IDC_ARROW), LPVOID)),
    "hand": user32.LoadCursorW(None, ctypes.cast(ctypes.c_void_p(IDC_HAND), LPVOID)),
    "move": user32.LoadCursorW(None, ctypes.cast(ctypes.c_void_p(IDC_SIZEALL), LPVOID)),
    "nwse": user32.LoadCursorW(None, ctypes.cast(ctypes.c_void_p(IDC_SIZENWSE), LPVOID)),
    "nesw": user32.LoadCursorW(None, ctypes.cast(ctypes.c_void_p(IDC_SIZENESW), LPVOID)),
}

_TOOLBAR_H_DIP = 40
_TOOLBAR_GAP_DIP = 14
_CANVAS_PAD_DIP = 22
_HANDLE_R_DIP = 6
_HANDLE_HIT_DIP = 18


def _find_knock_icon_path() -> str | None:
    for candidate in (
        os.path.join(_BASE, "app.ico"),
        os.path.join(_BASE, "assets", "app.ico"),
        os.path.join(_BASE, "ui_winui", "Knock.UI", "Assets", "app.png"),
    ):
        if os.path.isfile(candidate):
            return candidate
    return None


def compute_corner_resize(corner: str, anchor_x: float, anchor_y: float,
                          cursor_x: float, cursor_y: float,
                          dpi_scale: float, work_rect: tuple[int, int, int, int],
                          template: str = "macos"):
    """Compute aspect-locked (new_scale, card_x, card_y, card_w, card_h) from corner drag.

    Pure geometry helper (unit-testable without Win32 windows).
    """
    dpi = max(1.0, float(dpi_scale or 1.0))
    metrics = popup.get_template_metrics(template)
    base_w = metrics["w"] * dpi
    base_h = metrics["h"] * dpi

    req_w = (cursor_x - anchor_x) if corner in ("tr", "br") else (anchor_x - cursor_x)
    req_h = (cursor_y - anchor_y) if corner in ("bl", "br") else (anchor_y - cursor_y)

    # Project requested vector onto card aspect diagonal for smooth monotonic scaling.
    denom = base_w * base_w + base_h * base_h
    raw_scale = (req_w * base_w + req_h * base_h) / denom if denom > 0 else 1.0
    scale = clamp_popup_scale(raw_scale)

    # Also cap scale so card fits cleanly inside work_rect if monitor is compact.
    wl, wt, wr, wb = work_rect
    max_w_scale = max(MIN_POPUP_SCALE, (wr - wl) / base_w)
    max_h_scale = max(MIN_POPUP_SCALE, (wb - wt) / base_h)
    scale = round(max(MIN_POPUP_SCALE, min(scale, max_w_scale, max_h_scale)), 2)

    card_w = max(1, round(base_w * scale))
    card_h = max(1, round(base_h * scale))

    if corner == "br":
        card_x, card_y = round(anchor_x), round(anchor_y)
    elif corner == "bl":
        card_x, card_y = round(anchor_x) - card_w, round(anchor_y)
    elif corner == "tr":
        card_x, card_y = round(anchor_x), round(anchor_y) - card_h
    else:  # "tl"
        card_x, card_y = round(anchor_x) - card_w, round(anchor_y) - card_h

    card_x = max(wl, min(card_x, max(wl, wr - card_w)))
    card_y = max(wt, min(card_y, max(wt, wb - card_h)))
    return scale, card_x, card_y, card_w, card_h


def card_rect_to_custom_anchor(card_x: int, card_y: int, card_w: int, card_h: int,
                               monitor_info: dict) -> dict:
    """Convert visible card coordinates into monitor-relative [0..1] anchor metadata."""
    wl, wt, wr, wb = monitor_info["work_rect"]
    span_x = max(1, (wr - wl) - card_w)
    span_y = max(1, (wb - wt) - card_h)
    rel_x = max(0.0, min(1.0, (card_x - wl) / span_x))
    rel_y = max(0.0, min(1.0, (card_y - wt) / span_y))
    return {
        "monitor": str(monitor_info.get("device") or "").strip(),
        "rel_x": round(rel_x, 4),
        "rel_y": round(rel_y, 4),
    }


def _editor_strings(lang: str) -> dict[str, str]:
    is_en = resolve_language(lang).lower().startswith("en")
    if is_en:
        return {
            "hint": "Drag to move · Drag corners to resize",
            "save": "Save",
            "reset": "Reset",
            "cancel": "Cancel",
        }
    return {
        "hint": "拖动调整位置 · 拖动四角等比缩放",
        "save": "确定",
        "reset": "恢复默认",
        "cancel": "取消",
    }


def _render_editor_surface(
    *,
    dpi_scale: float,
    user_scale: float,
    style: str,
    rounded: bool,
    lang: str,
    toolbar_above: bool,
    hover_zone: str | None,
    active_zone: str | None,
    icon_path: str | None,
    template: str = "macos",
):
    """Render the unified editor RGBA surface (card + 4 corner handles + floating toolbar).

    Returns (rgba_img, card_offset_xy, hit_boxes) where hit_boxes maps button/handle
    names to local (x1, y1, x2, y2) rectangles.
    """
    from popup_glass import normalize_popup_template, resolve_effective_theme

    dpi = max(1.0, float(dpi_scale or 1.0))
    scale = clamp_popup_scale(user_scale)
    tmpl = normalize_popup_template(template)
    eff_style = resolve_effective_theme(style)
    strings = _editor_strings(lang)
    is_dark = eff_style == "dark"
    metrics = popup.get_template_metrics(tmpl, rounded=rounded)

    # Render authentic Knock notification card at exact target physical size
    card_img, _ = popup._render_native_card_layers(
        "Knock",
        strings["hint"],
        eff_style,
        rounded,
        "K",
        icon_path,
        "#0067C0",
        scale=dpi,
        size_scale=scale,
        time_text="",
        skip_shadow=True,
        template=tmpl,
        translucent=False,
    )
    cw, ch = card_img.size

    # Adaptive supersampling (4x @ 100-125%, 3x @ 150%, 2x @ 200%+) for razor-sharp
    # anti-aliased borders, corner handles, and rounded toolbar pills (zero jaggedness).
    ss = 4 if dpi <= 1.25 else (3 if dpi <= 1.75 else 2)

    pad = max(12, round(_CANVAS_PAD_DIP * dpi))
    tb_h = max(32, round(_TOOLBAR_H_DIP * dpi))
    tb_gap = max(10, round(_TOOLBAR_GAP_DIP * dpi))

    # Measure toolbar buttons at supersampled resolution for exact text centering
    btn_font_ss = load_windows_font(max(11 * ss, round(13 * dpi * ss)), bold=True)
    badge_font_ss = load_windows_font(max(10 * ss, round(11.5 * dpi * ss)), bold=True)
    tmp_draw = ImageDraw.Draw(Image.new("RGBA", (10, 10)))

    btn_pad_x = max(12, round(16 * dpi))
    btn_gap = max(6, round(8 * dpi))
    bar_pad_x = max(8, round(10 * dpi))
    bar_pad_y = max(5, round(6 * dpi))
    btn_h = tb_h - bar_pad_y * 2

    btn_specs = [
        ("save", strings["save"], True),
        ("reset", strings["reset"], False),
        ("cancel", strings["cancel"], False),
    ]
    btn_widths = []
    for _, label, _ in btn_specs:
        bb = tmp_draw.textbbox((0, 0), label, font=btn_font_ss)
        text_w = round((bb[2] - bb[0]) / ss)
        btn_widths.append(max(round(56 * dpi), text_w + btn_pad_x * 2))

    tb_w = bar_pad_x * 2 + sum(btn_widths) + btn_gap * (len(btn_specs) - 1)
    win_w = max(cw, tb_w) + pad * 2
    win_h = ch + tb_gap + tb_h + pad * 2

    card_ox = (win_w - cw) // 2
    if toolbar_above:
        tb_oy = pad
        card_oy = pad + tb_h + tb_gap
    else:
        card_oy = pad
        tb_oy = pad + ch + tb_gap
    tb_ox = (win_w - tb_w) // 2

    canvas = Image.new("RGBA", (win_w, win_h), (0, 0, 0, 0))

    # Soft shadow behind card & toolbar (drawn at 2x then blurred for smooth gradients)
    sh_s = 2
    shadow_mask = Image.new("L", (win_w * sh_s, win_h * sh_s), 0)
    sm_draw = ImageDraw.Draw(shadow_mask)
    cr_card_f = metrics["cr"] * dpi * scale
    sm_draw.rounded_rectangle(
        [
            card_ox * sh_s,
            (card_oy + round(3 * dpi)) * sh_s,
            (card_ox + cw) * sh_s - 1,
            (card_oy + ch + round(3 * dpi)) * sh_s - 1,
        ],
        radius=round(cr_card_f * sh_s),
        fill=54,
    )
    sm_draw.rounded_rectangle(
        [
            tb_ox * sh_s,
            (tb_oy + round(2 * dpi)) * sh_s,
            (tb_ox + tb_w) * sh_s - 1,
            (tb_oy + tb_h + round(2 * dpi)) * sh_s - 1,
        ],
        radius=round(tb_h * sh_s / 2),
        fill=48,
    )
    blurred_shadow = shadow_mask.filter(
        ImageFilter.GaussianBlur(max(4 * sh_s, round(9 * dpi * sh_s)))
    ).resize((win_w, win_h), Image.Resampling.LANCZOS)
    shadow_rgba = Image.new("RGBA", (win_w, win_h), (0, 0, 0, 0))
    shadow_rgba.putalpha(blurred_shadow)
    canvas.alpha_composite(shadow_rgba)

    # Composite crisp sample card (already 4x-rendered by popup._render_native_card_layers)
    canvas.alpha_composite(card_img, (card_ox, card_oy))

    # Supersampled vector chrome layer (border, % pill, 4 corner handles, floating toolbar)
    chrome = Image.new("RGBA", (win_w * ss, win_h * ss), (0, 0, 0, 0))
    draw = ImageDraw.Draw(chrome)

    # Subtle live scale percentage pill inside card top-right (avoid colliding with Win11 close 'x')
    pct_text = f"{int(round(scale * 100))}%"
    pbb = draw.textbbox((0, 0), pct_text, font=badge_font_ss)
    pw_ss = (pbb[2] - pbb[0]) + round(14 * dpi * ss)
    ph_ss = (pbb[3] - pbb[1]) + round(6 * dpi * ss)
    pill_right_inset = round((42 if tmpl == "win11" else 14) * dpi * ss)
    px2_ss = (card_ox + cw) * ss - pill_right_inset
    px1_ss = px2_ss - pw_ss
    py1_ss = card_oy * ss + round((12 if tmpl == "win11" else 14) * dpi * ss)
    py2_ss = py1_ss + ph_ss
    is_resizing = active_zone in ("tl", "tr", "bl", "br")
    pill_fill = (
        (0, 103, 192, 238)
        if is_resizing
        else ((40, 82, 130, 224) if is_dark else (234, 243, 255, 248))
    )
    pill_fg = (255, 255, 255, 255) if (is_resizing or is_dark) else (0, 103, 192, 255)
    draw.rounded_rectangle([px1_ss, py1_ss, px2_ss, py2_ss], radius=ph_ss // 2, fill=pill_fill)
    draw.text(
        (
            px1_ss + (pw_ss - (pbb[2] - pbb[0])) // 2 - pbb[0],
            py1_ss + (ph_ss - (pbb[3] - pbb[1])) // 2 - pbb[1],
        ),
        pct_text,
        fill=pill_fg,
        font=badge_font_ss,
    )

    # Crisp anti-aliased WinUI cobalt focus border hugging the card silhouette
    border_w_ss = max(ss, round(1.8 * dpi * ss))
    accent_col = (22, 119, 255, 248) if is_resizing else (0, 103, 192, 226)
    draw.rounded_rectangle(
        [
            card_ox * ss,
            card_oy * ss,
            (card_ox + cw) * ss - 1,
            (card_oy + ch) * ss - 1,
        ],
        radius=round(cr_card_f * ss),
        outline=accent_col,
        width=border_w_ss,
    )

    # 4 corner resize handles (with soft halo + anti-aliased vector ring)
    hr_ss = max(5 * ss, round(_HANDLE_R_DIP * dpi * ss))
    hit_r = max(14, round(_HANDLE_HIT_DIP * dpi))
    corners = {
        "tl": (card_ox, card_oy),
        "tr": (card_ox + cw - 1, card_oy),
        "bl": (card_ox, card_oy + ch - 1),
        "br": (card_ox + cw - 1, card_oy + ch - 1),
    }
    hit_boxes: dict[str, tuple[int, int, int, int]] = {
        "card": (card_ox, card_oy, card_ox + cw, card_oy + ch),
    }
    ring_w_ss = max(ss, round(2.0 * dpi * ss))
    for cname, (hx, hy) in corners.items():
        hit_boxes[cname] = (hx - hit_r, hy - hit_r, hx + hit_r, hy + hit_r)
        is_hi = hover_zone == cname or active_zone == cname
        r_draw = hr_ss + (round(1.5 * dpi * ss) if is_hi else 0)
        hxs = round((hx + 0.5) * ss)
        hys = round((hy + 0.5) * ss)
        # Subtle outer soft drop ring under each corner handle
        halo_pad = round(1.5 * dpi * ss)
        draw.ellipse(
            [
                hxs - r_draw - halo_pad,
                hys - r_draw - halo_pad + round(1.0 * dpi * ss),
                hxs + r_draw + halo_pad,
                hys + r_draw + halo_pad + round(1.0 * dpi * ss),
            ],
            fill=(10, 22, 40, 38),
        )
        fill_c = (0, 103, 192, 255) if is_hi else (255, 255, 255, 255)
        ring_c = (255, 255, 255, 255) if is_hi else (0, 103, 192, 255)
        draw.ellipse(
            [hxs - r_draw, hys - r_draw, hxs + r_draw, hys + r_draw],
            fill=fill_c,
            outline=ring_c,
            width=ring_w_ss,
        )

    # Floating action toolbar pill
    bar_bg = (36, 36, 40, 248) if is_dark else (255, 255, 255, 250)
    bar_border = (255, 255, 255, 40) if is_dark else (15, 76, 145, 36)
    draw.rounded_rectangle(
        [
            tb_ox * ss,
            tb_oy * ss,
            (tb_ox + tb_w) * ss - 1,
            (tb_oy + tb_h) * ss - 1,
        ],
        radius=(tb_h * ss) // 2,
        fill=bar_bg,
        outline=bar_border,
        width=max(ss, round(1.0 * dpi * ss)),
    )

    bx = tb_ox + bar_pad_x
    by1 = tb_oy + bar_pad_y
    by2 = by1 + btn_h
    btn_h_ss = btn_h * ss
    for (bkey, label, is_primary), bw in zip(btn_specs, btn_widths):
        bx2 = bx + bw
        hit_boxes[bkey] = (bx, by1, bx2, by2)
        hovered = hover_zone == bkey
        if is_primary:
            bg = (0, 88, 168, 255) if hovered else (0, 103, 192, 255)
            fg = (255, 255, 255, 255)
        else:
            if is_dark:
                bg = (62, 62, 68, 255) if hovered else (48, 48, 54, 255)
                fg = (240, 240, 244, 255)
            else:
                bg = (232, 241, 252, 255) if hovered else (244, 246, 250, 255)
                fg = (0, 103, 192, 255) if hovered else (29, 36, 45, 255)
        bx1_ss, bx2_ss = bx * ss, bx2 * ss - 1
        by1_ss, by2_ss = by1 * ss, by2 * ss - 1
        draw.rounded_rectangle(
            [bx1_ss, by1_ss, bx2_ss, by2_ss],
            radius=btn_h_ss // 2,
            fill=bg,
        )
        bb = draw.textbbox((0, 0), label, font=btn_font_ss)
        draw.text(
            (
                bx1_ss + (bw * ss - (bb[2] - bb[0])) // 2 - bb[0],
                by1_ss + (btn_h_ss - (bb[3] - bb[1])) // 2 - bb[1],
            ),
            label,
            fill=fg,
            font=btn_font_ss,
        )
        bx = bx2 + btn_gap

    chrome_final = chrome.resize((win_w, win_h), Image.Resampling.LANCZOS)
    canvas.alpha_composite(chrome_final, (0, 0))
    return canvas, (card_ox, card_oy), hit_boxes


class PopupLayoutEditor:
    """Singleton controller for the interactive desktop layout & size editor."""

    def __init__(self):
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._hwnd = None
        self._open = False
        self._wndproc = WNDPROC_TYPE(self._wndproc_impl)
        self._class_registered = False

        # Mutable session state (owned by editor thread while open)
        self._on_save = None
        self._on_close = None
        self._style = "auto"
        self._template = "macos"
        self._rounded = True
        self._lang = "zh-CN"
        self._icon_path: str | None = None

        self._dpi_scale = 1.0
        self._user_scale = 1.0
        self._work_rect = (0, 0, 1920, 1080)
        self._monitor_info: dict = {}
        self._card_x = 1200
        self._card_y = 800
        self._card_w = popup._NATIVE_CARD_W
        self._card_h = popup._NATIVE_CARD_H
        self._card_ox = 0
        self._card_oy = 0
        self._win_w = 0
        self._win_h = 0
        self._toolbar_above = False
        self._hit_boxes: dict[str, tuple[int, int, int, int]] = {}
        self._hover_zone: str | None = None
        self._tracking_leave = False
        self._drag_mode: str | None = None
        self._drag_start_pt = (0, 0)
        self._drag_start_card = (0, 0)
        self._resize_anchor = (0.0, 0.0)
        self._last_resize_draw = 0.0
        self._reset_requested = False

        self._hdc = None
        self._hbmp = None
        self._old = None
        self._bits = None

    @property
    def is_open(self) -> bool:
        with self._lock:
            return self._open

    def open(self, cfg: dict, on_save, on_close=None) -> bool:
        with self._lock:
            if self._open and self._hwnd:
                try:
                    user32.SetForegroundWindow(self._hwnd)
                except Exception:
                    pass
                return True
            self._open = True

        snapshot_cfg = dict(cfg) if isinstance(cfg, dict) else {}
        self._on_save = on_save
        self._on_close = on_close
        self._thread = threading.Thread(
            target=self._run_session,
            args=(snapshot_cfg,),
            daemon=True,
            name="popup-layout-editor",
        )
        self._thread.start()
        return True

    def close(self):
        with self._lock:
            hwnd = self._hwnd
        if hwnd:
            try:
                user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass

    def _hit_test_local(self, lx: int, ly: int) -> str | None:
        # Check corners and toolbar buttons BEFORE card interior so corners always win!
        for key in ("tl", "tr", "bl", "br", "save", "reset", "cancel", "card"):
            box = self._hit_boxes.get(key)
            if box and box[0] <= lx <= box[2] and box[1] <= ly <= box[3]:
                return key
        return None

    def _cursor_for_zone(self, zone: str | None):
        if zone in ("tl", "br"):
            return _CURSORS["nwse"]
        if zone in ("tr", "bl"):
            return _CURSORS["nesw"]
        if zone in ("save", "reset", "cancel"):
            return _CURSORS["hand"]
        if zone in ("card", "move"):
            return _CURSORS["move"]
        return _CURSORS["arrow"]

    def _should_toolbar_be_above(self) -> bool:
        _, wt, _, wb = self._work_rect
        need = round((_TOOLBAR_H_DIP + _TOOLBAR_GAP_DIP + _CANVAS_PAD_DIP) * self._dpi_scale)
        space_below = wb - (self._card_y + self._card_h)
        space_above = self._card_y - wt
        return space_below < need and space_above >= need

    def _redraw(self):
        if not self._hwnd:
            return
        self._toolbar_above = self._should_toolbar_be_above()
        canvas, (ox, oy), hit_boxes = _render_editor_surface(
            dpi_scale=self._dpi_scale,
            user_scale=self._user_scale,
            style=self._style,
            rounded=self._rounded,
            lang=self._lang,
            toolbar_above=self._toolbar_above,
            hover_zone=self._hover_zone,
            active_zone=self._drag_mode,
            icon_path=self._icon_path,
            template=self._template,
        )
        self._card_ox, self._card_oy = ox, oy
        self._hit_boxes = hit_boxes
        self._win_w, self._win_h = canvas.size
        card_box = hit_boxes["card"]
        self._card_w = card_box[2] - card_box[0]
        self._card_h = card_box[3] - card_box[1]

        win_x = self._card_x - ox
        win_y = self._card_y - oy

        old_hdc, old_hbmp, old_obj = self._hdc, self._hbmp, self._old
        surface, _, _ = popup_native.NativePopupBackend._upload_layered_surface(
            self._hwnd, canvas, win_x, win_y, alpha=255
        )
        if surface is not None:
            self._hdc, self._hbmp, self._old, self._bits = surface
            popup_native.NativePopupBackend._free_surface(old_hdc, old_hbmp, old_obj)

    def _move_fast(self):
        if not self._hwnd:
            return
        want_above = self._should_toolbar_be_above()
        if want_above != self._toolbar_above:
            self._redraw()
            return
        win_x = self._card_x - self._card_ox
        win_y = self._card_y - self._card_oy
        user32.SetWindowPos(
            self._hwnd, None, int(win_x), int(win_y), 0, 0,
            SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
        )

    def _reset_to_default(self):
        work_rect, dpi_scale = get_target_monitor_geometry("右上", None)
        self._work_rect = work_rect
        self._dpi_scale = dpi_scale
        self._monitor_info = get_monitor_info_at_point(
            (work_rect[0] + work_rect[2]) // 2,
            (work_rect[1] + work_rect[3]) // 2,
        )
        self._user_scale = 1.0
        metrics = popup.get_template_metrics(self._template, rounded=self._rounded)
        cw = max(1, round(metrics["w"] * dpi_scale))
        ch = max(1, round(metrics["h"] * dpi_scale))
        pad_l = max(1, round(metrics["pad"][0] * dpi_scale))
        pad_r = max(1, round(metrics["pad"][1] * dpi_scale))
        pad_t = max(1, round(metrics["pad"][2] * dpi_scale))
        pad_b = max(1, round(metrics["pad"][3] * dpi_scale))
        bx, by = anchor_position(
            "右上", cw + pad_l + pad_r, ch + pad_t + pad_b,
            (pad_l, pad_t, cw, ch), work_rect, dpi_scale,
            side_margin=popup_native.SIDE_MARGIN_DIP,
            top_margin=popup_native.TOP_MARGIN_DIP,
        )
        self._card_x = bx + pad_l
        self._card_y = by + pad_t
        self._card_w = cw
        self._card_h = ch
        self._reset_requested = True
        self._redraw()

    def _commit_and_close(self):
        cb = self._on_save
        if callable(cb):
            if self._reset_requested:
                payload = {
                    "position": "右上",
                    "popup_scale": 1.0,
                    "custom_anchor": None,
                }
            else:
                mon = get_monitor_info_at_point(
                    self._card_x + self._card_w // 2,
                    self._card_y + self._card_h // 2,
                )
                payload = {
                    "position": "自定义",
                    "popup_scale": clamp_popup_scale(self._user_scale),
                    "custom_anchor": card_rect_to_custom_anchor(
                        self._card_x, self._card_y, self._card_w, self._card_h, mon
                    ),
                }
            try:
                cb(payload)
            except Exception as exc:
                print(f"[layout_editor] on_save failed: {exc}")
        if self._hwnd:
            user32.DestroyWindow(self._hwnd)

    def _wndproc_impl(self, hwnd, msg, wparam, lparam):
        try:
            return self._wndproc_inner(hwnd, msg, wparam, lparam)
        except Exception:
            import traceback
            print(f"[layout_editor] WNDPROC exception:\n{traceback.format_exc()}")
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _wndproc_inner(self, hwnd, msg, wparam, lparam):
        if msg == WM_NCHITTEST:
            sx = ctypes.c_short(lparam & 0xFFFF).value
            sy = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            pt = POINT(sx, sy)
            user32.ScreenToClient(hwnd, ctypes.byref(pt))
            zone = self._hit_test_local(pt.x, pt.y)
            return HTCLIENT if zone is not None else HTTRANSPARENT

        if msg == WM_SETCURSOR:
            cur = self._cursor_for_zone(self._drag_mode or self._hover_zone)
            user32.SetCursor(cur)
            return 1

        if msg == WM_KEYDOWN:
            vk = int(wparam)
            if vk == VK_ESCAPE:
                user32.DestroyWindow(hwnd)
                return 0
            if vk == VK_RETURN:
                self._commit_and_close()
                return 0

        if msg == WM_LBUTTONDOWN:
            lx = ctypes.c_short(lparam & 0xFFFF).value
            ly = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            zone = self._hit_test_local(lx, ly)
            if zone == "save":
                self._commit_and_close()
                return 0
            if zone == "reset":
                self._reset_to_default()
                return 0
            if zone == "cancel":
                user32.DestroyWindow(hwnd)
                return 0
            if zone in ("card", "tl", "tr", "bl", "br"):
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                self._drag_mode = "move" if zone == "card" else zone
                self._drag_start_pt = (pt.x, pt.y)
                self._drag_start_card = (self._card_x, self._card_y)
                if zone == "br":
                    self._resize_anchor = (float(self._card_x), float(self._card_y))
                elif zone == "bl":
                    self._resize_anchor = (float(self._card_x + self._card_w), float(self._card_y))
                elif zone == "tr":
                    self._resize_anchor = (float(self._card_x), float(self._card_y + self._card_h))
                elif zone == "tl":
                    self._resize_anchor = (
                        float(self._card_x + self._card_w),
                        float(self._card_y + self._card_h),
                    )
                self._reset_requested = False
                user32.SetCapture(hwnd)
                user32.SetCursor(self._cursor_for_zone(self._drag_mode))
                if zone != "card":
                    self._redraw()
                return 0

        if msg == WM_MOUSEMOVE:
            if self._drag_mode == "move":
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                mon = get_monitor_info_at_point(pt.x, pt.y)
                dpi_changed = abs(mon["scale"] - self._dpi_scale) > 0.01
                self._monitor_info = mon
                self._work_rect = mon["work_rect"]
                if dpi_changed:
                    ratio = mon["scale"] / max(1.0, self._dpi_scale)
                    self._dpi_scale = mon["scale"]
                    metrics = popup.get_template_metrics(self._template, rounded=self._rounded)
                    self._card_w = max(1, round(metrics["w"] * self._dpi_scale * self._user_scale))
                    self._card_h = max(1, round(metrics["h"] * self._dpi_scale * self._user_scale))
                    # Re-anchor grab offset proportionally so card stays under the cursor
                    grab_dx = round((self._drag_start_pt[0] - self._drag_start_card[0]) * ratio)
                    grab_dy = round((self._drag_start_pt[1] - self._drag_start_card[1]) * ratio)
                    self._drag_start_pt = (pt.x, pt.y)
                    self._drag_start_card = (pt.x - grab_dx, pt.y - grab_dy)
                nx = self._drag_start_card[0] + (pt.x - self._drag_start_pt[0])
                ny = self._drag_start_card[1] + (pt.y - self._drag_start_pt[1])
                wl, wt, wr, wb = self._work_rect
                self._card_x = max(wl, min(nx, max(wl, wr - self._card_w)))
                self._card_y = max(wt, min(ny, max(wt, wb - self._card_h)))
                if dpi_changed:
                    self._redraw()
                else:
                    self._move_fast()
                return 0

            if self._drag_mode in ("tl", "tr", "bl", "br"):
                now = time.perf_counter()
                if now - self._last_resize_draw < 0.014:
                    return 0
                self._last_resize_draw = now
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                scale, cx, cy, cw, ch = compute_corner_resize(
                    self._drag_mode,
                    self._resize_anchor[0],
                    self._resize_anchor[1],
                    float(pt.x),
                    float(pt.y),
                    self._dpi_scale,
                    self._work_rect,
                    template=self._template,
                )
                if (scale != self._user_scale or cx != self._card_x or cy != self._card_y):
                    self._user_scale = scale
                    self._card_x, self._card_y = cx, cy
                    self._card_w, self._card_h = cw, ch
                    self._redraw()
                return 0

            # Idle hover feedback
            if not self._tracking_leave:
                tme = TRACKMOUSEEVENT(
                    cbSize=ctypes.sizeof(TRACKMOUSEEVENT),
                    dwFlags=TME_LEAVE,
                    hwndTrack=hwnd,
                    dwHoverTime=0,
                )
                if user32.TrackMouseEvent(ctypes.byref(tme)):
                    self._tracking_leave = True
            lx = ctypes.c_short(lparam & 0xFFFF).value
            ly = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            zone = self._hit_test_local(lx, ly)
            if zone != self._hover_zone:
                prev = self._hover_zone
                self._hover_zone = zone
                user32.SetCursor(self._cursor_for_zone(zone))
                # Only redraw when hover enters/leaves buttons or handles (not card body)
                if (prev in ("tl", "tr", "bl", "br", "save", "reset", "cancel")
                        or zone in ("tl", "tr", "bl", "br", "save", "reset", "cancel")):
                    self._redraw()
            return 0

        if msg == WM_MOUSELEAVE:
            self._tracking_leave = False
            prev = self._hover_zone
            self._hover_zone = None
            if prev in ("tl", "tr", "bl", "br", "save", "reset", "cancel"):
                self._redraw()
            return 0

        if msg in (WM_LBUTTONUP, WM_CAPTURECHANGED):
            if self._drag_mode is not None:
                was_resize = self._drag_mode in ("tl", "tr", "bl", "br")
                if was_resize and msg == WM_LBUTTONUP:
                    pt = POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    scale, cx, cy, cw, ch = compute_corner_resize(
                        self._drag_mode,
                        self._resize_anchor[0],
                        self._resize_anchor[1],
                        float(pt.x),
                        float(pt.y),
                        self._dpi_scale,
                        self._work_rect,
                    )
                    self._user_scale = scale
                    self._card_x, self._card_y = cx, cy
                    self._card_w, self._card_h = cw, ch
                self._drag_mode = None
                if msg == WM_LBUTTONUP:
                    user32.ReleaseCapture()
                if was_resize:
                    self._redraw()
            return 0

        if msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0

        if msg == WM_DESTROY:
            popup_native.NativePopupBackend._free_surface(self._hdc, self._hbmp, self._old)
            self._hdc = self._hbmp = self._old = self._bits = None
            user32.PostQuitMessage(0)
            return 0

        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _run_session(self, cfg: dict):
        try:
            self._style = cfg.get("banner_style", "auto")
            self._template = cfg.get("popup_template", "macos")
            self._rounded = bool(cfg.get("banner_rounded", True))
            self._lang = cfg.get("language", "auto")
            self._icon_path = _find_knock_icon_path()
            self._hover_zone = None
            self._tracking_leave = False
            self._drag_mode = None
            self._reset_requested = False

            pos = cfg.get("position", "右上")
            custom_anchor = cfg.get("custom_anchor")
            self._user_scale = clamp_popup_scale(cfg.get("popup_scale", 1.0))

            work_rect, dpi_scale = get_target_monitor_geometry(pos, custom_anchor)
            self._work_rect = work_rect
            self._dpi_scale = dpi_scale
            self._monitor_info = get_monitor_info_at_point(
                (work_rect[0] + work_rect[2]) // 2,
                (work_rect[1] + work_rect[3]) // 2,
            )

            render_scale = dpi_scale * self._user_scale
            metrics = popup.get_template_metrics(self._template, rounded=self._rounded)
            cw = max(1, round(metrics["w"] * render_scale))
            ch = max(1, round(metrics["h"] * render_scale))
            pad_l = max(1, round(metrics["pad"][0] * render_scale))
            pad_r = max(1, round(metrics["pad"][1] * render_scale))
            pad_t = max(1, round(metrics["pad"][2] * render_scale))
            pad_b = max(1, round(metrics["pad"][3] * render_scale))
            bx, by = anchor_position(
                pos, cw + pad_l + pad_r, ch + pad_t + pad_b,
                (pad_l, pad_t, cw, ch), work_rect, dpi_scale,
                side_margin=popup_native.SIDE_MARGIN_DIP,
                top_margin=popup_native.TOP_MARGIN_DIP,
                custom_anchor=custom_anchor,
            )
            self._card_x = bx + pad_l
            self._card_y = by + pad_t
            self._card_w = cw
            self._card_h = ch

            hinst = kernel32.GetModuleHandleW(None)
            if not self._class_registered:
                wc = WNDCLASSEXW()
                wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
                wc.style = 0
                wc.lpfnWndProc = ctypes.cast(self._wndproc, LPVOID)
                wc.hInstance = hinst
                wc.hCursor = _CURSORS["arrow"]
                wc.lpszClassName = ctypes.cast(
                    ctypes.c_wchar_p(EDITOR_CLASS_NAME), LPVOID
                )
                atom = user32.RegisterClassExW(ctypes.byref(wc))
                if atom or ctypes.get_last_error() == 1410:  # ERROR_CLASS_ALREADY_EXISTS
                    self._class_registered = True
                else:
                    return

            ex_style = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW
            hwnd = user32.CreateWindowExW(
                ex_style,
                ctypes.cast(ctypes.c_wchar_p(EDITOR_CLASS_NAME), LPVOID),
                ctypes.cast(ctypes.c_wchar_p("KnockLayoutEditor"), LPVOID),
                WS_POPUP,
                self._card_x, self._card_y, 100, 100,
                None, None, hinst, None,
            )
            if not hwnd:
                return
            with self._lock:
                self._hwnd = hwnd

            self._redraw()
            user32.ShowWindow(hwnd, SW_SHOW)
            user32.SetForegroundWindow(hwnd)

            msg = MSG()
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            with self._lock:
                self._hwnd = None
                self._open = False
            cb = self._on_close
            if callable(cb):
                try:
                    cb()
                except Exception:
                    pass


_editor_singleton = PopupLayoutEditor()


def get_layout_editor() -> PopupLayoutEditor:
    return _editor_singleton
