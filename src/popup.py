
# -*- coding: utf-8 -*-
import re
"""
弹窗通知模块 — tkinter + PIL 渲染（旧 backend）
        + Native Win32 layered popup（v1.4.7 Phase 1A 迁移期新 backend）
"""

import tkinter as tk
import os, queue, threading, winsound, time as _time
from PIL import Image, ImageDraw, ImageTk

import popup_native
from win_utils import load_windows_font

_q = queue.Queue()
_popup_stack = []  # [(base_y, base_x, stacked_y, stacked_x, win), ...]
_win_alpha = {}     # win -> current_alpha
_fade_timers = {}   # win -> after_id，用于刷新消失计时
_tk_root = None

# ==================== Native backend 迁移开关 ====================
# 迁移期临时开关：v1.4.7 开发分支内部使用，不暴露给用户。
# Native 全部验收通过后，必须删除旧 Tk backend 与本 flag（不要变成长期双 backend）。
USE_NATIVE_POPUP = True

_native_backend = None
_native_backend_lock = threading.Lock()

APP_COLORS = {
    '微信': '#07C160', '企业微信': '#1677FF', '钉钉': '#0089FF',
    'QQ': '#12B7F5', '飞书': '#3370FF', 'Telegram': '#0088CC',
}
DEFAULT_APP_COLOR = '#636366'

BANNER_W, BANNER_H = 440, 96
SHADOW_SZ = 18
CW = BANNER_W + SHADOW_SZ * 2
CH = BANNER_H + SHADOW_SZ * 2
S = 4      # 4x 渲染
CR = 22    # 圆角半径
TRANS_LIGHT = "#F6F6F4"  # 暖白键（匹配暖白卡片）
TRANS_DARK  = "#18181A"  # 暗灰键，微蓝避免命中文字抗锯齿


def _tk_loop():
    global _tk_root
    root = tk.Tk(); root.withdraw()
    _tk_root = root
    def check():
        try: _show(_q.get_nowait())
        except queue.Empty: pass
        root.after(80, check)
    root.after(80, check); root.mainloop()

_legacy_tk_started = False
_legacy_tk_start_lock = threading.Lock()


def _ensure_legacy_tk_started():
    global _legacy_tk_started
    if _legacy_tk_started:
        return
    with _legacy_tk_start_lock:
        if not _legacy_tk_started:
            threading.Thread(
                target=_tk_loop,
                name="KnockLegacyPopup",
                daemon=True,
            ).start()
            _legacy_tk_started = True


_render_diag_lock = threading.Lock()
_last_render_snapshot = None


def get_render_diagnostics() -> dict:
    """Return privacy-safe runtime popup render state for diagnostics."""
    backend = _native_backend
    backend_alive = bool(
        backend is not None
        and getattr(backend, "_thread", None) is not None
        and backend._thread.is_alive()
    )
    gpu_blur_available = None
    if backend_alive:
        try:
            gpu_blur_available = bool(backend.has_gpu_blur())
        except Exception:
            gpu_blur_available = False
    with _render_diag_lock:
        last_render = dict(_last_render_snapshot) if isinstance(_last_render_snapshot, dict) else None
    return {
        "native_enabled": bool(USE_NATIVE_POPUP),
        "backend_alive": backend_alive,
        "gpu_blur_available": gpu_blur_available,
        "last_render": last_render,
    }


def _get_native_backend():
    """thread-safe 单例：并发首次调用只创建一个 backend（与 startup lock 配套）。"""
    global _native_backend
    if _native_backend is None:
        with _native_backend_lock:
            if _native_backend is None:
                _native_backend = popup_native.NativePopupBackend()
    return _native_backend


def show_popup(app_name, message="", position="右上", duration=5, sound=True,
               style="auto", rounded=True, icon_char="", icon_path=None,
               proc_name=None, icon_color=None, diagnostic_callback=None,
               popup_scale=1.0, custom_anchor=None, stack_mode="list",
               enter_animation="pop", slide_direction="auto",
               template="macos", translucent=True, blur_opacity=30):
    """对外弹窗入口。迁移期：USE_NATIVE_POPUP=True 走 Native backend；
    Native 路径初始化失败 / thread 死亡 / 提交失败（show 返回 False）时
    记录并回退旧 Tk 队列。"""
    if USE_NATIVE_POPUP:
        try:
            from popup_glass import (
                capture_desktop_backdrop,
                get_frost_params,
                normalize_blur_opacity,
                normalize_popup_template,
                resolve_effective_theme,
                sample_backdrop_luminance,
                should_use_dark_glass,
            )
            from popup_stack_layout import anchor_position, clamp_popup_scale

            tmpl = normalize_popup_template(template)
            eff_style = resolve_effective_theme(style)
            use_glass = bool(translucent)
            g_opacity = normalize_blur_opacity(blur_opacity)

            work_rect, dpi_scale = popup_native.get_target_monitor_geometry(position, custom_anchor)
            user_scale = clamp_popup_scale(popup_scale, default=1.0)
            total_scale = dpi_scale * user_scale
            metrics = get_template_metrics(tmpl, rounded=rounded)
            card_w = max(1, round(metrics["w"] * total_scale))
            card_h = max(1, round(metrics["h"] * total_scale))
            pad_l = max(1, round(metrics["pad"][0] * total_scale))
            pad_r = max(1, round(metrics["pad"][1] * total_scale))
            pad_t = max(1, round(metrics["pad"][2] * total_scale))
            pad_b = max(1, round(metrics["pad"][3] * total_scale))

            backend = _get_native_backend()
            use_gpu_blur = use_glass and backend.has_gpu_blur()
            backdrop_img = None
            backdrop_pad = 0
            dark_glass = (eff_style == "dark")

            if use_glass:
                bx, by = anchor_position(
                    position,
                    card_w + pad_l + pad_r,
                    card_h + pad_t + pad_b,
                    (pad_l, pad_t, card_w, card_h),
                    work_rect,
                    dpi_scale,
                    side_margin=popup_native.SIDE_MARGIN_DIP,
                    top_margin=popup_native.TOP_MARGIN_DIP,
                    custom_anchor=custom_anchor,
                )
                target_cx = bx + pad_l
                target_cy = by + pad_t
                exclude_hwnds = backend.get_active_hwnds()
                if use_gpu_blur:
                    # Only sample fast desktop luminance when in light theme for adaptive contrast
                    bg_luma = None
                    if eff_style != "dark":
                        bg_luma = sample_backdrop_luminance(
                            target_cx, target_cy, card_w, card_h,
                            exclude_hwnds=exclude_hwnds,
                        )
                    dark_glass = should_use_dark_glass(
                        eff_style, bg_luma, translucent=True, blur_opacity=g_opacity
                    )
                else:
                    # CPU frosted fallback when GPU Composition is unavailable
                    backdrop_pad = max(16, round(24 * total_scale))
                    backdrop_img = capture_desktop_backdrop(
                        target_cx - backdrop_pad,
                        target_cy - backdrop_pad,
                        card_w + backdrop_pad * 2,
                        card_h + backdrop_pad * 2,
                        exclude_hwnds=exclude_hwnds,
                    )
                    from popup_glass import compute_image_luminance
                    bg_luma = compute_image_luminance(backdrop_img) if eff_style != "dark" else None
                    dark_glass = should_use_dark_glass(
                        eff_style, bg_luma, translucent=True, blur_opacity=g_opacity
                    )

            frozen_time = _time.strftime("%H:%M", _time.localtime())
            dark_glass_box = [dark_glass]
            backdrop_box = [backdrop_img]

            def _render_variant(hover_state="none", *, override_dark=None, skip_shadow=True):
                dg = dark_glass_box[0] if override_dark is None else bool(override_dark)
                return _render_native_card_layers(
                    app_name, message, eff_style, rounded,
                    icon_char, icon_path, icon_color,
                    scale=dpi_scale, size_scale=user_scale,
                    time_text=frozen_time,
                    skip_shadow=skip_shadow,
                    template=tmpl,
                    translucent=use_glass,
                    blur_opacity=g_opacity,
                    gpu_blur=use_gpu_blur,
                    dark_glass_override=(dg if use_glass else None),
                    backdrop_image=backdrop_box[0],
                    backdrop_pad=backdrop_pad,
                    hover_state=hover_state,
                )

            card_img, shadow_img = _render_variant("none", skip_shadow=False)
            close_rect = _get_close_button_rect(tmpl, total_scale)

            gpu_blur_spec = None
            adaptive_contrast = None
            if use_gpu_blur:
                frost = get_frost_params(g_opacity, dpi_scale=total_scale)
                gpu_blur_spec = {
                    "blur_amount": float(frost["gpu_blur"]),
                    "corner_radius": float(metrics["cr"] * total_scale),
                }
                if eff_style != "dark":
                    adaptive_contrast = {
                        "eff_style": eff_style,
                        "blur_opacity": g_opacity,
                        "dark_glass_box": dark_glass_box,
                        "render_rest": lambda dg: _render_variant("none", override_dark=dg, skip_shadow=True)[0],
                    }

            def _render_hover(hover_state):
                return _render_variant(hover_state, skip_shadow=True)[0]

            dur_ms = int(duration * 1000) if duration and duration > 0 else 0
            ok = backend.show(
                card_img, dur_ms, position,
                card_rect=(pad_l, pad_t,
                           card_img.size[0], card_img.size[1]),
                on_click=(lambda: _open_im_for(
                    app_name, proc_name,
                    diagnostic_callback=diagnostic_callback)),
                on_status=diagnostic_callback,
                shadow_image=shadow_img,
                custom_anchor=custom_anchor,
                stack_mode=stack_mode,
                enter_animation=enter_animation,
                slide_direction=slide_direction,
                close_rect=close_rect,
                render_hover=_render_hover,
                hover_shows_close=(tmpl == "macos"),
                gpu_blur_spec=gpu_blur_spec,
                adaptive_contrast=adaptive_contrast,
            )
            if not ok:
                raise RuntimeError("native submission failed")
            if use_glass and not use_gpu_blur and diagnostic_callback is not None:
                try:
                    diagnostic_callback("popup_gpu_blur_fallback", None)
                except Exception:
                    pass

            render_snapshot = {
                "template": tmpl,
                "theme": eff_style,
                "translucent": use_glass,
                "blur_mode": ("gpu" if use_gpu_blur else "cpu_fallback") if use_glass else "solid",
                "blur_opacity": g_opacity,
                "dark_glass": bool(dark_glass),
                "position": position,
                "stack_mode": stack_mode if stack_mode in ("list", "stack") else "list",
                "animation": enter_animation if enter_animation in ("pop", "slide", "fade") else "pop",
                "slide_direction": slide_direction if slide_direction in ("auto", "top", "bottom", "left", "right") else "auto",
                "dpi_scale": round(float(dpi_scale), 2),
                "popup_scale": round(float(user_scale), 2),
                "card_w": int(card_img.size[0]),
                "card_h": int(card_img.size[1]),
            }
            with _render_diag_lock:
                global _last_render_snapshot
                _last_render_snapshot = dict(render_snapshot)

            sound_result = "disabled" if not sound else "played"
            if sound:
                try:
                    winsound.MessageBeep(winsound.MB_ICONASTERISK)
                except Exception:
                    sound_result = "failed"
            return {"submission": "native_accepted", "sound": sound_result, "render": render_snapshot}
        except Exception as e:
            if diagnostic_callback is not None:
                try:
                    diagnostic_callback("popup_native_backend_failed", None)
                except Exception:
                    pass
            print(f"[popup] native backend error, using Tk fallback: {e}")
    # 旧 Tk backend（v1.4.6 已发布逻辑，保留至 Native 全部验收后删除）
    _ensure_legacy_tk_started()
    _q.put((app_name, message, position, duration, sound, style, rounded,
            icon_char, icon_path, proc_name, icon_color))
    return {"submission": "legacy_queued", "sound": "deferred"}


def _popup_avatar_from_cache(icon_path, size):
    """Render full-size icon artwork even from old 128-in-256 avatar caches.

    The cached file stays unmodified. Real icons never receive gray/color
    circular backgrounds; only the text-only fallback does.
    """
    with Image.open(icon_path) as image:
        avatar = image.convert('RGBA')
    bounds = avatar.getchannel('A').point(lambda a: 255 if a > 3 else 0).getbbox()
    if bounds is not None:
        fraction = min((bounds[2] - bounds[0]) / avatar.width,
                       (bounds[3] - bounds[1]) / avatar.height)
        if fraction < 0.80:
            avatar = avatar.crop(bounds)
    avatar.thumbnail((size, size), resample=Image.Resampling.LANCZOS)
    # Existing 128px content is displayed at the target frame size even if
    # the enclosing cached PNG used to have large transparent margins.
    if avatar.width < size or avatar.height < size:
        ratio = min(size / avatar.width, size / avatar.height)
        avatar = avatar.resize((max(1, round(avatar.width * ratio)),
                                max(1, round(avatar.height * ratio))),
                               Image.Resampling.LANCZOS)
    tile = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    tile.alpha_composite(avatar, ((size-avatar.width)//2, (size-avatar.height)//2))
    return tile


def _rgb(h): return tuple(int(h.lstrip('#')[i:i+2],16) for i in (0,2,4))


def _font(sz, *, bold=False, emoji=False):
    return load_windows_font(sz, bold=bold, emoji=emoji)


def _draw_avatar_glyph(draw, center_x, center_y, glyph, font_size, app_name):
    """Render fallback avatar glyph centered at (center_x, center_y) safely.

    If emoji font loading or FreeType glyph rendering fails on the host OS,
    falls back to a plain character/title initial so notification display never crashes.
    """
    is_emoji = any(ord(c) >= 0x1F000 for c in glyph)
    try:
        fb = _font(font_size, emoji=is_emoji)
        bb = draw.textbbox((0, 0), glyph, font=fb)
        tw = bb[2] - bb[0]
        th = bb[3] - bb[1]
        draw.text(
            (center_x - tw // 2 - bb[0], center_y - th // 2 - bb[1]),
            glyph,
            fill=(255, 255, 255, 255),
            font=fb,
        )
    except Exception:
        safe_char = next((c for c in (app_name or "") if ord(c) < 0x1F000), "?")
        fb = _font(font_size)
        bb = draw.textbbox((0, 0), safe_char, font=fb)
        tw = bb[2] - bb[0]
        th = bb[3] - bb[1]
        draw.text(
            (center_x - tw // 2 - bb[0], center_y - th // 2 - bb[1]),
            safe_char,
            fill=(255, 255, 255, 255),
            font=fb,
        )


# ==================== Native backend（v1.4.7 Phase 1A 迁移期） ====================
# 阴影/透明边距参数锁定自 Phase 0.2 人工验收，勿调。
# 主体视觉（图标/字体/配色/圆角）沿用旧 _render_banner 的产品参数。

_NATIVE_CARD_W, _NATIVE_CARD_H = BANNER_W, BANNER_H   # 440 x 96
_NATIVE_PAD = (40, 40, 36, 44)                        # L R T B（锁定）
_NATIVE_BLUR = 16      # px（锁定）
_NATIVE_OFFSET_Y = 3   # px（锁定）
_NATIVE_PEAK = 40      # alpha 0-255（锁定）
_NATIVE_S = 4          # supersampling（锁定）
_NATIVE_CR = CR        # 正式 popup 圆角 22（产品参数优先）

# ---- Phase 1B 布局参数（卡片内坐标，final px） ----
_NATIVE_ICON_SIZE = 48          # 图标边长
_NATIVE_ICON_X = 18             # 卡片内左偏移
_NATIVE_ICON_Y = 24             # 卡片内顶部偏移
_NATIVE_TEXT_X = 80             # 卡片内左偏移（= 18 + 48 + 14 gap）
_NATIVE_TITLE_Y = 24            # 卡片内
_NATIVE_BODY_Y = 52             # 卡片内
_NATIVE_RIGHT_PAD = 18          # 时间右内边距


def _emit_click_diag(diagnostic_callback, event, code=None):
    if diagnostic_callback is None:
        return
    try:
        diagnostic_callback(event, code)
    except Exception:
        pass


def _open_im_for(app_name, proc_name, diagnostic_callback=None):
    """点击弹窗 → 打开对应 IM 窗口（Tk 与 Native backend 共享的实现）。

    由 Click Worker 线程调用（Native）或 Tk 线程调用（旧 backend），
    不在 WNDPROC 内直接执行。激活失败会打印诊断（开发期，仅 HWND 数值）。

    v1.4.7 W2.1+: 微信专用恢复策略（隐藏/最小化时走 UIA tray/taskbar invoke，
    避免 ShowWindow 制造白窗；UIA 失败时禁止强制恢复）。
    """
    import time as _t
    t0 = _t.time()
    print(f"[click] OPEN_IM_BEGIN proc={proc_name}")
    if not proc_name:
        return
    import ctypes, ctypes.wintypes as _wt, win32gui, win32con, psutil, win32process
    from core_settings import get_equivalent_process_names
    user32 = ctypes.windll.user32
    eq_names = get_equivalent_process_names(proc_name)

    def _enum(hwnd, wins):
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            pname = psutil.Process(pid).name().casefold()
            if pname in eq_names:
                title = win32gui.GetWindowText(hwnd)
                wins.append((hwnd, title))
        except Exception:
            pass

    def _rect_dims(hwnd):
        try:
            r = win32gui.GetWindowRect(hwnd)
            return max(0, r[2] - r[0]), max(0, r[3] - r[1])
        except Exception:
            return 0, 0

    def _rect_area(hwnd):
        w, h = _rect_dims(hwnd)
        return w * h

    t1 = _t.time()
    wins = []
    win32gui.EnumWindows(_enum, wins)
    t2 = _t.time()
    print(f"[click] ENUM_END {int((t2 - t1) * 1000)}ms candidates={len(wins)}")
    if wins:
        # 1) 优先：可见 + 标题含软件名 + 面积大
        visible_name = [(h, t) for h, t in wins
            if win32gui.IsWindowVisible(h) and app_name in t]
        if visible_name:
            best = max(visible_name, key=lambda x: _rect_area(x[0]))[0]
        else:
            # 2) 次选：标题含软件名（可能最小化到托盘）
            named = [(h, t) for h, t in wins if app_name in t and
                not any(w in t for w in ["Tray", "TrayIcon", "MessageWindow",
                                          "NotifyIcon", "GDI+", "Default IME"])]
            if named:
                best = max(named, key=lambda x: _rect_area(x[0]))[0]
            else:
                # 3) 兜底：面积最大的可见窗口（跳过 1x1 隐藏宿主窗口）
                visible = [(h, t) for h, t in wins if win32gui.IsWindowVisible(h)]
                substantive = [x for x in visible
                               if _rect_dims(x[0])[0] > 16 and _rect_dims(x[0])[1] > 16]
                pool = substantive or visible
                if pool:
                    best = max(pool, key=lambda x: _rect_area(x[0]))[0]
                else:
                    best = wins[0][0]

        # ---- 微信专用恢复策略（W2.1+） ----
        # 微信隐藏到托盘 / 最小化时，ShowWindow 系列会绕过微信自身的
        # Qt restore 流程导致白窗（W0/W1 实机验证）。改为 UIA tray/taskbar invoke，
        # 由微信自己恢复；UIA 失败时禁止强制恢复（"没反应"比白窗安全）。
        is_wechat = proc_name.lower() == "weixin.exe"
        if is_wechat:
            vis_now = win32gui.IsWindowVisible(best)
            icon_now = win32gui.IsIconic(best)
            if vis_now and not icon_now:
                # Case A: 正常可见（可能被遮挡）→ 现有 foreground 路径
                print("[click] WECHAT_RESTORE: state=visible -> foreground path")
            else:
                # Case B/C: 托盘隐藏 / 最小化 → UIA tray/taskbar invoke
                print("[click] WECHAT_RESTORE: "
                      f"state={'hidden' if not vis_now else 'minimized'} "
                      "-> tray UIA")
                try:
                    import win_tray_uia
                    uia_ok = win_tray_uia.invoke_tray_icon(
                        ("微信", "WeChat"),
                        allow_taskbar_button=bool(vis_now and icon_now),
                    )
                except Exception as e:
                    uia_ok = False
                    print(f"[click] WECHAT_RESTORE: UIA exception {e}")
                if not uia_ok:
                    print("[click] WECHAT_RESTORE: UIA failed - "
                          "skip force restore (no white window)")
                    _emit_click_diag(diagnostic_callback, "popup_click_activate_failed", "wechat_uia_failed")
                    return
                print("[click] WECHAT_RESTORE: tray UIA invoked - verifying")
                # 只读验证：微信是否自己恢复可见（最多 ~1s，不强制 foreground）
                waited = 0.0
                for step in (0.1, 0.2, 0.4, 0.3):
                    _t.sleep(step)
                    waited += step
                    if not win32gui.IsWindow(best):
                        print("[click] WECHAT_RESTORE: hwnd gone, re-select")
                        break
                    if win32gui.IsWindowVisible(best) and not win32gui.IsIconic(best):
                        print(f"[click] WECHAT_RESTORE: visible after "
                              f"{int(waited * 1000)}ms")
                        break
                _emit_click_diag(diagnostic_callback, "popup_click_activate_ok", "wechat_uia")
                print("[click] WECHAT_RESTORE: done")
                return

        # 激活序列（Native popup 为 NOACTIVATE，进程非前台时 SetForegroundWindow
        # 会被前台锁拒绝：先模拟 Alt 键释放锁，再执行完整激活链）
        t3 = _t.time()
        try:
            user32.keybd_event(0x12, 0, 0, 0)    # VK_MENU down（释放前台锁）
            user32.keybd_event(0x12, 0, 2, 0)    # VK_MENU up
            user32.AllowSetForegroundWindow(-1)
            if win32gui.IsIconic(best):
                win32gui.ShowWindow(best, win32con.SW_RESTORE)
            elif not win32gui.IsWindowVisible(best):
                win32gui.ShowWindow(best, win32con.SW_SHOWNORMAL)
            r1 = user32.SetForegroundWindow(_wt.HWND(best))
            user32.BringWindowToTop(_wt.HWND(best))
            user32.SwitchToThisWindow(_wt.HWND(best), True)
        except Exception:
            r1 = 0
        t4 = _t.time()
        try:
            fg = user32.GetForegroundWindow()
        except Exception:
            fg = 0
        _emit_click_diag(
            diagnostic_callback,
            "popup_click_activate_ok" if r1 else "popup_click_activate_failed",
            "foreground" if r1 else "set_foreground_zero",
        )
        print(f"[click] ACTIVATE result={r1} target=0x{best:x} "
              f"fg=0x{fg:x} {int((t4 - t3) * 1000)}ms")
    else:
        _emit_click_diag(diagnostic_callback, "popup_click_activate_failed", "no_window")
    print(f"[click] OPEN_IM_END {int((_t.time() - t0) * 1000)}ms")


POPUP_TEMPLATE_SPECS = {
    # Authentic macOS-inspired rounded notification banner (original Knock proportions)
    "macos": {
        "w": _NATIVE_CARD_W,
        "h": _NATIVE_CARD_H,
        "cr": _NATIVE_CR,
        "pad": _NATIVE_PAD,
        "blur": _NATIVE_BLUR,
        "offset_y": _NATIVE_OFFSET_Y,
        "peak": _NATIVE_PEAK,
        "close_dip": (0, 0, 24, 24),
    },
    # Windows 11 native Fluent 2 Toast (364px width, 8px OverlayCornerRadius, 16px pad)
    "win11": {
        "w": 364,
        "h": 94,
        "cr": 8,
        "pad": (32, 32, 28, 36),
        "blur": 14,
        "offset_y": 4,
        "peak": 38,
        "close_dip": (326, 11, 354, 39),
    },
}


def get_template_metrics(template: str = "macos", *, rounded: bool = True) -> dict:
    from popup_glass import normalize_popup_template
    tmpl = normalize_popup_template(template)
    spec = dict(POPUP_TEMPLATE_SPECS[tmpl])
    if not rounded:
        spec["cr"] = 0
    return spec


def _get_close_button_rect(template: str, render_scale: float) -> tuple[int, int, int, int]:
    spec = get_template_metrics(template)
    x1, y1, x2, y2 = spec["close_dip"]
    return (
        round(x1 * render_scale),
        round(y1 * render_scale),
        round(x2 * render_scale),
        round(y2 * render_scale),
    )


def _truncate_text(draw, text: str, font, max_w: int) -> str:
    if not text or max_w <= 0:
        return text or ""
    bb = draw.textbbox((0, 0), text, font=font)
    if (bb[2] - bb[0]) <= max_w:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    best = ell
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = text[:mid].rstrip() + ell
        cbb = draw.textbbox((0, 0), cand, font=font)
        if (cbb[2] - cbb[0]) <= max_w:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _draw_crisp_x(draw, cx: float, cy: float, half: float, color, width: int):
    draw.line([(cx - half, cy - half), (cx + half, cy + half)], fill=color, width=width)
    draw.line([(cx + half, cy - half), (cx - half, cy + half)], fill=color, width=width)


def _draw_text_adaptive(draw, pos, text, fill, font, *, liquid_halo: bool, dark: bool, px_scale: float):
    if liquid_halo:
        halo_col = (0, 0, 0, 95) if dark else (255, 255, 255, 130)
        off = max(1, round(0.8 * px_scale))
        draw.text((pos[0], pos[1] + off), text, fill=halo_col, font=font)
    draw.text(pos, text, fill=fill, font=font)


def _composite_icon_badge(target_img, icon_path, icon_char, icon_col, app_name,
                          x: int, y: int, size: int, px_scale: float, *, small: bool = False):
    if icon_path and os.path.exists(icon_path):
        try:
            icon_square = _popup_avatar_from_cache(icon_path, size)
            target_img.alpha_composite(icon_square, (x, y))
            return
        except Exception:
            pass
    ib = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ib_draw = ImageDraw.Draw(ib)
    pad2 = max(1, round((1 if small else 2) * px_scale))
    if small:
        ib_draw.rounded_rectangle(
            [pad2, pad2, size - pad2, size - pad2],
            radius=max(2, round(4 * px_scale)),
            fill=icon_col,
        )
    else:
        ib_draw.ellipse([pad2, pad2, size - pad2, size - pad2], fill=icon_col)
    ch_ = icon_char if icon_char else (app_name[0] if app_name else "?")
    if small:
        fs2 = max(1, round((9 if len(ch_) > 1 else 10.5) * px_scale))
    else:
        fs2 = max(1, round((16 if len(ch_) > 1 else 22) * px_scale))
    _draw_avatar_glyph(ib_draw, size // 2, size // 2, ch_, fs2, app_name)
    target_img.alpha_composite(ib, (x, y))


def _render_native_card_layers(app_name, message, style, rounded, icon_char,
                               icon_path, icon_color=None, scale=1.0, size_scale=1.0,
                               time_text=None, skip_shadow=False,
                               template="macos", translucent=False,
                               blur_opacity=50, gpu_blur=False,
                               dark_glass_override=None,
                               backdrop_image=None, backdrop_pad=0,
                               hover_state="none"):
    """Render separated (card_img, shadow_img) layers for Win32 click-through.

    Supports 2 refined templates ('macos', 'win11'), unified Light/Dark theme
    resolution ('auto'/'light'/'dark'), real-time GPU frosted blur composition
    (semi-transparent tint + 100% opaque foreground icons/text), adaptive dark/light
    backdrop text contrast, and hover-aware independent close ('x') buttons.
    """
    from PIL import ImageChops, ImageFilter
    from popup_glass import (
        get_frost_params,
        normalize_popup_template,
        render_frosted_fallback_surface,
        resolve_effective_theme,
    )
    from popup_stack_layout import clamp_popup_scale

    tmpl = normalize_popup_template(template)
    eff_theme = resolve_effective_theme(style)
    use_glass = bool(translucent)
    is_dark = (
        bool(dark_glass_override)
        if (use_glass and dark_glass_override is not None)
        else (eff_theme == "dark")
    )

    dpi_scale = max(1.0, float(scale or 1.0))
    user_scale = clamp_popup_scale(size_scale, default=1.0)
    render_scale = dpi_scale * user_scale

    metrics = get_template_metrics(tmpl, rounded=rounded)
    card_w = max(1, round(metrics["w"] * render_scale))
    card_h = max(1, round(metrics["h"] * render_scale))
    pad_l = max(1, round(metrics["pad"][0] * render_scale))
    pad_r = max(1, round(metrics["pad"][1] * render_scale))
    pad_t = max(1, round(metrics["pad"][2] * render_scale))
    pad_b = max(1, round(metrics["pad"][3] * render_scale))
    win_w = card_w + pad_l + pad_r
    win_h = card_h + pad_t + pad_b

    # Keep ~4x DIP effective supersampling while bounding 4K render cost.
    if render_scale <= 1.25:
        S = _NATIVE_S        # 4x
    elif render_scale <= 1.75:
        S = 3                # 3x * 1.5 = 4.5x DIP
    else:
        S = 2                # 2x * 2.0 = 4.0x DIP

    W, H = win_w * S, win_h * S
    cw, ch = card_w * S, card_h * S
    cx, cy = pad_l * S, pad_t * S
    cr_dip = metrics["cr"]
    cr_final = cr_dip * render_scale
    cr = round(cr_final * S)
    blur = metrics["blur"] * render_scale * S
    offset = round(metrics["offset_y"] * render_scale * S)
    peak = metrics["peak"]

    icon_hex = (icon_color if isinstance(icon_color, str) and
                re.fullmatch(r"#[0-9a-fA-F]{6}", icon_color)
                else APP_COLORS.get(app_name, DEFAULT_APP_COLOR))
    icon_col = _rgb(icon_hex)

    # ---- Shadow layer ----
    if skip_shadow:
        shadow_img = None
    else:
        mask = Image.new("L", (W, H), 0)
        if cr > 0:
            ImageDraw.Draw(mask).rounded_rectangle(
                [cx, cy + offset, cx + cw - 1, cy + offset + ch - 1],
                radius=cr, fill=255)
        else:
            ImageDraw.Draw(mask).rectangle(
                [cx, cy + offset, cx + cw - 1, cy + offset + ch - 1],
                fill=255)
        blurred = mask.filter(ImageFilter.GaussianBlur(blur))
        shadow_alpha = blurred.point(lambda v: int(v * peak / 255.0))
        inset = S
        if cr > 0:
            ImageDraw.Draw(shadow_alpha).rounded_rectangle(
                [cx + inset, cy + inset, cx + cw - 1 - inset, cy + ch - 1 - inset],
                radius=max(0, cr - inset), fill=0)
        else:
            ImageDraw.Draw(shadow_alpha).rectangle(
                [cx + inset, cy + inset, cx + cw - 1 - inset, cy + ch - 1 - inset],
                fill=0)
        shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        shadow.putalpha(shadow_alpha)
        shadow_img = shadow.resize((win_w, win_h), Image.Resampling.LANCZOS)

    # ---- Card surface (GPU translucent tint OR CPU frosted fallback OR solid card) ----
    if use_glass:
        frost = get_frost_params(blur_opacity, dpi_scale=render_scale)
        if gpu_blur:
            tint_rgb = (26, 28, 34) if is_dark else (246, 248, 252)
            base_surface = Image.new("RGBA", (card_w, card_h), (*tint_rgb, int(frost["tint_alpha"])))
        else:
            base_surface = render_frosted_fallback_surface(
                backdrop_image,
                card_w,
                card_h,
                backdrop_pad,
                dark_glass=is_dark,
                opacity_pct=blur_opacity,
                dpi_scale=render_scale,
            )
    else:
        if tmpl == "win11":
            cf = (44, 44, 46, 255) if is_dark else (244, 246, 250, 255)
        else:
            cf = (30, 30, 30, 255) if is_dark else (252, 251, 249, 255)
        base_surface = Image.new("RGBA", (card_w, card_h), cf)

    # Exact outer silhouette mask (BOX downsample has zero Lanczos ringing,
    # guaranteeing alpha == 0 outside rounded corners for OS click-through).
    card_mask_4x = Image.new("L", (cw, ch), 0)
    if cr > 0:
        ImageDraw.Draw(card_mask_4x).rounded_rectangle(
            [0, 0, cw - 1, ch - 1], radius=cr, fill=255)
    else:
        ImageDraw.Draw(card_mask_4x).rectangle(
            [0, 0, cw - 1, ch - 1], fill=255)

    # Foreground overlay rendered at S-times supersampling for razor-sharp typography/borders/icons
    fg_4x = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    draw = ImageDraw.Draw(fg_4x)
    px_scale = render_scale * S
    ts = _time.strftime("%H:%M", _time.localtime()) if time_text is None else str(time_text)
    msg_text = message or "可能有新消息！"

    # Crisp 1px surface border
    if tmpl == "win11":
        border_col = (255, 255, 255, 42 if use_glass else 28) if is_dark else (0, 0, 0, 26)
        border_w = max(S, round(1.0 * px_scale))
        if cr > 0:
            draw.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=cr, outline=border_col, width=border_w)
        else:
            draw.rectangle([0, 0, cw - 1, ch - 1], outline=border_col, width=border_w)
    elif use_glass:
        border_col = (255, 255, 255, 46) if is_dark else (0, 0, 0, 22)
        border_w = max(S, round(1.0 * px_scale))
        if cr > 0:
            draw.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=cr, outline=border_col, width=border_w)
        else:
            draw.rectangle([0, 0, cw - 1, ch - 1], outline=border_col, width=border_w)

    # ---- Template-specific foreground layout ----
    if tmpl == "win11":
        # Windows 11 native Fluent 2 toast (364 x 94 DIP, 8 DIP corners, 16 DIP pad):
        # Slightly enlarged 20x20 header icon + bold 14.5 DIP app name + lighter regular gray message.
        app_fg = (255, 255, 255, 255) if is_dark else (22, 22, 26, 255)
        body_fg = (220, 222, 228, 255) if (is_dark and use_glass) else ((192, 192, 198, 255) if is_dark else ((82, 84, 92, 255) if use_glass else (104, 104, 112, 255)))
        time_fg = (194, 196, 204, 255) if (is_dark and use_glass) else ((152, 152, 160, 255) if is_dark else ((98, 100, 108, 255) if use_glass else (122, 122, 130, 255)))

        ico_sz = max(1, round(20 * px_scale))
        ix = round(16 * px_scale)
        iy = round(15 * px_scale)
        _composite_icon_badge(fg_4x, icon_path, icon_char, icon_col, app_name,
                              ix, iy, ico_sz, px_scale, small=True)

        f_app = _font(max(1, round(14.5 * px_scale)), bold=True)
        f_time = _font(max(1, round(11.5 * px_scale)))
        f_body = _font(max(1, round(13.5 * px_scale)), bold=False)

        # Close button top-right (28x28 DIP Fluent 2 tile with crisp hover & pressed states)
        bx1, by1, bx2, by2 = [round(v * px_scale) for v in metrics["close_dip"]]
        btn_rad = round(5 * px_scale)
        btn_bw = max(S, round(1.0 * px_scale))
        if hover_state == "close_pressed":
            btn_bg = (255, 255, 255, 116) if is_dark else (0, 0, 0, 76)
            btn_ol = (255, 255, 255, 128) if is_dark else (0, 0, 0, 56)
            draw.rounded_rectangle(
                [bx1, by1, bx2, by2], radius=btn_rad, fill=btn_bg, outline=btn_ol, width=btn_bw
            )
            x_col = (255, 255, 255, 255) if is_dark else (12, 12, 16, 255)
            x_arm = 4.0 * px_scale
            x_w = max(S, round(1.55 * px_scale))
        elif hover_state == "close":
            btn_bg = (255, 255, 255, 72) if is_dark else (0, 0, 0, 44)
            btn_ol = (255, 255, 255, 82) if is_dark else (0, 0, 0, 34)
            draw.rounded_rectangle(
                [bx1, by1, bx2, by2], radius=btn_rad, fill=btn_bg, outline=btn_ol, width=btn_bw
            )
            x_col = (255, 255, 255, 255) if is_dark else (18, 18, 22, 255)
            x_arm = 4.7 * px_scale
            x_w = max(S, round(1.55 * px_scale))
        else:
            x_col = (212, 214, 222, 240) if is_dark else (86, 86, 94, 235)
            x_arm = 4.5 * px_scale
            x_w = max(S, round(1.35 * px_scale))
        _draw_crisp_x(
            draw,
            (bx1 + bx2) * 0.5,
            (by1 + by2) * 0.5,
            x_arm,
            x_col,
            x_w,
        )

        # Timestamp left of close button
        right_limit = bx1 - round(10 * px_scale)
        if ts:
            tbb = draw.textbbox((0, 0), ts, font=f_time)
            tw = tbb[2] - tbb[0]
            tx_pos = right_limit - tw
            draw.text((tx_pos, round(17.5 * px_scale)), ts, fill=time_fg, font=f_time)
            app_max_w = max(round(60 * px_scale), tx_pos - round(52 * px_scale))
        else:
            app_max_w = max(round(60 * px_scale), right_limit - round(52 * px_scale))

        app_label = _truncate_text(draw, app_name, f_app, app_max_w)
        draw.text((round(44 * px_scale), round(15 * px_scale)), app_label, fill=app_fg, font=f_app)

        body_max_w = cw - round(32 * px_scale)
        body_label = _truncate_text(draw, msg_text, f_body, body_max_w)
        draw.text((round(16 * px_scale), round(50 * px_scale)), body_label, fill=body_fg, font=f_body)

    else:
        # macOS rounded banner (440 x 96 DIP, 22 DIP corners, hover circular 'x' on top-left)
        tf = (255, 255, 255, 255) if is_dark else (24, 24, 28, 255)
        sf = (224, 226, 234, 255) if (is_dark and use_glass) else ((180, 180, 185, 255) if is_dark else ((82, 84, 92, 255) if use_glass else (122, 122, 122, 255)))
        tif = (196, 198, 206, 255) if (is_dark and use_glass) else ((152, 152, 157, 255) if is_dark else ((98, 100, 108, 255) if use_glass else (152, 152, 157, 255)))

        ico_size = max(1, round(_NATIVE_ICON_SIZE * px_scale))
        ix = round(_NATIVE_ICON_X * px_scale)
        iy = round(_NATIVE_ICON_Y * px_scale)
        _composite_icon_badge(fg_4x, icon_path, icon_char, icon_col, app_name,
                              ix, iy, ico_size, px_scale, small=False)

        tx = round(_NATIVE_TEXT_X * px_scale)
        title_y = round(_NATIVE_TITLE_Y * px_scale)
        body_y = round(_NATIVE_BODY_Y * px_scale)
        time_x_right = cw - round(_NATIVE_RIGHT_PAD * px_scale)

        fn = _font(max(1, round(17 * px_scale)), bold=True)
        fm = _font(max(1, round(13 * px_scale)))
        ft = _font(max(1, round(11 * px_scale)))

        if ts:
            tb = draw.textbbox((0, 0), ts, font=ft)
            ts_x = time_x_right - (tb[2] - tb[0])
            draw.text((ts_x, title_y), ts, fill=tif, font=ft)
            title_max_w = max(round(100 * px_scale), ts_x - tx - round(10 * px_scale))
        else:
            title_max_w = cw - tx - round(_NATIVE_RIGHT_PAD * px_scale)

        title_label = _truncate_text(draw, app_name, fn, title_max_w)
        body_label = _truncate_text(draw, msg_text, fm, cw - tx - round(_NATIVE_RIGHT_PAD * px_scale))
        draw.text((tx, title_y), title_label, fill=tf, font=fn)
        draw.text((tx, body_y), body_label, fill=sf, font=fm)

        # Authentic macOS hover close pill: circular 'x' floating on top-left corner shoulder
        if hover_state in ("card", "close", "close_pressed"):
            pill_cx = round(12 * px_scale)
            pill_cy = round(12 * px_scale)
            pill_r = round(9.5 * px_scale)
            halo_r = pill_r + round(1.2 * px_scale)
            draw.ellipse(
                [pill_cx - halo_r, pill_cy - halo_r + round(0.8 * px_scale),
                 pill_cx + halo_r, pill_cy + halo_r + round(0.8 * px_scale)],
                fill=(0, 0, 0, 42),
            )
            if hover_state == "close_pressed":
                p_bg = (112, 112, 120, 255) if is_dark else (202, 208, 216, 255)
                p_ring = (255, 255, 255, 115) if is_dark else (0, 0, 0, 58)
                p_x = (255, 255, 255, 255) if is_dark else (18, 18, 22, 255)
                p_arm = 3.1 * px_scale
            elif hover_state == "close":
                p_bg = (82, 82, 88, 250) if is_dark else (228, 232, 238, 252)
                p_ring = (255, 255, 255, 85) if is_dark else (0, 0, 0, 42)
                p_x = (255, 255, 255, 255) if is_dark else (28, 28, 30, 255)
                p_arm = 3.6 * px_scale
            else:
                p_bg = (62, 62, 68, 240) if is_dark else (246, 247, 249, 248)
                p_ring = (255, 255, 255, 58) if is_dark else (0, 0, 0, 32)
                p_x = (225, 225, 230, 255) if is_dark else (92, 92, 98, 255)
                p_arm = 3.6 * px_scale
            draw.ellipse(
                [pill_cx - pill_r, pill_cy - pill_r, pill_cx + pill_r, pill_cy + pill_r],
                fill=p_bg, outline=p_ring, width=max(S, round(1.0 * px_scale)),
            )
            _draw_crisp_x(draw, pill_cx, pill_cy, p_arm, p_x, max(S, round(1.4 * px_scale)))
            ImageDraw.Draw(card_mask_4x).ellipse(
                [pill_cx - halo_r, pill_cy - halo_r, pill_cx + halo_r, pill_cy + halo_r + round(1.0 * px_scale)],
                fill=255,
            )

    fg_final = fg_4x.resize((card_w, card_h), Image.Resampling.LANCZOS)
    card_img = Image.alpha_composite(base_surface, fg_final)
    card_alpha = card_mask_4x.resize((card_w, card_h), Image.Resampling.BOX)
    if use_glass and gpu_blur:
        # Preserve semi-transparent glass field alpha while clipping corners strictly to 0
        # and keeping foreground icons/text/borders at full alpha=255.
        final_alpha = ImageChops.multiply(card_img.getchannel("A"), card_alpha)
        card_img.putalpha(final_alpha)
    else:
        card_img.putalpha(card_alpha)
    return card_img, shadow_img


def _render_native_card(app_name, message, style, rounded, icon_char,
                        icon_path, icon_color=None, scale=1.0, size_scale=1.0):
    """正式视觉（沿用 _render_banner 的图标/字体/配色）+ Native 阴影。
    返回最终尺寸 RGBA PIL 图（scale=1.0, size_scale=1.0 时 520x176，含透明边距与柔和阴影）。"""
    from popup_stack_layout import clamp_popup_scale
    dpi_scale = max(1.0, float(scale or 1.0))
    user_scale = clamp_popup_scale(size_scale, default=1.0)
    render_scale = dpi_scale * user_scale
    card_img, shadow_img = _render_native_card_layers(
        app_name, message, style, rounded, icon_char, icon_path, icon_color,
        scale=dpi_scale, size_scale=user_scale)
    pad_l = max(1, round(_NATIVE_PAD[0] * render_scale))
    pad_t = max(1, round(_NATIVE_PAD[2] * render_scale))
    composed = shadow_img.copy()
    composed.alpha_composite(card_img, (pad_l, pad_t))
    return composed


def _render_banner(app_name, message, style, rounded, icon_char, icon_path, icon_color=None):
    icon_hex = (icon_color if isinstance(icon_color, str) and
                re.fullmatch(r"#[0-9a-fA-F]{6}", icon_color)
                else APP_COLORS.get(app_name, DEFAULT_APP_COLOR))
    icon_col = _rgb(icon_hex)

    if style == "dark":
        cf,tf,sf,tif=(30,30,30,255),(255,255,255,255),(180,180,185,255),(152,152,157,255)
        trans_hex = TRANS_DARK
    else:
        cf,tf,sf,tif=(252,251,249,255),(29,29,31,255),(122,122,122,255),(152,152,157,255)
        trans_hex = TRANS_LIGHT

    trans_rgb = _rgb(trans_hex)
    w2, h2 = CW * S, CH * S
    img = Image.new("RGBA", (w2, h2), trans_rgb + (255,))

    cr2 = CR * S
    draw = ImageDraw.Draw(img)
    bx2, by2 = SHADOW_SZ * S, SHADOW_SZ * S
    bw2, bh2 = BANNER_W * S, BANNER_H * S

    if rounded:
        draw.rounded_rectangle([bx2, by2, bx2 + bw2, by2 + bh2],
                               radius=cr2, fill=cf)
    else:
        draw.rectangle([bx2, by2, bx2 + bw2, by2 + bh2], fill=cf)

    ico_r2 = 23 * S
    icx2 = SHADOW_SZ * S + 40 * S
    icy2 = SHADOW_SZ * S + (BANNER_H * S) // 2
    icon_size2 = ico_r2 * 2

    if icon_path and os.path.exists(icon_path):
        try:
            icon_square = _popup_avatar_from_cache(icon_path, icon_size2)
            img.alpha_composite(icon_square, (icx2 - ico_r2, icy2 - ico_r2))
        except Exception:
            icon_path = None

    if not icon_path:
        ib = Image.new("RGBA", (160 * S, 160 * S), (0, 0, 0, 0))
        ib_draw = ImageDraw.Draw(ib)
        pad2 = 4 * S
        ib_draw.ellipse([pad2, pad2, 160 * S - pad2, 160 * S - pad2], fill=icon_col)
        ch = icon_char if icon_char else (app_name[0] if app_name else "?")
        fs2 = (52 if len(ch) > 1 else 72) * S
        _draw_avatar_glyph(ib_draw, 80 * S, 80 * S, ch, fs2, app_name)
        ico_img = ib.resize((icon_size2, icon_size2), resample=Image.LANCZOS)
        img.paste(ico_img, (icx2 - ico_r2, icy2 - ico_r2), ico_img)

    tx2 = SHADOW_SZ * S + ico_r2 * 2 + 16 * S + 16 * S
    fn = _font(17 * S, bold=True)
    fm = _font(13 * S); ft = _font(11 * S)
    draw.text((tx2, SHADOW_SZ * S + 22 * S), app_name, fill=tf, font=fn)
    draw.text((tx2, SHADOW_SZ * S + 50 * S), message or "可能有新的消息！", fill=sf, font=fm)
    ts = _time.strftime("%H:%M", _time.localtime())
    tb = draw.textbbox((0, 0), ts, font=ft)
    draw.text((SHADOW_SZ * S + BANNER_W * S - 18 * S - (tb[2] - tb[0]),
               SHADOW_SZ * S + 24 * S), ts, fill=tif, font=ft)

    return img.resize((CW, CH), resample=Image.LANCZOS), trans_hex


def _show(args):
    app_name, message, position, duration, sound, style, rounded, icon_char, icon_path, proc_name, icon_color = args

    img, trans = _render_banner(app_name, message, style, rounded, icon_char, icon_path, icon_color)
    tk_img = ImageTk.PhotoImage(img)

    win = tk.Toplevel(); win.overrideredirect(True); win.attributes("-topmost", True)
    win.attributes("-transparentcolor", trans); win.configure(bg=trans)
    lbl = tk.Label(win, image=tk_img, bg=trans, borderwidth=0); lbl.image = tk_img; lbl.pack()

    scr_w = win.winfo_screenwidth(); scr_h = win.winfo_screenheight(); m = 6
    if position == "右下": px, py = scr_w - CW - m, scr_h - CH - m - 40
    elif position == "左下": px, py = m, scr_h - CH - m - 40
    elif position == "右上": px, py = scr_w - CW - m, m + 40
    elif position == "左上": px, py = m, m + 40
    else: px, py = scr_w - CW - m, scr_h - CH - m - 40

    is_left = "左" in position

    STACK_GAP_Y, STACK_GAP_X = 10, 10
    n_existing = len(_popup_stack)
    x_dir = -1 if is_left else 1
    py_stack = py - n_existing * STACK_GAP_Y
    px_stack = px + n_existing * STACK_GAP_X * x_dir

    # 动画起点：上一个弹窗位置分裂出来
    if n_existing > 0:
        prev_win = _popup_stack[-1][4]
        try:
            prev_geo = prev_win.geometry()
            _, _, prev_x, prev_y = prev_geo.replace("x", "+").split("+")
            sx, sy = int(prev_x), int(prev_y)
        except Exception:
            sx = -CW - 60 if is_left else scr_w + 60; sy = py_stack
    else:
        sx = -CW - 60 if is_left else scr_w + 60; sy = py_stack

    win.geometry(f"{CW}x{CH}+{sx}+{sy}")

    # 旧弹窗降透明度
    for entry in _popup_stack:
        try:
            entry[4].attributes("-alpha", 0.5)
            _win_alpha[entry[4]] = 0.5
        except Exception: pass

    # 保存旧弹窗列表（入栈前），用于刷新计时
    old_wins = [e[4] for e in _popup_stack]

    _popup_stack.append((py, px, py_stack, px_stack, win))
    _win_alpha[win] = 1.0

    # 新弹窗到达 → 刷新已有弹窗的消失计时
    for w in old_wins:
        old_timer = _fade_timers.pop(w, None)
        if old_timer is not None:
            try: _tk_root.after_cancel(old_timer)
            except Exception: pass
        if duration > 0:
            tid = _tk_root.after(int(duration * 1000),
                                 lambda w=w: _fade_all_out(w))
            _fade_timers[w] = tid

    def _start_fade_timer():
        if duration > 0:
            tid = _tk_root.after(int(duration * 1000),
                                 lambda: _fade_all_out(win))
            _fade_timers[win] = tid

    def _fade_all_out(trigger_win):
        """任何弹窗计时到期 → 全部同步淡出"""
        all_wins = [e[4] for e in _popup_stack]
        def fade_all(step=8):
            if step > 0:
                a = step / 8.0
                for w in all_wins:
                    try:
                        w.attributes("-alpha", a * _win_alpha.get(w, 1.0))
                    except Exception: pass
                _tk_root.after(25, fade_all, step - 1)
            else:
                for w in all_wins:
                    try:
                        _win_alpha.pop(w, None)
                        _fade_timers.pop(w, None)
                        _popup_stack[:] = [e for e in _popup_stack if e[4] is not w]
                        w.destroy()
                    except Exception: pass
        fade_all()

    if sound:
        try: winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception: pass

    def _reflow_stack():
        """重新计算堆叠位置并平滑移动"""
        for i, (base_y, base_x, _, _, w) in enumerate(_popup_stack):
            if not w.winfo_exists():
                continue
            new_y = base_y - i * STACK_GAP_Y
            new_x = base_x + i * STACK_GAP_X * x_dir
            try:
                cur_geo = w.geometry()
                _, _, cur_x, cur_y = cur_geo.replace("x", "+").split("+")
                cur_x, cur_y = int(cur_x), int(cur_y)
                if cur_x != new_x or cur_y != new_y:
                    _popup_stack[i] = (base_y, base_x, new_y, new_x, w)
                    _animate_move(w, cur_x, cur_y, new_x, new_y)
            except Exception:
                pass

    def on_done():
        _win_alpha.pop(win, None)
        _fade_timers.pop(win, None)
        win.destroy()
        _popup_stack[:] = [e for e in _popup_stack if e[4] is not win]
        if _popup_stack:
            try:
                _popup_stack[-1][4].attributes("-alpha", 1.0)
                _win_alpha[_popup_stack[-1][4]] = 1.0
            except Exception: pass
        _reflow_stack()

    def _animate_move(w, fx, fy, tx, ty, step=0):
        if step <= 6:
            t = step / 6; p = 1 - (1 - t) ** 2
            cx = int(fx + (tx - fx) * p)
            cy = int(fy + (ty - fy) * p)
            try:
                w.geometry(f"{CW}x{CH}+{cx}+{cy}")
            except Exception:
                pass
            _tk_root.after(15, _animate_move, w, fx, fy, tx, ty, step + 1)

    def slide_in(step=0):
        if step <= 10:
            t = step / 10; p = 1 - (1 - t) ** 2
            cx = int(sx + (px_stack - sx) * p)
            cy = int(sy + (py_stack - sy) * p)
            win.geometry(f"{CW}x{CH}+{cx}+{cy}")
            _tk_root.after(18, slide_in, step + 1)
        elif duration > 0:
            _start_fade_timer()

    def _open_im():
        """点击弹窗 → 打开对应 IM 窗口（共享 _open_im_for，避免双实现漂移）"""
        _open_im_for(app_name, proc_name)

    def _click_handler():
        _open_im()
        _fade_all_out(win)

    slide_in()
    win.bind("<Button-1>", lambda e: _click_handler())
