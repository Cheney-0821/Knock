# Changelog

All notable changes to **Knock** starting from its first public open-source release are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
