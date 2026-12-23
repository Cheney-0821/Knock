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
WM_LBUTTONUP            = 0x0202
WM_QUIT                 = 0x0012
WM_NCHITTEST            = 0x0084

HTCLIENT                = 1
HTTRANSPARENT           = -1

SW_SHOW_NOACTIVATE      = 4

ULW_ALPHA               = 0x00000002
AC_SRC_OVER             = 0x00
AC_SRC_ALPHA            = 0x01

SPI_GETWORKAREA         = 0x0030
MONITOR_DEFAULTTOPRIMARY = 0x00000001
MDT_EFFECTIVE_DPI       = 0
BI_RGB                  = 0
DIB_RGB_COLORS          = 0

WM_APP_SHOW             = 0x8000 + 1
DISMISS_TIMER_ID        = 1
SLIDE_TIMER_ID          = 2
FADE_TIMER_ID           = 3

SLIDE_DURATION_MS       = 180
SLIDE_TICK_MS           = 10
SLIDE_OFFSCREEN_GAP     = 60

FADE_DURATION_MS        = 180
FADE_TICK_MS            = 10
REFLOW_TIMER_ID         = 4
REFLOW_DURATION_MS      = 200
REFLOW_TICK_MS          = 10

MAX_VISIBLE_POPUPS      = 3
MAX_PENDING_POPUPS      = 3  # capped pending requests during bursts
STACK_GAP_X             = 12
STACK_GAP_Y             = 12
TOP_MARGIN_DIP          = 64
SIDE_MARGIN_DIP         = 56

SWP_NOSIZE              = 0x0001
SWP_NOZORDER            = 0x0004
SWP_NOACTIVATE          = 0x0010

WM_SETCURSOR            = 0x0020

IDC_ARROW               = 32512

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


# ============================================================================
# Win32 API 声明
# ============================================================================
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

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
user32.GetMonitorInfoW.argtypes = [HANDLE, ctypes.POINTER(MONITORINFO)]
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


# ============================================================================
# 工具函数
# ============================================================================
def to_bgra_premultiplied(img):
    """
    RGBA -> premultiplied BGRA bytes（top-down，与 PIL 行序一致）。

    UpdateLayeredWindow + AC_SRC_ALPHA 要求 premultiplied alpha:
        R' = R*A/255, G' = G*A/255, B' = B*A/255, A' = A
    内存顺序 B' G' R' A'。
    premultiplication 全流程只发生在这里一次：渲染层使用 straight alpha。
    """
    w, h = img.size
    out = bytearray(w * h * 4)
    off = 0
    for r, g, b, a in img.get_flattened_data():
        out[off]     = b * a // 255
        out[off + 1] = g * a // 255
        out[off + 2] = r * a // 255
        out[off + 3] = a
        off += 4
    return bytes(out)


def _monitor_geometry():
    """Return the PRIMARY monitor's work rectangle and its effective DPI scale.

    Windows places the primary display's virtual origin at (0, 0). Always
    anchor notifications there, regardless of foreground window or cursor.
    MONITOR_DEFAULTTOPRIMARY keeps a safe fallback if the origin is invalid.
    Re-evaluated after the current popup group finishes.
    """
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


def _position_xy(position, win_w, win_h, card, work_rect, scale):
    """Anchor the visible card, not its transparent shadow canvas."""
    from popup_stack_layout import anchor_position
    return anchor_position(position, win_w, win_h, card, work_rect, scale,
                           side_margin=SIDE_MARGIN_DIP, top_margin=TOP_MARGIN_DIP)


def _slide_start_x(position, win_w, work_rect):
    """Enter from the side of the selected monitor's work rectangle."""
    left, _, right, _ = work_rect
    if "右" in position:
        return right + SLIDE_OFFSCREEN_GAP
    return left - win_w - SLIDE_OFFSCREEN_GAP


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

    # ---------------- 公共 API ----------------

    def show(self, image, duration_ms, position="右下", card_rect=None,
             on_click=None, on_status=None, shadow_image=None):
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
            "on_click": on_click,
            "on_status": on_status,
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
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        # 线程退出前清理剩余窗口
        for hwnd in list(self._windows):
            user32.DestroyWindow(hwnd)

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
            # 兜底：始终保持标准箭头（hCursor 之外的第二道保险）
            user32.SetCursor(_arrow_cursor)
            return 1                      # TRUE：已处理
        if msg == WM_LBUTTONUP:
            # 非阻塞点击路径：复制回调 → 投递 click worker → 独立淡出当前项。
            # 不在 WNDPROC 内执行业务逻辑（窗口搜索/激活会阻塞 message pump）。
            print("[click] CLICK_WM_RECEIVED")
            item = self._windows.get(hwnd)
            click_fn = item.get("on_click") if item else None
            if click_fn is not None:
                item["on_click"] = None  # prevent duplicate click callbacks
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
        """Move an existing popup (card + paired shadow) atomically without activation."""
        item = self._windows.get(hwnd)
        ix, iy = int(x), int(y)
        shadow_hwnd = item.get("shadow_hwnd") if item else None
        if shadow_hwnd:
            card_x, card_y = self._card_origin(item, ix, iy)
            hdwp = user32.BeginDeferWindowPos(2)
            moved = False
            if hdwp:
                hdwp = user32.DeferWindowPos(
                    hdwp, hwnd, None, card_x, card_y, 0, 0,
                    SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
                )
            if hdwp:
                hdwp = user32.DeferWindowPos(
                    hdwp, shadow_hwnd, hwnd, ix, iy, 0, 0,
                    SWP_NOSIZE | SWP_NOACTIVATE,
                )
            if hdwp:
                moved = bool(user32.EndDeferWindowPos(hdwp))
            if not moved:
                ok1 = user32.SetWindowPos(
                    hwnd, None, card_x, card_y, 0, 0,
                    SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
                )
                ok2 = user32.SetWindowPos(
                    shadow_hwnd, hwnd, ix, iy, 0, 0,
                    SWP_NOSIZE | SWP_NOACTIVATE,
                )
                moved = bool(ok1 and ok2)
            if not moved:
                print(
                    f"[popup_native] MoveWindow(paired) FAILED "
                    f"err={ctypes.get_last_error()}"
                )
                return False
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

        user32.KillTimer(hwnd, SLIDE_TIMER_ID)

        if snap_to_final:
            if not self._move_window(
                hwnd,
                item["final_x"],
                item["final_y"],
            ):
                user32.DestroyWindow(hwnd)
                return

        item["slide_complete"] = True

        if not self._arm_dismiss_timer(hwnd, item):
            user32.DestroyWindow(hwnd)

    def _advance_slide(self, hwnd):
        item = self._windows.get(hwnd)
        if not item or item.get("slide_complete"):
            return

        started_at = item.get("slide_started_at")
        if started_at is None:
            # Defensive only; normal creation initializes it before SetTimer.
            started_at = time.perf_counter()
            item["slide_started_at"] = started_at

        elapsed_ms = (
            time.perf_counter() - started_at
        ) * 1000.0

        progress = min(
            max(elapsed_ms / SLIDE_DURATION_MS, 0.0),
            1.0,
        )

        x = _slide_x(
            item["slide_start_x"],
            item["final_x"],
            progress,
        )
        y = _slide_x(
            item["slide_start_y"],
            item["final_y"],
            progress,
        )

        if not self._move_window(
            hwnd,
            x,
            y,
        ):
            # Native already owns this notification.
            # Preserve delivery by degrading to the final static position.
            self._finish_slide(
                hwnd,
                item,
                snap_to_final=True,
            )
            return

        if progress >= 1.0:
            # _slide_x(progress=1) already moved to exact final_x, final_y.
            self._finish_slide(
                hwnd,
                item,
                snap_to_final=False,
            )

    def _update_window_alpha(self, hwnd, item, alpha):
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

        ok = user32.UpdateLayeredWindow(
            hwnd,
            None,
            ctypes.byref(pt_dst),
            ctypes.byref(size),
            item["hdc"],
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
        user32.KillTimer(hwnd, SLIDE_TIMER_ID)
        user32.KillTimer(hwnd, REFLOW_TIMER_ID)
        user32.KillTimer(hwnd, DISMISS_TIMER_ID)
        item["fade_started_at"] = time.perf_counter()
        item["fade_complete"] = False
        item["fade_base_alpha"] = item.get("base_alpha", 255)
        if not user32.SetTimer(hwnd, FADE_TIMER_ID, FADE_TICK_MS, None):
            user32.DestroyWindow(hwnd)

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
                image_size=item.get("canvas_size", item["image"].size))
            # A new popup has its own entry slide; set final target only.
            item["final_x"], item["final_y"] = target_x, target_y
            if not item.get("slide_complete", False):
                continue
            if (item.get("current_x"), item.get("current_y")) == (target_x, target_y):
                user32.KillTimer(hwnd, REFLOW_TIMER_ID)
                continue
            user32.KillTimer(hwnd, REFLOW_TIMER_ID)
            item["reflow_from_x"] = item["current_x"]
            item["reflow_from_y"] = item["current_y"]
            item["reflow_started_at"] = time.perf_counter()
            if not user32.SetTimer(hwnd, REFLOW_TIMER_ID, REFLOW_TICK_MS, None):
                self._move_window(hwnd, target_x, target_y)

    def _advance_reflow(self, hwnd):
        item = self._windows.get(hwnd)
        if not item or item.get("fade_started_at") is not None:
            user32.KillTimer(hwnd, REFLOW_TIMER_ID)
            return
        t0 = item.get("reflow_started_at")
        if t0 is None:
            user32.KillTimer(hwnd, REFLOW_TIMER_ID)
            return
        progress = min(1.0, max(0.0,
            (time.perf_counter() - t0) * 1000 / REFLOW_DURATION_MS))
        x = _slide_x(item["reflow_from_x"], item["final_x"], progress)
        y = _slide_x(item["reflow_from_y"], item["final_y"], progress)
        if not self._move_window(hwnd, x, y):
            user32.DestroyWindow(hwnd)
        elif progress >= 1:
            user32.KillTimer(hwnd, REFLOW_TIMER_ID)

    def _advance_fade(self, hwnd):
        item = self._windows.get(hwnd)
        if not item or item.get("fade_complete"):
            return

        started_at = item.get("fade_started_at")
        if started_at is None:
            return

        elapsed_ms = (
            time.perf_counter() - started_at
        ) * 1000.0

        progress = min(
            max(elapsed_ms / FADE_DURATION_MS, 0.0),
            1.0,
        )

        fade_factor = _fade_alpha(progress)
        base_alpha = item.get(
            "fade_base_alpha",
            item.get("base_alpha", 255),
        )
        alpha = int(round(
            base_alpha * fade_factor / 255.0
        ))

        if not self._update_window_alpha(
            hwnd,
            item,
            alpha,
        ):
            user32.DestroyWindow(hwnd)
            return

        if progress >= 1.0:
            item["fade_complete"] = True
            user32.KillTimer(hwnd, FADE_TIMER_ID)
            user32.DestroyWindow(hwnd)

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
    def _upload_layered_surface(hwnd, img, dst_x, dst_y):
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
        blend.SourceConstantAlpha = 255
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
        img = item["image"]
        shadow_img = item.get("shadow_image")
        win_w, win_h = item.get("canvas_size", img.size)
        if self._placement is None:
            self._placement = _monitor_geometry()
        work_rect, scale = self._placement
        base_x, base_y = _position_xy(item["position"], win_w, win_h,
                                     item["card_rect"], work_rect, scale)
        item["base_x"], item["base_y"] = base_x, base_y
        item["work_rect"], item["placement_scale"] = work_rect, scale

        # Latest goes to main slot; existing popups will reflow to rear slots.
        final_x, final_y = base_x, base_y
        # New notification always comes from the side; do not reuse an older
        # card's current position or the new card may appear instantaneously.
        start_x = _slide_start_x(item["position"], win_w, work_rect)
        start_y = final_y

        item["slide_start_x"] = start_x
        item["slide_start_y"] = start_y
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
                shadow_hwnd, shadow_img, start_x, start_y)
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
            hwnd, img, card_x, card_y)
        if surface is None:
            print(f"[popup_native] {stage} FAILED err={error_code}")
            self._notify_status(item, "popup_native_window_failed", error_code)
            user32.DestroyWindow(hwnd)
            return

        item["hdc"], item["hbmp"], item["old"], item["bits"] = surface

        if item.get("shadow_hwnd"):
            user32.ShowWindow(item["shadow_hwnd"], SW_SHOW_NOACTIVATE)
        user32.ShowWindow(hwnd, SW_SHOW_NOACTIVATE)
        if item.get("shadow_hwnd"):
            # Pin shadow strictly beneath its card HWND in Z-order.
            user32.SetWindowPos(
                item["shadow_hwnd"], hwnd, start_x, start_y, 0, 0,
                SWP_NOSIZE | SWP_NOACTIVATE,
            )
        self._notify_status(item, "popup_native_window_shown")

        # The visible count never exceeds MAX_VISIBLE_POPUPS, even during fade.
        self._stack.append(hwnd)
        self._reflow_stack()

        # Arm slide timer for this new item only; other cards use reflow timers.
        item["slide_started_at"] = time.perf_counter()

        tid = user32.SetTimer(
            hwnd,
            SLIDE_TIMER_ID,
            SLIDE_TICK_MS,
            None,
        )

        if not tid:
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

        user32.KillTimer(
            hwnd,
            SLIDE_TIMER_ID,
        )

        user32.KillTimer(
            hwnd,
            DISMISS_TIMER_ID,
        )

        user32.KillTimer(hwnd, FADE_TIMER_ID)
        user32.KillTimer(hwnd, REFLOW_TIMER_ID)

        self._stack[:] = [h for h in self._stack if h != hwnd]

        shadow_hwnd = item.get("shadow_hwnd")
        if shadow_hwnd:
            item["shadow_hwnd"] = None
            try:
                user32.DestroyWindow(shadow_hwnd)
            except Exception:
                pass
        self._free_surface(item.get("shadow_hdc"), item.get("shadow_hbmp"),
                           item.get("shadow_old"))
        item["shadow_hdc"] = item["shadow_hbmp"] = item["shadow_old"] = item["shadow_bits"] = None

        # WM_DESTROY is synchronous with DestroyWindow, keep model consistent.
        if not self._stack:
            self._placement = None
        if self._waiting:
            self._pump_waiting()
        else:
            self._reflow_stack()
        self._free_surface(item.get("hdc"), item.get("hbmp"), item.get("old"))
        item["hdc"] = item["hbmp"] = item["old"] = item["bits"] = None
