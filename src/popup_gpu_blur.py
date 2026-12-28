# -*- coding: utf-8 -*-
"""Pure-Python Windows.UI.Composition real-time GPU Gaussian blur backdrop host.

Zero external packages, zero C# sidecar, zero Win2D DLL: activates Windows's own
in-box WinRT Compositor + CreateBackdropBrush + Direct2D CLSID_D2D1GaussianBlur
via IGraphicsEffectD2D1Interop, clipped with GPU anti-aliased
CompositionRoundedRectangleGeometry to any corner radius (e.g., 22px macOS / 8px Win11).

Must be created and used exclusively on the native-popup STA message-loop thread
(which runs GetMessageW/DispatchMessageW and pumps the thread's DispatcherQueue).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import uuid

HRESULT = ctypes.c_long
HSTRING = ctypes.c_void_p
PVOID = ctypes.c_void_p

WS_POPUP = 0x80000000
WS_EX_NOREDIRECTIONBITMAP = 0x00200000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

SW_SHOWNOACTIVATE = 4
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

DWMWA_USE_HOSTBACKDROPBRUSH = 17
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_DONOTROUND = 1

BLUR_CLASS_NAME = "KnockGpuBlurBackdropClass"


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, s: str) -> "_GUID":
        b = uuid.UUID(s).bytes_le
        g = cls()
        ctypes.memmove(ctypes.byref(g), b, 16)
        return g

    def to_str(self) -> str:
        return str(uuid.UUID(bytes_le=ctypes.string_at(ctypes.byref(self), 16)))


class _Vector2(ctypes.Structure):
    _fields_ = [("x", ctypes.c_float), ("y", ctypes.c_float)]


class _Vector3(ctypes.Structure):
    _fields_ = [("x", ctypes.c_float), ("y", ctypes.c_float), ("z", ctypes.c_float)]


class _DispatcherQueueOptions(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("threadType", ctypes.c_int),
        ("apartmentType", ctypes.c_int),
    ]


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


# Official Windows SDK WinRT / COM IIDs (verified from System32/WinMetadata & windows-rs)
_IID_IUnknown = _GUID.from_str("00000000-0000-0000-c000-000000000046")
_IID_IInspectable = _GUID.from_str("af86e2e0-b12d-4c6a-9c5a-d7aa65101e90")
_IID_ICompositor = _GUID.from_str("b403ca50-7f8c-4e83-985f-cc45060036d8")
_IID_ICompositor2 = _GUID.from_str("735081dc-5e24-45da-a38f-e32cc349a9a0")
_IID_ICompositor5 = _GUID.from_str("48ea31ad-7fcd-4076-a79c-90cc4b852c9b")
_IID_ICompositor6 = _GUID.from_str("7a38b2bd-cec8-4eeb-830f-d8d07aedebc3")
_IID_ICompositorDesktopInterop = _GUID.from_str("29e691fa-4567-4dca-b319-d0f207eb6807")
_IID_IVisual = _GUID.from_str("117e202d-a859-4c89-873b-c2aa566788e3")
_IID_ISpriteVisual = _GUID.from_str("08e05581-1ad1-4f97-9757-402d76e4233b")
_IID_ICompositionTarget = _GUID.from_str("a1bea8ba-d726-4663-8129-6b5e7927ffa6")
_IID_ICompositionEffectFactory = _GUID.from_str("be5624af-ba7e-4510-9850-41c0b4ff74df")
_IID_ICompositionEffectBrush = _GUID.from_str("bf7f795e-83cc-44bf-a447-3e3c071789ec")
_IID_ICompositionEffectSourceParameterFactory = _GUID.from_str("b3d9f276-aba3-4724-acf3-d0397464db1c")
_IID_ICompositionRoundedRectangleGeometry = _GUID.from_str("8770c822-1d50-4b8b-b013-7c9a0e46935f")
_IID_IGraphicsEffect = _GUID.from_str("cb51c0ce-8fe6-4636-b202-861faa07d8f3")
_IID_IGraphicsEffectSource = _GUID.from_str("2d8f9ddc-4339-4eb9-9216-f9deb75658a2")
_IID_IGraphicsEffectD2D1Interop = _GUID.from_str("2fc57384-a068-44d7-a331-30982fcf7177")
_IID_IPropertyValueStatics = _GUID.from_str("629bdbc8-d932-4ff4-96b9-8d96c5c1e858")
_CLSID_D2D1GaussianBlur = _GUID.from_str("1feb6d69-2fe6-4ac9-8c58-1d7f93e7a6a5")


def _vtbl(ptr_val: int, slot: int, restype, *argtypes):
    vtbl_ptr = ctypes.cast(ptr_val, ctypes.POINTER(ctypes.c_void_p)).contents.value
    fn_addr = ctypes.cast(vtbl_ptr, ctypes.POINTER(ctypes.c_void_p))[slot]
    return ctypes.WINFUNCTYPE(restype, PVOID, *argtypes)(fn_addr)


def _qi(ptr_val: int, iid: _GUID) -> int:
    out = PVOID()
    hr = _vtbl(ptr_val, 0, HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(PVOID))(
        ptr_val, ctypes.byref(iid), ctypes.byref(out)
    )
    if hr != 0 or not out.value:
        raise OSError(f"QueryInterface({iid.to_str()}) failed: {hr:#x}")
    return int(out.value)


def _addref(ptr_val: int):
    if ptr_val:
        _vtbl(ptr_val, 1, ctypes.c_uint32)(ptr_val)


def _release(ptr_val: int):
    if ptr_val:
        try:
            _vtbl(ptr_val, 2, ctypes.c_uint32)(ptr_val)
        except Exception:
            pass


class _GaussianBlurEffectObject:
    """Minimal COM wrapper exposing CLSID_D2D1GaussianBlur via IGraphicsEffectD2D1Interop."""

    def __init__(self, combase, pv_statics: int, src_iface: int, blur_amount: float):
        self._combase = combase
        self._ref = 1
        self._pv = pv_statics
        self._src = src_iface
        _addref(self._src)
        self._blur = max(0.5, float(blur_amount))
        self._name = self._make_hstr("Blur")

        QI_T = ctypes.WINFUNCTYPE(HRESULT, PVOID, ctypes.POINTER(_GUID), ctypes.POINTER(PVOID))
        ADD_T = ctypes.WINFUNCTYPE(ctypes.c_uint32, PVOID)
        REL_T = ctypes.WINFUNCTYPE(ctypes.c_uint32, PVOID)
        GIIDS_T = ctypes.WINFUNCTYPE(HRESULT, PVOID, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(PVOID))
        GRCN_T = ctypes.WINFUNCTYPE(HRESULT, PVOID, ctypes.POINTER(HSTRING))
        GTL_T = ctypes.WINFUNCTYPE(HRESULT, PVOID, ctypes.POINTER(ctypes.c_int))
        GNAME_T = ctypes.WINFUNCTYPE(HRESULT, PVOID, ctypes.POINTER(HSTRING))
        PNAME_T = ctypes.WINFUNCTYPE(HRESULT, PVOID, HSTRING)

        GEID_T = ctypes.WINFUNCTYPE(HRESULT, PVOID, ctypes.POINTER(_GUID))
        GNPM_T = ctypes.WINFUNCTYPE(HRESULT, PVOID, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_int))
        GPC_T = ctypes.WINFUNCTYPE(HRESULT, PVOID, ctypes.POINTER(ctypes.c_uint32))
        GP_T = ctypes.WINFUNCTYPE(HRESULT, PVOID, ctypes.c_uint32, ctypes.POINTER(PVOID))
        GS_T = ctypes.WINFUNCTYPE(HRESULT, PVOID, ctypes.c_uint32, ctypes.POINTER(PVOID))
        GSC_T = ctypes.WINFUNCTYPE(HRESULT, PVOID, ctypes.POINTER(ctypes.c_uint32))

        ge_iids = {
            _IID_IUnknown.to_str(),
            _IID_IInspectable.to_str(),
            _IID_IGraphicsEffect.to_str(),
            _IID_IGraphicsEffectSource.to_str(),
        }
        d2d_iid = _IID_IGraphicsEffectD2D1Interop.to_str()

        def _on_qi(_this, riid_p, ppv):
            g = riid_p.contents.to_str()
            if g in ge_iids:
                self._ref += 1
                ppv[0] = self._obj_ge_ptr
                return 0
            if g == d2d_iid:
                self._ref += 1
                ppv[0] = self._obj_d2d_ptr
                return 0
            ppv[0] = 0
            return -2147467262  # E_NOINTERFACE

        def _on_addref(_this):
            self._ref += 1
            return self._ref

        def _on_release(_this):
            self._ref -= 1
            return max(0, self._ref)

        def _on_get_iids(_this, count_p, iids_p):
            count_p[0] = 0
            iids_p[0] = 0
            return 0

        def _on_get_runtime_name(_this, hstr_p):
            hstr_p[0] = self._make_hstr("Knock.GaussianBlurEffect")
            return 0

        def _on_get_trust_level(_this, level_p):
            level_p[0] = 0
            return 0

        def _on_get_name(_this, hstr_p):
            dup = HSTRING()
            self._combase.WindowsDuplicateString(self._name, ctypes.byref(dup))
            hstr_p[0] = dup.value
            return 0

        def _on_put_name(_this, _val):
            return 0

        def _on_get_effect_id(_this, guid_p):
            ctypes.memmove(guid_p, ctypes.byref(_CLSID_D2D1GaussianBlur), 16)
            return 0

        def _on_get_named_prop(_this, name, idx_p, map_p):
            if name == "BlurAmount":
                idx_p[0] = 0
                map_p[0] = 1  # GRAPHICS_EFFECT_PROPERTY_MAPPING_DIRECT
                return 0
            return -2147024809  # E_INVALIDARG

        def _on_get_prop_count(_this, cnt_p):
            cnt_p[0] = 3
            return 0

        def _on_get_prop(_this, idx, out_p):
            out = PVOID()
            if idx == 0:
                hr = _vtbl(self._pv, 14, HRESULT, ctypes.c_float, ctypes.POINTER(PVOID))(
                    self._pv, ctypes.c_float(self._blur), ctypes.byref(out)
                )
            elif idx == 1:
                hr = _vtbl(self._pv, 11, HRESULT, ctypes.c_uint32, ctypes.POINTER(PVOID))(
                    self._pv, ctypes.c_uint32(1), ctypes.byref(out)  # BALANCED
                )
            elif idx == 2:
                hr = _vtbl(self._pv, 11, HRESULT, ctypes.c_uint32, ctypes.POINTER(PVOID))(
                    self._pv, ctypes.c_uint32(1), ctypes.byref(out)  # HARD border mode
                )
            else:
                out_p[0] = 0
                return -2147024809
            if hr != 0:
                out_p[0] = 0
                return hr
            out_p[0] = out.value
            return 0

        def _on_get_source(_this, idx, out_p):
            if idx == 0:
                _addref(self._src)
                out_p[0] = self._src
                return 0
            out_p[0] = 0
            return -2147024809

        def _on_get_source_count(_this, cnt_p):
            cnt_p[0] = 1
            return 0

        self._cbs = [
            QI_T(_on_qi), ADD_T(_on_addref), REL_T(_on_release),
            GIIDS_T(_on_get_iids), GRCN_T(_on_get_runtime_name), GTL_T(_on_get_trust_level),
            GNAME_T(_on_get_name), PNAME_T(_on_put_name),
            GEID_T(_on_get_effect_id), GNPM_T(_on_get_named_prop), GPC_T(_on_get_prop_count),
            GP_T(_on_get_prop), GS_T(_on_get_source), GSC_T(_on_get_source_count),
        ]
        self._vtbl_ge = (PVOID * 8)(*[ctypes.cast(cb, PVOID) for cb in self._cbs[:8]])
        self._vtbl_d2d = (PVOID * 9)(
            *[ctypes.cast(cb, PVOID) for cb in self._cbs[:3]],
            *[ctypes.cast(cb, PVOID) for cb in self._cbs[8:]],
        )
        self._obj_ge = PVOID(ctypes.addressof(self._vtbl_ge))
        self._obj_d2d = PVOID(ctypes.addressof(self._vtbl_d2d))
        self._obj_ge_ptr = ctypes.addressof(self._obj_ge)
        self._obj_d2d_ptr = ctypes.addressof(self._obj_d2d)

    def _make_hstr(self, s: str) -> HSTRING:
        h = HSTRING()
        self._combase.WindowsCreateString(ctypes.c_wchar_p(s), len(s), ctypes.byref(h))
        return h

    @property
    def ptr(self) -> int:
        return self._obj_ge_ptr

    def dispose(self):
        if self._name:
            try:
                self._combase.WindowsDeleteString(self._name)
            except Exception:
                pass
            self._name = None
        if self._src:
            _release(self._src)
            self._src = 0


class GpuBlurSurface:
    """Per-popup click-through HWND backed by a real-time GPU blurred rounded visual."""

    def __init__(self, host: "GpuBlurHost", hwnd: int, target: int, tgt_iface: int,
                 sprite: int, sp_iface: int, vis_iface: int,
                 rrect: int, rr_iface: int, gclip: int,
                 effect_brush: int, eb_iface: int, backdrop: int,
                 x: int, y: int, width: int, height: int, radius: float):
        self._host = host
        self.hwnd = hwnd
        self._target = target
        self._tgt_iface = tgt_iface
        self._sprite = sprite
        self._sp_iface = sp_iface
        self._vis_iface = vis_iface
        self._rrect = rrect
        self._rr_iface = rr_iface
        self._gclip = gclip
        self._effect_brush = effect_brush
        self._eb_iface = eb_iface
        self._backdrop = backdrop
        self._hwnd_x = int(x)
        self._hwnd_y = int(y)
        self._hwnd_w = int(width)
        self._hwnd_h = int(height)
        self._ox = 0.0
        self._oy = 0.0
        self._w = int(width)
        self._h = int(height)
        self._r = float(radius)
        self._disposed = False

    def set_opacity(self, alpha_0_to_255: int):
        if self._disposed:
            return
        op = max(0.0, min(1.0, float(alpha_0_to_255) / 255.0))
        _vtbl(self._vis_iface, 23, HRESULT, ctypes.c_float)(self._vis_iface, ctypes.c_float(op))

    def _set_visual_geometry(self, ox: float, oy: float, w: float, h: float, radius: float):
        if abs(ox - self._ox) > 0.01 or abs(oy - self._oy) > 0.01:
            self._ox, self._oy = ox, oy
            _vtbl(self._vis_iface, 21, HRESULT, _Vector3)(
                self._vis_iface, _Vector3(ox, oy, 0.0)
            )
        if abs(w - self._w) > 0.01 or abs(h - self._h) > 0.01 or abs(radius - self._r) > 0.15:
            self._w, self._h, self._r = w, h, radius
            sz = _Vector2(w, h)
            _vtbl(self._vis_iface, 36, HRESULT, _Vector2)(self._vis_iface, sz)
            _vtbl(self._rr_iface, 11, HRESULT, _Vector2)(self._rr_iface, sz)
            _vtbl(self._rr_iface, 7, HRESULT, _Vector2)(self._rr_iface, _Vector2(radius, radius))

    def set_visual_rect(self, x: int, y: int, w: int, h: int, radius: float, *,
                        insert_after_hwnd=None, alpha: int | None = None,
                        envelope_rect=None):
        """Animate blur bounds via GPU Visual Offset+Size without per-frame HWND resize.

        Avoids synchronous DWM surface reallocation (~3-5ms/frame) so 144Hz/240Hz pop
        animations stay smooth. Expands the click-through host HWND at most once if
        the requested rect (or optional envelope_rect) extends outside current HWND bounds.
        """
        if self._disposed:
            return
        ix, iy = int(x), int(y)
        iw, ih = max(1, int(w)), max(1, int(h))
        rf = max(0.0, float(radius))
        need_resize = (
            ix < self._hwnd_x
            or iy < self._hwnd_y
            or (ix + iw) > (self._hwnd_x + self._hwnd_w)
            or (iy + ih) > (self._hwnd_y + self._hwnd_h)
        )
        if need_resize:
            if envelope_rect is not None:
                ex, ey, ew, eh = (int(v) for v in envelope_rect)
                nx = min(ix, ex)
                ny = min(iy, ey)
                nr = max(ix + iw, ex + ew)
                nb = max(iy + ih, ey + eh)
                nw, nh = max(1, nr - nx), max(1, nb - ny)
            else:
                pad = max(16, int(max(iw, ih) * 0.08))
                nx, ny = ix - pad, iy - pad
                nw, nh = iw + pad * 2, ih + pad * 2
            self._hwnd_x, self._hwnd_y, self._hwnd_w, self._hwnd_h = nx, ny, nw, nh
            flags = SWP_NOACTIVATE
            if insert_after_hwnd is None:
                flags |= SWP_NOZORDER
            self._host._user32.SetWindowPos(
                self.hwnd, insert_after_hwnd, nx, ny, nw, nh, flags
            )
        self._set_visual_geometry(float(ix - self._hwnd_x), float(iy - self._hwnd_y), float(iw), float(ih), rf)
        if alpha is not None:
            self.set_opacity(alpha)

    def note_window_pos(self, x: int, y: int):
        """Keep cached HWND origin synced when parent repositions HWND via DeferWindowPos."""
        self._hwnd_x = int(x)
        self._hwnd_y = int(y)

    def set_bounds(self, x: int, y: int, w: int, h: int, radius: float, *,
                   insert_after_hwnd=None, alpha: int | None = None):
        if self._disposed:
            return
        ix, iy = int(x), int(y)
        iw, ih = max(1, int(w)), max(1, int(h))
        rf = max(0.0, float(radius))
        self._set_visual_geometry(0.0, 0.0, float(iw), float(ih), rf)
        if alpha is not None:
            self.set_opacity(alpha)
        self._hwnd_x, self._hwnd_y, self._hwnd_w, self._hwnd_h = ix, iy, iw, ih
        flags = SWP_NOACTIVATE
        if insert_after_hwnd is None:
            flags |= SWP_NOZORDER
        self._host._user32.SetWindowPos(
            self.hwnd, insert_after_hwnd, ix, iy, iw, ih, flags
        )

    def show(self):
        if not self._disposed:
            self._host._user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)

    def destroy(self):
        if self._disposed:
            return
        self._disposed = True
        try:
            _vtbl(self._tgt_iface, 7, HRESULT, PVOID)(self._tgt_iface, None)  # Root = null
        except Exception:
            pass
        for ptr in (
            self._eb_iface, self._effect_brush, self._backdrop,
            self._gclip, self._rr_iface, self._rrect,
            self._vis_iface, self._sp_iface, self._sprite,
            self._tgt_iface, self._target,
        ):
            _release(ptr)
        if self.hwnd:
            try:
                self._host._user32.DestroyWindow(self.hwnd)
            except Exception:
                pass
            self.hwnd = 0


class GpuBlurHost:
    """Thread-local Windows.UI.Composition host owned by the native-popup STA thread."""

    def __init__(self):
        self._ready = False
        self._failed = False
        self._combase = None
        self._coremsg = None
        self._user32 = None
        self._dwmapi = None
        self._kernel32 = None
        self._dq = 0
        self._comp = 0
        self._comp1 = 0
        self._comp2 = 0
        self._comp5 = 0
        self._comp6 = 0
        self._comp_interop = 0
        self._pv_statics = 0
        self._src_param = 0
        self._src_iface = 0
        self._hs_source = None
        # Cache compiled EffectFactories by rounded blur sigma (avoids recompiling shaders)
        self._factories: dict[float, tuple[_GaussianBlurEffectObject, int]] = {}
        self._class_registered = False

    @property
    def available(self) -> bool:
        return self._ready and not self._failed

    def ensure_initialized(self) -> bool:
        if self._ready:
            return True
        if self._failed or sys.platform != "win32":
            return False
        # Require Windows 10 1803+ (build >= 17134) for RoundedRectangleGeometry + BackdropBrush
        try:
            ver = sys.getwindowsversion()
            if ver.major < 10 or ver.build < 17134:
                self._failed = True
                return False
        except Exception:
            self._failed = True
            return False

        try:
            self._combase = ctypes.WinDLL("combase")
            self._coremsg = ctypes.WinDLL("CoreMessaging")
            self._user32 = ctypes.WinDLL("user32", use_last_error=True)
            self._dwmapi = ctypes.WinDLL("dwmapi")
            self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

            self._user32.CreateWindowExW.restype = PVOID
            self._user32.CreateWindowExW.argtypes = [
                wt.DWORD, ctypes.c_wchar_p, ctypes.c_wchar_p, wt.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                PVOID, PVOID, PVOID, PVOID,
            ]
            self._user32.ShowWindow.restype = ctypes.c_int
            self._user32.ShowWindow.argtypes = [PVOID, ctypes.c_int]
            self._user32.SetWindowPos.restype = ctypes.c_int
            self._user32.SetWindowPos.argtypes = [
                PVOID, PVOID, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT
            ]
            self._user32.DestroyWindow.restype = ctypes.c_int
            self._user32.DestroyWindow.argtypes = [PVOID]
            self._kernel32.GetModuleHandleW.restype = PVOID
            self._kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]

            hr = self._combase.RoInitialize(0)  # RO_INIT_SINGLETHREADED
            if hr not in (0, 1) and (hr & 0xFFFFFFFF) != 0x80010106:  # RPC_E_CHANGED_MODE
                raise OSError(f"RoInitialize failed: {hr:#x}")

            dq = PVOID()
            opts = _DispatcherQueueOptions(ctypes.sizeof(_DispatcherQueueOptions), 2, 2)
            hr = self._coremsg.CreateDispatcherQueueController(opts, ctypes.byref(dq))
            if hr != 0 or not dq.value:
                raise OSError(f"CreateDispatcherQueueController failed: {hr:#x}")
            self._dq = int(dq.value)

            hs_comp = self._hstr("Windows.UI.Composition.Compositor")
            comp_raw = PVOID()
            try:
                hr = self._combase.RoActivateInstance(hs_comp, ctypes.byref(comp_raw))
                if hr != 0 or not comp_raw.value:
                    raise OSError(f"RoActivateInstance(Compositor) failed: {hr:#x}")
                self._comp = int(comp_raw.value)
            finally:
                self._combase.WindowsDeleteString(hs_comp)

            self._comp1 = _qi(self._comp, _IID_ICompositor)
            self._comp2 = _qi(self._comp, _IID_ICompositor2)
            self._comp5 = _qi(self._comp, _IID_ICompositor5)
            self._comp6 = _qi(self._comp, _IID_ICompositor6)
            self._comp_interop = _qi(self._comp, _IID_ICompositorDesktopInterop)
            self._pv_statics = self._ro_factory("Windows.Foundation.PropertyValue", _IID_IPropertyValueStatics)

            sp_factory = self._ro_factory(
                "Windows.UI.Composition.CompositionEffectSourceParameter",
                _IID_ICompositionEffectSourceParameterFactory,
            )
            self._hs_source = self._hstr("Source")
            src_param = PVOID()
            try:
                hr = _vtbl(sp_factory, 6, HRESULT, HSTRING, ctypes.POINTER(PVOID))(
                    sp_factory, self._hs_source, ctypes.byref(src_param)
                )
                if hr != 0 or not src_param.value:
                    raise OSError(f"CreateSourceParameter failed: {hr:#x}")
                self._src_param = int(src_param.value)
                self._src_iface = _qi(self._src_param, _IID_IGraphicsEffectSource)
            finally:
                _release(sp_factory)

            self._ready = True
            return True
        except Exception as exc:
            print(f"[popup_gpu_blur] init unavailable, will use fallback: {exc}")
            self._failed = True
            self.shutdown()
            return False

    def _hstr(self, s: str) -> HSTRING:
        h = HSTRING()
        hr = self._combase.WindowsCreateString(ctypes.c_wchar_p(s), len(s), ctypes.byref(h))
        if hr != 0:
            raise OSError(f"WindowsCreateString failed: {hr:#x}")
        return h

    def _ro_factory(self, class_name: str, iid: _GUID) -> int:
        hs = self._hstr(class_name)
        out = PVOID()
        try:
            hr = self._combase.RoGetActivationFactory(hs, ctypes.byref(iid), ctypes.byref(out))
            if hr != 0 or not out.value:
                raise OSError(f"RoGetActivationFactory({class_name}) failed: {hr:#x}")
            return int(out.value)
        finally:
            self._combase.WindowsDeleteString(hs)

    def _get_factory(self, blur_amount: float) -> int:
        key = round(max(2.0, min(60.0, float(blur_amount))), 1)
        cached = self._factories.get(key)
        if cached is not None:
            return cached[1]
        effect = _GaussianBlurEffectObject(self._combase, self._pv_statics, self._src_iface, key)
        factory = PVOID()
        hr = _vtbl(self._comp1, 11, HRESULT, PVOID, ctypes.POINTER(PVOID))(
            self._comp1, effect.ptr, ctypes.byref(factory)
        )
        if hr != 0 or not factory.value:
            effect.dispose()
            raise OSError(f"CreateEffectFactory failed: {hr:#x}")
        f_ptr = int(factory.value)
        self._factories[key] = (effect, f_ptr)
        return f_ptr

    def create_surface(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        corner_radius: float,
        *,
        blur_amount: float = 18.0,
        initial_alpha: int = 255,
    ) -> GpuBlurSurface | None:
        """Create a real-time GPU-blurred click-through backdrop HWND."""
        if not self.ensure_initialized():
            return None
        hwnd = 0
        target = tgt_iface = sprite = sp_iface = vis_iface = 0
        rrect = rr_iface = gclip = effect_brush = eb_iface = backdrop = 0
        try:
            iw, ih = max(1, int(width)), max(1, int(height))
            rf = max(0.0, float(corner_radius))
            ex_style = (
                WS_EX_NOREDIRECTIONBITMAP
                | WS_EX_TRANSPARENT
                | WS_EX_TOPMOST
                | WS_EX_TOOLWINDOW
                | WS_EX_NOACTIVATE
            )
            hinst = self._kernel32.GetModuleHandleW(None)
            hwnd = int(
                self._user32.CreateWindowExW(
                    ex_style, "STATIC", "KnockGpuBlur", WS_POPUP,
                    int(x), int(y), iw, ih,
                    None, None, hinst, None,
                )
            )
            if not hwnd:
                return None

            # Mirror Curtain's Windows 11 DWM setup: disable default rounding (no double shadow)
            # and extend frame into full client area so Composition BackdropBrush blurs live desktop.
            try:
                disabled = ctypes.c_int(0)
                self._dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_USE_HOSTBACKDROPBRUSH, ctypes.byref(disabled), 4)
                no_round = ctypes.c_int(DWMWCP_DONOTROUND)
                self._dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(no_round), 4)
            except Exception:
                pass
            margins = _MARGINS(-1, -1, -1, -1)
            self._dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))

            factory_ptr = self._get_factory(blur_amount)

            eb_raw = PVOID()
            hr = _vtbl(factory_ptr, 6, HRESULT, ctypes.POINTER(PVOID))(factory_ptr, ctypes.byref(eb_raw))
            if hr != 0 or not eb_raw.value:
                raise OSError(f"CreateBrush failed: {hr:#x}")
            effect_brush = int(eb_raw.value)
            eb_iface = _qi(effect_brush, _IID_ICompositionEffectBrush)

            bd_raw = PVOID()
            hr = _vtbl(self._comp2, 8, HRESULT, ctypes.POINTER(PVOID))(self._comp2, ctypes.byref(bd_raw))
            if hr != 0 or not bd_raw.value:
                raise OSError(f"CreateBackdropBrush failed: {hr:#x}")
            backdrop = int(bd_raw.value)

            hr = _vtbl(eb_iface, 7, HRESULT, HSTRING, PVOID)(eb_iface, self._hs_source, backdrop)
            if hr != 0:
                raise OSError(f"SetSourceParameter failed: {hr:#x}")

            sp_raw = PVOID()
            hr = _vtbl(self._comp1, 22, HRESULT, ctypes.POINTER(PVOID))(self._comp1, ctypes.byref(sp_raw))
            if hr != 0 or not sp_raw.value:
                raise OSError(f"CreateSpriteVisual failed: {hr:#x}")
            sprite = int(sp_raw.value)
            sp_iface = _qi(sprite, _IID_ISpriteVisual)
            vis_iface = _qi(sprite, _IID_IVisual)

            if _vtbl(sp_iface, 7, HRESULT, PVOID)(sp_iface, effect_brush) != 0:
                raise OSError("put_Brush failed")

            sz = _Vector2(float(iw), float(ih))
            if _vtbl(vis_iface, 36, HRESULT, _Vector2)(vis_iface, sz) != 0:
                raise OSError("put_Size failed")
            op = max(0.0, min(1.0, float(initial_alpha) / 255.0))
            _vtbl(vis_iface, 23, HRESULT, ctypes.c_float)(vis_iface, ctypes.c_float(op))

            rr_raw = PVOID()
            hr = _vtbl(self._comp5, 20, HRESULT, ctypes.POINTER(PVOID))(self._comp5, ctypes.byref(rr_raw))
            if hr != 0 or not rr_raw.value:
                raise OSError(f"CreateRoundedRectangleGeometry failed: {hr:#x}")
            rrect = int(rr_raw.value)
            rr_iface = _qi(rrect, _IID_ICompositionRoundedRectangleGeometry)
            _vtbl(rr_iface, 7, HRESULT, _Vector2)(rr_iface, _Vector2(rf, rf))
            _vtbl(rr_iface, 11, HRESULT, _Vector2)(rr_iface, sz)

            gc_raw = PVOID()
            hr = _vtbl(self._comp6, 7, HRESULT, PVOID, ctypes.POINTER(PVOID))(
                self._comp6, rrect, ctypes.byref(gc_raw)
            )
            if hr != 0 or not gc_raw.value:
                raise OSError(f"CreateGeometricClip failed: {hr:#x}")
            gclip = int(gc_raw.value)
            _vtbl(vis_iface, 15, HRESULT, PVOID)(vis_iface, gclip)

            tgt_raw = PVOID()
            hr = _vtbl(self._comp_interop, 3, HRESULT, PVOID, ctypes.c_int, ctypes.POINTER(PVOID))(
                self._comp_interop, hwnd, 0, ctypes.byref(tgt_raw)
            )
            if hr != 0 or not tgt_raw.value:
                raise OSError(f"CreateDesktopWindowTarget failed: {hr:#x}")
            target = int(tgt_raw.value)
            tgt_iface = _qi(target, _IID_ICompositionTarget)
            if _vtbl(tgt_iface, 7, HRESULT, PVOID)(tgt_iface, sprite) != 0:
                raise OSError("put_Root failed")

            return GpuBlurSurface(
                self, hwnd, target, tgt_iface, sprite, sp_iface, vis_iface,
                rrect, rr_iface, gclip, effect_brush, eb_iface, backdrop,
                int(x), int(y), iw, ih, rf,
            )
        except Exception as exc:
            print(f"[popup_gpu_blur] create_surface failed: {exc}")
            for ptr in (
                eb_iface, effect_brush, backdrop, gclip, rr_iface, rrect,
                vis_iface, sp_iface, sprite, tgt_iface, target,
            ):
                _release(ptr)
            if hwnd:
                try:
                    self._user32.DestroyWindow(hwnd)
                except Exception:
                    pass
            return None

    def shutdown(self):
        for effect, f_ptr in list(self._factories.values()):
            _release(f_ptr)
            effect.dispose()
        self._factories.clear()
        if self._hs_source and self._combase:
            try:
                self._combase.WindowsDeleteString(self._hs_source)
            except Exception:
                pass
            self._hs_source = None
        for attr in ("_src_iface", "_src_param", "_pv_statics", "_comp_interop",
                     "_comp6", "_comp5", "_comp2", "_comp1", "_comp", "_dq"):
            ptr = getattr(self, attr, 0)
            if ptr:
                _release(ptr)
                setattr(self, attr, 0)
        self._ready = False
