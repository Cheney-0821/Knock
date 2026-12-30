# Changelog

All notable changes to **Knock** starting from its first public open-source release are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.8.1] - 2026-12-30

### 优化
- **精简软件内更新日志**：内置更新说明与历史更新日志改为面向普通用户的独立双语精简版本，阅读更直观清晰。
- **优化更新弹窗排版**：收紧底部按钮栏比例与条目间距，单按钮靠右展示更紧凑协调。

<details>
<summary>English</summary>

### Improved
- **Curated in-app release notes**: Switched in-app release notes and history to concise, fully bilingual user-facing summaries.
- **Refined update dialog layout**: Tightened the dialog footer bar, bullet spacing, and single-button alignment.

</details>

## [1.8.0] - 2026-12-28

### 新增
- **更新说明与日志**：升级后自动展示本版变更摘要，并可在「关于」页随时查看历史更新日志。
- **反馈进度查看**：提交问题反馈后，可在「关于 → 我的反馈」中查看处理状态与回复。

### 修复与优化
- **修复点击弹窗不跳转应用**：提升微信最小化到托盘等场景下点击通知打开目标窗口的成功率。
- **优化 macOS 样式关闭按钮**：将悬停关闭按钮移至卡片右上角，排版更自然协调。

<details>
<summary>English</summary>

### Added
- **What's New & Changelog**: Shows a brief summary after updating, with full release history available on the About page.
- **Feedback status tracking**: Track the status and replies of your submitted feedback under About → My Feedback.

### Fixed & Improved
- **Click-to-open reliability**: Improved opening the target app window when clicking notifications, including WeChat minimized to the system tray.
- **macOS close button refinement**: Moved the hover close button to the top-right corner of the card for a cleaner layout.

</details>

## [1.7.2] - 2026-12-28

### 优化
- **弹窗动画自动适配高刷新率屏幕**：通知弹出、滑入、淡入、消失以及多条消息顶推动画现自动匹配当前显示器的原生刷新率（支持 60Hz / 120Hz / 144Hz / 240Hz 等高刷屏），高刷新率下画面更跟手顺滑，静止时仍保持零额外占用。
- **优化磨砂弹窗弹跳流畅度**：改善开启透明磨砂效果时「弹出」动画的帧率稳定性，高刷屏下同样顺滑。

<details>
<summary>English</summary>

### Improved
- **High-refresh-rate adaptive popup animations**: Entrance, exit, and multi-card reflow animations now automatically match your display's native refresh rate (60Hz / 120Hz / 144Hz / 240Hz+), delivering noticeably smoother motion on high-refresh monitors with zero extra idle overhead.
- **Smoother frosted-glass pop animation**: Improved animation smoothness when using the Pop effect together with frosted glass on high-refresh displays.

</details>

## [1.7.1] - 2026-12-25

### 新增
- **支持关闭软件提示音时照常弹窗**：现在可以直接在微信、企业微信等应用内关闭「新消息提示音」，不再打扰安静办公环境，同时保留应用内语音消息、视频与通话声音，Knock 依然会在收到新消息时弹出桌面提醒；应用缩入系统托盘后同样有效。
- **开声与无声自动兼容**：目标应用保留提示音或关闭提示音时均可开箱即用，无需额外切换设置，同一条消息不会重复弹窗。

### 优化
- **精简外观设置**：移除通知外观页中多余的「提示音」开关，界面更简洁。
- **完善诊断状态**：复制诊断信息与诊断包同步记录窗口提醒监听状态与触发来源，方便排查问题。

<details>
<summary>English</summary>

### Added
- **Popups even when app notification sounds are turned off**: You can now disable "New message alert sound" directly inside WeChat, WeCom, and other apps for a quieter workspace — while keeping voice messages, videos, and calls audible — and Knock will still surface desktop popups, including when minimized to the system tray.
- **Seamless audible & silent detection**: Works out of the box whether monitored apps have alert sounds enabled or muted, with no extra toggle required and no duplicate popups for the same message.

### Improved
- **Cleaner Appearance settings**: Removed the redundant extra "Alert sound" switch from the Appearance page.
- **Updated diagnostics**: Diagnostic reports and bundles now include alert-listener readiness and trigger source information to aid troubleshooting.

</details>

## [1.7.0] - 2026-12-24

### 新增
- **双样式通知卡片**：提供 **macOS 风格**（默认）与 **Windows 11 原生** 两套精细排版样式，均支持独立关闭按钮（macOS 左上角悬停浮出、Win11 右上角常驻，带清晰悬停与按下反馈；点击 `×` 仅关闭弹窗，不拉起目标软件）。
- **实时 GPU 透明磨砂效果**：基于 Windows 原生 `Windows.UI.Composition` 硬件合成实现 60–144fps 实时模糊，背景视频、网页滚动与弹窗顶推均可实时流动模糊，所有样式共用并提供 **通透 / 适中（默认）/ 柔和** 三档；支持按底层明暗自动切换暗色磨砂白字与浅色磨砂深字，老系统自动优雅回退。
- **自定义弹窗位置、大小与排布**：支持 6 处预设位置（默认右上角）及桌面直接拖拽定位、四角等比缩放（75%–135%，多屏独立记忆）；多条消息支持 **列表平铺**（新默认）与 **交错堆叠**，并在通知外观页新增「预览效果」按钮。
- **统一出入场动效**：新增 **弹出**（新默认，Q 弹弹簧）、**滑入**（支持自定义滑入方向）、**淡入** 三套动效，且出场动画与入场形成自然镜像呼应。
- **全屏自动免打扰**：内置真全屏自动识别，全屏游戏、全屏观影或演示文稿期间自动静音拦截弹窗，普通最大化窗口与锁屏不受影响。

### 优化
- **主题联动与界面精简**：「关于与诊断」中的「外观主题」现同步控制设置窗口与桌面弹窗深浅配色；透明磨砂与版本更新折叠栏默认收起，界面更清爽。
- **诊断信息完善**：复制诊断信息与诊断 ZIP 同步记录脱敏后的外观配置、实际渲染模式（GPU/回退）、DPI 缩放与全屏拦截事件，便于快速排查显示异常。

<details>
<summary>English</summary>

### Added
- **Two refined popup styles**: choose between **macOS style** (default) and **Windows 11 native** layouts, both featuring an independent close (`×`) button with crisp hover and pressed feedback that dismisses the popup without activating the target app.
- **Real-time GPU frosted glass**: hardware-accelerated `Windows.UI.Composition` backdrop blur shared across all styles so live videos, scrolling pages, and reflowing cards blur smoothly in real time. Includes three calibrated presets (**Light / Balanced / Soft**) plus automatic dark-backdrop white-text legibility and graceful fallback on older systems.
- **Custom position, size, and layout**: pick from 6 presets (default Top-right) or drag & corner-resize directly on the desktop (`75%–135%`, per-monitor anchor), switch between **Vertical list** (new default) and **Staggered stack**, and test live via the new **Preview** button.
- **Unified entrance & exit animations**: choose **Pop** (new default Q-bounce spring), **Slide** (with configurable edge direction), or **Fade**, with matching mirrored dismiss animations.
- **Automatic fullscreen suppression**: quietly suppresses popups during true fullscreen games, videos, and presentations while leaving normal maximized windows and lock screens unaffected.

### Improved
- **Unified theme & cleaner defaults**: the Theme setting in About now controls both the Settings window and desktop popups; the Frosted Glass and Version & Updates expanders stay collapsed by default.
- **Expanded sanitized diagnostics**: diagnostic reports and ZIP bundles now include strictly allowlisted appearance settings, live render mode (GPU vs. fallback), DPI scale, and fullscreen suppression events.

</details>

## [1.6.5] - 2026-12-23

### 修复
- **点击通知弹窗重新支持拉起微信窗口**：修复此前正式安装包缺少 Windows UI Automation 类型库及后台点击线程 COM 模式不匹配的问题，无论微信是最小化在任务栏、缩在托盘区，还是收在 Windows 11 隐藏图标（`^`）中，点击弹窗都能顺滑唤起且不出现白窗。
- **优化通用窗口激活体验**：点击企业微信、钉钉等其他软件的通知弹窗时，恢复最小化窗口保留原有最大化状态，并过滤 1×1 隐藏宿主窗口避免误激活。

<details>
<summary>English</summary>

### Fixed
- **Restored click-to-open for WeChat notifications**: bundled the required Windows UI Automation client wrapper in cloud-built releases, switched tray UIA invocation to an MTA worker context with direct `ElementFromHandle` lookup, and added taskbar-button and Windows 11 overflow tray (`^`) fallbacks so clicking a WeChat popup reliably restores minimized or tray-hidden windows without triggering a blank Qt window.
- **Improved window activation across apps**: preserved maximized state when restoring minimized windows via `SW_RESTORE`, skipped `1x1` invisible host windows in fallback selection, and added privacy-safe click activation diagnostics.

</details>

## [1.6.4] - 2026-12-23

### 修复
- **高分屏清晰渲染（修复 #1）**：为设置窗口与后台弹窗进程开启 `PerMonitorV2` 高分屏感知，解决 Windows 125% / 150% / 200% 缩放下界面与弹窗被系统拉伸发糊的问题。感谢 [@wqinf](https://github.com/wqinf) 在 #1 中反馈此问题！
- **桌面弹窗原生按 DPI 缩放**：通知卡片、图标、字体、圆角与阴影按主屏缩放比例原生绘制，并在高缩放小屏下自动限制设置窗口尺寸不超出可用工作区。

<details>
<summary>English</summary>

### Fixed
- **Crisp Per-Monitor V2 HiDPI rendering (fixes #1)**: added `PerMonitorV2` DPI awareness to both the unpackaged WinUI 3 settings window (`app.manifest`) and the background service (`SetProcessDpiAwarenessContext`), eliminating Windows bitmap upscaling blur on 125% / 150% / 200% displays. Thanks to [@wqinf](https://github.com/wqinf) for reporting this in #1!
- **Native DPI-scaled desktop popups**: rendered floating notification cards, icons, typography, rounded corners, and soft shadows natively at the primary display's DPI scale while clamping the settings window cleanly inside the work area on compact high-DPI screens.

</details>

## [1.6.3] - 2026-12-22

### Fixed
- **Cross-process click-through on popup shadows and rounded corners**: separated native popups into a `WS_EX_TRANSPARENT` shadow layer and a tight rounded card layer synchronized atomically via `DeferWindowPos`, so buttons and controls behind a popup's shadow halo or outer rounded corners remain fully clickable across all Windows apps.
- **Unified update action in About page**: consolidated Check / Download / Cancel / Install into a single morphing header button inside the Version & Updates card, removing the redundant second button row.

## [1.6.2] - 2026-12-22

### Changed
- **Official website link in About page**: replaced the Releases link in the About hero section with a direct **Website / 官网** link to [knock.cheneylab.cn](https://knock.cheneylab.cn/), and updated project metadata and privacy disclosures accordingly.
- **Install update dialog emphasis**: styled the **Install / 立即安装** primary button in the ready-to-install update prompt with Windows accent styling.
- **Cleaner repository structure**: organized Python source modules under `src/`, packaging assets under `packaging/`, and icons under `assets/`.

## [1.6.1] - 2026-12-21

### Added
- **In-app diagnostic feedback upload**: submit a locally generated, sanitized diagnostic ZIP directly to the maintainer's private Cloudflare R2 inbox (`knock-feedback.cheneylab.cn`, 14-day automatic retention, zero public read endpoints) with optional description/email and mandatory explicit consent (`X-Knock-Consent: 1`).
- **Cloudflare Worker source**: added `infra/feedback-worker/` with privacy-safe outcome logging, ZIP structural checks, dual rate limiting, and storage soft budget.
- **GitHub & Releases links** in the About page hero section.

### Changed
- **Refined Fluent UI across all pages**: added native Fluent icons to settings cards across Apps, Appearance, Quiet Hours, and About pages.
- **Collapsible settings Expanders**: grouped Quiet Hours schedule, Version & Updates, and Local Diagnostics into clean WinUI 3 `Expander` cards for a denser, more consistent layout.

## [1.6.0] - 2026-12-21

First public open-source release of **Knock** under the MIT License.

### Highlights
- **Native WinUI 3 interface** powered by Windows App SDK and a lightweight headless Python 3.14 audio-monitoring core.
- **Smart app management**: drag and drop `.lnk` / `.exe` files, pick directly from currently running apps, and customize display names, avatars, color swatches, or monitored executables via a clean profile card modal.
- **Privacy-first WASAPI detection**: detects alert sound peaks locally without reading chat messages, contacts, or window titles, and suppresses notifications when the target app is already active in the foreground.
- **Customizable popups & quiet hours**: configure screen corner, auto-dismiss duration, extra alert sound, click-to-dismiss mode, and recurring weekday quiet hours.
- **Bilingual UI & installer**: automatic Windows display language detection with instant in-app switching between **English** and **简体中文**, paired with an auto-detecting bilingual Inno Setup installer.
- **Clean runtime & compliance packaging**: removes 41 MSVC/UCRT/API-set binaries from the app payload, checks for Microsoft Visual C++ v14 Redistributable (x64) during setup, downloads and installs the SHA-256-verified official runtime automatically when missing, and archives all 30 third-party runtime license/notice texts under `licenses/third-party/`.
