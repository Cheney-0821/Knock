# Changelog

All notable changes to **Knock** starting from its first public open-source release are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.6.0] - 2026-12-21

First public open-source release of **Knock** under the MIT License.

### Highlights
- **Native WinUI 3 interface** powered by Windows App SDK and a lightweight headless Python 3.14 audio-monitoring core.
- **Smart app management**: drag and drop `.lnk` / `.exe` files, pick directly from currently running apps, and customize display names, avatars, color swatches, or monitored executables via a clean profile card modal.
- **Privacy-first WASAPI detection**: detects alert sound peaks locally without reading chat messages, contacts, or window titles, and suppresses notifications when the target app is already active in the foreground.
- **Customizable popups & quiet hours**: configure screen corner, auto-dismiss duration, extra alert sound, click-to-dismiss mode, and recurring weekday quiet hours.
- **Bilingual UI & installer**: automatic Windows display language detection with instant in-app switching between **English** and **简体中文**, paired with an auto-detecting bilingual Inno Setup installer.
- **Clean runtime & compliance packaging**: removes 41 MSVC/UCRT/API-set binaries from the app payload, checks for Microsoft Visual C++ v14 Redistributable (x64) during setup, downloads and installs the SHA-256-verified official runtime automatically when missing, and archives all 30 third-party runtime license/notice texts under `licenses/third-party/`.
