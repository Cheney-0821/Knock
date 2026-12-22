# -*- coding: utf-8 -*-
"""
Windows 工具：.lnk 快捷方式解析 + .exe 图标提取
零额外依赖，仅用标准库 + 可选 COM + pywin32（已随项目依赖安装）。
"""

import os
import re


# ==================== .lnk 快捷方式解析 ====================


def lnk_target(path):
    """从 .lnk 文件中提取目标路径。

    优先使用 COM（WScript.Shell），失败时回退到二进制正则扫描。
    返回目标路径字符串，或 None。
    """
    target = _lnk_via_com(path)
    if target and os.path.exists(target):
        return target

    target = _lnk_parse(path)
    if target:
        return target

    return None


def _lnk_via_com(path):
    try:
        import win32com.client
        return win32com.client.Dispatch("WScript.Shell").CreateShortcut(path).TargetPath
    except Exception:
        return None


def _lnk_parse(path):
    try:
        with open(path, "rb") as f:
            data = f.read()
    except (OSError, IOError):
        return None

    matches = re.findall(rb'[A-Za-z]:\\[^\x00]{3,}', data)
    if matches:
        raw = matches[-1]
        try:
            return raw.decode("mbcs")
        except UnicodeDecodeError:
            return raw.decode("utf-8", errors="replace")

    matches = re.findall(rb'\\\\[^\x00]{5,}', data)
    if matches:
        raw = matches[-1]
        try:
            return raw.decode("mbcs")
        except UnicodeDecodeError:
            return raw.decode("utf-8", errors="replace")

    return None


# ==================== Windows 高分辨率图标资源提取 ====================


def _shell_extract_hicon(icon_path, index, size):
    """Request the largest matching EXE/DLL icon resource via the Windows Shell.

    Unlike ExtractIconEx(), SHDefExtractIconW accepts 256px requests and honors
    both zero-based icon indexes and negative resource IDs from .lnk IconLocation.
    Returns a borrowed Win32 HICON handle which the CALLER MUST destroy.
    """
    import ctypes
    from ctypes import wintypes

    dll = ctypes.WinDLL('shell32', use_last_error=True)
    method = dll.SHDefExtractIconW
    method.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.UINT,
                       ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.HICON),
                       wintypes.UINT]
    method.restype = ctypes.c_long
    large = wintypes.HICON()
    small = wintypes.HICON()
    packed_sizes = (size & 0xffff) | ((size & 0xffff) << 16)
    hr = method(icon_path, index, 0, ctypes.byref(large),
                ctypes.byref(small), packed_sizes)
    if hr != 0 or not large.value:
        for handle in (large.value, small.value):
            if handle:
                ctypes.windll.user32.DestroyIcon(handle)
        return None
    # The large and small outputs might refer to distinct icon handles.
    if small.value and small.value != large.value:
        ctypes.windll.user32.DestroyIcon(small.value)
    return int(large.value)


def _paint_icon(hicon, size):
    """Render an HICON into transparent RGBA pixels at the requested dimension."""
    import ctypes
    from PIL import Image

    screen_dc = None
    mem_dc = None
    bitmap = None
    previous_object = None
    try:
        # Use a 32-bit top-down DIB section directly. This avoids win32ui,
        # whose MFC-backed extension causes pywin32 to bundle mfc140u.dll.
        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", ctypes.c_uint32),
                ("biWidth", ctypes.c_int32),
                ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16),
                ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32),
                ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32),
            ]

        class RGBQUAD(ctypes.Structure):
            _fields_ = [
                ("rgbBlue", ctypes.c_ubyte),
                ("rgbGreen", ctypes.c_ubyte),
                ("rgbRed", ctypes.c_ubyte),
                ("rgbReserved", ctypes.c_ubyte),
            ]

        class BITMAPINFO(ctypes.Structure):
            _fields_ = [
                ("bmiHeader", BITMAPINFOHEADER),
                ("bmiColors", RGBQUAD * 1),
            ]

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

        user32.GetDC.argtypes = [ctypes.c_void_p]
        user32.GetDC.restype = ctypes.c_void_p
        user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        user32.ReleaseDC.restype = ctypes.c_int
        user32.DrawIconEx.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
            ctypes.c_int, ctypes.c_int, ctypes.c_uint32, ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        user32.DrawIconEx.restype = ctypes.c_int

        gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
        gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
        gdi32.CreateDIBSection.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_uint32,
        ]
        gdi32.CreateDIBSection.restype = ctypes.c_void_p
        gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        gdi32.SelectObject.restype = ctypes.c_void_p
        gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
        gdi32.DeleteObject.restype = ctypes.c_int
        gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
        gdi32.DeleteDC.restype = ctypes.c_int

        screen_dc = user32.GetDC(None)
        if not screen_dc:
            raise ctypes.WinError(ctypes.get_last_error())
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        if not mem_dc:
            raise ctypes.WinError(ctypes.get_last_error())

        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = size
        info.bmiHeader.biHeight = -size  # top-down: first row is the image top
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0  # BI_RGB
        info.bmiHeader.biSizeImage = size * size * 4
        pixel_address = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(
            screen_dc, ctypes.byref(info), 0, ctypes.byref(pixel_address), None, 0
        )
        if not bitmap or not pixel_address.value:
            raise ctypes.WinError(ctypes.get_last_error())

        selected = gdi32.SelectObject(mem_dc, bitmap)
        if not selected or selected == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        previous_object = selected

        byte_count = size * size * 4
        ctypes.memset(pixel_address, 0, byte_count)
        if not user32.DrawIconEx(
            mem_dc, 0, 0, ctypes.c_void_p(hicon), size, size, 0, None, 0x0003
        ):
            raise ctypes.WinError(ctypes.get_last_error())

        pixels = ctypes.string_at(pixel_address, byte_count)
        image = Image.frombuffer('RGBA', (size, size), pixels,
                                 'raw', 'BGRA', 0, 1).copy()
        # Not every old icon has a valid alpha channel from GDI. Do not cache
        # an invisible image; allow the legacy extraction fallback to try.
        if not image.getchannel('A').getbbox():
            return None
        return image
    finally:
        if mem_dc is not None:
            if previous_object is not None:
                try:
                    gdi32.SelectObject(mem_dc, previous_object)
                except Exception:
                    pass
        if bitmap is not None:
            gdi32.DeleteObject(bitmap)
        if mem_dc is not None:
            gdi32.DeleteDC(mem_dc)
        if screen_dc is not None:
            user32.ReleaseDC(None, screen_dc)


def extract_icon(exe_path, out_png, size=256, index=0):
    """Save the highest locally available icon resource as transparent PNG.

    New app registration requests a 256px icon (not a 32px EXE list icon).
    Do not start the selected app, crawl folders, or fetch remote logo assets.
    """
    import ctypes
    import win32gui
    icon = None
    owns_icon = False
    old_icons = ([], [])
    try:
        icon = _shell_extract_hicon(exe_path, index, size)
        if icon:
            owns_icon = True
        else:
            # Last resort for software with unusual icon resource layout.
            old_icons = win32gui.ExtractIconEx(exe_path, max(index, 0))
            icon = (old_icons[0][0] if old_icons[0] else None) or (
                old_icons[1][0] if old_icons[1] else None)
        if not icon:
            return False
        image = _paint_icon(icon, size)
        if image is None:
            return False
        os.makedirs(os.path.dirname(out_png), exist_ok=True)
        image.save(out_png, 'PNG')
        return True
    except Exception:
        return False
    finally:
        if owns_icon and icon:
            ctypes.windll.user32.DestroyIcon(icon)
        else:
            seen = set()
            for handles in old_icons:
                for handle in handles:
                    if handle and handle not in seen:
                        seen.add(handle)
                        try:
                            win32gui.DestroyIcon(handle)
                        except Exception:
                            pass


# ==================== Windows 系统字体解析 ====================

_FONT_REGULAR_CANDIDATES = (
    "msyh.ttc",
    "msyh.ttf",
    "Deng.ttf",
    "simhei.ttf",
    "simsun.ttc",
    "segoeui.ttf",
    "arial.ttf",
)

_FONT_BOLD_CANDIDATES = (
    "msyhbd.ttc",
    "msyh.ttc",
    "Dengb.ttf",
    "Deng.ttf",
    "simhei.ttf",
    "segoeuib.ttf",
    "segoeui.ttf",
    "arialbd.ttf",
    "arial.ttf",
)

_FONT_EMOJI_CANDIDATES = (
    "seguiemj.ttf",
    "seguisym.ttf",
) + _FONT_REGULAR_CANDIDATES


def _windows_font_dirs():
    """Return existing Windows system and per-user font directories."""
    dirs = []
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
    sys_fonts = os.path.join(windir, "Fonts")
    if os.path.isdir(sys_fonts):
        dirs.append(sys_fonts)
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        user_fonts = os.path.join(local_app, "Microsoft", "Windows", "Fonts")
        if os.path.isdir(user_fonts):
            dirs.append(user_fonts)
    return dirs


def load_windows_font(size: int, *, bold: bool = False, emoji: bool = False):
    """Load a Windows-installed font with sensible CJK/emoji/Latin fallbacks.

    Uses fonts provided by the host Windows installation instead of bundling
    non-redistributable font files inside the application package.
    """
    from PIL import ImageFont

    if emoji:
        candidates = _FONT_EMOJI_CANDIDATES
    elif bold:
        candidates = _FONT_BOLD_CANDIDATES
    else:
        candidates = _FONT_REGULAR_CANDIDATES

    font_dirs = _windows_font_dirs()
    for name in candidates:
        for d in font_dirs:
            full_path = os.path.join(d, name)
            if os.path.isfile(full_path):
                try:
                    return ImageFont.truetype(full_path, size)
                except Exception:
                    pass
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue

    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()
