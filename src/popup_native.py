# -*- coding: utf-8 -*-
"""
Native Win32 layered popup backend — v1.4.7 Phase 1A

技术路线来自 Phase 0 Probe 人工验收通过的结果:
  WS_POPUP + WS_EX_LAYERED/TOPMOST/TOOLWINDOW/NOACTIVATE
  + CreateDIBSection(32-bit top-down BGRA) + UpdateLayeredWindow(ULW_ALPHA)
  + premultiplied BGRA（仅此处一次）
  + SPI_GETWORKAREA 定位 + 卡片可见边距定位

架构:
  - 长期存活 daemon 线程 + Win32 message loop（不是每通知一线程）
  - thread-safe Queue + PostThreadMessage(WM_APP_SHOW) 唤醒
  - 最多 3 个 HWND（包括淡出的窗口）；候补最多 3 条，快速消息只保留最新候补
  - 每条独立 fade/dismiss，overflow 先淡出最旧，再平滑让位
  - 每条通知一个独立 HWND（与旧 Tk 多窗口语义一致），独立 WM_TIMER 销毁
  - WNDPROC 强引用持有于 self._wndproc

职责边界:
  本模块只做 Win32 显示。不知道音频监控/更新/统计/settings UI/GitHub/installer。
  渲染（RGBA 图 + 阴影）由调用方（popup.py）完成，本模块只负责把 RGBA 图
  变成窗口显示出来。

本模块为迁移期新 backend。旧 Tk backend 仍在 popup.py 中保留，全部验收后删除。
"""

import collections
import ctypes
import ctypes.wintypes as wt
import math
import threading
import time

from PIL import Image

# ============================================================================
# Win32 常量
# ============================================================================
WS_POPUP                = 0x80000000

WS_EX_LAYERED           = 0x00080000
WS_EX_TRANSPARENT       = 0x00000020
WS_EX_TOPMOST           = 0x00000008
WS_EX_TOOLWINDOW        = 0x00000080
WS_EX_NOACTIVATE        = 0x08000000

WM_NCCREATE             = 0x0081
WM_DESTROY              = 0x0002
WM_TIMER                = 0x0113
WM_MOUSEMOVE            = 0x0200
WM_LBUTTONDOWN          = 0x0201
WM_LBUTTONUP            = 0x0202
WM_MOUSELEAVE           = 0x02A3
WM_QUIT                 = 0x0012
WM_NCHITTEST            = 0x0084

TME_LEAVE               = 0x00000002

HTCLIENT                = 1
HTTRANSPARENT           = -1

SW_SHOW_NOACTIVATE      = 4

ULW_ALPHA               = 0x00000002
AC_SRC_OVER             = 0x00
AC_SRC_ALPHA            = 0x01

SPI_GETWORKAREA         = 0x0030
MONITOR_DEFAULTTOPRIMARY = 0x00000001
MONITOR_DEFAULTTONEAREST = 0x00000002
MONITORINFOF_PRIMARY     = 0x00000001
MDT_EFFECTIVE_DPI       = 0
BI_RGB                  = 0
DIB_RGB_COLORS          = 0

WM_APP_SHOW             = 0x8000 + 1
WM_APP_VSYNC            = 0x8000 + 2
DISMISS_TIMER_ID        = 1
SLIDE_TIMER_ID          = 2
FADE_TIMER_ID           = 3

SLIDE_DURATION_MS       = 180
SLIDE_EXIT_DURATION_MS  = 180
SLIDE_TICK_MS           = 10
SLIDE_OFFSCREEN_GAP     = 60
FADE_IN_DURATION_MS     = 320
POP_DURATION_MS         = 340
POP_EXIT_DURATION_MS    = 240
POP_START_SCALE         = 0.80
POP_SPRING_ZETA         = 0.42
POP_SPRING_OMEGA        = 10.0

FADE_DURATION_MS        = 180
FADE_TICK_MS            = 10
REFLOW_TIMER_ID         = 4
REFLOW_DURATION_MS      = 200
REFLOW_TICK_MS          = 10

MAX_VISIBLE_POPUPS      = 3
MAX_PENDING_POPUPS      = 3  # capped pending requests during bursts
STACK_GAP_X             = 12
STACK_GAP_Y             = 12
LIST_GAP_Y              = 10
TOP_MARGIN_DIP          = 64
SIDE_MARGIN_DIP         = 56

SWP_NOSIZE              = 0x0001
SWP_NOZORDER            = 0x0004
SWP_NOACTIVATE          = 0x0010
ASFW_ANY                = 0xFFFFFFFF

WM_SETCURSOR            = 0x0020

IDC_ARROW               = 32512
IDC_HAND                = 32649

CLASS_NAME              = "KnockNativePopupClass"

# ============================================================================
# ctypes 结构定义（显式类型，避免 64 位指针截断）
# ============================================================================
LRESULT   = ctypes.c_ssize_t
WPARAM    = ctypes.c_size_t
LPARAM    = ctypes.c_ssize_t
HANDLE    = ctypes.c_void_p
HINSTANCE = HANDLE
HWND      = HANDLE
HDC       = HANDLE
HBITMAP   = HANDLE
HBRUSH    = HANDLE
HMENU     = HANDLE
HICON     = HANDLE
HCURSOR   = HANDLE
LPVOID    = ctypes.c_void_p
LONG_PTR  = ctypes.c_ssize_t
UINT      = wt.UINT
DWORD     = wt.DWORD
WORD      = wt.WORD
BYTE      = ctypes.c_ubyte
LONG      = ctypes.c_long
BOOL      = ctypes.c_int


class POINT(ctypes.Structure):
    _fields_ = [("x", LONG), ("y", LONG)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", LONG), ("cy", LONG)]


class RECT(ctypes.Structure):
    _fields_ = [("left", LONG), ("top", LONG),
                ("right", LONG), ("bottom", LONG)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", DWORD), ("rcMonitor", RECT),
                ("rcWork", RECT), ("dwFlags", DWORD)]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", DWORD), ("rcMonitor", RECT),
                ("rcWork", RECT), ("dwFlags", DWORD),
                ("szDevice", ctypes.c_wchar * 32)]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", HWND),
        ("message", UINT),
        ("wParam", WPARAM),
        ("lParam", LPARAM),
        ("time", DWORD),
        ("pt", POINT),
        ("lPrivate", DWORD),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", UINT),
        ("style", UINT),
        ("lpfnWndProc", LPVOID),       # WNDPROC
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", HINSTANCE),
        ("hIcon", HICON),
        ("hCursor", HCURSOR),
        ("hbrBackground", HBRUSH),
        ("lpszMenuName", LPVOID),
        ("lpszClassName", LPVOID),
        ("hIconSm", HICON),
    ]


class CREATESTRUCTW(ctypes.Structure):
    _fields_ = [
        ("lpCreateParams", LPVOID),
        ("hInstance", HINSTANCE),
        ("hMenu", HMENU),
        ("hwndParent", HWND),
        ("cy", ctypes.c_int), ("cx", ctypes.c_int),
        ("y", ctypes.c_int), ("x", ctypes.c_int),
        ("style", LONG_PTR),
        ("lpszName", LPVOID),
        ("lpszClass", LPVOID),
        ("dwExStyle", DWORD),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", DWORD),
        ("biWidth", LONG),
        ("biHeight", LONG),            # 负数 = top-down
        ("biPlanes", WORD),
        ("biBitCount", WORD),
        ("biCompression", DWORD),
        ("biSizeImage", DWORD),
        ("biXPelsPerMeter", LONG),
        ("biYPelsPerMeter", LONG),
        ("biClrUsed", DWORD),
        ("biClrImportant", DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", BYTE),
        ("BlendFlags", BYTE),
        ("SourceConstantAlpha", BYTE),
        ("AlphaFormat", BYTE),
    ]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [
        ("cbSize", DWORD),
        ("dwFlags", DWORD),
        ("hwndTrack", HWND),
        ("dwHoverTime", DWORD),
    ]


# ============================================================================
# Win32 API 声明
# ============================================================================
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
try:
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=False)
    dwmapi.DwmFlush.argtypes = []
    dwmapi.DwmFlush.restype = ctypes.c_long  # HRESULT (S_OK == 0)
except Exception:
    dwmapi = None

WNDPROC_TYPE = ctypes.WINFUNCTYPE(LRESULT, HWND, UINT, WPARAM, LPARAM)

user32.RegisterClassExW.restype = WORD
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]

user32.CreateWindowExW.restype = HWND
user32.CreateWindowExW.argtypes = [
    DWORD, LPVOID, LPVOID, DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    HWND, HMENU, HINSTANCE, LPVOID,
]

user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [HWND, UINT, WPARAM, LPARAM]

user32.DestroyWindow.restype = BOOL
user32.DestroyWindow.argtypes = [HWND]

user32.ShowWindow.restype = BOOL
user32.ShowWindow.argtypes = [HWND, ctypes.c_int]

user32.SetTimer.restype = LONG_PTR
user32.SetTimer.argtypes = [HWND, LONG_PTR, UINT, LPVOID]

user32.KillTimer.restype = BOOL
user32.KillTimer.argtypes = [HWND, LONG_PTR]

user32.SetWindowPos.restype = BOOL
user32.SetWindowPos.argtypes = [
    HWND, HWND,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    UINT,
]

user32.BeginDeferWindowPos.restype = HANDLE
user32.BeginDeferWindowPos.argtypes = [ctypes.c_int]

user32.DeferWindowPos.restype = HANDLE
user32.DeferWindowPos.argtypes = [
    HANDLE, HWND, HWND,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    UINT,
]

user32.EndDeferWindowPos.restype = BOOL
user32.EndDeferWindowPos.argtypes = [HANDLE]

user32.GetMessageW.restype = BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), HWND, UINT, UINT]

user32.TranslateMessage.restype = BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]

user32.DispatchMessageW.restype = LRESULT
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]

user32.PostThreadMessageW.restype = BOOL
user32.PostThreadMessageW.argtypes = [DWORD, UINT, WPARAM, LPARAM]

user32.SystemParametersInfoW.restype = BOOL
user32.SystemParametersInfoW.argtypes = [UINT, UINT, LPVOID, UINT]

# Notifications are anchored to the Windows-designated PRIMARY display,
# never the active application, pointer, or a secondary monitor.
user32.MonitorFromPoint.restype = HANDLE
user32.MonitorFromPoint.argtypes = [POINT, DWORD]
user32.GetMonitorInfoW.restype = BOOL
user32.GetMonitorInfoW.argtypes = [HANDLE, LPVOID]
MONITORENUMPROC = ctypes.WINFUNCTYPE(BOOL, HANDLE, HDC, ctypes.POINTER(RECT), LPARAM)
user32.EnumDisplayMonitors.restype = BOOL
user32.EnumDisplayMonitors.argtypes = [HDC, ctypes.POINTER(RECT), MONITORENUMPROC, LPARAM]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]

try:
    _shcore = ctypes.WinDLL("shcore", use_last_error=True)
    _shcore.GetDpiForMonitor.restype = ctypes.c_long
    _shcore.GetDpiForMonitor.argtypes = [HANDLE, ctypes.c_int,
                                         ctypes.POINTER(UINT), ctypes.POINTER(UINT)]
except (OSError, AttributeError):
    _shcore = None

user32.ScreenToClient.restype = BOOL
user32.ScreenToClient.argtypes = [HWND, ctypes.POINTER(POINT)]

user32.LoadCursorW.restype = HCURSOR
user32.LoadCursorW.argtypes = [HINSTANCE, LPVOID]

user32.SetCursor.restype = HCURSOR
user32.SetCursor.argtypes = [HCURSOR]

user32.TrackMouseEvent.restype = BOOL
user32.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]

user32.AllowSetForegroundWindow.restype = BOOL
user32.AllowSetForegroundWindow.argtypes = [DWORD]

user32.UpdateLayeredWindow.restype = BOOL
user32.UpdateLayeredWindow.argtypes = [
    HWND, HDC,
    ctypes.POINTER(POINT),   # pptDst
    ctypes.POINTER(SIZE),    # psize
    HDC,                     # hdcSrc
    ctypes.POINTER(POINT),   # pptSrc
    DWORD,                   # crKey
    ctypes.POINTER(BLENDFUNCTION),
    DWORD,                   # dwFlags
]

gdi32.CreateCompatibleDC.restype = HDC
gdi32.CreateCompatibleDC.argtypes = [HDC]

gdi32.CreateDIBSection.restype = HBITMAP
gdi32.CreateDIBSection.argtypes = [HDC, ctypes.POINTER(BITMAPINFO),
                                   UINT, ctypes.POINTER(LPVOID), HANDLE, DWORD]

gdi32.SelectObject.restype = HANDLE
gdi32.SelectObject.argtypes = [HDC, HANDLE]

gdi32.DeleteObject.restype = BOOL
gdi32.DeleteObject.argtypes = [HANDLE]

gdi32.DeleteDC.restype = BOOL
gdi32.DeleteDC.argtypes = [HDC]

kernel32.GetCurrentThreadId.restype = DWORD
kernel32.GetCurrentThreadId.argtypes = []

kernel32.GetModuleHandleW.restype = HINSTANCE
kernel32.GetModuleHandleW.argtypes = [LPVOID]


# ============================================================================
# 全局 cursor（模块级强引用，防止 HCURSOR 句柄被回收）
# ============================================================================
_arrow_cursor = user32.LoadCursorW(
    None, ctypes.cast(ctypes.c_void_p(IDC_ARROW), LPVOID))
_hand_cursor = user32.LoadCursorW(
    None, ctypes.cast(ctypes.c_void_p(IDC_HAND), LPVOID))


# ============================================================================
# 工具函数
# ============================================================================
def to_bgra_premultiplied(img):
    """
    RGBA -> premultiplied BGRA bytes（top-down，与 PIL 行序一致）。

    UpdateLayeredWindow + AC_SRC_ALPHA 要求 premultiplied alpha:
        R' = R*A/255, G' = G*A/255, B' = B*A/255, A' = A
    内存顺序 B' G' R' A'。
    使用 Pillow 原生 C 路径（RGBa -> BGRa），较纯 Python 循环快 15-30x。
    """
    pm = img if img.mode == "RGBa" else img.convert("RGBa")
    return pm.tobytes("raw", "BGRa")


def _dpi_scale_for_monitor(hmon):
    dpi_x, dpi_y = UINT(96), UINT(96)
    if _shcore is not None and hmon:
        try:
            status = _shcore.GetDpiForMonitor(
                hmon, MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x), ctypes.byref(dpi_y)
            )
            if status != 0 or not dpi_x.value:
                dpi_x = UINT(96)
        except (OSError, AttributeError):
            dpi_x = UINT(96)
    return max(1.0, dpi_x.value / 96.0)


def enumerate_monitors():
    """Return list of active Windows displays with work rect, monitor rect, device name, and DPI scale."""
    monitors = []

    def _cb(hmon, _hdc, _lprc, _data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            wa = info.rcWork
            mr = info.rcMonitor
            monitors.append({
                "device": (info.szDevice or "").strip(),
                "primary": bool(info.dwFlags & MONITORINFOF_PRIMARY),
                "work_rect": (wa.left, wa.top, wa.right, wa.bottom),
                "monitor_rect": (mr.left, mr.top, mr.right, mr.bottom),
                "scale": _dpi_scale_for_monitor(hmon),
            })
        return 1

    try:
        cb = MONITORENUMPROC(_cb)
        user32.EnumDisplayMonitors(None, None, cb, 0)
    except Exception:
        pass
    if not monitors:
        work_rect, scale = _monitor_geometry()
        monitors.append({
            "device": "",
            "primary": True,
            "work_rect": work_rect,
            "monitor_rect": work_rect,
            "scale": scale,
        })
    return monitors


def get_monitor_info_at_point(x, y):
    """Return monitor dict for the display nearest to virtual screen point (x, y)."""
    try:
        hmon = user32.MonitorFromPoint(POINT(int(x), int(y)), MONITOR_DEFAULTTONEAREST)
        if hmon:
            info = MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(MONITORINFOEXW)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                wa = info.rcWork
                mr = info.rcMonitor
                return {
                    "device": (info.szDevice or "").strip(),
                    "primary": bool(info.dwFlags & MONITORINFOF_PRIMARY),
                    "work_rect": (wa.left, wa.top, wa.right, wa.bottom),
                    "monitor_rect": (mr.left, mr.top, mr.right, mr.bottom),
                    "scale": _dpi_scale_for_monitor(hmon),
                }
    except Exception:
        pass
    work_rect, scale = _monitor_geometry()
    return {
        "device": "",
        "primary": True,
        "work_rect": work_rect,
        "monitor_rect": work_rect,
        "scale": scale,
    }


def _monitor_geometry(target_device=None):
    """Return target monitor's (work_rect, effective DPI scale), defaulting to PRIMARY display.

    When target_device is provided (e.g. '\\\\.\\DISPLAY2' from custom_anchor) and
    matches an active monitor, returns that monitor; otherwise safely falls back
    to the primary monitor so unplugging a secondary screen never loses popups.
    """
    if isinstance(target_device, str) and target_device.strip():
        want = target_device.strip().casefold()
        for mon_info in enumerate_monitors():
            if mon_info["device"].casefold() == want:
                return mon_info["work_rect"], mon_info["scale"]

    rect = RECT()
    mon = user32.MonitorFromPoint(POINT(0, 0), MONITOR_DEFAULTTOPRIMARY)
    if mon:
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(mon, ctypes.byref(info)):
            dpi_x, dpi_y = UINT(96), UINT(96)
            if _shcore is not None:
                try:
                    status = _shcore.GetDpiForMonitor(
                        mon, MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x),
                        ctypes.byref(dpi_y))
                    if status != 0 or not dpi_x.value:
                        dpi_x = UINT(96)
                except (OSError, AttributeError):
                    dpi_x = UINT(96)
            wa = info.rcWork
            return (wa.left, wa.top, wa.right, wa.bottom), dpi_x.value / 96.0
    if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        return (rect.left, rect.top, rect.right, rect.bottom), 1.0
    return (0, 0, max(1, user32.GetSystemMetrics(0)),
            max(1, user32.GetSystemMetrics(1))), 1.0


def get_primary_dpi_scale():
    """Return the primary monitor's effective DPI scale (>= 1.0)."""
    try:
        _, scale = _monitor_geometry()
        return max(1.0, float(scale or 1.0))
    except Exception:
        return 1.0


def get_target_monitor_geometry(position="右上", custom_anchor=None):
    """Return (work_rect, dpi_scale) for the display where this notification will appear."""
    target_device = None
    if position == "自定义" and isinstance(custom_anchor, dict):
        target_device = custom_anchor.get("monitor")
    return _monitor_geometry(target_device=target_device)


def _position_xy(position, win_w, win_h, card, work_rect, scale, *, custom_anchor=None):
    """Anchor the visible card, not its transparent shadow canvas."""
    from popup_stack_layout import anchor_position
    return anchor_position(position, win_w, win_h, card, work_rect, scale,
                           side_margin=SIDE_MARGIN_DIP, top_margin=TOP_MARGIN_DIP,
                           custom_anchor=custom_anchor)


def _slide_start_x(position, win_w, work_rect):
    """Legacy horizontal start-x helper retained for backward compatibility."""
    left, _, right, _ = work_rect
    if "右" in position:
        return right + SLIDE_OFFSCREEN_GAP
    return left - win_w - SLIDE_OFFSCREEN_GAP


def _ease_out_cubic(progress):
    t = max(0.0, min(float(progress), 1.0))
    return 1.0 - (1.0 - t) ** 3


def _fade_in_ease(progress):
    """Smooth S-curve (cubic smoothstep) for calm in-place fade-in without initial flash."""
    t = max(0.0, min(float(progress), 1.0))
    return t * t * (3.0 - 2.0 * t)


def _pop_spring_scale(progress):
    """Underdamped spring curve for lively Q-bounce pop entrance.

    Starts at POP_START_SCALE (0.80), overshoots gently to ~1.044 around t=0.35,
    subtly rebounds to ~0.987, and settles smoothly to 1.000 at t=1.0.
    """
    t = max(0.0, min(float(progress), 1.0))
    if t <= 0.0:
        return POP_START_SCALE
    if t >= 1.0:
        return 1.0
    zeta = POP_SPRING_ZETA
    omega = POP_SPRING_OMEGA
    root = math.sqrt(1.0 - zeta * zeta)
    wd = omega * root
    k = zeta / root

    def _raw(x):
        return 1.0 - math.exp(-zeta * omega * x) * (
            math.cos(wd * x) + k * math.sin(wd * x)
        )

    eased = _raw(t) / _raw(1.0)
    return POP_START_SCALE + (1.0 - POP_START_SCALE) * eased


def _pop_exit_scale(progress):
    """Q-bounce pop-out curve mirroring _pop_spring_scale.

    Gently anticipates outward (1.000 -> 1.042 with zero-slope crest at t=0.30)
    then snaps inward smoothly down to POP_START_SCALE (0.800) at t=1.0.
    """
    t = max(0.0, min(float(progress), 1.0))
    if t <= 0.0:
        return 1.0
    if t >= 1.0:
        return POP_START_SCALE
    crest = 0.30
    peak = 1.042
    if t <= crest:
        u = t / crest
        return 1.0 + (peak - 1.0) * (1.0 - (1.0 - u) ** 2)
    u = (t - crest) / (1.0 - crest)
    return peak - (peak - POP_START_SCALE) * (u * u)


def _slide_x(start_x, final_x, progress):
    """Quadratic ease-out position from normalized elapsed-time progress."""
    t = max(0.0, min(float(progress), 1.0))

    if t <= 0.0:
        return start_x
    if t >= 1.0:
        return final_x

    eased = 1.0 - (1.0 - t) ** 2
    return int(round(
        start_x + (final_x - start_x) * eased
    ))


def _slide_out_x(start_x, end_x, progress):
    """Quadratic ease-in position (exact time-reverse of _slide_x)."""
    t = max(0.0, min(float(progress), 1.0))
    if t <= 0.0:
        return start_x
    if t >= 1.0:
        return end_x
    eased = t * t
    return int(round(start_x + (end_x - start_x) * eased))


def _fade_alpha(progress):
    """Linear SourceConstantAlpha from 255 to 0."""
    t = max(0.0, min(float(progress), 1.0))

    if t <= 0.0:
        return 255
    if t >= 1.0:
        return 0

    return int(round(255 * (1.0 - t)))


# ============================================================================
# Native Popup Backend
# ============================================================================
class NativePopupBackend:
    """
    长期存活 daemon 线程 + Win32 message loop + thread-safe Queue。

    最多三个 HWND（含正在淡出的 HWND）；oldest → newest。
    最新消息始终位于基准位置；旧消息向角落内侧错开 12 DIP。
    第四条到来时先让最旧的 180ms 淡出并销毁，剩余卡片
    200ms 平滑补位，再滑入新卡片。独立计时与点击，不再整组消失。
    """

    def __init__(self):
        self._q = collections.deque()        # pending requests（FIFO）
        self._q_lock = threading.Lock()      # 保护 deque 与 ownership 判定
        self._thread = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._init_failed = False
        self._startup_lock = threading.Lock()  # 并发首次 show 只启动一个线程
        self._windows = {}                     # hwnd -> item dict
        self._stack = []                       # active HWNDs, oldest -> newest
        self._hwnd_lock = threading.Lock()
        self._active_hwnds = set()             # all live popup + blur + shadow HWNDs (thread-safe)
        self._gpu_blur = None                  # GpuBlurHost owned by native-popup STA thread
        self._waiting = collections.deque(maxlen=MAX_PENDING_POPUPS)
        self._placement = None                # (work rect, effective DPI scale)
        self._wndproc = WNDPROC_TYPE(self._wndproc_impl)   # 强引用，防 GC
        self._class_atom = 0
        # 点击 worker：WNDPROC 只投递，业务（窗口搜索/激活）在独立线程执行，
        # 避免阻塞 Native message pump（busy 鼠标根因）。
        self._click_q = collections.deque()
        self._click_q_lock = threading.Lock()
        self._click_wake = threading.Event()
        self._click_stop = threading.Event()
        self._click_thread = threading.Thread(
            target=self._click_worker, daemon=True, name="popup-click")
        self._click_thread.start()
        # VSync 动画驱动：动画进行期间由独立线程调用 DwmFlush() 对齐显示器原生刷新率
        # （60/120/144/240Hz 自动拉满）；无活动动画时事件阻塞休眠（0% CPU），
        # DWM 不可用时无缝回退既有 SetTimer(10ms)。
        self._anim_slide = set()
        self._anim_fade = set()
        self._anim_reflow = set()
        self._vsync_active = threading.Event()
        self._vsync_stop = threading.Event()
        self._vsync_lock = threading.Lock()
        self._vsync_pending = False
        self._vsync_enabled = dwmapi is not None
        self._vsync_thread = None
        self._vsync_ticks = 0
        self._last_anim_fps = 0.0

    # ---------------- 公共 API ----------------

    def get_active_hwnds(self):
        """Thread-safe snapshot of all live Knock popup, blur & shadow HWNDs for capture exclusion."""
        with self._hwnd_lock:
            return tuple(self._active_hwnds)

    def has_gpu_blur(self):
        """Ensure native STA thread is running and report whether GPU Composition blur is ready."""
        try:
            self._ensure_thread()
            return bool(self._gpu_blur and self._gpu_blur.available)
        except Exception:
            return False

    def show(self, image, duration_ms, position="右上", card_rect=None,
             on_click=None, on_status=None, shadow_image=None,
             custom_anchor=None, stack_mode="stack",
             enter_animation="slide", slide_direction="auto",
             close_rect=None, render_hover=None, hover_shows_close=False,
             gpu_blur_spec=None, adaptive_contrast=None):
        """
        从任意线程调用。
        - 双层穿透模式（shadow_image 不为 None）：image 为仅卡片 RGBA 图（440x96），
          shadow_image 为含外围阴影的完整画布 RGBA 图（520x176），card_rect 为卡片
          在 shadow_image 内的 (x, y, w, h)。阴影画在 WS_EX_TRANSPARENT 窗口上，
          实现操作系统级跨进程鼠标/悬停/滚轮穿透。
        - 兼容单层模式（shadow_image 为 None）：image 为完整图像，card_rect 为图像内卡片矩形。

        失败语义（Phase 1B.4 ownership）:
          - Native thread 未 ready / 初始化失败 / 已死亡 → raise RuntimeError
            （调用方 popup.py 捕获后走旧 Tk fallback）
          - PostThreadMessageW 失败 → 尝试从 pending 中精确移除本 request
            （dict identity 比较）：
              * 移除成功 → Native 未接管 → 返回 False（调用方 fallback Tk）
              * 移除失败（已被 drain）→ Native 已接管 → 返回 True（禁止 fallback）
        每个 request 只有一个最终 owner：Native 或 Tk fallback，不会双显示。
        """
        self._ensure_thread()          # 失败 raise RuntimeError
        if shadow_image is not None:
            canvas_size = shadow_image.size
            if card_rect is None:
                pad_l = max(0, (canvas_size[0] - image.size[0]) // 2)
                pad_t = max(0, (canvas_size[1] - image.size[1]) // 2)
                card_rect = (pad_l, pad_t, image.size[0], image.size[1])
        else:
            canvas_size = image.size
            if card_rect is None:
                card_rect = (0, 0, image.size[0], image.size[1])
        if self._thread is None or not self._thread.is_alive():
            raise RuntimeError("native popup thread not available")
        item = {
            "image": image,
            "shadow_image": shadow_image,
            "canvas_size": canvas_size,
            "duration_ms": duration_ms,
            "position": position,
            "card_rect": card_rect,
            "custom_anchor": custom_anchor,
            "stack_mode": stack_mode if stack_mode in ("stack", "list") else "stack",
            "enter_animation": enter_animation if enter_animation in ("slide", "fade", "pop") else "slide",
            "slide_direction": slide_direction if slide_direction in ("auto", "top", "bottom", "left", "right") else "auto",
            "on_click": on_click,
            "on_status": on_status,
            "close_rect": close_rect,
            "render_hover": render_hover,
            "hover_shows_close": bool(hover_shows_close),
            "hover_state": "none",
            "tracking_leave": False,
            "hover_surfaces": {},
            "gpu_blur_spec": gpu_blur_spec,
            "blur_surface": None,
            "adaptive_contrast": adaptive_contrast,
            "hdc": None, "hbmp": None, "old": None, "bits": None,
            "shadow_hwnd": None,
            "shadow_hdc": None, "shadow_hbmp": None,
            "shadow_old": None, "shadow_bits": None,
        }
        with self._q_lock:
            self._q.append(item)
        if not self._thread_id or not user32.PostThreadMessageW(
                self._thread_id, WM_APP_SHOW, 0, 0):
            err = ctypes.get_last_error()
            print(f"[popup_native] PostThreadMessageW FAILED err={err}")
            # ownership 判定：item 是否仍未被 Native 接管？
            # 注意：不能用 deque.remove(item)（== 值比较，PIL Image 定义了
            # __eq__，内容相同的 item 会被误匹配）——必须用 is identity。
            with self._q_lock:
                still_pending = False
                for idx, it in enumerate(self._q):
                    if it is item:
                        del self._q[idx]
                        still_pending = True
                        break
            if still_pending:
                print("[popup_native] request released (Native not taken) — "
                      "caller falls back to Tk")
                return False
            # Native 已接管（另一条 wake 已 drain）：禁止 fallback
            print("[popup_native] request already taken by Native — "
                  "no fallback")
            return True
        return True

    def stop(self):
        """请求线程退出（daemon 线程，进程退出时也会自动结束）。"""
        self._click_stop.set()
        self._click_wake.set()
        self._vsync_stop.set()
        self._vsync_active.set()
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    @property
    def init_failed(self):
        return self._init_failed

    # ---------------- 线程 ----------------

    def _ensure_thread(self):
        """thread-safe lazy-start。失败 raise RuntimeError（不静默）。"""
        if self._thread is not None:
            if not self._thread.is_alive():
                # 线程已死（含 init 失败后 _run 已返回）：标记不可用，
                # 后续通知由 popup.py fallback 到旧 Tk。
                raise RuntimeError("native popup thread has died")
            return
        with self._startup_lock:
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, daemon=True, name="native-popup")
                self._thread.start()
                if not self._ready.wait(timeout=5):
                    raise RuntimeError(
                        "native popup thread init timeout")
                if self._init_failed:
                    raise RuntimeError(
                        "native popup thread init failed "
                        "(RegisterClassExW)")

    def _run(self):
        self._thread_id = kernel32.GetCurrentThreadId()

        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = 0
        wc.lpfnWndProc = ctypes.cast(self._wndproc, LPVOID)
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = hinst
        wc.hIcon = None
        wc.hCursor = _arrow_cursor    # 标准箭头，避免悬停出现忙碌 cursor
        wc.hbrBackground = None
        wc.lpszMenuName = None
        wc.lpszClassName = ctypes.cast(
            ctypes.c_wchar_p(CLASS_NAME), LPVOID)
        wc.hIconSm = None

        atom = user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            self._init_failed = True
            print(f"[popup_native] RegisterClassExW FAILED "
                  f"err={ctypes.get_last_error()}")
            self._ready.set()
            return
        self._class_atom = atom
        try:
            import popup_gpu_blur
            self._gpu_blur = popup_gpu_blur.GpuBlurHost()
            self._gpu_blur.ensure_initialized()
        except Exception:
            self._gpu_blur = None
        if self._vsync_enabled and self._vsync_thread is None:
            self._vsync_stop.clear()
            self._vsync_thread = threading.Thread(
                target=self._vsync_worker, daemon=True, name="popup-vsync")
            self._vsync_thread.start()
        self._ready.set()

        msg = MSG()
        while True:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret == 0:
                break                      # WM_QUIT
            if ret == -1:
                print(f"[popup_native] GetMessageW FAILED "
                      f"err={ctypes.get_last_error()}")
                break
            if msg.message == WM_APP_SHOW:
                self._on_show()            # 线程消息（hwnd=None），自行处理
                continue
            if msg.message == WM_APP_VSYNC:
                self._on_vsync()           # 合并 VSync 动画帧（hwnd=None）
                continue
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        # 线程退出前停止 VSync 线程并清理剩余窗口与 GPU Composition 资源
        self._vsync_stop.set()
        self._vsync_active.set()
        if self._vsync_thread is not None and self._vsync_thread.is_alive():
            self._vsync_thread.join(timeout=0.5)
        for hwnd in list(self._windows):
            user32.DestroyWindow(hwnd)
        if self._gpu_blur is not None:
            try:
                self._gpu_blur.shutdown()
            except Exception:
                pass
            self._gpu_blur = None

    # ---------------- VSync 动画驱动 ----------------

    @staticmethod
    def _dwm_flush() -> int:
        """Wait for next DWM hardware VSync. Returns HRESULT (0 == S_OK)."""
        if dwmapi is None:
            return -1
        return int(dwmapi.DwmFlush())

    def _sync_vsync_state(self):
        """Wake VSync thread while any animation is active; sleep at 0% CPU when idle."""
        if (self._vsync_enabled
                and (self._anim_slide or self._anim_fade or self._anim_reflow)):
            self._vsync_active.set()
        else:
            self._vsync_active.clear()

    def _anim_registry(self, kind: str):
        if kind == "slide":
            return self._anim_slide, SLIDE_TIMER_ID, SLIDE_TICK_MS
        if kind == "fade":
            return self._anim_fade, FADE_TIMER_ID, FADE_TICK_MS
        return self._anim_reflow, REFLOW_TIMER_ID, REFLOW_TICK_MS

    def _arm_anim(self, hwnd, kind: str) -> bool:
        anim_set, timer_id, tick_ms = self._anim_registry(kind)
        if (self._vsync_enabled
                and self._vsync_thread is not None
                and self._vsync_thread.is_alive()):
            user32.KillTimer(hwnd, timer_id)
            anim_set.add(hwnd)
            self._sync_vsync_state()
            return True
        anim_set.discard(hwnd)
        return bool(user32.SetTimer(hwnd, timer_id, tick_ms, None))

    def _disarm_anim(self, hwnd, kind: str):
        anim_set, timer_id, _ = self._anim_registry(kind)
        anim_set.discard(hwnd)
        user32.KillTimer(hwnd, timer_id)
        self._sync_vsync_state()

    def _migrate_active_anims_to_timers(self):
        """Fallback when DwmFlush becomes unavailable mid-animation (e.g. RDP/DWM reset)."""
        for anim_set, timer_id, tick_ms in (
            (self._anim_slide, SLIDE_TIMER_ID, SLIDE_TICK_MS),
            (self._anim_reflow, REFLOW_TIMER_ID, REFLOW_TICK_MS),
            (self._anim_fade, FADE_TIMER_ID, FADE_TICK_MS),
        ):
            for h in list(anim_set):
                anim_set.discard(h)
                if h in self._windows:
                    user32.SetTimer(h, timer_id, tick_ms, None)
        self._sync_vsync_state()

    def _vsync_worker(self):
        """Idle-sleeping VSync waiter posting coalesced WM_APP_VSYNC to the STA thread."""
        consec_err = 0
        consec_fast = 0
        while not self._vsync_stop.is_set():
            self._vsync_active.wait()
            if self._vsync_stop.is_set():
                break
            t0 = time.perf_counter()
            try:
                hr = self._dwm_flush()
            except Exception:
                hr = -1
            if self._vsync_stop.is_set():
                break
            if hr != 0:
                consec_err += 1
                consec_fast = 0
                if consec_err >= 3:
                    self._vsync_enabled = False
                    self._vsync_active.clear()
                    if self._thread_id:
                        user32.PostThreadMessageW(self._thread_id, WM_APP_VSYNC, 0, 0)
                    return
                time.sleep(0.016)
                continue
            consec_err = 0
            # Guard against tight busy-spin if DwmFlush returns immediately on locked/headless desktops.
            if (time.perf_counter() - t0) < 0.0005:
                consec_fast += 1
                if consec_fast >= 2:
                    time.sleep(0.004)
            else:
                consec_fast = 0
            if not self._vsync_active.is_set() or self._vsync_stop.is_set():
                continue
            should_post = False
            with self._vsync_lock:
                if not self._vsync_pending:
                    self._vsync_pending = True
                    should_post = True
            if should_post and self._thread_id:
                if not user32.PostThreadMessageW(self._thread_id, WM_APP_VSYNC, 0, 0):
                    with self._vsync_lock:
                        self._vsync_pending = False

    def _on_vsync(self):
        """Advance all active animations in lockstep on the native STA thread."""
        try:
            if not self._vsync_enabled:
                self._migrate_active_anims_to_timers()
                return
            self._vsync_ticks += 1
            for h in list(self._anim_slide):
                if h in self._anim_slide:
                    self._advance_slide(h)
            for h in list(self._anim_reflow):
                if h in self._anim_reflow:
                    self._advance_reflow(h)
            for h in list(self._anim_fade):
                if h in self._anim_fade:
                    self._advance_fade(h)
            self._sync_vsync_state()
        finally:
            with self._vsync_lock:
                self._vsync_pending = False

    # ---------------- WNDPROC ----------------

    def _wndproc_impl(self, hwnd, msg, wparam, lparam):
        """ctypes callback exception boundary：异常不越过 callback 边界，
        保留 traceback 后回退 DefWindowProcW。"""
        try:
            return self._wndproc_inner(hwnd, msg, wparam, lparam)
        except Exception:
            import traceback
            print(f"[popup_native] WNDPROC exception:\n{traceback.format_exc()}")
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _wndproc_inner(self, hwnd, msg, wparam, lparam):
        if msg == WM_NCHITTEST:
            # 双层模式下 card HWND 仅覆盖卡片本体（圆角外 alpha == 0 由系统直接跨进程穿透），
            # 阴影在独立 WS_EX_TRANSPARENT 窗口上原生跨进程穿透；
            # 兼容单层模式（shadow_image 为 None）保留 card_rect 判定。
            item = self._windows.get(hwnd)
            if item:
                if item.get("shadow_image") is not None:
                    return HTCLIENT
                x = ctypes.c_short(lparam & 0xFFFF).value
                y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                pt = POINT(x, y)
                user32.ScreenToClient(hwnd, ctypes.byref(pt))
                cx, cy, cw, ch = item.get("card_rect", (0, 0, 1, 1))
                if cx <= pt.x < cx + cw and cy <= pt.y < cy + ch:
                    return HTCLIENT
            return HTTRANSPARENT
        if msg == WM_NCCREATE:
            cs = ctypes.cast(lparam, ctypes.POINTER(CREATESTRUCTW)).contents
            if cs.lpCreateParams:
                item = ctypes.cast(cs.lpCreateParams,
                                   ctypes.POINTER(ctypes.py_object)).contents.value
                self._windows[hwnd] = item
            return 1
        if msg == WM_TIMER:
            timer_id = int(wparam)

            if timer_id == SLIDE_TIMER_ID:
                self._advance_slide(hwnd)
                return 0

            if timer_id == DISMISS_TIMER_ID:
                user32.KillTimer(hwnd, DISMISS_TIMER_ID)
                self._start_fade(hwnd)
                return 0

            if timer_id == FADE_TIMER_ID:
                self._advance_fade(hwnd)
                return 0

            if timer_id == REFLOW_TIMER_ID:
                self._advance_reflow(hwnd)
                return 0

            return user32.DefWindowProcW(
                hwnd,
                msg,
                wparam,
                lparam,
            )
        if msg == WM_SETCURSOR:
            item = self._windows.get(hwnd)
            if item and item.get("hover_state") in ("close", "close_pressed"):
                user32.SetCursor(_hand_cursor)
            else:
                user32.SetCursor(_arrow_cursor)
            return 1                      # TRUE：已处理
        if msg == WM_MOUSEMOVE:
            item = self._windows.get(hwnd)
            if item and item.get("slide_complete") and item.get("fade_started_at") is None:
                if not item.get("tracking_leave"):
                    tme = TRACKMOUSEEVENT(
                        cbSize=ctypes.sizeof(TRACKMOUSEEVENT),
                        dwFlags=TME_LEAVE,
                        hwndTrack=hwnd,
                        dwHoverTime=0,
                    )
                    if user32.TrackMouseEvent(ctypes.byref(tme)):
                        item["tracking_leave"] = True
                lx = ctypes.c_short(lparam & 0xFFFF).value
                ly = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                if item.get("shadow_image") is None:
                    cr_x, cr_y = item.get("card_rect", (0, 0, 1, 1))[:2]
                    lx -= cr_x
                    ly -= cr_y
                in_close = self._point_in_close_rect(item, lx, ly)
                if in_close:
                    next_state = "close_pressed" if item.get("pressed_close") else "close"
                else:
                    next_state = "card" if item.get("hover_shows_close") else "none"
                if next_state != item.get("hover_state", "none"):
                    self._apply_hover_state(hwnd, item, next_state)
            return 0
        if msg == WM_MOUSELEAVE:
            item = self._windows.get(hwnd)
            if item:
                item["tracking_leave"] = False
                item["pressed_close"] = False
                if item.get("fade_started_at") is None and item.get("hover_state", "none") != "none":
                    self._apply_hover_state(hwnd, item, "none")
            return 0
        if msg == WM_LBUTTONDOWN:
            item = self._windows.get(hwnd)
            if item and item.get("fade_started_at") is None:
                lx = ctypes.c_short(lparam & 0xFFFF).value
                ly = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                if item.get("shadow_image") is None:
                    cr_x, cr_y = item.get("card_rect", (0, 0, 1, 1))[:2]
                    lx -= cr_x
                    ly -= cr_y
                if self._point_in_close_rect(item, lx, ly):
                    item["pressed_close"] = True
                    if item.get("hover_state") != "close_pressed":
                        self._apply_hover_state(hwnd, item, "close_pressed")
                else:
                    item["pressed_close"] = False
            return 0
        if msg == WM_LBUTTONUP:
            # 非阻塞点击路径：点关闭按钮仅淡出不激活软件；点卡片本体投递 click worker 并淡出。
            print("[click] CLICK_WM_RECEIVED")
            item = self._windows.get(hwnd)
            lx = ctypes.c_short(lparam & 0xFFFF).value
            ly = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            if item and item.get("shadow_image") is None:
                cr_x, cr_y = item.get("card_rect", (0, 0, 1, 1))[:2]
                lx -= cr_x
                ly -= cr_y
            was_pressed_close = bool(item.pop("pressed_close", False)) if item else False
            in_close = bool(item and self._point_in_close_rect(item, lx, ly))
            if was_pressed_close and not in_close:
                # User pressed on close button then dragged away to cancel.
                if item and item.get("fade_started_at") is None:
                    fallback_st = "card" if item.get("hover_shows_close") else "none"
                    if item.get("hover_state") != fallback_st:
                        self._apply_hover_state(hwnd, item, fallback_st)
                return 0
            if in_close:
                if item is not None:
                    item["on_click"] = None
                    self._notify_status(item, "popup_click_close")
                self._start_fade(hwnd)
                return 0
            click_fn = item.get("on_click") if item else None
            if click_fn is not None:
                item["on_click"] = None  # prevent duplicate click callbacks
                # Grant foreground activation right immediately while Knock holds
                # Windows's "last real input event" privilege on WM_LBUTTONUP.
                try:
                    user32.AllowSetForegroundWindow(ASFW_ANY)
                except Exception:
                    pass
                self._notify_status(item, "popup_click_received")
                with self._click_q_lock:
                    self._click_q.append(click_fn)
                self._click_wake.set()
            self._start_fade(hwnd)
            return 0
        if msg == WM_DESTROY:
            self._cleanup_window(hwnd)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ---------------- Click Worker ----------------

    def _click_worker(self):
        """单 daemon worker：执行点击回调（_open_im_for 等业务逻辑）。"""
        while True:
            self._click_wake.clear()
            with self._click_q_lock:
                try:
                    fn = self._click_q.popleft()
                except IndexError:
                    fn = None
            if fn is None:
                if self._click_stop.is_set():
                    return
                self._click_wake.wait()
                continue
            print("[click] CALLBACK_BEGIN")
            t0 = __import__("time").time()
            try:
                fn()
            except Exception:
                import traceback
                print(f"[click] CALLBACK_ERROR\n{traceback.format_exc()}")
            print(f"[click] CALLBACK_END "
                  f"{int((__import__('time').time() - t0) * 1000)}ms")

    # ---------------- 窗口生命周期 ----------------

    def _on_show(self):
        """drain pending queue：一条 wake 消息处理全部待显示通知。
        不依赖 1 request = 1 message 的严格映射。
        取出即视为 Native 接管（与 show() 的 ownership 判定互斥）。"""
        while True:
            with self._q_lock:
                try:
                    item = self._q.popleft()
                except IndexError:
                    return
            # Window ownership already transferred to Native: never hand back to Tk.
            # Pending is bounded to the newest three requests under high burst load.
            self._waiting.append(item)
            try:
                self._pump_waiting()
            except Exception:
                import traceback
                print(f"[popup_native] show failed:\n{traceback.format_exc()}")

    def _card_origin(self, item, canvas_x, canvas_y):
        """Return screen origin for the primary card HWND given canvas (x, y)."""
        if item.get("shadow_image") is not None:
            cx, cy = item["card_rect"][0], item["card_rect"][1]
            return int(canvas_x) + cx, int(canvas_y) + cy
        return int(canvas_x), int(canvas_y)

    def _move_window(self, hwnd, x, y):
        """Move popup stack (card + optional GPU blur + shadow) atomically without activation."""
        item = self._windows.get(hwnd)
        ix, iy = int(x), int(y)
        shadow_hwnd = item.get("shadow_hwnd") if item else None
        blur_surf = item.get("blur_surface") if item else None
        blur_hwnd = blur_surf.hwnd if blur_surf and blur_surf.hwnd else None
        if shadow_hwnd or blur_hwnd:
            card_x, card_y = self._card_origin(item, ix, iy)
            count = 1 + (1 if blur_hwnd else 0) + (1 if shadow_hwnd else 0)
            hdwp = user32.BeginDeferWindowPos(count)
            moved = False
            if hdwp:
                hdwp = user32.DeferWindowPos(
                    hdwp, hwnd, None, card_x, card_y, 0, 0,
                    SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
                )
            prev_hwnd = hwnd
            if hdwp and blur_hwnd:
                hdwp = user32.DeferWindowPos(
                    hdwp, blur_hwnd, prev_hwnd, card_x, card_y, 0, 0,
                    SWP_NOSIZE | SWP_NOACTIVATE,
                )
                prev_hwnd = blur_hwnd
            if hdwp and shadow_hwnd:
                hdwp = user32.DeferWindowPos(
                    hdwp, shadow_hwnd, prev_hwnd, ix, iy, 0, 0,
                    SWP_NOSIZE | SWP_NOACTIVATE,
                )
            if hdwp:
                moved = bool(user32.EndDeferWindowPos(hdwp))
            if not moved:
                ok_all = bool(user32.SetWindowPos(
                    hwnd, None, card_x, card_y, 0, 0,
                    SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
                ))
                prev_hwnd = hwnd
                if blur_hwnd:
                    ok_all = bool(user32.SetWindowPos(
                        blur_hwnd, prev_hwnd, card_x, card_y, 0, 0,
                        SWP_NOSIZE | SWP_NOACTIVATE,
                    )) and ok_all
                    prev_hwnd = blur_hwnd
                if shadow_hwnd:
                    ok_all = bool(user32.SetWindowPos(
                        shadow_hwnd, prev_hwnd, ix, iy, 0, 0,
                        SWP_NOSIZE | SWP_NOACTIVATE,
                    )) and ok_all
                moved = ok_all
            if not moved:
                print(
                    f"[popup_native] MoveWindow(paired) FAILED "
                    f"err={ctypes.get_last_error()}"
                )
                return False
            if blur_surf is not None and hasattr(blur_surf, "note_window_pos"):
                blur_surf.note_window_pos(card_x, card_y)
        else:
            ok = user32.SetWindowPos(
                hwnd, None, ix, iy, 0, 0,
                SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
            )
            if not ok:
                print(
                    f"[popup_native] SetWindowPos FAILED "
                    f"err={ctypes.get_last_error()}"
                )
                return False
        if item:
            item["current_x"] = ix
            item["current_y"] = iy
        return True

    def _arm_dismiss_timer(self, hwnd, item):
        """Start user-visible duration countdown after slide completion."""
        dur = item["duration_ms"]
        if dur <= 0:
            return True

        tid = user32.SetTimer(
            hwnd,
            DISMISS_TIMER_ID,
            dur,
            None,
        )
        if not tid:
            print(
                f"[popup_native] SetTimer(dismiss) FAILED "
                f"err={ctypes.get_last_error()}"
            )
            return False

        return True

    def _finish_slide(self, hwnd, item, *, snap_to_final=True):
        if item.get("slide_complete"):
            return

        self._disarm_anim(hwnd, "slide")
        started_at = item.get("slide_started_at")
        frames = int(item.get("slide_frames", 0))
        if started_at is not None and frames > 0:
            elapsed_s = max(0.001, time.perf_counter() - started_at)
            self._last_anim_fps = round(frames / elapsed_s, 1)

        if snap_to_final:
            if not self._move_window(
                hwnd,
                item["final_x"],
                item["final_y"],
            ):
                user32.DestroyWindow(hwnd)
                return

        if item.get("enter_animation") in ("fade", "pop") or item.get("fade_with_slide"):
            item["current_x"] = item["final_x"]
            item["current_y"] = item["final_y"]
            blur_surf = item.get("blur_surface")
            if blur_surf is not None and item.get("enter_animation") == "pop":
                card_x, card_y = self._card_origin(item, item["final_x"], item["final_y"])
                cw, ch = item["image"].size
                cr = float((item.get("gpu_blur_spec") or {}).get("corner_radius", 0.0))
                blur_surf.set_bounds(
                    card_x, card_y, cw, ch, cr,
                    insert_after_hwnd=hwnd, alpha=item.get("base_alpha", 255),
                )
            if not self._update_window_alpha(hwnd, item, item.get("base_alpha", 255)):
                user32.DestroyWindow(hwnd)
                return

        if (item.get("adaptive_contrast") is not None
                and (item["final_x"], item["final_y"]) != (item["base_x"], item["base_y"])):
            self._update_adaptive_contrast_at(hwnd, item, item["final_x"], item["final_y"])

        item.pop("pop_card_pm", None)
        item.pop("pop_shadow_pm", None)
        item["slide_complete"] = True

        if not self._arm_dismiss_timer(hwnd, item):
            user32.DestroyWindow(hwnd)

    def _upload_transient_frame(self, hwnd, img, dst_x, dst_y, alpha):
        """Upload a transient resized frame for pop scale animation and free immediately."""
        surface, _, _ = self._upload_layered_surface(hwnd, img, dst_x, dst_y, alpha=alpha)
        if surface is None:
            return False
        hdc, hbmp, old, _ = surface
        self._free_surface(hdc, hbmp, old)
        return True

    def _render_scaled_pop_frame(self, hwnd, item, canvas_x, canvas_y, factor, alpha):
        """Render one centered scaled frame across card, GPU blur, and shadow layers."""
        card_pm = item.get("pop_card_pm")
        if card_pm is None:
            card_pm = item["image"].convert("RGBa")
            item["pop_card_pm"] = card_pm
        card_w, card_h = card_pm.size
        card_x, card_y = self._card_origin(item, canvas_x, canvas_y)
        center_x = card_x + card_w * 0.5
        center_y = card_y + card_h * 0.5

        scaled_w = max(2, int(round(card_w * factor)))
        scaled_h = max(2, int(round(card_h * factor)))
        dst_cx = int(round(center_x - scaled_w * 0.5))
        dst_cy = int(round(center_y - scaled_h * 0.5))

        card_frame = card_pm.resize((scaled_w, scaled_h), Image.Resampling.BILINEAR)
        if not self._upload_transient_frame(hwnd, card_frame, dst_cx, dst_cy, alpha):
            return False

        blur_surf = item.get("blur_surface")
        if blur_surf is not None:
            base_cr = float((item.get("gpu_blur_spec") or {}).get("corner_radius", 0.0))
            if hasattr(blur_surf, "set_visual_rect"):
                # Pre-size envelope to cover the ~1.06x spring peak once so mid-animation
                # frames avoid synchronous SetWindowPos DWM reallocations.
                env_w = int(round(card_w * 1.08)) + 4
                env_h = int(round(card_h * 1.08)) + 4
                env_x = int(round(center_x - env_w * 0.5))
                env_y = int(round(center_y - env_h * 0.5))
                blur_surf.set_visual_rect(
                    dst_cx, dst_cy, scaled_w, scaled_h, base_cr * factor,
                    insert_after_hwnd=hwnd, alpha=alpha,
                    envelope_rect=(env_x, env_y, env_w, env_h),
                )
            else:
                blur_surf.set_bounds(
                    dst_cx, dst_cy, scaled_w, scaled_h, base_cr * factor,
                    insert_after_hwnd=hwnd, alpha=alpha,
                )

        shadow_hwnd = item.get("shadow_hwnd")
        shadow_img = item.get("shadow_image")
        if shadow_hwnd and shadow_img is not None:
            shadow_pm = item.get("pop_shadow_pm")
            if shadow_pm is None:
                shadow_pm = shadow_img.convert("RGBa")
                item["pop_shadow_pm"] = shadow_pm
            sw, sh = shadow_pm.size
            s_scaled_w = max(2, int(round(sw * factor)))
            s_scaled_h = max(2, int(round(sh * factor)))
            pad_l, pad_t = item["card_rect"][0], item["card_rect"][1]
            pivot_sx = (pad_l + card_w * 0.5) * factor
            pivot_sy = (pad_t + card_h * 0.5) * factor
            s_dst_x = int(round(center_x - pivot_sx))
            s_dst_y = int(round(center_y - pivot_sy))
            shadow_frame = shadow_pm.resize((s_scaled_w, s_scaled_h), Image.Resampling.BILINEAR)
            if not self._upload_transient_frame(shadow_hwnd, shadow_frame, s_dst_x, s_dst_y, alpha):
                return False
        return True

    def _advance_pop(self, hwnd, item, progress):
        factor = _pop_spring_scale(progress)
        alpha_t = min(1.0, progress / 0.28)
        alpha = max(1, min(255, int(round(item.get("base_alpha", 255) * _ease_out_cubic(alpha_t)))))

        canvas_x = item["final_x"]
        canvas_y = item["final_y"]
        item["current_x"] = canvas_x
        item["current_y"] = canvas_y
        return self._render_scaled_pop_frame(hwnd, item, canvas_x, canvas_y, factor, alpha)

    def _advance_pop_exit(self, hwnd, item, progress, base_alpha):
        factor = _pop_exit_scale(progress)
        if progress <= 0.28:
            alpha = max(0, min(255, int(base_alpha)))
        else:
            au = min(1.0, (progress - 0.28) / 0.72)
            alpha = max(0, min(255, int(round(base_alpha * (1.0 - au * au)))))
        canvas_x = item.get("exit_from_x", item["final_x"])
        canvas_y = item.get("exit_from_y", item["final_y"])
        item["current_x"] = canvas_x
        item["current_y"] = canvas_y
        return self._render_scaled_pop_frame(hwnd, item, canvas_x, canvas_y, factor, alpha)

    def _advance_slide(self, hwnd):
        item = self._windows.get(hwnd)
        if not item or item.get("slide_complete"):
            self._disarm_anim(hwnd, "slide")
            return

        item["slide_frames"] = int(item.get("slide_frames", 0)) + 1
        started_at = item.get("slide_started_at")
        if started_at is None:
            started_at = time.perf_counter()
            item["slide_started_at"] = started_at

        anim = item.get("enter_animation", "slide")
        dur_ms = (
            FADE_IN_DURATION_MS if anim == "fade"
            else POP_DURATION_MS if anim == "pop"
            else SLIDE_DURATION_MS
        )
        elapsed_ms = (time.perf_counter() - started_at) * 1000.0
        progress = min(max(elapsed_ms / dur_ms, 0.0), 1.0)

        if anim == "fade":
            alpha = int(round(item.get("base_alpha", 255) * _fade_in_ease(progress)))
            item["current_x"] = item["final_x"]
            item["current_y"] = item["final_y"]
            if not self._update_window_alpha(hwnd, item, alpha):
                self._finish_slide(hwnd, item, snap_to_final=True)
                return
            if progress >= 1.0:
                self._finish_slide(hwnd, item, snap_to_final=False)
            return

        if anim == "pop":
            if progress >= 1.0:
                self._finish_slide(hwnd, item, snap_to_final=True)
                return
            if not self._advance_pop(hwnd, item, progress):
                self._finish_slide(hwnd, item, snap_to_final=True)
            return

        x = _slide_x(item["slide_start_x"], item["final_x"], progress)
        y = _slide_x(item["slide_start_y"], item["final_y"], progress)

        if item.get("fade_with_slide"):
            item["current_x"] = int(x)
            item["current_y"] = int(y)
            alpha = int(round(item.get("base_alpha", 255) * _ease_out_cubic(progress)))
            if not self._update_window_alpha(hwnd, item, alpha, sync_blur_pos=True):
                self._finish_slide(hwnd, item, snap_to_final=True)
                return
        elif not self._move_window(hwnd, x, y):
            self._finish_slide(hwnd, item, snap_to_final=True)
            return

        if progress >= 1.0:
            self._finish_slide(hwnd, item, snap_to_final=False)

    @staticmethod
    def _point_in_close_rect(item, lx: int, ly: int) -> bool:
        cr = item.get("close_rect")
        if not cr or len(cr) != 4:
            return False
        x1, y1, x2, y2 = cr
        return x1 <= lx <= x2 and y1 <= ly <= y2

    def _get_or_build_hover_hdc(self, item, state: str):
        if state == "none":
            return item.get("hdc")
        cache = item.setdefault("hover_surfaces", {})
        if state in cache:
            return cache[state][0]
        render_fn = item.get("render_hover")
        if not callable(render_fn):
            return item.get("hdc")
        try:
            img_h = render_fn(state)
            if img_h is None:
                return item.get("hdc")
            w, h = img_h.size
            bgra = to_bgra_premultiplied(img_h)
            bmi = BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = w
            bmi.bmiHeader.biHeight = -h
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = BI_RGB
            bmi.bmiHeader.biSizeImage = w * h * 4
            hdc = gdi32.CreateCompatibleDC(None)
            if not hdc:
                return item.get("hdc")
            bits = LPVOID()
            hbmp = gdi32.CreateDIBSection(
                hdc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0
            )
            if not hbmp:
                gdi32.DeleteDC(hdc)
                return item.get("hdc")
            old = gdi32.SelectObject(hdc, hbmp)
            ctypes.memmove(bits, bgra, len(bgra))
            cache[state] = (hdc, hbmp, old, bits)
            return hdc
        except Exception:
            return item.get("hdc")

    def _apply_hover_state(self, hwnd, item, next_state: str):
        item["hover_state"] = next_state
        user32.SetCursor(_hand_cursor if next_state in ("close", "close_pressed") else _arrow_cursor)
        target_hdc = self._get_or_build_hover_hdc(item, next_state)
        if not target_hdc:
            return
        canvas_x = item.get("current_x", item["final_x"])
        canvas_y = item.get("current_y", item["final_y"])
        card_x, card_y = self._card_origin(item, canvas_x, canvas_y)
        card_w, card_h = item["image"].size
        pt_dst = POINT(card_x, card_y)
        size = SIZE(card_w, card_h)
        pt_src = POINT(0, 0)
        blend = BLENDFUNCTION()
        blend.BlendOp = AC_SRC_OVER
        blend.BlendFlags = 0
        blend.SourceConstantAlpha = max(0, min(255, int(item.get("base_alpha", 255))))
        blend.AlphaFormat = AC_SRC_ALPHA
        user32.UpdateLayeredWindow(
            hwnd, None, ctypes.byref(pt_dst), ctypes.byref(size),
            target_hdc, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA,
        )

    def _update_window_alpha(self, hwnd, item, alpha, *, sync_blur_pos=False):
        alpha = max(0, min(int(alpha), 255))

        canvas_x = item.get("current_x", item["final_x"])
        canvas_y = item.get("current_y", item["final_y"])
        card_x, card_y = self._card_origin(item, canvas_x, canvas_y)
        img = item["image"]
        card_w, card_h = img.size

        pt_dst = POINT(card_x, card_y)
        size = SIZE(card_w, card_h)
        pt_src = POINT(0, 0)

        blend = BLENDFUNCTION()
        blend.BlendOp = AC_SRC_OVER
        blend.BlendFlags = 0
        blend.SourceConstantAlpha = alpha
        blend.AlphaFormat = AC_SRC_ALPHA

        active_state = item.get("hover_state", "none")
        hover_cache = item.get("hover_surfaces") or {}
        active_hdc = hover_cache[active_state][0] if active_state in hover_cache else item["hdc"]

        ok = user32.UpdateLayeredWindow(
            hwnd,
            None,
            ctypes.byref(pt_dst),
            ctypes.byref(size),
            active_hdc,
            ctypes.byref(pt_src),
            0,
            ctypes.byref(blend),
            ULW_ALPHA,
        )

        if not ok:
            print(
                f"[popup_native] UpdateLayeredWindow(fade) FAILED "
                f"alpha={alpha} err={ctypes.get_last_error()}"
            )
            return False

        blur_surf = item.get("blur_surface")
        if blur_surf is not None:
            if sync_blur_pos:
                cr = float((item.get("gpu_blur_spec") or {}).get("corner_radius", 0.0))
                blur_surf.set_bounds(
                    card_x, card_y, card_w, card_h, cr,
                    insert_after_hwnd=hwnd, alpha=alpha,
                )
            else:
                blur_surf.set_opacity(alpha)

        shadow_hwnd = item.get("shadow_hwnd")
        shadow_hdc = item.get("shadow_hdc")
        shadow_img = item.get("shadow_image")
        if shadow_hwnd and shadow_hdc and shadow_img is not None:
            s_w, s_h = shadow_img.size
            s_dst = POINT(canvas_x, canvas_y)
            s_size = SIZE(s_w, s_h)
            s_ok = user32.UpdateLayeredWindow(
                shadow_hwnd,
                None,
                ctypes.byref(s_dst),
                ctypes.byref(s_size),
                shadow_hdc,
                ctypes.byref(pt_src),
                0,
                ctypes.byref(blend),
                ULW_ALPHA,
            )
            if not s_ok:
                print(
                    f"[popup_native] UpdateLayeredWindow(shadow fade) FAILED "
                    f"alpha={alpha} err={ctypes.get_last_error()}"
                )
                return False

        return True

    def _pump_waiting(self):
        """Admission control on the native message thread; max 3 HWNDs always."""
        self._stack[:] = [h for h in self._stack if h in self._windows]
        while self._waiting and len(self._stack) < MAX_VISIBLE_POPUPS:
            item = self._waiting.popleft()
            self._create_window(item)
        if self._waiting and len(self._stack) >= MAX_VISIBLE_POPUPS:
            # Fade an existing oldest; do not create a fourth transient HWND.
            self._start_fade(self._stack[0])

    def _start_fade(self, hwnd):
        item = self._windows.get(hwnd)
        if not item or item.get("fade_started_at") is not None:
            return
        self._disarm_anim(hwnd, "slide")
        self._disarm_anim(hwnd, "reflow")
        user32.KillTimer(hwnd, DISMISS_TIMER_ID)
        item["fade_started_at"] = time.perf_counter()
        item["fade_complete"] = False
        item["fade_base_alpha"] = item.get("base_alpha", 255)

        anim = item.get("enter_animation", "slide")
        item["exit_animation"] = anim
        cur_x = int(item.get("current_x", item["final_x"]))
        cur_y = int(item.get("current_y", item["final_y"]))
        item["exit_from_x"] = cur_x
        item["exit_from_y"] = cur_y

        if anim == "slide":
            from popup_stack_layout import resolve_slide_direction, slide_start_xy
            win_w, win_h = item.get("canvas_size", item["image"].size)
            direction = item.get("resolved_slide_dir") or resolve_slide_direction(
                item["position"], item.get("slide_direction", "auto"),
                cur_x, cur_y, item["card_rect"], item["work_rect"],
            )
            to_x, to_y, exit_fade = slide_start_xy(
                cur_x, cur_y, direction, win_w, win_h,
                item["card_rect"], item["work_rect"], item["placement_scale"],
                offscreen_gap=SLIDE_OFFSCREEN_GAP,
            )
            item["exit_to_x"] = to_x
            item["exit_to_y"] = to_y
            item["exit_fade_with_slide"] = exit_fade
        elif anim == "pop":
            active_img = item["image"]
            st = item.get("hover_state", "none")
            if st != "none" and callable(item.get("render_hover")):
                try:
                    h_img = item["render_hover"](st)
                    if h_img is not None and h_img.size == active_img.size:
                        active_img = h_img
                except Exception:
                    pass
            item["pop_card_pm"] = active_img.convert("RGBa")
            if item.get("shadow_image") is not None:
                item["pop_shadow_pm"] = item["shadow_image"].convert("RGBa")

        if not self._arm_anim(hwnd, "fade"):
            user32.DestroyWindow(hwnd)

    def _clear_hover_surfaces(self, item):
        for surf in (item.get("hover_surfaces") or {}).values():
            self._free_surface(surf[0], surf[1], surf[2])
        item["hover_surfaces"] = {}

    def _update_adaptive_contrast_at(self, hwnd, item, canvas_x, canvas_y):
        """Re-check desktop luminance after reflow and flip white/dark glass text if needed."""
        ac = item.get("adaptive_contrast")
        bits = item.get("bits")
        hdc = item.get("hdc")
        if ac is None or not bits or not hdc:
            return
        try:
            from popup_glass import sample_backdrop_luminance, should_use_dark_glass
            card_x, card_y = self._card_origin(item, canvas_x, canvas_y)
            cw, ch = item["image"].size
            bg_luma = sample_backdrop_luminance(
                card_x, card_y, cw, ch, exclude_hwnds=self.get_active_hwnds()
            )
            next_dark = should_use_dark_glass(
                ac["eff_style"], bg_luma, translucent=True, blur_opacity=ac["blur_opacity"]
            )
            if next_dark == ac["dark_glass_box"][0]:
                return
            ac["dark_glass_box"][0] = next_dark
            new_img = ac["render_rest"](next_dark)
            if new_img is None or new_img.size != (cw, ch):
                return
            bgra = to_bgra_premultiplied(new_img)
            ctypes.memmove(bits, bgra, len(bgra))
            item["image"] = new_img
            self._clear_hover_surfaces(item)
            self._update_window_alpha(hwnd, item, item.get("base_alpha", 255))
            if item.get("hover_state", "none") != "none":
                self._apply_hover_state(hwnd, item, item["hover_state"])
        except Exception:
            pass

    def _reflow_stack(self):
        """Reassign overlapping slots; animate only existing, fully-owned HWNDs."""
        from popup_stack_layout import slot_position
        count = len(self._stack)
        for index, hwnd in enumerate(self._stack):
            item = self._windows.get(hwnd)
            if not item or item.get("fade_started_at") is not None:
                continue
            base_x, base_y = item["base_x"], item["base_y"]
            position = item["position"]
            scale = item["placement_scale"]
            target_x, target_y = slot_position(base_x, base_y,
                count - index - 1, position, scale,
                gap_x=STACK_GAP_X, gap_y=STACK_GAP_Y,
                work_rect=item["work_rect"],
                image_size=item.get("canvas_size", item["image"].size),
                card_rect=item.get("card_rect"),
                stack_mode=item.get("stack_mode", "stack"),
                list_gap=LIST_GAP_Y)
            # A new popup has its own entry slide; set final target only.
            item["final_x"], item["final_y"] = target_x, target_y
            if not item.get("slide_complete", False):
                continue
            if (item.get("current_x"), item.get("current_y")) == (target_x, target_y):
                self._disarm_anim(hwnd, "reflow")
                continue
            self._disarm_anim(hwnd, "reflow")
            item["reflow_from_x"] = item["current_x"]
            item["reflow_from_y"] = item["current_y"]
            item["reflow_started_at"] = time.perf_counter()
            if not self._arm_anim(hwnd, "reflow"):
                self._move_window(hwnd, target_x, target_y)

    def _advance_reflow(self, hwnd):
        item = self._windows.get(hwnd)
        if not item or item.get("fade_started_at") is not None:
            self._disarm_anim(hwnd, "reflow")
            return
        t0 = item.get("reflow_started_at")
        if t0 is None:
            self._disarm_anim(hwnd, "reflow")
            return
        progress = min(1.0, max(0.0,
            (time.perf_counter() - t0) * 1000 / REFLOW_DURATION_MS))
        x = _slide_x(item["reflow_from_x"], item["final_x"], progress)
        y = _slide_x(item["reflow_from_y"], item["final_y"], progress)
        if not self._move_window(hwnd, x, y):
            user32.DestroyWindow(hwnd)
            return
        if progress >= 1.0:
            self._disarm_anim(hwnd, "reflow")
            if item.get("adaptive_contrast") is not None:
                self._update_adaptive_contrast_at(hwnd, item, item["final_x"], item["final_y"])

    def _advance_fade(self, hwnd):
        item = self._windows.get(hwnd)
        if not item or item.get("fade_complete"):
            self._disarm_anim(hwnd, "fade")
            return

        started_at = item.get("fade_started_at")
        if started_at is None:
            self._disarm_anim(hwnd, "fade")
            return

        anim = item.get("exit_animation", "fade")
        dur_ms = (
            SLIDE_EXIT_DURATION_MS if anim == "slide"
            else POP_EXIT_DURATION_MS if anim == "pop"
            else FADE_DURATION_MS
        )
        elapsed_ms = (time.perf_counter() - started_at) * 1000.0
        progress = min(max(elapsed_ms / dur_ms, 0.0), 1.0)

        if progress >= 1.0:
            item["fade_complete"] = True
            self._disarm_anim(hwnd, "fade")
            user32.DestroyWindow(hwnd)
            return

        base_alpha = item.get("fade_base_alpha", item.get("base_alpha", 255))

        if anim == "slide":
            x = _slide_out_x(item["exit_from_x"], item["exit_to_x"], progress)
            y = _slide_out_x(item["exit_from_y"], item["exit_to_y"], progress)
            if item.get("exit_fade_with_slide"):
                item["current_x"] = int(x)
                item["current_y"] = int(y)
                alpha = max(0, min(255, int(round(base_alpha * (1.0 - progress * progress)))))
                if not self._update_window_alpha(hwnd, item, alpha, sync_blur_pos=True):
                    user32.DestroyWindow(hwnd)
                    return
            else:
                if not self._move_window(hwnd, x, y):
                    user32.DestroyWindow(hwnd)
                    return
            return

        if anim == "pop":
            if not self._advance_pop_exit(hwnd, item, progress, base_alpha):
                user32.DestroyWindow(hwnd)
            return

        fade_factor = _fade_alpha(progress)
        alpha = int(round(base_alpha * fade_factor / 255.0))
        if not self._update_window_alpha(hwnd, item, alpha):
            user32.DestroyWindow(hwnd)
            return

    @staticmethod
    def _notify_status(item, event, code=None):
        callback = item.get("on_status") if isinstance(item, dict) else None
        if callback is None:
            return
        try:
            callback(event, code)
        except Exception:
            # Diagnostic callbacks must never break the native popup thread.
            pass

    @staticmethod
    def _upload_layered_surface(hwnd, img, dst_x, dst_y, alpha=255):
        """Create 32-bit top-down premultiplied BGRA DIB and commit via UpdateLayeredWindow."""
        w, h = img.size
        bgra = to_bgra_premultiplied(img)

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h              # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        bmi.bmiHeader.biSizeImage = w * h * 4

        hdc = gdi32.CreateCompatibleDC(None)
        if not hdc:
            return None, ctypes.get_last_error(), "CreateCompatibleDC"
        bits = LPVOID()
        hbmp = gdi32.CreateDIBSection(
            hdc, ctypes.byref(bmi), DIB_RGB_COLORS,
            ctypes.byref(bits), None, 0)
        if not hbmp:
            err = ctypes.get_last_error()
            gdi32.DeleteDC(hdc)
            return None, err, "CreateDIBSection"
        old = gdi32.SelectObject(hdc, hbmp)
        old_val = old.value if hasattr(old, "value") else int(old)
        if not old or old_val in (0, 0xFFFFFFFFFFFFFFFF):   # NULL / HGDI_ERROR
            err = ctypes.get_last_error()
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc)
            return None, err, "SelectObject"
        ctypes.memmove(bits, bgra, len(bgra))

        pt_dst = POINT(int(dst_x), int(dst_y))
        size = SIZE(w, h)
        pt_src = POINT(0, 0)
        blend = BLENDFUNCTION()
        blend.BlendOp = AC_SRC_OVER
        blend.BlendFlags = 0
        blend.SourceConstantAlpha = max(0, min(255, int(alpha)))
        blend.AlphaFormat = AC_SRC_ALPHA

        ok = user32.UpdateLayeredWindow(
            hwnd, None,
            ctypes.byref(pt_dst), ctypes.byref(size),
            hdc, ctypes.byref(pt_src),
            0, ctypes.byref(blend), ULW_ALPHA,
        )
        if not ok:
            err = ctypes.get_last_error()
            gdi32.SelectObject(hdc, old)
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc)
            return None, err, "UpdateLayeredWindow"
        return (hdc, hbmp, old, bits), 0, None

    @staticmethod
    def _free_surface(hdc, hbmp, old):
        try:
            if old and hbmp:
                gdi32.SelectObject(hdc, old)
            if hbmp:
                gdi32.DeleteObject(hbmp)
            if hdc:
                gdi32.DeleteDC(hdc)
        except Exception:
            pass

    def _create_window(self, item):
        from popup_stack_layout import resolve_slide_direction, slide_start_xy

        img = item["image"]
        shadow_img = item.get("shadow_image")
        win_w, win_h = item.get("canvas_size", img.size)
        custom_anchor = item.get("custom_anchor")
        target_dev = (
            custom_anchor.get("monitor", "")
            if item["position"] == "自定义" and isinstance(custom_anchor, dict)
            else ""
        )
        if self._placement is None or self._placement[0] != target_dev:
            work_rect, scale = get_target_monitor_geometry(item["position"], custom_anchor)
            self._placement = (target_dev, work_rect, scale)
        else:
            _, work_rect, scale = self._placement

        base_x, base_y = _position_xy(
            item["position"], win_w, win_h, item["card_rect"], work_rect, scale,
            custom_anchor=custom_anchor,
        )
        item["base_x"], item["base_y"] = base_x, base_y
        item["work_rect"], item["placement_scale"] = work_rect, scale

        # Latest goes to main slot; existing popups will reflow to rear slots.
        final_x, final_y = base_x, base_y
        anim = item.get("enter_animation", "slide")
        if anim in ("fade", "pop"):
            start_x, start_y = final_x, final_y
            fade_with_slide = False
            initial_alpha = 0
        else:
            direction = resolve_slide_direction(
                item["position"], item.get("slide_direction", "auto"),
                final_x, final_y, item["card_rect"], work_rect,
            )
            item["resolved_slide_dir"] = direction
            start_x, start_y, fade_with_slide = slide_start_xy(
                final_x, final_y, direction, win_w, win_h,
                item["card_rect"], work_rect, scale,
                offscreen_gap=SLIDE_OFFSCREEN_GAP,
            )
            initial_alpha = 0 if fade_with_slide else 255

        item["slide_start_x"] = start_x
        item["slide_start_y"] = start_y
        item["fade_with_slide"] = fade_with_slide
        item["final_x"] = final_x
        item["final_y"] = final_y
        item["current_x"] = start_x
        item["current_y"] = start_y
        item["base_alpha"] = 255
        item["fade_base_alpha"] = 255
        item["slide_started_at"] = None
        item["slide_complete"] = False
        item["fade_started_at"] = None
        item["fade_complete"] = False
        if anim == "pop":
            item["pop_card_pm"] = img.convert("RGBa")
            if shadow_img is not None:
                item["pop_shadow_pm"] = shadow_img.convert("RGBa")

        hinst = kernel32.GetModuleHandleW(None)
        ex_style = (WS_EX_LAYERED | WS_EX_TOPMOST
                    | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)

        # 1) Create click-through shadow HWND first (sits directly behind card HWND)
        if shadow_img is not None:
            s_w, s_h = shadow_img.size
            shadow_hwnd = user32.CreateWindowExW(
                ex_style | WS_EX_TRANSPARENT,
                ctypes.cast(ctypes.c_wchar_p(CLASS_NAME), LPVOID),
                ctypes.cast(ctypes.c_wchar_p("KnockPopupShadow"), LPVOID),
                WS_POPUP,
                start_x, start_y, s_w, s_h,
                None, None, hinst, None,
            )
            if not shadow_hwnd:
                error_code = ctypes.get_last_error()
                print(f"[popup_native] CreateWindowExW(shadow) FAILED err={error_code}")
                self._notify_status(item, "popup_native_window_failed", error_code)
                return
            surface, error_code, stage = self._upload_layered_surface(
                shadow_hwnd, shadow_img, start_x, start_y, alpha=initial_alpha)
            if surface is None:
                print(f"[popup_native] {stage}(shadow) FAILED err={error_code}")
                self._notify_status(item, "popup_native_window_failed", error_code)
                user32.DestroyWindow(shadow_hwnd)
                return
            item["shadow_hwnd"] = shadow_hwnd
            (item["shadow_hdc"], item["shadow_hbmp"],
             item["shadow_old"], item["shadow_bits"]) = surface

        # 2) Create clickable card HWND directly on top of its shadow HWND
        card_x, card_y = self._card_origin(item, start_x, start_y)
        card_w, card_h = img.size
        # Python 3.12+: py_object 需经 byref 转指针；item_ref 存活至
        # CreateWindowExW 返回（WM_NCCREATE 在调用栈内同步触发）。
        item_ref = ctypes.py_object(item)
        hwnd = user32.CreateWindowExW(
            ex_style,
            ctypes.cast(ctypes.c_wchar_p(CLASS_NAME), LPVOID),
            ctypes.cast(ctypes.c_wchar_p("KnockPopup"), LPVOID),
            WS_POPUP,
            card_x, card_y, card_w, card_h,
            None, None, hinst,
            ctypes.cast(ctypes.byref(item_ref), ctypes.c_void_p),
        )
        if not hwnd:
            error_code = ctypes.get_last_error()
            print(f"[popup_native] CreateWindowExW FAILED err={error_code}")
            self._notify_status(item, "popup_native_window_failed", error_code)
            if item.get("shadow_hwnd"):
                user32.DestroyWindow(item["shadow_hwnd"])
                self._free_surface(item["shadow_hdc"], item["shadow_hbmp"], item["shadow_old"])
                item["shadow_hwnd"] = item["shadow_hdc"] = item["shadow_hbmp"] = item["shadow_old"] = item["shadow_bits"] = None
            return

        surface, error_code, stage = self._upload_layered_surface(
            hwnd, img, card_x, card_y, alpha=initial_alpha)
        if surface is None:
            print(f"[popup_native] {stage} FAILED err={error_code}")
            self._notify_status(item, "popup_native_window_failed", error_code)
            user32.DestroyWindow(hwnd)
            return

        item["hdc"], item["hbmp"], item["old"], item["bits"] = surface

        # 3) Optional real-time GPU Gaussian blur backdrop sitting strictly between card & shadow
        blur_spec = item.get("gpu_blur_spec")
        blur_surf = None
        if blur_spec and self._gpu_blur is not None and self._gpu_blur.available:
            blur_surf = self._gpu_blur.create_surface(
                card_x, card_y, card_w, card_h,
                float(blur_spec.get("corner_radius", 0.0)),
                blur_amount=float(blur_spec.get("blur_amount", 20.0)),
                initial_alpha=initial_alpha,
            )
            item["blur_surface"] = blur_surf

        with self._hwnd_lock:
            self._active_hwnds.add(int(hwnd))
            if blur_surf and blur_surf.hwnd:
                self._active_hwnds.add(int(blur_surf.hwnd))
            if item.get("shadow_hwnd"):
                self._active_hwnds.add(int(item["shadow_hwnd"]))

        if item.get("shadow_hwnd"):
            user32.ShowWindow(item["shadow_hwnd"], SW_SHOW_NOACTIVATE)
        if blur_surf is not None:
            blur_surf.show()
        user32.ShowWindow(hwnd, SW_SHOW_NOACTIVATE)

        # Pin strict Z-order: card (top) -> gpu blur (middle) -> shadow (bottom)
        prev_hwnd = hwnd
        if blur_surf is not None and blur_surf.hwnd:
            user32.SetWindowPos(
                blur_surf.hwnd, prev_hwnd, card_x, card_y, 0, 0,
                SWP_NOSIZE | SWP_NOACTIVATE,
            )
            prev_hwnd = blur_surf.hwnd
        if item.get("shadow_hwnd"):
            user32.SetWindowPos(
                item["shadow_hwnd"], prev_hwnd, start_x, start_y, 0, 0,
                SWP_NOSIZE | SWP_NOACTIVATE,
            )
        self._notify_status(item, "popup_native_window_shown")

        # The visible count never exceeds MAX_VISIBLE_POPUPS, even during fade.
        self._stack.append(hwnd)
        self._reflow_stack()

        # Arm entrance animation on VSync driver (falls back to SetTimer if DWM unavailable).
        item["slide_started_at"] = time.perf_counter()
        item["slide_frames"] = 0

        if not self._arm_anim(hwnd, "slide"):
            print(
                f"[popup_native] SetTimer(slide) FAILED "
                f"err={ctypes.get_last_error()} "
                f"— using static fallback"
            )

            self._finish_slide(
                hwnd,
                item,
                snap_to_final=True,
            )
            return

    def _cleanup_window(self, hwnd):
        item = self._windows.pop(hwnd, None)
        if not item:
            return

        self._disarm_anim(hwnd, "slide")
        user32.KillTimer(
            hwnd,
            DISMISS_TIMER_ID,
        )
        self._disarm_anim(hwnd, "fade")
        self._disarm_anim(hwnd, "reflow")

        shadow_hwnd = item.get("shadow_hwnd")
        blur_surf = item.get("blur_surface")
        blur_hwnd = blur_surf.hwnd if blur_surf and blur_surf.hwnd else None
        with self._hwnd_lock:
            self._active_hwnds.discard(int(hwnd))
            if blur_hwnd:
                self._active_hwnds.discard(int(blur_hwnd))
            if shadow_hwnd:
                self._active_hwnds.discard(int(shadow_hwnd))
        if blur_surf is not None:
            item["blur_surface"] = None
            blur_surf.destroy()
        if shadow_hwnd:
            item["shadow_hwnd"] = None
            try:
                user32.DestroyWindow(shadow_hwnd)
            except Exception:
                pass
        self._free_surface(item.get("shadow_hdc"), item.get("shadow_hbmp"),
                           item.get("shadow_old"))
        item["shadow_hdc"] = item["shadow_hbmp"] = item["shadow_old"] = item["shadow_bits"] = None

        self._stack[:] = [h for h in self._stack if h != hwnd]

        # WM_DESTROY is synchronous with DestroyWindow, keep model consistent.
        if not self._stack:
            self._placement = None
        if self._waiting:
            self._pump_waiting()
        else:
            self._reflow_stack()
        self._free_surface(item.get("hdc"), item.get("hbmp"), item.get("old"))
        item["hdc"] = item["hbmp"] = item["old"] = item["bits"] = None
        self._clear_hover_surfaces(item)
        item.pop("adaptive_contrast", None)
        item.pop("gpu_blur_spec", None)
        item.pop("render_hover", None)
        item.pop("pop_card_pm", None)
        item.pop("pop_shadow_pm", None)
