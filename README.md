<div align="center">

<img src="assets/knock-logo.png" alt="Knock app icon" width="92" />

# Knock

### A lightweight notification companion for Windows.

Watch for alert sounds from the desktop apps you choose and surface clean, customizable floating popups — without ever reading your messages, contacts, or window titles.

<p>
  <img alt="Windows x64" src="https://img.shields.io/badge/Windows-x64-0078D4?style=flat-square" />
  <img alt="WinUI 3" src="https://img.shields.io/badge/WinUI-3-536DFE?style=flat-square" />
  <img alt="Python 3.14" src="https://img.shields.io/badge/Python-3.14-3776AB?style=flat-square" />
  <a href="LICENSE"><img alt="License MIT" src="https://img.shields.io/badge/license-MIT-2e8b57?style=flat-square" /></a>
  <a href="https://github.com/Cheney-0821/Knock/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/Cheney-0821/Knock?style=flat-square&color=2e8b57&label=release" /></a>
</p>

**[Website](https://knock.cheneylab.cn/)** · **[Download for Windows](https://knock.cheneylab.cn/download/)** · **[GitHub Releases](https://github.com/Cheney-0821/Knock/releases)** · **[简体中文](README.zh-CN.md)**

<sub>Windows x64 · MIT License · Supports Windows 10 (1809+) and Windows 11</sub>

</div>

---

<div align="center">
  <img src="assets/en-01-apps.png" alt="Knock Monitored Apps screen on Windows 11" width="820" />

  <sub>Real Knock screenshot on Windows 11.</sub>
</div>

## Clean controls for every part of your alerts

<table>
  <tr>
    <td width="33%" align="center"><b>Tailored popups</b></td>
    <td width="33%" align="center"><b>Scheduled quiet hours</b></td>
    <td width="33%" align="center"><b>Themes, languages &amp; updates</b></td>
  </tr>
  <tr>
    <td><img src="assets/en-02-appearance.png" alt="Knock Appearance settings" width="390" /></td>
    <td><img src="assets/en-03-quiet-hours.png" alt="Knock Quiet Hours schedule" width="390" /></td>
    <td><img src="assets/en-04-about.png" alt="Knock About and Diagnostics page" width="390" /></td>
  </tr>
  <tr>
    <td>Pick screen corner, auto-dismiss duration, extra alert sound, or keep popups visible until clicked.</td>
    <td>Pause desktop notifications automatically on the days and hours you choose.</td>
    <td>Switch light/dark themes and English/Chinese live, with built-in update and diagnostic tools.</td>
  </tr>
</table>

## Designed to stay out of the way

- **Add apps in seconds.** Drag and drop `.lnk` shortcuts or `.exe` files onto Knock, or click **Add app** to pick directly from running applications.
- **Audio-session detection.** Monitors Windows WASAPI audio session peaks for your chosen apps, and automatically stays quiet when the app is already in the foreground.
- **Click to jump straight in.** Floating notification cards stack neatly on your chosen screen corner and bring the target app forward when clicked.
- **Profile-style customization.** Click an app's avatar edit badge to rename it, pick a custom image or color swatch, or update its monitored executable.
- **Scheduled quiet hours.** Configure recurring quiet windows by weekday and time range so alerts pause when you need focus.
- **Bilingual and theme-aware.** Follows your Windows display language and light/dark theme automatically, with instant **English** and **简体中文** switching inside the app.
- **Quiet in the system tray.** Closing the settings window keeps monitoring active in the tray with quick toggle, open, and exit controls.
- **Local-first diagnostics.** Export sanitized diagnostic summaries or ZIPs locally only when you ask — nothing is uploaded automatically.
- **Native Windows feel.** Built with WinUI 3, Windows App SDK, and a lightweight Python background core.

## Get started

1. **Download** the latest Windows x64 installer from the **[official website](https://knock.cheneylab.cn/)** or **[GitHub Releases](https://github.com/Cheney-0821/Knock/releases/latest)**.
2. **Run the installer.** If your PC does not already have Microsoft Visual C++ v14 Redistributable (x64) installed, Setup discloses the Microsoft license terms, downloads the verified official runtime directly from Microsoft, and installs it automatically before finishing.
3. **Add the apps you want to watch.** Drag a desktop shortcut (`.lnk`) or executable (`.exe`) into Knock, or click **Add app** to pick from currently running apps.

> [!NOTE]
> The Windows installer is **not code-signed**, so Windows SmartScreen may display an unrecognized publisher warning. Verify the installer's **SHA-256 checksum** published in the corresponding GitHub Release notes rather than disabling Windows security protections.

<details>
<summary><b>Build from source &amp; system requirements</b></summary>

### System requirements

- **OS:** Windows 10 version 1809 (build 17763) or later, or Windows 11 (x64)
- **Runtime prerequisite:** Microsoft Visual C++ v14 Redistributable (x64) `>= 14.42.34438.0` (checked and installed automatically by the installer if missing)

### Build environment

- Python `3.14.5` (x64)
- .NET SDK `10.0.301` (pinned in `global.json`)
- Inno Setup `6.7+` (`ISCC.exe`)

### Reproducible build steps

Use an isolated Python virtual environment containing only `packaging/requirements-build.txt` so unrelated packages are not collected by PyInstaller:

```powershell
py -3.14 -m venv .venv_build
.venv_build\Scripts\python.exe -m pip install -r packaging/requirements-build.txt
.venv_build\Scripts\python.exe -m unittest discover -s tests -t . -p "test_*.py"
.venv_build\Scripts\python.exe scripts/build_installer.py --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
```

The build script verifies the third-party license archive (`scripts/verify_license_archive.py --require-provenance`) and version consistency (`scripts/check_version.py`), restores WinUI dependencies in locked mode (`dotnet restore --locked-mode`), builds the self-contained WinUI 3 frontend and PyInstaller backend, and compiles the bilingual Inno Setup installer into `Output/`.

</details>

## What Knock is — and isn't

Knock is a **local audio-alert notification companion**. It listens to Windows WASAPI audio session activity for the processes you explicitly add so desktop apps that lack reliable or prominent popups still get your attention.

Knock **does not** hook into chat apps, inject DLLs, or read message text, contact names, or window titles. See [PRIVACY.md](PRIVACY.md) for a full disclosure of local storage, update requests, and bundled Microsoft SDK boundaries, and [SECURITY.md](SECURITY.md) for vulnerability reporting.

## Feedback and contributing

Bug reports, feature ideas, and pull requests are welcome. Please open an issue on **[GitHub Issues](https://github.com/Cheney-0821/Knock/issues)** or review [CONTRIBUTING.md](CONTRIBUTING.md) before submitting code.

See [CHANGELOG.md](CHANGELOG.md) for release history.

## License

Knock's original source code is licensed under the **MIT License**. See [LICENSE](LICENSE).

Third-party components retain their respective licenses and copyright notices. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and the archived license texts in [licenses/third-party](licenses/third-party).

<sub>Knock is an independent open-source application and is not affiliated with or endorsed by Microsoft. Windows and other third-party marks belong to their respective owners.</sub>
