# -*- coding: utf-8 -*-
"""
Knock — 设置界面
三页导航：监控 / 弹窗 / 个性化
"""

import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
from tkinterdnd2 import TkinterDnD, DND_FILES
import json, os, re, threading, sys as _sys

import win_utils
import popup
from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
import pystray
from PIL import Image, ImageDraw, ImageTk
import warnings
warnings.filterwarnings("ignore", ".*iCCP.*")

from version import (
    APP_NAME,
    APP_VERSION,
    UPDATE_REPO,
    UPDATE_RELEASES_URL,
    UPDATE_LATEST_RELEASE_API,
    UPDATE_LATEST_INSTALLER_URL,
    PUBLIC_SITE_URL,
    PUBLIC_RELEASES_URL,
    PUBLIC_LATEST_INSTALLER_URL,
    compare_versions,
    get_app_title,
)
from update_state import UpdateStateStore, format_update_state_for_ui
from update_client import (
    ReleaseInfo,
    fetch_latest_release,
    verify_installer,
    verified_installer_path,
    download_installer,
    UpdateCancelledError,
    UpdateError,
)
from pathlib import Path
from app_log import AppLog

# ==================== 配色 ====================
C_BG       = "#EAEAEC"
C_SIDEBAR  = "#F6F6F7"
C_CARD     = "#FFFFFF"
C_TEXT     = "#1A1A1A"
C_SUBTEXT  = "#888888"
C_ACCENT   = "#0066CC"
C_ACCENT_LT = "#EBF2FA"
C_BORDER   = "#E4E4E8"
C_DIVIDER  = "#EDEDF0"
C_HOVER    = "#EBEBED"
C_GREEN    = "#107C10"
C_RED      = "#C42B1C"

PRESET_MSGS = [
    "可能有新的消息！", "你的老板好像发话了...", "似乎有活来了 👀",
    "有人拍了拍你", "快看，有新消息！", "谁在说话？",
    "叮咚~ 有消息啦", "消息轰炸预警 🚨", "别看我了，看消息",
    "有新的未读消息", "有人在找你", "(自定义输入...)",
]

from core_settings import (
    KNOWN_EXE, EXE_TO_NAME, _BASE, _DATA_DIR, SETTINGS_FILE, ICONS_DIR,
    DEFAULT_ICONS_DIR, STATS_FILE, DEFAULTS, load_settings, save, ensure_default_icons,
)
from monitor_core import MonitorCoreMixin

# ==================== 原生按钮开关 ====================
class Switch(tk.Button):
    def __init__(self, parent, on=False, on_change=None):
        self._on = bool(on); self.cb = on_change
        super().__init__(parent, command=self._flip, cursor="hand2",
                         relief="flat", padx=16, pady=6, borderwidth=0)
        self._redraw()
    def _flip(self):
        self._on = not self._on; self._redraw()
        if self.cb: self.cb(self._on)
    def get(self): return self._on
    def set(self, v): self._on = bool(v); self._redraw()
    def _redraw(self):
        self.configure(
            text="● 开" if self._on else "○ 关",
            font=("Microsoft YaHei", 10, "bold"),
            fg="white" if self._on else "#999999",
            bg=C_ACCENT if self._on else "#E5E5E5",
            activebackground=C_ACCENT if self._on else "#D8D8D8",
            activeforeground="white")

# ==================== 主应用 ====================
class SettingsApp(MonitorCoreMixin):
    def __init__(self, start_minimized=False, ui_next_mode=False):
        self._ui_next_mode = bool(ui_next_mode)
        self._ui_proc = None
        self._ui_bridge = None
        self._monitor_generation = 0
        self.cfg = load_settings()
        self._ensure_default_icons()
        self._start_minimized = start_minimized or self._ui_next_mode
        self._update_state_store = UpdateStateStore()
        self._app_log = AppLog(_DATA_DIR)
        self._app_log.record(
            "app_started",
            version=APP_VERSION,
            frozen=bool(getattr(_sys, "frozen", False)),
            executable=_sys.executable,
            data_dir=_DATA_DIR,
        )
        try:
            startup_info = self._get_startup_shortcut_info()
            self._app_log.record(
                "startup_shortcut_checked",
                exists=startup_info.get("exists"),
                status=startup_info.get("status"),
                target=startup_info.get("target"),
                arguments=startup_info.get("arguments"),
                working_dir=startup_info.get("working_dir"),
            )
        except Exception:
            pass
        self.monitoring = True; self.tray = None; self._quit = False
        self._page = "监控"; self._inds = {}; self._lbls = {}

        self.win = TkinterDnD.Tk()
        if self._start_minimized:
            self.win.withdraw()  # 立即隐藏，避免闪白
        self.win.title("Knock"); self.win.geometry("840x620")
        try:
            ico = os.path.join(_BASE, "app.ico")
            if not os.path.exists(ico):
                ico = os.path.join(_BASE, "assets", "app.ico")
            if os.path.exists(ico):
                self.win.iconbitmap(ico)
        except Exception: pass
        self.win.minsize(640, 480); self.win.configure(bg=C_SIDEBAR)
        self._init_ttk(); self._build_nav(); self._setup_tray()
        if not self._ui_next_mode:
            if not self._start_minimized:
                self._show_page("监控")
            self._check_update_success()
            threading.Thread(target=self._check_update, daemon=True).start()
        self._auto_start()
        self._sync_auto_start()
        if self._ui_next_mode:
            from ui_bridge import UiBridge
            from ui_bridge_adapter import SettingsBridgeAdapter
            self._ui_adapter = SettingsBridgeAdapter(self, save)
            self._ui_bridge = UiBridge(self.win, self._ui_adapter.handle)
            self.win.after(150, self._launch_winui)

    def _ensure_default_icons(self):
        ensure_default_icons(self.cfg)


    def _init_ttk(self):
        s = ttk.Style(); s.theme_use("clam")
        s.configure("TCombobox", fieldbackground="white", background="white",
                    selectbackground=C_ACCENT, selectforeground="white")

    # ==================== 导航 ====================
    NAV_ITEMS = [("监控", "监控设置"), ("弹窗", "弹窗设置"),
                  ("个性化", "个性化"), ("免打扰", "免打扰"),
                  ("统计", "使用统计"), ("帮助", "使用说明")]

    def _build_nav(self):
        self.nav = tk.Frame(self.win, bg=C_SIDEBAR, width=180)
        self.nav.pack(side="left", fill="y"); self.nav.pack_propagate(False)
        tk.Frame(self.nav, bg=C_BORDER, width=1).pack(side="right", fill="y")
        h = tk.Frame(self.nav, bg=C_SIDEBAR, height=50)
        h.pack(fill="x", padx=16, pady=(18, 14)); h.pack_propagate(False)
        tk.Label(h, text="Knock", font=("Microsoft YaHei", 12, "bold"),
                 fg=C_TEXT, bg=C_SIDEBAR, anchor="w").pack(fill="both")
        for key, text in self.NAV_ITEMS:
            self._nav_btn(key, text)
        ver_frame = tk.Frame(self.nav, bg=C_SIDEBAR)
        ver_frame.pack(side="bottom", pady=14)
        tk.Label(ver_frame, text=f"{get_app_title()} · Cheney", font=("Microsoft YaHei", 9),
                 fg=C_SUBTEXT, bg=C_SIDEBAR).pack()
        self._update_btn = tk.Label(ver_frame, text="检查更新", font=("Microsoft YaHei", 8),
                                     fg=C_ACCENT, bg=C_SIDEBAR, cursor="hand2")
        self._update_btn.pack()
        self._update_btn.bind("<Button-1>", lambda e: self._on_check_update())
        self._update_status_var = tk.StringVar(
            value=format_update_state_for_ui(self._update_state_store.load())
        )
        tk.Label(ver_frame, textvariable=self._update_status_var, font=("Microsoft YaHei", 7),
                 fg=C_SUBTEXT, bg=C_SIDEBAR).pack()
        site_btn = tk.Label(ver_frame, text="官网下载页", font=("Microsoft YaHei", 8),
                            fg=C_ACCENT, bg=C_SIDEBAR, cursor="hand2")
        site_btn.pack()
        site_btn.bind("<Button-1>", lambda e: self._open_public_download_page())

        # 预建所有页面（只建一次，永不销毁）
        self.pages = {}
        for key, _ in self.NAV_ITEMS:
            page = tk.Frame(self.win, bg=C_BG)
            self.pages[key] = page
            getattr(self, f"_page_{key}")(page)  # 建好所有页面内容

    def _nav_btn(self, key, text):
        item = tk.Frame(self.nav, bg=C_SIDEBAR, height=38)
        item.pack(fill="x", pady=(6 if key == "监控" else 0, 0)); item.pack_propagate(False)
        ind = tk.Frame(item, bg=C_SIDEBAR, width=4); ind.pack(side="left", fill="y")
        self._inds[key] = ind
        lbl = tk.Label(item, text=f"  {text}", font=("Microsoft YaHei", 11),
                       fg=C_TEXT, bg=C_SIDEBAR, anchor="w", padx=14, cursor="hand2")
        lbl.pack(side="left", fill="both", expand=True)
        lbl.bind("<Button-1>", lambda e, k=key: self._show_page(k))
        lbl.bind("<Enter>", lambda e, l=lbl, k=key:
                 l.configure(bg=C_HOVER if self._page != k else C_ACCENT_LT))
        lbl.bind("<Leave>", lambda e, l=lbl, k=key:
                 l.configure(bg=C_ACCENT_LT if self._page == k else C_SIDEBAR))
        self._lbls[key] = lbl

    def _show_page(self, k):
        self._page = k
        for key, ind in self._inds.items(): ind.configure(bg=C_ACCENT if key == k else C_SIDEBAR)
        for key, lbl in self._lbls.items(): lbl.configure(bg=C_ACCENT_LT if key == k else C_SIDEBAR)
        for v in self.pages.values(): v.pack_forget()
        self.pages[k].pack(side="right", fill="both", expand=True)
        if k == "统计":
            self._refresh_stats()

    # ==================== 监控页 ====================
    def _page_监控(self, p):
        self._title(p, "监控设置")
        card = self._card(p, (16, 12))
        tk.Label(card, text="监控列表", font=("Microsoft YaHei", 11, "bold"),
                 fg=C_TEXT, bg=C_CARD).pack(anchor="w", pady=(0, 2))
        tk.Label(card, text="将桌面快捷方式拖入下方列表，或点击浏览选择程序",
                 font=("Microsoft YaHei", 9), fg=C_SUBTEXT, bg=C_CARD,
                 ).pack(anchor="w", pady=(0, 6))
        lf = tk.Frame(card, bg=C_CARD); lf.pack(fill="x")
        self.lb = tk.Listbox(lf, height=5, font=("Microsoft YaHei", 11),
                             selectmode="single", bg="#FAFAFA", fg=C_TEXT,
                             relief="flat", borderwidth=1,
                             highlightbackground=C_BORDER, highlightthickness=1,
                             selectbackground=C_ACCENT, selectforeground="white", activestyle="none")
        self.lb.pack(side="left", fill="x", expand=True)
        # 在 Listbox 和它的父容器上都注册拖拽
        self._drag_ok = False
        for widget in [self.lb, lf, card]:
            try:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._drop)
                self._drag_ok = True
            except Exception:
                pass  # tkdnd 未正确加载时静默回退
        if not self._drag_ok:
            tk.Label(card, text="（拖拽注册失败，可通过「浏览添加」按钮添加程序）",
                     font=("Microsoft YaHei", 8), fg=C_SUBTEXT, bg=C_CARD,
                     ).pack(anchor="w", pady=(4, 0))
        sb = tk.Scrollbar(lf, command=self.lb.yview); sb.pack(side="right", fill="y")
        self.lb.config(yscrollcommand=sb.set); self._refresh_list()

        # 按钮行（分行，不挤压）
        btn = tk.Frame(card, bg=C_CARD); btn.pack(fill="x", pady=(10, 0))
        tk.Button(btn, text="📁 浏览添加", font=("Microsoft YaHei", 10),
                  fg=C_ACCENT, bg="white", activebackground=C_ACCENT, activeforeground="white",
                  relief="solid", padx=16, pady=6, borderwidth=1,
                  highlightbackground=C_ACCENT, command=self._browse, cursor="hand2",
                  ).pack(side="left", padx=(0, 8))
        tk.Button(btn, text="✕  移除选中", font=("Microsoft YaHei", 10),
                  fg=C_RED, bg="white", activebackground=C_RED, activeforeground="white",
                  relief="solid", padx=16, pady=6, borderwidth=1,
                  highlightbackground=C_RED, command=self._remove, cursor="hand2",
                  ).pack(side="left")

        ctrl = self._card(p, (12, 16))
        sr = tk.Frame(ctrl, bg=C_CARD); sr.pack(fill="x")
        self.st_lbl = tk.Label(sr, text="● 监控中", font=("Microsoft YaHei", 10),
                               fg=C_GREEN, bg=C_CARD)
        self.st_lbl.pack(side="left", padx=(0, 6))
        tk.Label(sr, text="自动检测提示音，随时可暂停",
                 font=("Microsoft YaHei", 9), fg=C_SUBTEXT, bg=C_CARD).pack(side="left")
        self.pause_btn = tk.Button(
            sr, text="暂停监控", font=("Microsoft YaHei", 10),
            fg=C_RED, bg="white", activebackground=C_RED, activeforeground="white",
            relief="solid", padx=16, pady=6, borderwidth=1,
            highlightbackground=C_RED, command=self._toggle_mon, cursor="hand2")
        self.pause_btn.pack(side="right")

        tk.Frame(ctrl, bg=C_DIVIDER, height=1).pack(fill="x", pady=8)
        self._toggle_row(ctrl, "开机自启", "电脑启动时自动在后台运行", "auto_start", True)

    def _refresh_list(self):
        self.lb.delete(0, "end")
        [self.lb.insert("end", dn) for dn in self.cfg.get("targets", {})]


    def _check_update_success(self):
        """检测更新成功标记，弹窗提示"""
        import tempfile
        flag = os.path.join(tempfile.gettempdir(), "Knock_Updated")
        if os.path.exists(flag):
            try:
                with open(flag, "r") as f:
                    ver = f.read().strip()
                os.remove(flag)
                self.win.after(2000, lambda: messagebox.showinfo("更新完成", f"已成功更新至 v{ver}"))
            except Exception:
                pass

    def _get_startup_shortcut_info(self):
        """只读 Startup 快捷方式信息，用于诊断。不修改、不创建、不删除。"""
        info = {"exists": False, "target": "", "arguments": "",
                "working_dir": "", "status": "missing"}
        try:
            import win32com.client
            startup = os.path.join(os.environ["APPDATA"],
                r"Microsoft\Windows\Start Menu\Programs\Startup\Knock.lnk")
            info["path"] = startup
            if not os.path.exists(startup):
                return info
            shell = win32com.client.Dispatch("WScript.Shell")
            sc = shell.CreateShortcut(startup)
            info.update({"exists": True, "target": sc.TargetPath or "",
                         "arguments": sc.Arguments or "",
                         "working_dir": sc.WorkingDirectory or "", "status": "ok"})
            if "python.exe" in (info["target"] or "").lower():
                info["status"] = "points_to_python"
            elif getattr(_sys, "frozen", False) and os.path.abspath(info.get("target", "")) != os.path.abspath(_sys.executable):
                info["status"] = "target_mismatch"
            elif "--tray" not in (info["arguments"] or ""):
                info["status"] = "missing_tray_arg"
        except Exception as e:
            info["status"] = "read_failed"
            info["error"] = f"{type(e).__name__}: {e}"
        return info


    def _refresh_update_status_label(self):
        if not hasattr(self, "_update_status_var"):
            return
        try:
            state = self._update_state_store.load()
            self._update_status_var.set(format_update_state_for_ui(state))
        except Exception:
            self._update_status_var.set("最近检查：状态读取失败")

    def _open_public_download_page(self):
        """Open the public download site as a manual fallback."""
        import webbrowser
        try:
            self._update_log("manual_download_page_opened", url=PUBLIC_SITE_URL)
        except Exception:
            pass
        try:
            webbrowser.open(PUBLIC_SITE_URL)
        except Exception as e:
            self._update_log("manual_download_page_open_failed",
                             url=PUBLIC_SITE_URL, error=f"{type(e).__name__}: {e}")

    def _collect_diagnostic_text(self):
        """生成可复制的诊断信息，供排查问题时使用。"""
        import platform
        from datetime import datetime

        lines = [
            "Knock 诊断信息",
            f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "【应用】",
            f"应用名称: {APP_NAME}",
            f"应用版本: {APP_VERSION}",
            f"运行模式: {'打包版' if getattr(_sys, 'frozen', False) else '开发版'}",
            f"运行路径: {_sys.executable}",
            f"安装路径: {os.path.dirname(_sys.executable) if getattr(_sys, 'frozen', False) else '开发模式'}",
            f"数据目录: {_DATA_DIR}",
            "",
            "【设置摘要】",
            f"开机自启: {'开启' if self.cfg.get('auto_start', True) else '关闭'}",
            f"监控应用数量: {len(self.cfg.get('targets', {}))}",
            f"免打扰: {'开启' if self.cfg.get('dnd_enabled', False) else '关闭'}"
            + (f"，{self.cfg.get('dnd_start', '?')}–{self.cfg.get('dnd_end', '?')}"
               f"，{'周' + ''.join(str(d+1) for d in sorted(self.cfg.get('dnd_days', []))) if self.cfg.get('dnd_days') else '全周'}" if self.cfg.get('dnd_enabled', False) else ""),
            "",
            "【系统】",
            f"系统: {platform.platform()}",
            f"Python: {_sys.version.split()[0]}",
            "",
            "【更新】",
        ]
        try:
            state = self._update_state_store.load()
            lines.extend([
                f"最近检查时间: {state.get('last_check_at') or '无'}",
                f"最近检查结果: {state.get('last_check_result') or '无'}",
                f"线上版本: {state.get('latest_version') or '无'}",
                f"更新错误: {state.get('error') or '无'}",
            ])
        except Exception:
            lines.append("更新状态: 读取失败")

        # 自启动状态
        lines.extend(["", "【开机自启】"])
        try:
            si = self._get_startup_shortcut_info()
            lines.append(f"快捷方式: {'存在' if si.get('exists') else '未找到'}")
            lines.append(f"状态: {si.get('status', '?')}")
            if si.get('exists'):
                lines.append(f"目标: {si.get('target', '')}")
                lines.append(f"参数: {si.get('arguments', '')}")
                lines.append(f"工作目录: {si.get('working_dir', '')}")
        except Exception:
            lines.append("快捷方式: 读取失败")

        lines.extend([
            "",
            "【链接】",
            f"官网: {PUBLIC_SITE_URL}",
            "",
            "说明: 以上信息不包含聊天内容或消息内容。发送前你可以自行删除不想提供的路径信息。",
        ])
        return "\n".join(lines)

    def _open_data_dir(self):
        """打开运行时数据目录，方便用户查看日志文件。"""
        try:
            os.makedirs(_DATA_DIR, exist_ok=True)
            os.startfile(_DATA_DIR)
            try:
                if hasattr(self, "_app_log") and self._app_log:
                    self._app_log.record("data_dir_opened", path=_DATA_DIR)
            except Exception:
                pass
        except Exception:
            messagebox.showerror("打开日志目录", "无法打开日志目录，请稍后重试。")

    def _copy_diagnostic_info(self):
        """复制诊断信息到剪贴板。"""
        try:
            text = self._collect_diagnostic_text()
            self.win.clipboard_clear()
            self.win.clipboard_append(text)
            self.win.update()
            messagebox.showinfo("诊断信息", "诊断信息已复制。")
        except Exception:
            messagebox.showerror("诊断信息", "复制失败，请稍后重试。")

    def _show_manual_download_fallback(self, status=None, bar=None):
        """Show manual download fallback in the update dialog."""
        try:
            if status is not None:
                status.configure(
                    text="自动更新失败，你可以前往官网下载最新版。",
                    fg=C_RED,
                )
        except Exception:
            pass
        try:
            if bar is not None:
                bar.pack_forget()
        except Exception:
            pass
        try:
            if hasattr(self, "_cancel_btn") and self._cancel_btn:
                self._cancel_btn.pack_forget()
        except Exception:
            pass
        try:
            if hasattr(self, "_upg_btn") and self._upg_btn:
                self._upg_btn.configure(
                    text="打开官网",
                    command=self._open_public_download_page,
                )
                self._upg_btn.pack(side="left", padx=6)
        except Exception:
            pass

    def _on_check_update(self):
        self._update_btn.configure(text="检查中...")
        self._update_status_var.set("最近检查：正在检查...")
        import threading; threading.Thread(target=self._check_update, args=(True,), daemon=True).start()

    def _check_update(self, silent=False):
        """检查 R2 发布清单是否有新版本"""
        current = APP_VERSION
        self._update_state_store.record_check_started()
        try:
            release = fetch_latest_release()
            try:
                cmp_result = compare_versions(release.version, current)
            except Exception:
                cmp_result = 1 if release.version != current else 0

            if cmp_result > 0:
                # 线上版本高于当前版本：有新版本
                self._update_state_store.record_check_success(
                    latest_version=release.version,
                    result="update_available",
                    release_url=release.notes_url or release.url,
                )
                cached_file = verified_installer_path(release)
                cached_ready = verify_installer(cached_file, release)
                self.win.after(0, lambda: self._show_update_dialog(release, cached_ready))
            elif cmp_result == 0:
                # 线上版本等于当前版本：已是最新
                self._update_state_store.record_check_success(
                    latest_version=release.version,
                    result="no_update",
                    release_url=release.notes_url or release.url,
                )
                if silent:
                    self.win.after(0, lambda: messagebox.showinfo("检查更新", f"已是最新版本 v{current}"))
            else:
                # 当前版本高于线上版本：开发版/预发布，不提示更新
                self._update_state_store.record_check_success(
                    latest_version=release.version,
                    result="current_newer_than_latest",
                    release_url=release.notes_url or release.url,
                )
                if silent:
                    self.win.after(0, lambda: messagebox.showinfo(
                        "检查更新",
                        f"当前版本 v{current} 高于线上最新 v{release.version}，无需更新。"
                    ))
        except Exception as e:
            self._update_state_store.record_check_failed(e)
            if silent:
                hint = (
                    "暂时无法检查更新。\n\n"
                    "这可能是网络波动或更新服务临时繁忙导致。\n"
                    "你可以稍后重试，或在帮助页打开官网下载页手动下载最新版。"
                )
                self.win.after(0, lambda h=hint: messagebox.showwarning("检查更新", h))
        finally:
            self.win.after(0, lambda: [self._update_btn.configure(text="检查更新"),
                                        self._refresh_update_status_label()])

    def _show_update_dialog(self, release: ReleaseInfo, cached=False):
        latest_ver = release.version
        body = (release.notes or "")[:400]
        cached_file = verified_installer_path(release)

        dlg = tk.Toplevel(self.win)
        dlg.title("发现新版本")
        dlg.geometry("420x320"); dlg.resizable(False, False)
        dlg.configure(bg=C_CARD)
        dlg.transient(self.win)
        # 居中于主窗口
        dlg.update_idletasks()
        wx, wy = self.win.winfo_x(), self.win.winfo_y()
        ww, wh = self.win.winfo_width(), self.win.winfo_height()
        dlg.geometry(f"+{wx + ww//2 - 210}+{wy + wh//2 - 160}")
        try:
            ico = os.path.join(_BASE, "app.ico")
            if not os.path.exists(ico):
                ico = os.path.join(_BASE, "assets", "app.ico")
            if os.path.exists(ico): dlg.iconbitmap(ico)
        except Exception: pass
        tk.Label(dlg, text="发现新版本", font=("Microsoft YaHei", 14, "bold"),
                 fg=C_TEXT, bg=C_CARD).pack(pady=(20, 4))
        tk.Label(dlg, text=f"v{APP_VERSION} → v{latest_ver}",
                 font=("Microsoft YaHei", 11), fg=C_ACCENT, bg=C_CARD).pack(pady=(0, 4))
        status = tk.Label(dlg, text="", font=("Microsoft YaHei", 9), fg=C_GREEN, bg=C_CARD)
        status.pack()
        if body:
            text = tk.Text(dlg, font=("Microsoft YaHei", 9), wrap="word",
                           bg="#F8F8F8", fg=C_TEXT, borderwidth=0,
                           height=6, padx=10, pady=8)
            text.insert("1.0", f"更新内容：\n{body}")
            text.config(state="disabled")
            text.pack(fill="x", padx=24, pady=(8, 12))
        # 进度条区域
        from tkinter import ttk
        btn = tk.Frame(dlg, bg=C_CARD); btn.pack(pady=(0, 16))
        cached_ready = bool(cached)

        btn_text = "立即安装" if cached_ready else "立即更新"
        self._upg_btn = tk.Button(btn, text=btn_text, font=("Microsoft YaHei", 10, "bold"),
                                   fg="white", bg=C_ACCENT, activebackground=C_ACCENT,
                                   relief="flat", padx=24, pady=8, borderwidth=0,
                                   cursor="hand2")
        self._upg_btn.pack(side="left", padx=6)
        self._upg_bar = ttk.Progressbar(btn, mode='determinate', length=200)
        self._cancel_btn = tk.Button(btn, text="取消", font=("Microsoft YaHei", 9),
                                      fg=C_SUBTEXT, bg=C_CARD, relief="flat", padx=10, pady=6,
                                      cursor="hand2")

        state = {
            "active": False,
            "closed": False,
            "cancel": None,
        }

        def close_dialog():
            state["closed"] = True
            if state["cancel"] is not None:
                state["cancel"][0] = True
            try:
                dlg.destroy()
            except Exception:
                pass

        def on_download_finish(cancelled=False):
            state["active"] = False
            if state["closed"]:
                return
            try:
                if not dlg.winfo_exists():
                    return
            except Exception:
                return
            if cancelled:
                self._upg_bar.pack_forget()
                self._cancel_btn.pack_forget()
                self._cancel_btn.configure(state="normal")
                self._upg_btn.pack(side="left", padx=6)
                self._upg_btn.configure(text="重新下载", command=do_update)
                status.configure(text="已取消", fg=C_SUBTEXT)

        def do_update():
            if state["closed"] or state["active"]:
                return

            # TOCTOU protection: Re-check cached file at the moment user clicks 立即安装
            if verify_installer(cached_file, release):
                self._update_log("cached_installer_used", path=str(cached_file))
                self._run_installer(cached_file, target_version=release.version)
                close_dialog()
                return

            # Not cached or cache invalid: initiate fresh download attempt
            cancel_flag = [False]  # fresh token, never reuse a cancelled token
            state["cancel"] = cancel_flag
            state["active"] = True

            self._upg_btn.pack_forget()
            self._upg_bar.pack(side="left", padx=6)
            self._cancel_btn.configure(state="normal")
            self._cancel_btn.pack(side="left", padx=2)
            status.configure(text="正在下载...", fg=C_GREEN)

            import threading
            threading.Thread(
                target=lambda: self._download_install(
                    release, status, dlg, self._upg_bar, cancel_flag,
                    on_finish=on_download_finish
                ),
                daemon=True
            ).start()

        def cancel():
            if state["cancel"] is not None:
                state["cancel"][0] = True
            try:
                if dlg.winfo_exists():
                    status.configure(text="正在取消...", fg=C_SUBTEXT)
                    self._cancel_btn.configure(state="disabled")
            except Exception:
                pass

        self._upg_btn.configure(command=do_update)
        self._cancel_btn.configure(command=cancel)
        tk.Button(btn, text="稍后提醒", font=("Microsoft YaHei", 10),
                  fg=C_SUBTEXT, bg=C_CARD, relief="flat", padx=16, pady=8,
                  command=close_dialog, cursor="hand2").pack(side="left", padx=6)

        dlg.protocol("WM_DELETE_WINDOW", close_dialog)
        dlg.focus_set()
        dlg.bind("<Escape>", lambda e: close_dialog())

    # ---- update installer helpers ----

    def _safe_remove_file(self, path):
        """Best-effort file deletion. Never raises."""
        import os
        if not path:
            return
        try:
            if os.path.exists(path):
                os.remove(path)
        except Exception:
            pass

    def _update_log(self, event, **fields):
        """Best-effort update log. Never passes secrets."""
        try:
            if hasattr(self, "_update_state_store") and self._update_state_store:
                self._update_state_store.append_log(event, **fields)
        except Exception:
            pass

    def _run_installer(self, path, target_version=None):
        import os, tempfile, subprocess
        path_obj = Path(path) if isinstance(path, (str, Path)) else None
        if not path_obj or not path_obj.exists():
            return
        if not getattr(_sys, "frozen", False):
            self._update_log("installer_skipped_dev_mode", path=str(path_obj), reason="not_frozen")
            return
        # Basic sanity check before running
        try:
            if path_obj.stat().st_size < 1_000_000:
                self._update_log("cached_installer_invalid", path=str(path_obj))
                self._safe_remove_file(str(path_obj))
                return
            with open(path_obj, "rb") as f:
                if f.read(2) != b"MZ":
                    self._update_log("cached_installer_invalid", path=str(path_obj))
                    self._safe_remove_file(str(path_obj))
                    return
        except Exception:
            return

        ver_marker = str(target_version or APP_VERSION)
        try:
            flag = os.path.join(tempfile.gettempdir(), "Knock_Updated")
            with open(flag, "w", encoding="utf-8") as f:
                f.write(ver_marker)
        except Exception:
            pass

        bat = os.path.join(tempfile.gettempdir(), "MsgUpdate.bat")
        exe = _sys.executable
        try:
            with open(bat, "w", encoding="gbk") as f:
                f.write('@echo off\r\n')
                f.write('timeout /t 2 /nobreak >nul\r\n')
                f.write(f'start "" /wait "{path_obj}" /VERYSILENT /SUPPRESSMSGBOXES\r\n')
                if getattr(_sys, 'frozen', False):
                    f.write(f'start "" "{exe}" --tray\r\n')
                f.write('del "%~f0"\r\n')
            self._update_log("installer_started", installer_path=str(path_obj), bat_path=bat, target_version=ver_marker)
            subprocess.Popen(["cmd", "/c", bat], creationflags=subprocess.CREATE_NO_WINDOW)
            self.win.after(500, lambda: self._quit_app())
        except Exception as e:
            self._update_log("installer_start_failed", installer_path=str(path_obj),
                             error=f"{type(e).__name__}: {e}")

    def _download_install(self, release, status, dlg, bar=None, cancel_flag=None, on_finish=None):
        import time
        if not isinstance(release, ReleaseInfo):
            return
        start_t = time.time()
        last_pct = [-5]

        def is_alive():
            try:
                return bool(dlg and dlg.winfo_exists())
            except Exception:
                return False

        def cancel_check():
            return bool(cancel_flag and cancel_flag[0])

        def progress_cb(downloaded: int, total: int):
            if total > 0:
                pct = downloaded * 100 // total
                if pct - last_pct[0] >= 3:
                    last_pct[0] = pct
                    elapsed = max(time.time() - start_t, 0.1)
                    speed = downloaded / elapsed / 1024
                    self.win.after(0, lambda p=min(pct, 99), s=speed: [
                        status.configure(text=f"正在下载... {p}% ({s:.0f} KB/s)") if is_alive() else None,
                        bar.configure(value=p) if (bar and is_alive()) else None
                    ])

        self._update_log("download_started", url=release.url, version=release.version)
        try:
            final_path = download_installer(release, cancel=cancel_check, progress=progress_cb)
            # Re-check cancellation immediately before installer handoff
            if cancel_check():
                self._update_log("download_cancelled", url=release.url, version=release.version,
                                 reason="cancelled_after_download")
                if on_finish:
                    self.win.after(0, lambda: on_finish(cancelled=True))
                return

            self._update_log("download_success", url=release.url, final_path=str(final_path),
                             bytes_downloaded=release.size, total_bytes=release.size)

            def handoff_on_main_thread():
                # close_dialog() marks the attempt's token cancelled, including X/Escape/稍后提醒.
                # is_alive() is safe here because this callback is on the Tk thread.
                if cancel_check() or not is_alive():
                    self._update_log(
                        "download_cancelled",
                        url=release.url,
                        version=release.version,
                        reason="dismissed_before_handoff",
                    )
                    if on_finish:
                        on_finish(cancelled=True)
                    return

                try:
                    status.configure(text="安装中，请稍候...")
                    if bar:
                        bar.configure(value=100)
                except Exception:
                    pass
                self._run_installer(final_path, target_version=release.version)
                if on_finish:
                    on_finish(cancelled=False)

            self.win.after(0, handoff_on_main_thread)
        except UpdateCancelledError:
            self._update_log("download_cancelled", url=release.url, version=release.version)
            if on_finish:
                self.win.after(0, lambda: on_finish(cancelled=True))
        except Exception as e:
            self._update_log("download_failed", url=release.url, version=release.version,
                             error=f"{type(e).__name__}: {e}")
            def show_fail():
                if on_finish:
                    on_finish(cancelled=False)
                if is_alive():
                    self._show_manual_download_fallback(status=status, bar=bar)
            self.win.after(0, show_fail)

    def _update_auto_start(self, enabled):
        self.cfg["auto_start"] = enabled
        save(self.cfg)
        self._sync_auto_start()


    def set_monitoring_from_ui(self, enabled):
        self._set_monitoring_state(enabled)

    def _toggle_mon(self):
        if self.monitoring:
            self._set_monitoring_state(False)
            if hasattr(self, 'st_lbl'):
                self.st_lbl.configure(text="● 已暂停", fg=C_SUBTEXT)
            if hasattr(self, 'pause_btn'):
                self.pause_btn.configure(text="恢复监控", fg=C_GREEN, highlightbackground=C_GREEN,
                                          activebackground=C_GREEN)
        else:
            self._save_cfg()
            self._set_monitoring_state(True)
            if hasattr(self, 'st_lbl'):
                self.st_lbl.configure(text="● 监控中", fg=C_GREEN)
            if hasattr(self, 'pause_btn'):
                self.pause_btn.configure(text="暂停监控", fg=C_RED, highlightbackground=C_RED,
                                          activebackground=C_RED)

    def _drop(self, ev): [self._add_path(fp) for fp in self._parse(ev.data)]
    def _parse(self, d):
        ps = [m.group(1) for m in re.finditer(r'\{([^}]*)\}', d)]
        return ps if ps else [p.strip() for p in d.split() if p.strip()]

    def _browse(self):
        fp = filedialog.askopenfilename(title="选择快捷方式或程序",
                                         filetypes=[("快捷方式和程序", "*.lnk;*.exe")])
        if fp: self._add_path(fp)

    def _add_path(self, fp):
        proc = disp = exe_path = None
        try:
            if fp.lower().endswith(".lnk"):
                exe_path = self._lnk_target(fp)
                if exe_path:
                    proc = os.path.basename(exe_path)
                    disp = EXE_TO_NAME.get(proc, os.path.splitext(proc)[0])
                else:
                    name = os.path.splitext(os.path.basename(fp))[0]
                    answer = simpledialog.askstring(
                        "手动输入", f"无法解析快捷方式。\n请手动输入 \"{name}\" 的进程名（如 Feishu.exe）：",
                        parent=self.win)
                    if answer:
                        proc = answer.strip()
                        if not proc.endswith(".exe"): proc += ".exe"
                        disp = name
            elif fp.lower().endswith(".exe"):
                proc = os.path.basename(fp)
                exe_path = fp
                disp = EXE_TO_NAME.get(proc, os.path.splitext(proc)[0])
        except Exception as e:
            messagebox.showwarning("提示", f"解析文件失败：{e}\n请尝试手动输入进程名添加。")
            return

        if not proc: messagebox.showwarning("提示", f"无法识别：{fp}"); return
        tgt = self.cfg.get("targets", {})
        for dn, pn in list(tgt.items()):
            if pn.lower() == proc.lower(): del tgt[dn]; break
        tgt[disp] = proc; self.cfg["targets"] = tgt

        # 图标：优先用预置高清图 → 从 exe 提取 → 无（回退彩色圆形）
        icon_path = os.path.join(ICONS_DIR, f"{disp}.png")
        default_icon = os.path.join(DEFAULT_ICONS_DIR, f"{disp}.png")
        if os.path.exists(default_icon):
            os.makedirs(ICONS_DIR, exist_ok=True)
            import shutil
            shutil.copy2(default_icon, icon_path)
            self.cfg.setdefault("icons", {})[disp] = icon_path
        elif exe_path and os.path.exists(exe_path):
            if win_utils.extract_icon(exe_path, icon_path, size=48):
                self.cfg.setdefault("icons", {})[disp] = icon_path

        save(self.cfg); self._refresh_list()
        messagebox.showinfo("提示", f"已添加 \"{disp}\"（{proc}）")

    def _lnk_target(self, p):
        return win_utils.lnk_target(p)

    def _remove(self):
        sel = self.lb.curselection()
        if not sel: messagebox.showwarning("提示", "请先选中要移除的软件"); return
        name = self.lb.get(sel[0])
        tgt = self.cfg.get("targets", {})
        if name in tgt: del tgt[name]
        self.cfg["targets"] = tgt; save(self.cfg); self._refresh_list()
        messagebox.showinfo("提示", f"已移除 \"{name}\"")

    # ==================== 弹窗页 ====================
    def _page_弹窗(self, p):
        self._title(p, "弹窗设置")
        c1 = self._card(p, (16, 12))
        tk.Label(c1, text="弹窗位置", font=("Microsoft YaHei", 11, "bold"),
                 fg=C_TEXT, bg=C_CARD).pack(anchor="w", pady=(0, 4))
        self.pos_cb = ttk.Combobox(c1, values=["左上","右上","左下","右下"],
                                    state="readonly", font=("Microsoft YaHei", 11), width=10)
        self.pos_cb.set(self.cfg.get("position", "右下"))
        self.pos_cb.pack(anchor="w")
        self.pos_cb.bind("<<ComboboxSelected>>", lambda e: self._setting_changed())
        tk.Frame(c1, bg=C_DIVIDER, height=1).pack(fill="x", pady=12)

        tk.Label(c1, text="停留时长", font=("Microsoft YaHei", 11, "bold"),
                 fg=C_TEXT, bg=C_CARD).pack(anchor="w", pady=(0, 4))
        tk.Label(c1, text="弹窗显示多久后自动消失（1-10秒）",
                 font=("Microsoft YaHei", 10), fg=C_SUBTEXT, bg=C_CARD).pack(anchor="w", pady=(0, 6))
        sr = tk.Frame(c1, bg=C_CARD); sr.pack(fill="x")
        self.dur_val = self.cfg.get("duration", 5)
        self.dur_lbl = tk.Label(sr, text=f"{self.dur_val} 秒",
                                font=("Microsoft YaHei", 14, "bold"),
                                fg=C_ACCENT, bg=C_CARD, width=5, anchor="e")
        self.dur_lbl.pack(side="right")
        # IntVar 控制滑块位置，command 回调做保存
        self.dur_ivar = tk.IntVar(value=self.dur_val)
        def dur_changed(v):
            self.dur_val = int(float(v))
            self.dur_lbl.configure(text=f"{self.dur_val} 秒")
            self._setting_changed()
        self.dur_scale = tk.Scale(sr, from_=1, to=10, orient="horizontal",
                                  bg=C_CARD, fg=C_ACCENT, highlightbackground=C_CARD,
                                  troughcolor=C_DIVIDER, activebackground=C_ACCENT,
                                  length=240, borderwidth=0, showvalue=False,
                                  command=dur_changed)
        self.dur_scale.pack(side="left")
        self.dur_scale.set(self.dur_val)

        c2 = self._card(p, (12, 12))
        self._toggle_row(c2, "提示音", "弹窗时播放系统提示音", "sound_enabled", True)
        tk.Frame(c2, bg=C_DIVIDER, height=1).pack(fill="x", pady=8)
        self._toggle_row(c2, "置顶直到点击", "开启后弹窗不自动消失，需手动关闭", "pin_until_click", False)

    def _toggle_row(self, parent, title, desc, key, default):
        row = tk.Frame(parent, bg=C_CARD); row.pack(fill="x", pady=4)
        t = tk.Frame(row, bg=C_CARD); t.pack(side="left")
        tk.Label(t, text=title, font=("Microsoft YaHei", 11, "bold"),
                 fg=C_TEXT, bg=C_CARD).pack(anchor="w")
        tk.Label(t, text=desc, font=("Microsoft YaHei", 10),
                 fg=C_SUBTEXT, bg=C_CARD).pack(anchor="w")
        sw = Switch(row, on=self.cfg.get(key, default),
                     on_change=lambda v: self._setting_changed()); sw.pack(side="right")
        if key == "sound_enabled": self.snd_sw = sw
        elif key == "pin_until_click": self.pin_sw = sw
        elif key == "dnd_enabled": self.dnd_sw = sw
        elif key == "auto_start": self.auto_sw = sw

    # ==================== 个性化页 ====================
    def _page_个性化(self, p):
        self._title(p, "个性化")

        # 外观
        c1 = self._card(p, (16, 12))
        tk.Label(c1, text="弹窗外观", font=("Microsoft YaHei", 11, "bold"),
                 fg=C_TEXT, bg=C_CARD).pack(anchor="w", pady=(0, 8))
        ar = tk.Frame(c1, bg=C_CARD); ar.pack(fill="x")
        tk.Label(ar, text="颜色:", font=("Microsoft YaHei", 10),
                 fg=C_SUBTEXT, bg=C_CARD).pack(side="left")
        self.style_cb = ttk.Combobox(ar, values=["light","dark"],
                                      state="readonly", font=("Microsoft YaHei", 10), width=8)
        self.style_cb.set(self.cfg.get("banner_style", "light"))
        self.style_cb.pack(side="left", padx=(4, 16))
        self.style_cb.bind("<<ComboboxSelected>>", lambda e: self._setting_changed())
        tk.Label(ar, text="圆角:", font=("Microsoft YaHei", 10),
                 fg=C_SUBTEXT, bg=C_CARD).pack(side="left")
        self.cnr_sw = Switch(ar, on=self.cfg.get("banner_rounded", True),
                              on_change=lambda v: (self.cnr_lbl.configure(text="圆角" if v else "直角"), self._setting_changed()))
        self.cnr_sw.pack(side="left", padx=(4, 6))
        self.cnr_lbl = tk.Label(ar, text="圆角" if self.cfg.get("banner_rounded", True) else "直角",
                                font=("Microsoft YaHei", 10), fg=C_SUBTEXT, bg=C_CARD)
        self.cnr_lbl.pack(side="left")

        # 提示语
        c2 = self._card(p, (12, 16))
        tk.Label(c2, text="提示语内容", font=("Microsoft YaHei", 11, "bold"),
                 fg=C_TEXT, bg=C_CARD).pack(anchor="w", pady=(0, 4))

        MAX_LEN = 22  # 最多 22 个字，超出会截断

        # 上行：预设选择
        r1 = tk.Frame(c2, bg=C_CARD); r1.pack(fill="x", pady=(8, 6))
        tk.Label(r1, text="预设提示语：", font=("Microsoft YaHei", 10),
                 fg=C_SUBTEXT, bg=C_CARD).pack(side="left")
        COMBO_VALS = ["自定义"] + [m for m in PRESET_MSGS if m != "(自定义输入...)"]
        self.pre_cb = ttk.Combobox(r1, values=COMBO_VALS,
                                    state="readonly", font=("Microsoft YaHei", 10), width=18)
        self.pre_cb.set("自定义")
        self.pre_cb.pack(side="left", padx=(4, 0))
        self.pre_cb.bind("<<ComboboxSelected>>", self._on_pre)

        # 下行：自定义输入 + 提交
        r2 = tk.Frame(c2, bg=C_CARD); r2.pack(fill="x")
        tk.Label(r2, text="自定义文本：", font=("Microsoft YaHei", 10),
                 fg=C_SUBTEXT, bg=C_CARD).pack(side="left")

        self.msg_entry = tk.Entry(r2, font=("Microsoft YaHei", 11),
                                   relief="solid", borderwidth=1,
                                   highlightbackground=C_BORDER, highlightthickness=1)
        self.msg_entry.pack(side="left", fill="x", expand=True, padx=(4, 8))
        self.msg_entry.insert(0, self.cfg.get("custom_message", "可能有新消息！"))
        self.msg_entry.bind("<Return>", lambda ev: self._submit_msg())

        tk.Button(r2, text="提交", font=("Microsoft YaHei", 10),
                  fg="white", bg=C_ACCENT,
                  activebackground=C_ACCENT, activeforeground="white",
                  relief="flat", padx=14, pady=4, borderwidth=0,
                  command=self._submit_msg, cursor="hand2",
                  ).pack(side="right")

        r3 = tk.Frame(c2, bg=C_CARD); r3.pack(fill="x", pady=(4, 0))
        tk.Label(r3, text=f"最多 {MAX_LEN} 个字，超出自动截断",
                 font=("Microsoft YaHei", 8), fg=C_SUBTEXT, bg=C_CARD,
                 ).pack(anchor="w")

        cur = self.cfg.get("custom_message", "可能有新消息！")
        if cur in PRESET_MSGS:
            self.pre_cb.set(cur)
        else:
            self.pre_cb.set("自定义")

    def _on_pre(self, ev):
        sel = self.pre_cb.get()
        if sel in ("自定义", "预设...", "(自定义输入...)"):
            return
        self.msg_entry.delete(0, "end")
        self.msg_entry.insert(0, sel)
        self._submit_msg()

    def _submit_msg(self):
        text = self.msg_entry.get().strip()
        if len(text) > 22:
            text = text[:22]
            self.msg_entry.delete(0, "end")
            self.msg_entry.insert(0, text)
        if text:
            self.cfg["custom_message"] = text
            save(self.cfg)
            if text in PRESET_MSGS:
                self.pre_cb.set(text)
            else:
                self.pre_cb.set("自定义")

    # ==================== 免打扰页 ====================
    def _page_免打扰(self, p):
        self._title(p, "免打扰")
        card = self._card(p, (16, 12))
        self._toggle_row(card, "启用免打扰",
                         "开启后，指定时段内不弹出消息通知",
                         "dnd_enabled", False)
        tk.Frame(card, bg=C_DIVIDER, height=1).pack(fill="x", pady=8)

        # 时间范围
        time_row = tk.Frame(card, bg=C_CARD)
        time_row.pack(fill="x", pady=4)
        tk.Label(time_row, text="免打扰时段", font=("Microsoft YaHei", 11, "bold"),
                 fg=C_TEXT, bg=C_CARD).pack(side="left")
        start_val = self.cfg.get("dnd_start", "22:00")
        end_val = self.cfg.get("dnd_end", "08:00")
        sh, sm = start_val.split(":")
        eh, em = end_val.split(":")

        tk.Label(time_row, text="  从", font=("Microsoft YaHei", 10),
                 fg=C_SUBTEXT, bg=C_CARD).pack(side="left")
        self.dnd_sh = ttk.Combobox(time_row, values=[f"{h:02d}:00" for h in range(24)],
                                   state="readonly", font=("Microsoft YaHei", 10), width=6)
        self.dnd_sh.set(start_val)
        self.dnd_sh.pack(side="left", padx=2)
        self.dnd_sh.bind("<<ComboboxSelected>>", lambda e: self._dnd_changed())

        tk.Label(time_row, text="到", font=("Microsoft YaHei", 10),
                 fg=C_SUBTEXT, bg=C_CARD).pack(side="left")
        self.dnd_eh = ttk.Combobox(time_row, values=[f"{h:02d}:00" for h in range(24)],
                                   state="readonly", font=("Microsoft YaHei", 10), width=6)
        self.dnd_eh.set(end_val)
        self.dnd_eh.pack(side="left", padx=2)
        self.dnd_eh.bind("<<ComboboxSelected>>", lambda e: self._dnd_changed())

        # 重复日期
        tk.Label(card, text="重复", font=("Microsoft YaHei", 11, "bold"),
                 fg=C_TEXT, bg=C_CARD).pack(anchor="w", pady=(14, 4))
        day_names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        dnd_days = self.cfg.get("dnd_days", list(range(7)))
        day_row = tk.Frame(card, bg=C_CARD)
        day_row.pack(fill="x")
        self._day_vars = []
        for i, dn in enumerate(day_names):
            v = tk.IntVar(value=1 if i in dnd_days else 0)
            self._day_vars.append(v)
            cb = tk.Checkbutton(day_row, text=dn, variable=v,
                                font=("Microsoft YaHei", 10),
                                bg=C_CARD, fg=C_TEXT, selectcolor=C_CARD,
                                activebackground=C_CARD,
                                command=self._dnd_changed)
            cb.pack(side="left", padx=(0, 10))

        # 说明
        tk.Label(card, text="免打扰时段内新消息仍会被检测，但不会弹窗提醒。",
                 font=("Microsoft YaHei", 9), fg=C_SUBTEXT, bg=C_CARD,
                 ).pack(anchor="w", pady=(8, 0))

    def _dnd_changed(self):
        self.cfg["dnd_start"] = self.dnd_sh.get()
        self.cfg["dnd_end"] = self.dnd_eh.get()
        self.cfg["dnd_days"] = [i for i, v in enumerate(self._day_vars) if v.get() == 1]
        self._save_cfg()

    # ==================== 统计页 ====================
    def _page_统计(self, p):
        self._title(p, "使用统计")
        card = self._card(p, (16, 12))

        # 时间筛选按钮
        filter_row = tk.Frame(card, bg=C_CARD); filter_row.pack(anchor="w", pady=(0, 8))
        self._stat_filter = tk.StringVar(value="本周")
        self._stat_filter_btns = {}
        for label, value in [("今天","今天"), ("本周","本周"), ("本月","本月"), ("总计","总计")]:
            is_sel = (label == "本周")
            btn = tk.Button(filter_row, text=label, font=("Microsoft YaHei", 9),
                            relief="solid", padx=14, pady=4, borderwidth=1, cursor="hand2",
                            fg="white" if is_sel else C_TEXT,
                            bg=C_ACCENT if is_sel else C_CARD,
                            highlightbackground=C_BORDER)
            btn.pack(side="left", padx=(0, 4))
            btn.configure(command=lambda v=value: self._on_stat_filter(v))
            self._stat_filter_btns[value] = btn

        # 月份/年份切换（本月和总计时显示）
        self._stat_nav = tk.Frame(card, bg=C_CARD)

        self._stat_today = tk.Label(card, font=("Microsoft YaHei", 14, "bold"),
                                     fg=C_TEXT, bg=C_CARD)
        self._stat_today.pack(anchor="w", pady=(0, 4))
        self._stat_top = tk.Label(card, font=("Microsoft YaHei", 11),
                                   fg=C_ACCENT, bg=C_CARD)

        self._stat_chart_title = tk.Label(card, text="本周趋势",
                 font=("Microsoft YaHei", 11, "bold"),
                 fg=C_TEXT, bg=C_CARD)
        self._stat_chart_title.pack(anchor="w", pady=(8, 4))
        self._stats_canvas = tk.Canvas(card, bg=C_CARD, highlightthickness=0, height=240)
        self._stats_canvas.pack(fill="x", pady=(0, 8))

        self._stat_apps_title = tk.Label(card, text="各应用分布",
                 font=("Microsoft YaHei", 11, "bold"),
                 fg=C_TEXT, bg=C_CARD)
        self._stat_apps_title.pack(anchor="w", pady=(4, 4))
        self._stat_apps = tk.Frame(card, bg=C_CARD)
        self._stat_apps.pack(fill="x")
        self._stat_empty = tk.Label(card,
            text="暂无数据，收到消息后自动开始记录。",
            font=("Microsoft YaHei", 10), fg=C_SUBTEXT, bg=C_CARD)

    def _on_stat_filter(self, value):
        self._stat_filter.set(value)
        for v, btn in self._stat_filter_btns.items():
            if v == value:
                btn.configure(fg="white", bg=C_ACCENT, highlightbackground=C_ACCENT)
            else:
                btn.configure(fg=C_TEXT, bg=C_CARD, highlightbackground=C_BORDER)
        # 显示导航（本月和总计）
        for w in self._stat_nav.winfo_children(): w.destroy()
        if value in ("本月", "总计"):
            self._build_date_nav(value)
            self._stat_nav.pack(anchor="w", pady=(0, 8))
        else:
            self._stat_nav.pack_forget()
        self._refresh_stats()

    def _build_date_nav(self, mode):
        """构建月份/年份切换导航"""
        try:
            with open(STATS_FILE, "r", encoding="utf-8") as f:
                events = json.load(f)
        except Exception: events = []
        from datetime import datetime
        months = sorted(set(e["time"][:7] for e in events))
        if not months: return
        if not hasattr(self, '_stat_nav_idx'):
            self._stat_nav_idx = len(months) - 1  # 默认最新月
        idx = max(0, min(self._stat_nav_idx, len(months) - 1))
        txt = months[idx]
        self._stat_nav_val = tk.Label(self._stat_nav, text=txt, font=("Microsoft YaHei", 10, "bold"),
                                       fg=C_TEXT, bg=C_CARD, width=8)
        self._stat_nav_val.pack(side="left")
        def prev():
            if self._stat_nav_idx > 0: self._stat_nav_idx -= 1; self._refresh_stats()
        def next():
            if self._stat_nav_idx < len(months) - 1: self._stat_nav_idx += 1; self._refresh_stats()
        tk.Button(self._stat_nav, text="◀", font=("Microsoft YaHei", 9), relief="flat",
                  fg=C_ACCENT, bg=C_CARD, cursor="hand2", command=prev).pack(side="left", padx=2)
        tk.Button(self._stat_nav, text="▶", font=("Microsoft YaHei", 9), relief="flat",
                  fg=C_ACCENT, bg=C_CARD, cursor="hand2", command=next).pack(side="left")

    def _refresh_stats(self):
        try:
            with open(STATS_FILE, "r", encoding="utf-8") as f:
                events = json.load(f)
        except Exception:
            events = []

        from datetime import datetime, timedelta
        now = datetime.now(); today_str = now.strftime("%Y-%m-%d")
        mode = self._stat_filter.get()

        # 时间筛选
        if mode == "今天":
            filtered = [e for e in events if e["time"][:10] == today_str]
            self._stat_chart_title.configure(text="今日时段分布")
            self._draw_hourly_chart(filtered)
        elif mode == "本周":
            week_start = now - timedelta(days=now.weekday())
            filtered = [e for e in events if e["time"][:10] >= week_start.strftime("%Y-%m-%d")]
            self._stat_chart_title.configure(text="本周趋势")
            self._draw_weekly_chart(events)
        elif mode == "本月":
            try:
                with open(STATS_FILE, "r", encoding="utf-8") as f:
                    all_events = json.load(f)
            except Exception: all_events = []
            months = sorted(set(e["time"][:7] for e in all_events))
            if months:
                idx = getattr(self, '_stat_nav_idx', len(months)-1)
                idx = max(0, min(idx, len(months)-1))
                target = months[idx]
                self._stat_nav_val.configure(text=target)
                filtered = [e for e in events if e["time"][:7] == target]
                self._stat_chart_title.configure(text=f"{target} 趋势")
                self._draw_monthly_chart(filtered, target)
            else:
                filtered = [e for e in events if e["time"][:7] == now.strftime("%Y-%m")]
                self._stat_chart_title.configure(text="本月趋势")
                self._draw_monthly_chart(filtered, now.strftime("%Y-%m"))
        else:  # 总计
            filtered = events
            self._stat_chart_title.configure(text="历史趋势（按月）")
            self._draw_total_chart(events)

        # 摘要
        count = len(filtered) if mode != "本周" else len(filtered)
        app_counts = {}
        for e in (filtered if mode != "本周" else [e for e in events if e["time"][:10] >= (now - timedelta(days=now.weekday())).strftime("%Y-%m-%d")]):
            app_counts[e["app"]] = app_counts.get(e["app"], 0) + 1
        total_count = sum(app_counts.values())
        range_label = {"今天":"今日","本周":"本周","本月":"本月","总计":"历史"}  [mode]
        self._stat_today.configure(text=f"{range_label}弹窗：{total_count} 次")
        if app_counts:
            top_app = max(app_counts, key=app_counts.get)
            self._stat_top.configure(text=f"最活跃：{top_app}（{app_counts[top_app]}次）")
            self._stat_top.pack(anchor="w", pady=(0, 4))
        else:
            self._stat_top.pack_forget()

        # 分布
        for w in self._stat_apps.winfo_children(): w.destroy()
        self._stat_empty.pack_forget()
        if app_counts:
            self._stat_apps_title.configure(text=f"{range_label}各应用分布")
            max_cnt = max(app_counts.values()) if app_counts else 1
            for app, cnt in sorted(app_counts.items(), key=lambda x: -x[1]):
                row = tk.Frame(self._stat_apps, bg=C_CARD); row.pack(fill="x", pady=1)
                tk.Label(row, text=app, font=("Microsoft YaHei", 10),
                         fg=C_TEXT, bg=C_CARD, width=8, anchor="w").pack(side="left")
                rgb = self._chart_colors(app)
                bar_color = f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"
                bar_w = int(cnt / max_cnt * 200) + 20  # 相对比例
                bar = tk.Frame(row, bg=bar_color, height=14, width=bar_w)
                bar.pack(side="left", padx=(4, 4))
                bar.pack_propagate(False)
                tk.Label(row, text=f"{cnt}次", font=("Microsoft YaHei", 10),
                         fg=C_SUBTEXT, bg=C_CARD).pack(side="left")
        else:
            self._stat_empty.pack(anchor="w", pady=(8, 0))

    def _draw_weekly_chart(self, events):
        """绘制本周堆叠柱状图——每天一个柱，颜色段代表不同app"""
        from datetime import datetime, timedelta
        today = datetime.now()
        week_start = today - timedelta(days=today.weekday())
        day_labels = ["一", "二", "三", "四", "五", "六", "日"]

        app_colors = {
            "微信": (7, 193, 96), "企业微信": (22, 119, 255),
            "钉钉": (0, 137, 255), "QQ": (18, 183, 245),
            "飞书": (51, 112, 255),
        }
        fallback = [(99, 99, 102), (255, 149, 0), (255, 45, 85),
                    (175, 82, 222), (52, 199, 89), (0, 199, 190)]

        daily = []  # [{app: count}]
        all_apps = set()
        for i in range(7):
            ds = (week_start + timedelta(days=i)).strftime("%Y-%m-%d")
            de = [e for e in events if e["time"][:10] == ds]
            ac = {}
            for e in de:
                a = e["app"]; ac[a] = ac.get(a, 0) + 1; all_apps.add(a)
            daily.append(ac)

        max_c = max((sum(ac.values()) for ac in daily), default=1) or 1
        w, h = 560, 188
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        bar_w, gap = 54, 24
        base_y, chart_h = h - 16, 110

        fn = self._chart_font(11)

        pal = {}; ci = 0
        for a in sorted(all_apps):
            pal[a] = app_colors.get(a, fallback[ci % len(fallback)]); ci += 1

        for i, ac in enumerate(daily):
            total = sum(ac.values())
            x = 10 + i * (bar_w + gap)
            cy = base_y
            for a, cnt in sorted(ac.items(), key=lambda x: x[1]):
                sh = int(cnt / max_c * chart_h)
                if sh > 0:
                    draw.rounded_rectangle([x, cy - sh, x + bar_w, cy],
                                           radius=4, fill=pal[a]); cy -= sh
            tb = draw.textbbox((0, 0), day_labels[i], font=fn)
            draw.text((x + bar_w // 2 - (tb[2] - tb[0]) // 2, base_y + 4),
                      day_labels[i], fill=(120, 120, 120, 255), font=fn)
            if total:
                cs = str(total)
                tb2 = draw.textbbox((0, 0), cs, font=fn)
                draw.text((x + bar_w // 2 - (tb2[2] - tb2[0]) // 2, cy - 16),
                          cs, fill=(100, 100, 100, 255), font=fn)

        # 图例
        lx = 10
        for a, c in pal.items():
            draw.rectangle([lx, 4, lx + 10, 12], fill=c)
            draw.text((lx + 12, 2), a, fill=(100, 100, 100, 255), font=fn)
            lx += 64

        chart = img
        self._chart_img = ImageTk.PhotoImage(chart, master=self.win)
        self._stats_canvas.delete("all")
        self._stats_canvas.create_image(0, 0, anchor="nw", image=self._chart_img)

    def _chart_colors(self, app):
        c = {"微信": (7,193,96),"企业微信":(22,119,255),"钉钉":(0,137,255),"QQ":(18,183,245),"飞书":(51,112,255)}
        return c.get(app, (99,99,102))

    def _chart_font(self, sz):
        return win_utils.load_windows_font(sz)

    def _draw_hourly_chart(self, events):
        """今天：24小时柱状图"""
        from datetime import datetime
        hours = [0]*24; app_hours = {}
        for e in events:
            h = datetime.fromisoformat(e["time"]).hour
            hours[h] += 1
            app_hours.setdefault(e["app"], [0]*24)[h] += 1
        max_v = max(hours) if max(hours) > 0 else 1
        w, h = 560, 180; S = 1
        img = Image.new("RGBA", (w, h), (0,0,0,0))
        draw = ImageDraw.Draw(img)
        fn = self._chart_font(7)
        bar_w, gap = 16, 6
        base_y, ch = h - 16, 120
        for i in range(24):
            total = hours[i]; cy = base_y
            x = 8 + i * (bar_w + gap)
            if total > 0:
                bar_h = int(total / max_v * ch)
                apps = sorted(app_hours.items(), key=lambda x: x[1][i])
                for app, counts in apps:
                    cnt = counts[i]
                    if cnt > 0:
                        seg = int(cnt / max_v * ch)
                        draw.rounded_rectangle([x, cy - seg, x + bar_w, cy], radius=2, fill=self._chart_colors(app))
                        cy -= seg
            tb = draw.textbbox((0,0), str(i), font=fn)
            draw.text((x + bar_w//2 - (tb[2]-tb[0])//2, base_y + 4), str(i), fill=(120,120,120,255), font=fn)
        chart = img
        self._chart_img = ImageTk.PhotoImage(chart, master=self.win)
        self._stats_canvas.delete("all")
        self._stats_canvas.create_image(0, 0, anchor="nw", image=self._chart_img)

    def _draw_monthly_chart(self, events, target_ym):
        """本月：每日折线/柱状图"""
        from datetime import datetime, timedelta
        y, m = int(target_ym[:4]), int(target_ym[5:7])
        days_in_month = 28
        for d in [31,30,29]:
            try: datetime(y,m,d); days_in_month = d; break
            except: pass
        counts = [0]*days_in_month; app_daily = {}
        from datetime import datetime as dt
        for e in events:
            day = dt.fromisoformat(e["time"]).day - 1
            if 0 <= day < days_in_month:
                counts[day] += 1
                app_daily.setdefault(e["app"], [0]*days_in_month)[day] += 1
        max_v = max(counts) if max(counts) > 0 else 1
        w, h = 560, 160; S = 1
        img = Image.new("RGBA", (w, h), (0,0,0,0))
        draw = ImageDraw.Draw(img); fn = self._chart_font(6)
        bar_w, gap = 10, 7
        base_y, ch = h - 14, 100
        for i in range(days_in_month):
            total = counts[i]; cy = base_y
            x = 10 + i * (bar_w + gap)
            if total > 0:
                bar_h = int(total / max_v * ch)
                apps = sorted(app_daily.items(), key=lambda x: x[1][i])
                for app, c in apps:
                    if c[i] > 0:
                        seg = int(c[i] / max_v * ch)
                        draw.rounded_rectangle([x, cy - seg, x + bar_w, cy], radius=1, fill=self._chart_colors(app))
                        cy -= seg
            tb = draw.textbbox((0,0), str(i+1), font=fn)
            draw.text((x + bar_w//2 - (tb[2]-tb[0])//2, base_y + 4), str(i+1), fill=(120,120,120,255), font=fn)
        chart = img
        self._chart_img = ImageTk.PhotoImage(chart, master=self.win)
        self._stats_canvas.delete("all")
        self._stats_canvas.create_image(0, 0, anchor="nw", image=self._chart_img)

    def _draw_total_chart(self, events):
        """总计：按月柱状图"""
        from datetime import datetime
        monthly = {}
        for e in events:
            ym = e["time"][:7]
            monthly[ym] = monthly.get(ym, 0) + 1
        if not monthly: return
        # 补全最早到最晚之间的所有月份
        from datetime import datetime
        min_ym = min(monthly.keys()); max_ym = max(monthly.keys())
        y0, m0 = int(min_ym[:4]), int(min_ym[5:7])
        yn, mn = int(max_ym[:4]), int(max_ym[5:7])
        all_months = []
        cy, cm = y0, m0
        while (cy, cm) <= (yn, mn):
            all_months.append(f"{cy}-{cm:02d}")
            cm += 1
            if cm > 12: cm = 1; cy += 1
        counts = [monthly.get(m, 0) for m in all_months]
        months = all_months
        max_v = max(counts) if max(counts) > 0 else 1
        w, h = 560, 160; S = 1
        img = Image.new("RGBA", (w, h), (0,0,0,0))
        draw = ImageDraw.Draw(img); fn = self._chart_font(9)
        bar_w, gap = 26, 20
        base_y, ch = h - 16, 100
        for i, (ym, cnt) in enumerate(zip(months, counts)):
            bar_h = int(cnt / max_v * ch)
            x = 10 + i * (bar_w + gap)
            draw.rounded_rectangle([x, base_y - bar_h, x + bar_w, base_y], radius=3, fill=(0,120,212,255))
            lbl = ym[2:].replace("-",".")
            tb = draw.textbbox((0,0), lbl, font=fn)
            draw.text((x + bar_w//2 - (tb[2]-tb[0])//2, base_y + 4), lbl, fill=(120,120,120,255), font=fn)
            if cnt > 0:
                cs = str(cnt)
                tb2 = draw.textbbox((0,0), cs, font=fn)
                draw.text((x + bar_w//2 - (tb2[2]-tb2[0])//2, base_y - bar_h - 14), cs, fill=(100,100,100,255), font=fn)
        chart = img
        self._chart_img = ImageTk.PhotoImage(chart, master=self.win)
        self._stats_canvas.delete("all")
        self._stats_canvas.create_image(0, 0, anchor="nw", image=self._chart_img)

    def _page_帮助(self, p):
        self._title(p, "使用说明")

        # Canvas + 滚动条（支持折叠块）
        self._help_canvas = canvas = tk.Canvas(p, bg=C_BG, highlightthickness=0)
        scrollbar = tk.Scrollbar(p, orient="vertical", command=canvas.yview)
        self._help_content = tk.Frame(canvas, bg=C_BG)
        self._help_labels = []  # 所有需要动态换行的 Label

        def _on_content_configure(e):
            canvas.configure(scrollregion=canvas.bbox("all"))
            # 计算可用宽度：canvas 实际宽度 - 卡片内边距
            cw = canvas.winfo_width() - 36  # card padx 18*2
            if cw > 100:
                for lbl in self._help_labels:
                    try:
                        lbl.configure(wraplength=cw)
                    except Exception:
                        pass

        self._help_content.bind("<Configure>", _on_content_configure)
        canvas.create_window((0, 0), window=self._help_content, anchor="nw", tags="inner")
        canvas.bind("<Configure>", lambda e: canvas.itemconfig("inner", width=e.width))
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side="left", fill="both", expand=True, padx=(28, 0), pady=(16, 16))
        scrollbar.pack(side="right", fill="y", padx=(0, 28), pady=(16, 16))

        def _on_mousewheel(e):
            canvas.yview_scroll(-1 * (e.delta // 120), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)

        # ---- 简介 ----
        self._help_section(p, "简介",
            "Knock 实时监测微信、QQ、企业微信、钉钉、飞书等聊天软件的新消息"
            "提示音，在桌面自定义位置（默认右下角）弹出横幅通知，确保你不会错过"
            "重要消息——即使软件在后台或最小化。")

        # ---- 工作原理 ----
        self._help_section(p, "工作原理",
            "程序通过 Windows 音量混音器读取每个应用的音频状态。当某个软件发出"
            "提示音，且其窗口不在前台时，弹出通知。无需扬声器或耳机——"
            "Windows 内部即处理音频数据。")

        # ---- 如何添加软件 ----
        self._help_section(p, "如何添加软件",
            "• 拖拽桌面快捷方式到监控列表\n"
            "• 点击「浏览添加」选择 .lnk 或 .exe 文件\n"
            "• 程序自动解析快捷方式，提取进程名用于监控")

        # ---- 图标 ----
        self._help_section(p, "图标",
            "目前预置了微信、QQ、企业微信、钉钉、飞书五款主流软件的图标，添加时"
            "自动匹配。其他软件暂用彩色圆形+首字方案，后续会更新补充。\n\n"
            "也支持自定义：在程序的 default_icons 文件夹中放入 PNG 图标"
            "（推荐 256×256，圆形透明底），命名与软件名一致即可。")

        # ---- 常见问题（折叠） ----
        self._help_section(p, "常见问题", "", collapsible=[
            ("收不到弹窗？",
             "确认该软件正在运行且通知声音已开启。检查是否已添加到监控列表。"
             "正在前台使用的软件不会弹窗。"),
            ("没有图标？",
             "目前只预置了五款主流软件图标，其他软件暂时显示彩色圆形+首字。"),
            ("拖拽添加没反应？",
             "部分电脑环境可能导致拖拽不生效，改用「浏览添加」按钮即可。"),
            ("怎么改位置和样式？",
             "弹窗页选四角位置、停留时长；个性化页切明暗主题、圆角、提示语。"),
        ])

        # ---- 系统要求 ----
        self._help_section(p, "系统要求", "Windows 10 / 11")

        # ---- 更新日志 ----
        log_card = tk.Frame(self._help_content, bg=C_CARD,
                            highlightbackground=C_BORDER, highlightthickness=1)
        log_card.pack(fill="x", padx=0, pady=(0, 10))
        log_h = tk.Frame(log_card, bg=C_CARD)
        log_h.pack(fill="x")
        tk.Label(log_h, text="更新日志", font=("Microsoft YaHei", 11, "bold"),
                 fg=C_TEXT, bg=C_CARD, anchor="w", padx=18, pady=14
                 ).pack(anchor="w")
        log_body = tk.Frame(log_card, bg=C_CARD)
        log_body.pack(fill="x")
        changelog = [
            ("v1.4.7",
             "• 全新通知弹窗视觉：加入更自然的柔和阴影与圆角层次。\n"
             "• 优化弹窗动画：滑入、停留、淡出衔接更顺滑。\n"
             "• 优化多消息通知：多条通知以阴影卡片方式自然堆叠。\n"
             "• 优化微信唤起：微信隐藏到系统托盘时，点击通知可更稳定地恢复窗口。"),
            ("v1.4 (2026-06-17)",
             "• 反馈系统上线：帮助页直接提交反馈，自动附带设备信息\n"
             "• 反馈对话面板：可在应用内与开发者双向对话，实时同步\n"
             "• 反馈状态跟踪：待回复→进行中→已完结，完结后自动弹窗通知\n"
             "• 隐私保护：设备信息仅用于问题定位，不分享不出售\n"
             "• 使用统计升级：今天/本周/本月/总计四视图，按小时/天/月分析"),
            ("v1.3 (2026-06-17)",
             "• 检查更新：侧栏按钮手动检查，启动自动检测，有新版弹窗提示\n"
             "• 自动更新：一键下载安装，进度条百分比，完成后自动重启\n"
             "• 开机自启开关（默认开），启动时静默托盘不闪窗\n"
             "• 新应用图标\n"
             "• 安装包覆盖安装自动关闭旧版本，卸载可选删除用户数据"),
            ("v1.2 (2026-06-16)",
             "• 点击弹窗打开对应聊天窗口（支持托盘恢复）\n"
             "• 免打扰模式：时段 + 日期设置，时段内不弹窗\n"
             "• 使用统计：堆叠柱状周趋势图 + 今日各应用分布\n"
             "• 支持面板自由缩放\n"
             "• 帮助页：可折叠常见问题 + 反馈邮箱（可选中复制）"),
            ("v1.1 (2026-06-15)",
             "• 首版发布，支持 Win10/Win11\n"
             "• 五款主流 IM 软件音频检测\n"
             "• 弹窗同步淡出消失，旧弹窗半透明层级分明\n"
             "• Light/Dark 双模式，Inno Setup 安装包"),
        ]
        for ver, desc in changelog:
            lbl = tk.Label(log_body, text=ver, font=("Microsoft YaHei", 10, "bold"),
                           fg=C_ACCENT, bg=C_CARD, anchor="w", padx=18, pady=8)
            lbl.pack(anchor="w")
            self._help_labels.append(lbl)
            lbl2 = tk.Label(log_body, text=desc, font=("Microsoft YaHei", 9),
                            fg=C_SUBTEXT, bg=C_CARD, anchor="w", justify="left",
                            padx=18, pady=0)
            lbl2.pack(anchor="w")
            self._help_labels.append(lbl2)

        # ---- 支持与诊断：保留本地诊断能力，不再提供内置反馈服务 ----
        support_card = tk.Frame(self._help_content, bg=C_CARD,
                                highlightbackground=C_BORDER, highlightthickness=1)
        support_card.pack(fill="x", padx=0, pady=(0, 10))
        tk.Label(support_card, text="支持与诊断", font=("Microsoft YaHei", 11, "bold"),
                 fg=C_TEXT, bg=C_CARD, anchor="w", padx=18, pady=14).pack(anchor="w")
        tk.Label(support_card,
                 text="遇到问题时，可打开官网获取帮助，或复制诊断信息、查看本地日志。",
                 font=("Microsoft YaHei", 9), fg=C_SUBTEXT, bg=C_CARD,
                 justify="left", anchor="w", padx=18).pack(anchor="w", fill="x")
        btn_row = tk.Frame(support_card, bg=C_CARD)
        btn_row.pack(fill="x", padx=18, pady=(12, 14))
        tk.Button(btn_row, text="打开官网", font=("Microsoft YaHei", 10),
                  fg="white", bg=C_ACCENT, activebackground=C_ACCENT,
                  relief="flat", padx=14, pady=6, borderwidth=0,
                  command=self._open_public_download_page, cursor="hand2").pack(side="left")
        tk.Button(btn_row, text="复制诊断信息", font=("Microsoft YaHei", 10),
                  fg=C_TEXT, bg="#F8F8F8", activebackground=C_HOVER,
                  relief="flat", padx=14, pady=6, borderwidth=0,
                  command=self._copy_diagnostic_info, cursor="hand2").pack(side="left", padx=(8, 0))
        tk.Button(btn_row, text="打开日志目录", font=("Microsoft YaHei", 10),
                  fg=C_TEXT, bg="#F8F8F8", activebackground=C_HOVER,
                  relief="flat", padx=14, pady=6, borderwidth=0,
                  command=self._open_data_dir, cursor="hand2").pack(side="left", padx=(8, 0))

    def _help_section(self, parent, title, body, collapsible=None):
        """添加帮助段落：普通文本块 或 可折叠 FAQ"""
        card = tk.Frame(self._help_content, bg=C_CARD,
                        highlightbackground=C_BORDER, highlightthickness=1)
        card.pack(fill="x", padx=0, pady=(0, 10))

        header = tk.Frame(card, bg=C_CARD, cursor="arrow")
        header.pack(fill="x")

        if collapsible is not None:
            # 可折叠：先放标题，再放折叠区
            tk.Label(header, text=title, font=("Microsoft YaHei", 11, "bold"),
                     fg=C_TEXT, bg=C_CARD, anchor="w", padx=18, pady=14
                     ).pack(anchor="w")

            for q, a in collapsible:
                self._faq_item(card, q, a)
        else:
            # 普通段落
            tk.Label(header, text=title, font=("Microsoft YaHei", 11, "bold"),
                     fg=C_TEXT, bg=C_CARD, anchor="w", padx=18, pady=14
                     ).pack(anchor="w")
            body_frame = tk.Frame(card, bg=C_CARD)
            body_frame.pack(fill="x")
            lbl = tk.Label(body_frame, text=body, font=("Microsoft YaHei", 10),
                           fg=C_SUBTEXT, bg=C_CARD, anchor="w", justify="left",
                           padx=18, pady=14)
            lbl.pack(anchor="w")
            self._help_labels.append(lbl)

    def _faq_item(self, parent, question, answer):
        """单个 FAQ 折叠项"""
        q_frame = tk.Frame(parent, bg=C_CARD, cursor="hand2")
        q_frame.pack(fill="x")

        # 展开/折叠状态
        state = {"open": False}
        arrow = tk.Label(q_frame, text="+ ", font=("Microsoft YaHei", 11, "bold"),
                         fg=C_ACCENT, bg=C_CARD, padx=18, pady=2)
        arrow.pack(side="left", anchor="n")

        q_label = tk.Label(q_frame, text=question, font=("Microsoft YaHei", 10),
                           fg=C_TEXT, bg=C_CARD, anchor="w", pady=2)
        q_label.pack(side="left")

        a_frame = tk.Frame(parent, bg=C_CARD)

        def toggle():
            if state["open"]:
                a_frame.pack_forget()
                arrow.configure(text="+ ")
                state["open"] = False
            else:
                a_frame.pack(fill="x", after=q_frame)
                arrow.configure(text="− ")
                state["open"] = True

        q_frame.bind("<Button-1>", lambda e: toggle())
        q_label.bind("<Button-1>", lambda e: toggle())
        arrow.bind("<Button-1>", lambda e: toggle())

        a_lbl = tk.Label(a_frame, text=answer, font=("Microsoft YaHei", 10),
                          fg=C_SUBTEXT, bg=C_CARD, anchor="w", justify="left",
                          padx=42, pady=10)
        a_lbl.pack(anchor="w")
        self._help_labels.append(a_lbl)

    # ==================== 通用工具 ====================
    def _title(self, p, text):
        f = tk.Frame(p, bg=C_BG, height=40); f.pack(fill="x", padx=28, pady=(16, 0))
        f.pack_propagate(False)
        tk.Label(f, text=text, font=("Microsoft YaHei", 16, "bold"),
                 fg=C_TEXT, bg=C_BG, anchor="w").pack(fill="both")

    def _card(self, p, pady):
        c = tk.Frame(p, bg=C_CARD, highlightbackground=C_BORDER, highlightthickness=1,
                     padx=28, pady=20)
        c.pack(fill="x", padx=28, pady=pady); return c

    def _setting_changed(self):
        """任何设置变更时自动保存到文件"""
        self._save_cfg()

    def _save_cfg(self):
        if hasattr(self, 'pos_cb'): self.cfg["position"] = self.pos_cb.get()
        if hasattr(self, 'dur_val'): self.cfg["duration"] = self.dur_val
        for attr, key in [("snd_sw","sound_enabled"), ("pin_sw","pin_until_click"),
                           ("cnr_sw","banner_rounded"), ("dnd_sw","dnd_enabled"),
                           ("auto_sw","auto_start")]:
            if hasattr(self, attr): self.cfg[key] = getattr(self, attr).get()
        if hasattr(self, 'style_cb'): self.cfg["banner_style"] = self.style_cb.get()
        if hasattr(self, 'msg_entry'): self.cfg["custom_message"] = self.msg_entry.get()
        if hasattr(self, 'auto_sw'): self._sync_auto_start()
        save(self.cfg)

    # ==================== 监控线程 ====================





    # ==================== 托盘 ====================
    def _setup_tray(self):
        # 托盘图标：优先用 app.ico，找不到就自绘
        ico = os.path.join(_BASE, "app.ico")
        if not os.path.exists(ico):
            ico = os.path.join(_BASE, "assets", "app.ico")
        if os.path.exists(ico):
            img = Image.open(ico)
        else:
            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            d.rounded_rectangle([4, 4, 60, 60], radius=14, fill=C_ACCENT)
            d.rectangle([26, 16, 38, 38], fill="white")
            d.ellipse([24, 36, 40, 44], fill="white"); d.ellipse([28, 42, 36, 48], fill="white")
        menu = pystray.Menu(
            pystray.MenuItem("显示窗口", self._show_win, default=True),
            pystray.MenuItem("退出", self._quit_app))
        self.tray = pystray.Icon("Knock", img, "Knock", menu)
        threading.Thread(target=self.tray.run, daemon=True).start()

    def _find_winui_exe(self):
        env_exe = os.environ.get("KNOCK_WINUI_EXE") or os.environ.get("MSGNOTIFIER_WINUI_EXE")
        if env_exe and os.path.exists(env_exe):
            return os.path.abspath(env_exe)
        built = os.path.join(_BASE, "ui_winui", "Knock.UI", "bin", "x64", "Debug", "net10.0-windows10.0.26100.0", "Knock.UI.exe")
        if os.path.exists(built):
            return os.path.abspath(built)
        return None

    def _activate_winui_window(self, pid):
        import win32gui, win32process
        found = False
        def enum_cb(hwnd, _):
            nonlocal found
            if not win32gui.IsWindow(hwnd):
                return True
            try:
                _, w_pid = win32process.GetWindowThreadProcessId(hwnd)
                if w_pid == pid:
                    cls = win32gui.GetClassName(hwnd)
                    if "WinUI" in cls or "DesktopChildSiteBridge" in cls or cls == "WinUIDesktopWin32WindowClass":
                        if win32gui.IsIconic(hwnd):
                            win32gui.ShowWindow(hwnd, 9)  # SW_RESTORE
                        else:
                            win32gui.ShowWindow(hwnd, 5)  # SW_SHOW
                        win32gui.SetForegroundWindow(hwnd)
                        found = True
                        return False
            except Exception:
                pass
            return True

        try:
            win32gui.EnumWindows(enum_cb, None)
        except Exception:
            pass
        return found

    def _launch_winui(self):
        if not self._ui_bridge:
            return
        if self._ui_proc and self._ui_proc.poll() is None:
            if self._activate_winui_window(self._ui_proc.pid):
                return

        exe_path = self._find_winui_exe()
        if not exe_path:
            self._app_log.record("winui_exe_not_found")
            return

        child_env = os.environ.copy()
        child_env["KNOCK_UI_API"] = self._ui_bridge.url
        child_env["KNOCK_UI_TOKEN"] = self._ui_bridge.token
        try:
            import subprocess
            self._ui_proc = subprocess.Popen([exe_path], env=child_env)
        except Exception as e:
            self._app_log.record("winui_launch_failed", error=str(e))

    def _show_win(self):
        if self._ui_next_mode:
            self.win.after(0, self._launch_winui)
            return
        self.win.after(0, self.win.deiconify)
        self.win.after(0, self.win.lift)

    def _quit_app(self):
        try:
            self._app_log.record("app_exiting", version=APP_VERSION)
        except Exception:
            pass
        self._quit = True; self.monitoring = False; self._save_cfg()
        if self._ui_proc and self._ui_proc.poll() is None:
            try:
                self._ui_proc.terminate()
            except Exception:
                pass
        if self._ui_bridge:
            try:
                self._ui_bridge.stop()
            except Exception:
                pass
        if self.tray: self.tray.stop()
        self.win.destroy()

    def run(self):
        def on_close():
            if self._quit: return
            self._save_cfg(); self.win.withdraw()
        self.win.protocol("WM_DELETE_WINDOW", on_close); self.win.mainloop()

if __name__ == "__main__": SettingsApp().run()
