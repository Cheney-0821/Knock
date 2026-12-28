# -*- coding: utf-8 -*-
"""
Windows 托盘图标 UI Automation — 微信 tray restore 专用（Phase W2.1+）

只负责: 在 taskbar / notification area（含 Windows 11 隐藏图标溢出区）中
查找微信 Button element 并触发默认点击（InvokePattern / LegacyIAccessible），
等价于用户真实点击。

已知边界:
  - 本模块不知道 popup / Native HWND / 音频监听 / 微信窗口 selector。
  - UIA 客户端在无消息泵的后台线程必须使用 MTA（COINIT_MULTITHREADED）执行；
    若调用线程已初始化为 STA（RPC_E_CHANGED_MODE），则自动切到一次性 MTA
    工作线程执行，避免 STA 跨进程 Invoke 超时卡死。
  - 顶层窗口定位使用 FindWindowW + ElementFromHandle（O(1) 直达），禁止在
    Desktop 根节点做 TreeScope_Descendants 遍历（避免扫描 Chrome/Electron DOM）。
  - 匹配条件严格限定精确名称（"微信" / "WeChat"）或任务栏窗口前缀（"微信 - " /
    "WeChat - "），不会误匹配"企业微信"。
"""

import ctypes
import threading
import time

import comtypes
from comtypes import CoCreateInstance, GUID

CLSID_CUIAutomation = GUID("{FF48DBA4-60EF-4201-AA87-54103EEF594E}")

# UIA 客户端在后台工作线程推荐使用 MTA（COINIT_MULTITHREADED = 0x0）
COINIT_MULTITHREADED = 0x0
COINIT_APARTMENTTHREADED = 0x2
S_OK = 0
S_FALSE = 1
RPC_E_CHANGED_MODE = 0x80010106

# UIA ControlType_Button
UIA_BUTTON_CONTROL_TYPE = 50000

# Windows 10 / 11 托盘隐藏图标溢出区窗口类名与展开按钮名称
_OVERFLOW_WINDOW_CLASSES = (
    "TopLevelWindowForOverflowXamlIsland",
    "NotifyIconOverflowWindow",
)
_OVERFLOW_CHEVRON_NAMES = (
    "显示隐藏的图标",
    "显示隐藏图标",
    "Show hidden icons",
    "Notification Chevron",
)

_ole32 = ctypes.WinDLL("ole32", use_last_error=True)
_ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
_ole32.CoInitializeEx.restype = ctypes.c_long
_ole32.CoUninitialize.argtypes = []
_ole32.CoUninitialize.restype = None

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
_user32.FindWindowW.restype = ctypes.c_void_p
_user32.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
_user32.FindWindowExW.restype = ctypes.c_void_p

# 安全托盘名称分隔符（仅匹配以目标名开头，如 "微信\n..." / "微信: ..."，
# 绝不误匹配以 "企业" 开头的 "企业微信"）
_TRAY_SAFE_SEPARATORS = ("\r", "\n", ":", "：", "(", "（")
_OVERFLOW_SAFE_SEPARATORS = ("\r", "\n", " ", ":", "：", "(", "（", "-")
_OVERFLOW_POLL_ATTEMPTS = 12
_OVERFLOW_POLL_INTERVAL_S = 0.05


def _load_uia():
    """优先导入打包好的 comtypes.gen.UIAutomationClient，缺失时回退动态加载。"""
    try:
        import comtypes.gen.UIAutomationClient as uia
        return uia
    except ImportError:
        import comtypes.client
        return comtypes.client.GetModule("UIAutomationCore.dll")


def _com_enter(coinit_flag=COINIT_MULTITHREADED):
    """在调用线程执行原生 ole32.CoInitializeEx，返回 (entered, hr_unsigned)。

    S_OK / S_FALSE 表示初始化成功，调用方必须配平调用 _com_leave()。
    RPC_E_CHANGED_MODE 表示线程已初始化为不同套间，不得调用 _com_leave()。
    """
    try:
        hr = _ole32.CoInitializeEx(None, coinit_flag) & 0xFFFFFFFF
    except Exception:
        return False, 0x80004005
    return hr in (S_OK, S_FALSE), hr


def _com_leave():
    try:
        _ole32.CoUninitialize()
    except Exception:
        pass


def _invoke_button(el, uia):
    """优先走 InvokePattern.Invoke()，不支持时回退 LegacyIAccessible.DoDefaultAction()
    （Windows 11 任务栏应用按钮 TaskListButtonAutomationPeer 仅支持后者）。"""
    ok, _ = _invoke_button_ex(el, uia)
    return ok


def _invoke_button_ex(el, uia):
    """返回 (ok, had_exception)：区分瞬态 COM/UIA 异常与不支持交互模式。"""
    had_exc = False
    try:
        pat = el.GetCurrentPattern(uia.UIA_InvokePatternId)
        if pat:
            inv = pat.QueryInterface(uia.IUIAutomationInvokePattern)
            inv.Invoke()
            return True, False
    except Exception:
        had_exc = True

    try:
        leg_pat = el.GetCurrentPattern(uia.UIA_LegacyIAccessiblePatternId)
        if leg_pat:
            leg = leg_pat.QueryInterface(uia.IUIAutomationLegacyIAccessiblePattern)
            leg.DoDefaultAction()
            return True, False
    except Exception:
        had_exc = True

    return False, had_exc


def _elements_from_window_class(automation, class_name):
    """枚举全部匹配类名的顶层窗口（用于扫描多屏副任务栏 Shell_SecondaryTrayWnd）。"""
    out = []
    after = None
    for _ in range(16):
        try:
            hwnd = _user32.FindWindowExW(None, after, class_name, None)
        except Exception:
            break
        if not hwnd:
            break
        after = hwnd
        try:
            el = automation.ElementFromHandle(hwnd)
            if el:
                out.append(el)
        except Exception:
            continue
    return out


def _is_taskbar_app_label(name: str, names) -> bool:
    if name.endswith(("已固定", "Pinned")) or "个运行窗口" in name or "running window" in name.lower():
        return True
    prefixes = tuple(f"{n} - " for n in names)
    return name.startswith(prefixes)


def _match_tray_buttons(buttons, names, *, in_overflow: bool = False):
    """优先精确名称匹配；未命中时仅对安全前缀做兜底（严格排除“企业微信”）。"""
    exact = [el for el, name in buttons if name in names]
    if exact:
        return exact
    seps = _OVERFLOW_SAFE_SEPARATORS if in_overflow else _TRAY_SAFE_SEPARATORS
    prefixes = tuple(f"{n}{sep}" for n in names for sep in seps)
    hits = []
    for el, name in buttons:
        if not in_overflow and _is_taskbar_app_label(name, names):
            continue
        if name.startswith(prefixes):
            hits.append(el)
    return hits


def _find_chevron_buttons(tray_buttons):
    exact = [el for el, name in tray_buttons if name in _OVERFLOW_CHEVRON_NAMES]
    if exact:
        return exact
    fallback = []
    for el, name in tray_buttons:
        low = name.lower()
        if "隐藏" in name or "hidden" in low or "overflow" in low:
            try:
                aid = str(el.CurrentAutomationId or "")
            except Exception:
                aid = ""
            if not aid or aid == "SystemTrayIcon":
                fallback.append(el)
    return fallback


def _element_from_window_class(automation, class_name):
    """通过 FindWindowW + ElementFromHandle O(1) 直达顶层窗口，避免桌面全树遍历。"""
    try:
        hwnd = _user32.FindWindowW(class_name, None)
        if not hwnd:
            return None
        return automation.ElementFromHandle(hwnd)
    except Exception:
        return None


def _scan_buttons(automation, container, uia):
    """仅查询 container 下的 Button 控件，返回 (el, stripped_name) 列表。"""
    out = []
    if not container:
        return out
    try:
        btn_cond = automation.CreatePropertyCondition(
            uia.UIA_ControlTypePropertyId, UIA_BUTTON_CONTROL_TYPE
        )
        elements = container.FindAll(uia.TreeScope_Descendants, btn_cond)
    except Exception:
        return out
    if not elements:
        return out
    for i in range(elements.Length):
        el = elements.GetElement(i)
        try:
            name = (el.CurrentName or "").strip()
        except Exception:
            continue
        if name:
            out.append((el, name))
    return out


def _pick_rightmost(elements):
    if len(elements) <= 1:
        return elements[0]

    def _right(e):
        try:
            return e.CurrentBoundingRectangle.right
        except Exception:
            return 0

    return max(elements, key=_right)


def _find_overflow_button(automation, names, uia):
    for cls_name in _OVERFLOW_WINDOW_CLASSES:
        win = _element_from_window_class(automation, cls_name)
        if not win:
            continue
        hits = _match_tray_buttons(_scan_buttons(automation, win, uia), names, in_overflow=True)
        if hits:
            return _pick_rightmost(hits)
    return None


def _invoke_tray_icon_in_current_thread(names, *, allow_taskbar_button, allow_overflow):
    uia = _load_uia()
    automation = CoCreateInstance(
        CLSID_CUIAutomation, interface=uia.IUIAutomation
    )

    tray = _element_from_window_class(automation, "Shell_TrayWnd")
    tray_buttons = _scan_buttons(automation, tray, uia) if tray else []

    # 1) 优先：固定在托盘区的目标图标（含安全前缀匹配；若遇闪烁瞬态 COM 异常重扫重试一次）
    tray_hits = _match_tray_buttons(tray_buttons, names, in_overflow=False)
    if tray_hits:
        ok, had_exc = _invoke_button_ex(_pick_rightmost(tray_hits), uia)
        if ok:
            return True
        if had_exc and tray:
            time.sleep(0.06)
            retry_hits = _match_tray_buttons(_scan_buttons(automation, tray, uia), names, in_overflow=False)
            if retry_hits and _invoke_button(_pick_rightmost(retry_hits), uia):
                return True

    # 2) 次选：最小化在主/副屏任务栏上的运行窗口按钮（"微信 - 1 个运行窗口..."）
    if allow_taskbar_button:
        prefixes = tuple(f"{n} - " for n in names)
        tb_hits = [el for el, name in tray_buttons
                   if name.startswith(prefixes)]
        if tb_hits:
            if _invoke_button(tb_hits[0], uia):
                return True
        for sec_tray in _elements_from_window_class(automation, "Shell_SecondaryTrayWnd"):
            sec_buttons = _scan_buttons(automation, sec_tray, uia)
            sec_hits = [el for el, name in sec_buttons if name.startswith(prefixes)]
            if sec_hits and _invoke_button(sec_hits[0], uia):
                return True

    # 3) 兜底：Windows 10/11 托盘隐藏图标溢出区（^）
    if allow_overflow:
        overflow_btn = _find_overflow_button(automation, names, uia)
        if overflow_btn is not None:
            ok, had_exc = _invoke_button_ex(overflow_btn, uia)
            if ok:
                return True
            if had_exc:
                time.sleep(0.06)
                retry_btn = _find_overflow_button(automation, names, uia)
                if retry_btn is not None and _invoke_button(retry_btn, uia):
                    return True

        chevron_hits = _find_chevron_buttons(tray_buttons)
        if chevron_hits and _invoke_button(chevron_hits[0], uia):
            for _ in range(_OVERFLOW_POLL_ATTEMPTS):
                time.sleep(_OVERFLOW_POLL_INTERVAL_S)
                overflow_btn = _find_overflow_button(automation, names, uia)
                if overflow_btn is not None:
                    ok, had_exc = _invoke_button_ex(overflow_btn, uia)
                    if ok:
                        return True
                    if had_exc:
                        time.sleep(0.06)
                        retry_btn = _find_overflow_button(automation, names, uia)
                        if retry_btn is not None and _invoke_button(retry_btn, uia):
                            return True
                    break
            # 未找到目标时收起溢出浮层，避免残留
            _invoke_button(chevron_hits[0], uia)

    return False


def invoke_tray_icon(names, *, allow_taskbar_button=False, allow_overflow=True):
    """
    在 taskbar / notification area 中查找目标应用并触发点击，等价于用户真实点击。

    查找优先级（全部严格避免误匹配"企业微信"）：
      1) 主任务栏托盘区精确匹配（如 "微信" / "WeChat"）— 零闪烁最快路径；
      2) 若窗口最小化在任务栏（allow_taskbar_button=True），匹配任务栏运行按钮
         前缀（"微信 - " / "WeChat - "），兼容 Win11 LegacyIAccessible；
      3) 若托盘图标被用户收在 Windows 10/11 隐藏图标区（^），检查溢出窗口并按需
         展开一次再点击（未找到时自动收起，不残留弹窗）。

    返回:
      True  = 找到目标 element 并成功触发点击
      False = 未找到 / 不支持点击 / COM-UIA 异常
    """
    entered, hr = _com_enter(COINIT_MULTITHREADED)
    if entered:
        try:
            return _invoke_tray_icon_in_current_thread(
                names,
                allow_taskbar_button=allow_taskbar_button,
                allow_overflow=allow_overflow,
            )
        except Exception as exc:
            print(f"[tray_uia] invoke failed: {exc}")
            return False
        finally:
            _com_leave()

    # 若当前线程已被初始化为 STA（如首次导入 comtypes 的线程），切到一次性 MTA 线程
    if hr == RPC_E_CHANGED_MODE:
        result = {"ok": False}

        def _mta_runner():
            sub_entered, _ = _com_enter(COINIT_MULTITHREADED)
            if not sub_entered:
                return
            try:
                result["ok"] = _invoke_tray_icon_in_current_thread(
                    names,
                    allow_taskbar_button=allow_taskbar_button,
                    allow_overflow=allow_overflow,
                )
            except Exception as exc:
                print(f"[tray_uia] mta helper failed: {exc}")
            finally:
                _com_leave()

        helper = threading.Thread(target=_mta_runner, daemon=True, name="tray-uia-mta")
        helper.start()
        helper.join(timeout=5.0)
        return bool(result["ok"])

    return False
