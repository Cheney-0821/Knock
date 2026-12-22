<div align="center">

<img src="assets/knock-logo.png" alt="Knock 应用图标" width="92" />

# Knock

### 轻量级 Windows 消息提醒助手。

监听你指定桌面应用的提示音，在屏幕上弹出清爽、可定制的悬浮提醒卡片——全程在本地运行，绝不读取聊天正文、联系人名单或窗口标题。

<p>
  <img alt="Windows x64" src="https://img.shields.io/badge/Windows-x64-0078D4?style=flat-square" />
  <img alt="WinUI 3" src="https://img.shields.io/badge/WinUI-3-536DFE?style=flat-square" />
  <img alt="Python 3.14" src="https://img.shields.io/badge/Python-3.14-3776AB?style=flat-square" />
  <a href="LICENSE"><img alt="MIT 许可证" src="https://img.shields.io/badge/license-MIT-2e8b57?style=flat-square" /></a>
  <a href="https://github.com/Cheney-0821/Knock/releases/latest"><img alt="最新版本" src="https://img.shields.io/github/v/release/Cheney-0821/Knock?style=flat-square&color=2e8b57&label=release" /></a>
</p>

**[官方网站](https://knock.cheneylab.cn/)** · **[下载 Windows 安装包](https://knock.cheneylab.cn/download/)** · **[GitHub 发布页](https://github.com/Cheney-0821/Knock/releases)** · **[English](README.md)**

<sub>Windows x64 · MIT 许可证 · 支持 Windows 10 (1809+) 与 Windows 11</sub>

</div>

---

<div align="center">
  <img src="assets/zh-01-apps.png" alt="Knock 在 Windows 11 上的应用监控界面" width="820" />

  <sub>Windows 11 下的真实 Knock 界面截图。</sub>
</div>

## 提醒体验的每一处，都清爽可控

<table>
  <tr>
    <td width="33%" align="center"><b>通知外观随心调</b></td>
    <td width="33%" align="center"><b>定时免打扰</b></td>
    <td width="33%" align="center"><b>主题、双语与维护</b></td>
  </tr>
  <tr>
    <td><img src="assets/zh-02-appearance.png" alt="Knock 通知外观设置页" width="390" /></td>
    <td><img src="assets/zh-03-quiet-hours.png" alt="Knock 免打扰时段设置页" width="390" /></td>
    <td><img src="assets/zh-04-about.png" alt="Knock 关于与诊断页面" width="390" /></td>
  </tr>
  <tr>
    <td>自定义弹出位置、停留时长、额外提示音，或保持显示直到手动点击。</td>
    <td>按星期与时间段自动暂停提醒，专注工作或休息时不被打扰。</td>
    <td>支持浅色/深色主题与中英文实时切换，内置更新检查与本地诊断。</td>
  </tr>
</table>

## 轻巧克制，够用就好

- **几秒完成添加。** 直接把 `.lnk` 快捷方式或 `.exe` 拖进 Knock，或点击 **添加应用** 从正在运行的程序中一键选取。
- **基于音频会话检测。** 通过 Windows WASAPI 监听已添加应用的提示音峰值；当目标应用已在前台使用时自动静默，不重复打扰。
- **点击弹窗直达应用。** 悬浮提醒卡片在屏幕指定角落整齐堆叠，点击即可唤起对应应用窗口。
- **头像卡片式自定义。** 点击应用图标右下角的小铅笔，即可修改显示名称、自定义图片或取色器底色、或重新识别监听进程。
- **定时免打扰。** 自由设定重复星期与免打扰时段，在需要专注的时间自动暂停弹窗。
- **中英双语与主题跟随。** 自动跟随 Windows 浅色/深色主题和系统语言，应用内可实时切换 **简体中文** 与 **English**。
- **常驻系统托盘。** 关闭设置窗口后静默留驻托盘继续监听，右键菜单可随时开关监控、打开界面或彻底退出。
- **本地优先的诊断导出。** 仅在你主动点击时在本地生成脱敏诊断摘要或压缩包，不自动上传。
- **原生 Windows 手感。** 采用 WinUI 3、Windows App SDK 与轻量级 Python 后台引擎构建。

## 快速开始

1. 前往 **[官方网站](https://knock.cheneylab.cn/)** 或 **[GitHub Releases](https://github.com/Cheney-0821/Knock/releases/latest)** 下载最新版 Windows x64 安装包。
2. **运行安装程序。** 如果系统尚未安装所需的 Microsoft Visual C++ v14 (x64) 运行库，安装程序会在准备安装页展示微软许可说明，并直连微软官方节点下载经 SHA-256 校验的安装包自动完成安装。
3. **添加需要监听的应用。** 将应用快捷方式（`.lnk`）或程序文件（`.exe`）拖入界面，或点击 **添加应用** 从当前运行程序中选择。

> [!NOTE]
> 本安装包**未进行代码签名**，Windows SmartScreen 可能会提示「未知发布者」。请核对对应 GitHub Release 说明中公布的 **SHA-256 校验值**，不要为了安装软件而关闭系统安全防护。

<details>
<summary><b>系统要求与从源码构建</b></summary>

### 系统要求

- **操作系统：** Windows 10 1809（Build 17763）及以上，或 Windows 11（x64）
- **运行库先决条件：** Microsoft Visual C++ v14 Redistributable (x64) `>= 14.42.34438.0`（缺失时安装器自动从微软官方下载并安装）

### 构建环境

- Python `3.14.5`（x64）
- .NET SDK `10.0.301`（由根目录 `global.json` 锁定）
- Inno Setup `6.7+`（`ISCC.exe`）

### 可复现构建步骤

请在仅安装 `packaging/requirements-build.txt` 的隔离 Python 虚拟环境中构建，避免 PyInstaller 打包进无关的全局依赖：

```powershell
py -3.14 -m venv .venv_build
.venv_build\Scripts\python.exe -m pip install -r packaging/requirements-build.txt
.venv_build\Scripts\python.exe -m unittest discover -s tests -t . -p "test_*.py"
.venv_build\Scripts\python.exe scripts/build_installer.py --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
```

构建脚本会自动执行第三方许可归档校验（`scripts/verify_license_archive.py --require-provenance`）、版本号一致性校验（`scripts/check_version.py`）、NuGet 锁定还原（`dotnet restore --locked-mode`）、自包含 WinUI 3 发布与 PyInstaller 打包，并在 `Output/` 生成双语安装包。

</details>

## Knock 是什么，不是什么

Knock 是一款**本地音频提示监听提醒工具**。它仅在本地读取你主动添加应用的 Windows WASAPI 音频会话状态，在出现提示音时补足醒目的桌面弹窗。

Knock **不会**注入目标进程，也**不会**读取聊天内容、联系人名单或窗口标题。关于本地数据存储、更新检查请求及微软 SDK 边界的完整说明，请参阅 [PRIVACY.md](PRIVACY.md)；安全漏洞请按 [SECURITY.md](SECURITY.md) 指引私密报告。

## 反馈与参与贡献

欢迎通过 **[GitHub Issues](https://github.com/Cheney-0821/Knock/issues)** 反馈问题或提出建议；提交代码前请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

版本发布记录见 [CHANGELOG.md](CHANGELOG.md)。

## 许可证

Knock 原创源代码采用 **MIT 许可证**发布，详见 [LICENSE](LICENSE)。

所有随附的第三方组件均保留各自原有版权与许可证条款，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 以及 [licenses/third-party](licenses/third-party) 中的归档文本。

<sub>Knock 为独立开源项目，与 Microsoft 无关联，亦未获其背书。Windows 及其他第三方标识归其各自权利人所有。</sub>
