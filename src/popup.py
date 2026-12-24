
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


def _get_native_backend():
    """thread-safe 单例：并发首次调用只创建一个 backend（与 startup lock 配套）。"""
    global _native_backend
    if _native_backend is None:
        with _native_backend_lock:
            if _native_backend is None:
                _native_backend = popup_native.NativePopupBackend()
    return _native_backend


def show_popup(app_name, message="", position="右上", duration=5, sound=True,
               style="light", rounded=True, icon_char="", icon_path=None,
               proc_name=None, icon_color=None, diagnostic_callback=None,
               popup_scale=1.0, custom_anchor=None, stack_mode="stack",
               enter_animation="slide", slide_direction="auto"):
    """对外弹窗入口。迁移期：USE_NATIVE_POPUP=True 走 Native backend；
    Native 路径初始化失败 / thread 死亡 / 提交失败（show 返回 False）时
    记录并回退旧 Tk 队列。"""
    if USE_NATIVE_POPUP:
        try:
            from popup_stack_layout import clamp_popup_scale
            _, dpi_scale = popup_native.get_target_monitor_geometry(position, custom_anchor)
            user_scale = clamp_popup_scale(popup_scale, default=1.0)
            total_scale = dpi_scale * user_scale
            card_img, shadow_img = _render_native_card_layers(
                app_name, message, style, rounded,
                icon_char, icon_path, icon_color,
                scale=dpi_scale, size_scale=user_scale)
            pad_l = max(1, round(_NATIVE_PAD[0] * total_scale))
            pad_t = max(1, round(_NATIVE_PAD[2] * total_scale))
            dur_ms = int(duration * 1000) if duration and duration > 0 else 0
            ok = _get_native_backend().show(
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
                slide_direction=slide_direction)
            if not ok:
                raise RuntimeError("native submission failed")
            sound_result = "disabled" if not sound else "played"
            if sound:
                try:
                    winsound.MessageBeep(winsound.MB_ICONASTERISK)
                except Exception:
                    sound_result = "failed"
            return {"submission": "native_accepted", "sound": sound_result}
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


def _render_native_card_layers(app_name, message, style, rounded, icon_char,
                               icon_path, icon_color=None, scale=1.0, size_scale=1.0,
                               time_text=None, skip_shadow=False):
    """Render separated (card_img, shadow_img) layers for Win32 click-through.

    - card_img (round(440*total_scale) x round(96*total_scale) RGBA): clickable card
      only; outside rounded corners has strictly alpha=0 (BOX-downsampled outer alpha
      avoids LANCZOS ringing), so Windows natively passes cross-process clicks
      through corner cutouts.
    - shadow_img (full padded canvas RGBA): soft Gaussian shadow only, rendered
      on a WS_EX_TRANSPARENT HWND directly beneath the card HWND so the entire
      shadow halo is 100% OS-level cross-process click-through.
    - scale: display DPI scale (>= 1.0).
    - size_scale: user size multiplier clamped to [0.75, 1.35].
    """
    from PIL import ImageFilter
    from popup_stack_layout import clamp_popup_scale

    dpi_scale = max(1.0, float(scale or 1.0))
    user_scale = clamp_popup_scale(size_scale, default=1.0)
    render_scale = dpi_scale * user_scale
    card_w = max(1, round(_NATIVE_CARD_W * render_scale))
    card_h = max(1, round(_NATIVE_CARD_H * render_scale))
    pad_l = max(1, round(_NATIVE_PAD[0] * render_scale))
    pad_r = max(1, round(_NATIVE_PAD[1] * render_scale))
    pad_t = max(1, round(_NATIVE_PAD[2] * render_scale))
    pad_b = max(1, round(_NATIVE_PAD[3] * render_scale))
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
    cr = round(_NATIVE_CR * render_scale * S)
    blur = _NATIVE_BLUR * render_scale * S
    offset = round(_NATIVE_OFFSET_Y * render_scale * S)

    icon_hex = (icon_color if isinstance(icon_color, str) and
                re.fullmatch(r"#[0-9a-fA-F]{6}", icon_color)
                else APP_COLORS.get(app_name, DEFAULT_APP_COLOR))
    icon_col = _rgb(icon_hex)

    if style == "dark":
        cf, tf, sf, tif = ((30,30,30,255),(255,255,255,255),
                           (180,180,185,255),(152,152,157,255))
    else:
        cf, tf, sf, tif = ((252,251,249,255),(29,29,31,255),
                           (122,122,122,255),(152,152,157,255))

    # ---- 阴影层：全画布 mask -> GaussianBlur -> 镂空卡片内部 ----
    if skip_shadow:
        shadow_img = None
    else:
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            [cx, cy + offset, cx + cw - 1, cy + offset + ch - 1],
            radius=cr if rounded else 0, fill=255)
        blurred = mask.filter(ImageFilter.GaussianBlur(blur))
        shadow_alpha = blurred.point(lambda v: int(v * _NATIVE_PEAK / 255.0))
        # Inset 1 final px so the 1px anti-aliased card border blends seamlessly
        # over the shadow at rest while fade-out stays clean inside the card.
        inset = S
        ImageDraw.Draw(shadow_alpha).rounded_rectangle(
            [cx + inset, cy + inset, cx + cw - 1 - inset, cy + ch - 1 - inset],
            radius=max(0, cr - inset) if rounded else 0, fill=0)
        shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        shadow.putalpha(shadow_alpha)
        shadow_img = shadow.resize((win_w, win_h), Image.Resampling.LANCZOS)

    # ---- 卡片层（仅实体卡片，无外围阴影边距） ----
    card_4x = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    ImageDraw.Draw(card_4x).rounded_rectangle(
        [0, 0, cw - 1, ch - 1],
        radius=cr if rounded else 0, fill=cf)

    # Exact outer silhouette mask (BOX downsample has zero Lanczos ringing,
    # guaranteeing alpha == 0 outside rounded corners for OS click-through).
    card_mask_4x = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(card_mask_4x).rounded_rectangle(
        [0, 0, cw - 1, ch - 1],
        radius=cr if rounded else 0, fill=255)

    draw = ImageDraw.Draw(card_4x)

    # ---- Phase 1B 布局（按 DPI 与用户缩放的卡片内坐标） ----
    px_scale = render_scale * S
    ico_size = max(1, round(_NATIVE_ICON_SIZE * px_scale))
    icx = round(_NATIVE_ICON_X * px_scale) + ico_size // 2    # 图标中心
    icy = round(_NATIVE_ICON_Y * px_scale) + ico_size // 2
    tx = round(_NATIVE_TEXT_X * px_scale)
    title_y = round(_NATIVE_TITLE_Y * px_scale)
    body_y = round(_NATIVE_BODY_Y * px_scale)
    time_x_right = cw - round(_NATIVE_RIGHT_PAD * px_scale)

    if icon_path and os.path.exists(icon_path):
        try:
            # 保持原图比例与 mask，不强制圆形
            icon_square = _popup_avatar_from_cache(icon_path, ico_size)
            card_4x.alpha_composite(icon_square,
                                    (icx - ico_size // 2, icy - ico_size // 2))
        except Exception:
            icon_path = None

    if not icon_path:
        # fallback：彩色圆形 + 首字（48 DIP 框，2 DIP 内边距）
        ib = Image.new("RGBA", (ico_size, ico_size), (0, 0, 0, 0))
        ib_draw = ImageDraw.Draw(ib)
        pad2 = max(1, round(2 * px_scale))
        ib_draw.ellipse([pad2, pad2, ico_size - pad2, ico_size - pad2], fill=icon_col)
        ch_ = icon_char if icon_char else (app_name[0] if app_name else "?")
        fs2 = max(1, round((16 if len(ch_) > 1 else 22) * px_scale))
        _draw_avatar_glyph(ib_draw, ico_size // 2, ico_size // 2, ch_, fs2, app_name)
        card_4x.paste(ib, (icx - ico_size // 2, icy - ico_size // 2), ib)

    # ---- 文字（正式字体）：标题/正文左对齐 @tx，时间右对齐弱化 ----
    fn = _font(max(1, round(17 * px_scale)), bold=True)
    fm = _font(max(1, round(13 * px_scale)))
    ft = _font(max(1, round(11 * px_scale)))
    draw.text((tx, title_y), app_name, fill=tf, font=fn)
    draw.text((tx, body_y), message or "可能有新消息！", fill=sf, font=fm)
    ts = _time.strftime("%H:%M", _time.localtime()) if time_text is None else str(time_text)
    if ts:
        tb = draw.textbbox((0, 0), ts, font=ft)
        draw.text((time_x_right - (tb[2] - tb[0]), title_y),
                  ts, fill=tif, font=ft)

    card_img = card_4x.resize((card_w, card_h), Image.Resampling.LANCZOS)
    card_alpha = card_mask_4x.resize((card_w, card_h), Image.Resampling.BOX)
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
