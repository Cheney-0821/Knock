# -*- coding: utf-8 -*-
"""
Windows 托盘图标 UI Automation — 微信 tray restore 专用（Phase W2.1）

只负责: 在 taskbar/notification area 中按 exact Name 查找 Button element
并调用 InvokePattern.Invoke()，等价于用户真实点击托盘图标。

已知边界:
  - 本模块不知道 popup / Native HWND / 音频监听 / 微信窗口 selector。
  - COM 初始化由调用线程负责（invoke_tray_icon 内部配对
    CoInitializeEx/CoUninitialize，S_OK 时清理、S_FALSE 时不清理）。
  - 搜索范围限定 Shell_TrayWnd 后代（W2 实机验证路径），不做全桌面遍历。
  - 匹配条件: Name exact match + ControlType=Button（企业微信 "企业微信"
    != "微信"，不会误匹配）。
"""

import comtypes
import comtypes.gen.UIAutomationClient as uia
from comtypes import CoCreateInstance, GUID

CLSID_CUIAutomation = GUID("{FF48DBA4-60EF-4201-AA87-54103EEF594E}")

# COINIT_APARTMENTTHREADED（UIA 需要）
COINIT_APARTMENTTHREADED = 0x2
S_OK = 0
S_FALSE = 1
RPC_E_CHANGED_MODE = 0x80010106

# UIA ControlType_Button
UIA_BUTTON_CONTROL_TYPE = 50000


def _com_enter():
    """在调用线程执行 CoInitializeEx(STA)。

    COM 配平规则（Phase W2.1.1 修正）:
      Microsoft 规定每一次成功的 CoInitializeEx 调用都必须对应一次
      CoUninitialize——包括返回 S_FALSE 的调用（S_FALSE = COM 此前已初始化，
      但本次调用仍然成功，同样消耗一次引用计数）。

      S_OK / S_FALSE → success → 本次调用必须 CoUninitialize（返回 True）
      RPC_E_CHANGED_MODE → failure → 本次不能 CoUninitialize（返回 False）
    """
    try:
        hr = comtypes.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
    except Exception:
        return False
    if hr in (S_OK, S_FALSE):
        return True
    return False   # RPC_E_CHANGED_MODE 或其他错误 → 本次调用失败


def invoke_tray_icon(names):
    """
    在 taskbar / notification area 中按 exact Name 查找 Button 并 Invoke。

    names: 允许的精确名称元组，如 ("微信", "WeChat")。exact match，
    不做 contains，避免误匹配"企业微信"。

    返回:
      True  = 找到目标 element 并成功调用 InvokePattern.Invoke()
      False = 未找到 / 不支持 Invoke / COM-UIA 异常
    """
    entered = _com_enter()
    try:
        automation = CoCreateInstance(
            CLSID_CUIAutomation, interface=uia.IUIAutomation)
        root = automation.GetRootElement()

        # 限定搜索范围：Shell_TrayWnd（W2 验证的托盘区域入口）
        tray_cond = automation.CreatePropertyCondition(
            uia.UIA_ClassNamePropertyId, "Shell_TrayWnd")
        tray = root.FindFirst(uia.TreeScope_Descendants, tray_cond)
        if not tray:
            return False

        elements = tray.FindAll(uia.TreeScope_Descendants,
                                automation.CreateTrueCondition())
        candidates = []
        for i in range(elements.Length):
            el = elements.GetElement(i)
            try:
                if el.CurrentControlType != UIA_BUTTON_CONTROL_TYPE:
                    continue
                name = (el.CurrentName or "").strip()
            except Exception:
                continue
            if name not in names:      # exact match，非 contains
                continue
            candidates.append(el)

        if not candidates:
            return False

        # 若存在多个 exact 候选（罕见），取 bounding 最靠右的
        # （W2 实机：微信托盘图标位于右下角最右区域）
        if len(candidates) > 1:
            candidates.sort(key=lambda e: e.CurrentBoundingRectangle.right,
                            reverse=True)
        target = candidates[0]

        # InvokePattern 支持检查 + Invoke
        try:
            pat = target.GetCurrentPattern(uia.UIA_InvokePatternId)
            inv = pat.QueryInterface(uia.IUIAutomationInvokePattern)
            inv.Invoke()
            return True
        except Exception:
            return False
    except Exception:
        return False
    finally:
        if entered:
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass
