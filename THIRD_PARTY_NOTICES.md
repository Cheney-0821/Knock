# 第三方组件与许可证声明（运行时全覆盖清单）

**适用基线：** Knock v1.6.1（WinUI 3 自包含前端 + 隔离 Python 3.14.5 后端，已移除 41 个顶层 CRT/API-set DLL）  
**最后核验日期：** 2026-12-21  
**状态：** 30 份运行时许可归档来源已全部完成上游核验（`provenance_pending=0`），39 个 UCRT/API-set 系统组件由 Windows 10 `10.0.17763`+ 原生提供；Knock 原创代码采用 **MIT** 许可证；安装器按需下载经 SHA-256 校验的微软官方 VC++ v14 x64 运行库并以 `/passive` 方式安装，已在干净 Windows 10 22H2 x64 虚拟机完成全场景验证。

本文件依据 `packaging/requirements.txt`、`packaging/requirements-build.txt`、`global.json`、`ui_winui/Knock.UI/packages.lock.json`、CPython `3.14.5` 上游构建配置（`PCbuild/python.props`、`Doc/license.rst`）、官方 `dotnet-runtime-10.0.9-win-x64.zip` 与实测合并目录 PE/签名扫描整理。第三方来源与 SHA-256 索引见 `licenses/third-party/SOURCES.md`，机器可读清单为 `licenses/third-party/SOURCES.json`。

---

## 1. Python 运行时、直接/传递库及原生扩展依赖（随安装包分发）

| 组件 | 精确版本 | 许可证 / 条款 | 是否随安装包分发 | 仓库许可证原文与实测二进制说明 |
|---|---:|---|---|---|
| CPython | `3.14.5` (`tags/v3.14.5:5607950`) | PSF-2.0 及内置第三方声明 | **是**（`python314.dll`、`python3.dll`、`base_library.zip`） | `licenses/third-party/python/cpython/3.14.5/LICENSE.txt`（已核验官方 `python-3.14.5-embed-amd64.zip`）及 `licenses/third-party/python/cpython/3.14.5/DOC-LICENSE-RST.txt`（官方内建声明） |
| OpenSSL | `3.0.20` | **Apache-2.0** | **是**（`_internal/libcrypto-3.dll`、`libssl-3.dll`） | `licenses/third-party/openssl/openssl/3.0.20/LICENSE.txt` 及 `licenses/third-party/apache/apache-license/2.0/LICENSE.txt`；实测 PE FileVersion `3.0.20`，PSF 签名，被 `_ssl.pyd` 与 `_hashlib.pyd` 导入 |
| zlib | `1.3.1` | zlib license | **是**（`_internal/zlib1.dll`） | `licenses/third-party/madler/zlib/1.3.1/LICENSE.txt`；实测 PE FileVersion `1.3.1`，被 `_internal/tcl86t.dll` 导入 |
| zlib-ng | `2.2.4` | zlib license (`Zlib`) | **是**（静态链接于 `python314.dll`） | `licenses/third-party/zlib-ng/zlib-ng/2.2.4/LICENSE.md`；实测 `zlib.ZLIB_RUNTIME_VERSION == '1.3.1.zlib-ng'` 且 `python314.dll` 含 `1.3.1.zlib-ng` / `2.2.4` |
| Expat | `2.8.0` | **MIT** | **是**（`_internal/pyexpat.pyd`） | `licenses/third-party/libexpat/expat/2.8.0/COPYING.txt`（对齐 CPython `Modules/expat/COPYING`）；实测 `EXPAT_VERSION == 'expat_2.8.0'` |
| libmpdec | `4.0.0` | **BSD-2-Clause / BSD-3-Clause** | **是**（`_internal/_decimal.pyd`） | `licenses/third-party/mpdecimal/libmpdec/4.0.0/COPYRIGHT.txt` 与 `DOC-LICENSE-RST.txt`；实测 `_decimal.pyd` 含 `mpdecimal-4.0.0\libmpdec\mpdecimal.c` |
| XZ / liblzma | `5.2.5` | **Public Domain（仅 pre-5.5.2beta liblzma 核心）** | **是**（`_internal/_lzma.pyd`） | `licenses/third-party/tukaani/xz-liblzma/5.2.5/COPYING.txt`；仅 `liblzma` 核心静态编入 `_lzma.pyd`，XZ CLI 的 GPL/LGPL 工具脚本未打包 |
| bzip2 / libffi / zstd + pyzstd | `1.0.8` / `3.4.4` / `1.5.7` | bzip2 / MIT / BSD-3-Clause | **是**（`_bz2.pyd`、`_ctypes.pyd` + `libffi-8.dll`、`_zstd.pyd`） | 前三者原文已完整含于 `licenses/third-party/python/cpython/3.14.5/LICENSE.txt`（`bzip2` 1.0.8、`libffi`、`zstd` 1.5.7）；`Modules/_zstd` (`pyzstd` BSD-3-Clause) 含于 `licenses/third-party/python/cpython/3.14.5/DOC-LICENSE-RST.txt` |
| Tcl / Tk | `8.6.15` | Tcl/Tk 自定义宽松许可 | **是**（`tcl86t.dll`、`tk86t.dll`、`_tcl_data`、`_tk_data`） | `licenses/third-party/tcl/tk/8.6/LICENSE.terms`（与合并目录 `_internal\_tk_data\license.terms` `2,307 B` 逐字节一致） |
| pycaw | `20251023` | MIT | **是** | `licenses/third-party/python/pycaw/20251023/LICENSE.txt` |
| comtypes | `1.4.16` | MIT | **是** | `licenses/third-party/python/comtypes/1.4.16/LICENSE.txt` |
| psutil | `7.2.2` | BSD-3-Clause | **是** | `licenses/third-party/python/psutil/7.2.2/LICENSE.txt` |
| pystray | `0.19.5` | **LGPL-3.0-or-later**（含随包 GPL 参照） | **是** | `licenses/third-party/python/pystray/0.19.5/COPYING.LGPL`（wheel 原文 `7,656 B`）与 `licenses/third-party/python/pystray/0.19.5/COPYING`（`35,152 B`）；通过 `packaging/hooks/hook-pystray.py` 将全部 12 个 `.py` 以外部源码形式收集至 `_internal/pystray/`（`PYZ-00.pyz` 为 0）；替换与重打包说明见 `docs/licensing/references/pystray-repackaging-guide-draft.md` |
| six | `1.17.0` | MIT | **是** | `licenses/third-party/python/six/1.17.0/LICENSE.txt` |
| pywin32（仅核心运行时子集） | `311` | **BSD-style / PSF 衍生条款** | **是**（`_internal/win32/*.pyd`、`pywintypes314.dll`、`pythoncom314.dll`、`PYZ/win32com`） | 仅随运行时分发模块对应原文保留在归档：`licenses/third-party/python/pywin32/311/win32-License.txt`、`licenses/third-party/python/pywin32/311/com-License.txt`；`adodbapi`、`Pythonwin`、`win32ui.pyd`、`mfc140u.dll`、`Scintilla`、`MAPIStubLibrary`、`IDLE` 在隔离合并包与 `PYZ-00.pyz` 中均为 `0`，对应参考文件保留在 `docs/licensing/references/` |
| Pillow | `12.2.0` | MIT-CMU + 内置原生编解码库 | **是** | `licenses/third-party/python/pillow/12.2.0/MIT-CMU.txt` 与 `licenses/third-party/python/pillow/12.2.0/THIRD-PARTY-LICENSES.txt`（覆盖 `_avif`/`_imaging`/`_imagingcms`/`_imagingft`/`_webp`） |
| tkinterdnd2 | `0.4.3` | MIT（Python 封装） | **是** | `licenses/third-party/python/tkinterdnd2/0.4.3/LICENSE.txt` |
| tkdnd（随 tkinterdnd2 分发） | `2.9.4` (Windows x64) | TkDnD 自定义宽松许可 | **是**（`_internal/tkinterdnd2/tkdnd/win-x64/libtkdnd2.9.4.dll` + 8 `.tcl`） | `licenses/third-party/tcl/tkdnd/2.9.4/LICENSE.terms`（`2,311 B`，SHA-256 `86501F2F...`，取自 `petasis/tkdnd` tag `tkdnd-release-test-v2.9.4` commit `61813a79...`；随附 `libtkdnd2.9.4.dll` 与 8 个 `.tcl` 已与官方 `tkdnd-2.9.4-windows-x64.zip` 逐字节匹配） |

> **可复现构建要求：** 正式构建**必须**在仅安装 `packaging/requirements-build.txt` 的隔离 Python 3.14.5 虚拟环境中执行（避免 `comtypes._npsupport` 拉入 `numpy`/`PyYAML`/`charset_normalizer`），配合 `global.json`（`.NET SDK 10.0.301`）与 `dotnet restore --locked-mode` / `dotnet publish --no-restore`。

---

## 2. .NET / WinUI 直接、传递与自包含运行时依赖

| 组件 | 精确版本 | 依赖层级 | 许可证 / 条款 | 是否随安装包分发 | 仓库许可证文本与实测说明 |
|---|---:|---|---|---|---|
| `Microsoft.WindowsAppSDK.WinUI` | `2.3.9` | 直接 | **Microsoft Software License Terms** | **是**（self-contained） | `licenses/third-party/microsoft/windows-app-sdk/shared-eula/2.3.9/LICENSE.txt`、`licenses/third-party/microsoft/windows-app-sdk/winui/2.3.9/NOTICE.txt` |
| `Microsoft.WindowsAppSDK.Base` | `2.0.4` | 传递 | **Microsoft Software License Terms** | **是**（self-contained） | 共用 `licenses/third-party/microsoft/windows-app-sdk/shared-eula/2.3.9/LICENSE.txt`；`licenses/third-party/microsoft/windows-app-sdk/base/2.0.4/NOTICE.txt`（含上游第三方 NOTICE 全文，不表示 MKL/AI 二进制进入运行目录） |
| `Microsoft.WindowsAppSDK.Foundation` | `2.3.12` | 传递 | **Microsoft Software License Terms** | **是**（self-contained） | 共用 `licenses/third-party/microsoft/windows-app-sdk/shared-eula/2.3.9/LICENSE.txt` |
| `Microsoft.WindowsAppSDK.InteractiveExperiences` | `2.1.9` | 传递 | **Microsoft Software License Terms** | **是**（self-contained） | 共用 `licenses/third-party/microsoft/windows-app-sdk/shared-eula/2.3.9/LICENSE.txt` |
| `Microsoft.Web.WebView2` | `1.0.3719.77` | 传递 | **BSD-3-Clause 与第三方 NOTICE** | **是**（Loader 与托管投影） | `licenses/third-party/microsoft/webview2/1.0.3719.77/LICENSE.txt` & `NOTICE.txt`；不含完整 `msedgewebview2.exe` Runtime |
| `.NET 10 Runtime`（Windows 自包含产品分发） | `10.0.9` | 运行时 | **Microsoft `.NET Library License`（Windows 产品分发条款，非 MIT）** + 第三方声明 | **是**（`coreclr.dll` 等） | `licenses/third-party/microsoft/dotnet-runtime/10.0.9/LICENSE.txt`（`9,519 B`）与 `licenses/third-party/microsoft/dotnet-runtime/10.0.9/THIRD-PARTY-NOTICES.txt`（`78,887 B`），已与官方 `dotnet-runtime-10.0.9-win-x64.zip` 逐字节核验一致 |
| `Microsoft.Windows.SDK.BuildTools` / `MSIX` | `10.0.26100.7175` / `1.7.251221100` | 构建工具 | Microsoft Windows SDK License | **否（仅构建期）** | 合并产物中实测 `0` 文件；参考说明见 `docs/licensing/references/windows-sdk-buildtools-10.0.26100.7175-LICENSE-REFERENCE.md` |

---

## 3. 安装与打包期组件及运行时 Bootloader / Hooks

| 工具 / 组件 | 精确版本 | 许可证 / 条款 | 是否随包 / 许可证位置 |
|---|---:|---|---|
| PyInstaller Bootloader & Runtime Hooks | `PyInstaller 6.20.0` / `pyinstaller-hooks-contrib 2026.5` | PyInstaller Bootloader Exception (`GPL-2.0-or-later`)；runtime hooks 为 `Apache-2.0` | `licenses/third-party/python/pyinstaller/6.20.0/COPYING.txt`、`licenses/third-party/apache/apache-license/2.0/LICENSE.txt`。纯构建期依赖 `altgraph 0.17.5`、`packaging 26.2`、`pefile 2024.8.26`、`pywin32-ctypes 0.2.3`、`setuptools 81.0.0` 及 `hooks-contrib` GPL hooks 不随成品进入运行时 |
| Inno Setup | `6.7.3` | Inno Setup License | 仅安装器编译器本身；参考原文保留在 `docs/licensing/references/inno-setup-6.7.3-LICENSE.txt`（不重复打入 `{app}\licenses\third-party\`） |

---

## 4. 操作系统 UCRT 边界与外部 VC++ 运行库先决条件

通过 `scripts/runtime_collection.py` 与 `packaging/Knock.spec` 精确过滤 `Analysis.binaries` 中 `41` 个顶层 MSVC/UCRT/API-set 二进制，合并产物中上述 `41` 个 DLL 均为 **`0`**，审计记录见 `docs/licensing/references/vcruntime-ucrt-redist-audit.md`：

1. **Windows 10+ UCRT 与 API-Set 转发 DLL（`ucrtbase.dll` + 38 个 `api-ms-win-core/crt-*.dll`，共 39 项）**：软件最低支持 Windows 10 `10.0.17763`（`packaging/setup.iss` `MinVersion=10.0.17763`），上述文件属操作系统原生组件；PE 导入表审计确认全部非 WinUI 二进制均无 `ucrtbase.dll` 直接导入（与 WinUI `.NET 10` 同走系统 API-Set）。
2. **Microsoft Visual C++ v14 Redistributable (x64)（`VCRUNTIME140.dll`、`VCRUNTIME140_1.dll`，共 2 项）**：安装包不再随应用分发这 2 个 DLL，亦不随安装包捆绑 `VC_redist.x64.exe`；`packaging/setup.iss` 在 `PrepareToInstall()` 前通过 `HKLM64\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64` 验证 `Installed=1` 且版本 `>= 14.42.34438.0`：已安装时离线直接跳过；缺失时在准备安装页告知微软许可条款（`https://aka.ms/VCRedistLicense`），由用户点击安装后直连微软官方 CDN 下载固定版本 `14.52.37029.0`、强制校验 SHA-256 并以 `/install /passive /norestart` 自动进度条完成安装，随后无缝续装本应用；`/VERYSILENT` / `/SUPPRESSMSGBOXES` 无人值守模式缺失时安全退出（退出码 7）；同时通过 `[InstallDelete]` 精确清理旧版遗留在 `{app}\_internal\` 下的 `41` 个历史运行库文件。

---

## 5. 许可证边界（重要声明）

1. 仓库根目录 `LICENSE`（**MIT**）**仅覆盖 Knock 原创代码**。
2. 所有第三方组件（Windows App SDK、`.NET 10.0.9`、`WebView2`、Python 及其原生库、`pystray`、VC/UCRT 等）均保留各自版权与原始许可条款，**绝不转授权为 MIT**。
3. 随安装包分发时保留全部微软与开源许可原文与 NOTICE（`licenses/third-party/`），并保持 `_internal/pystray/` 以外部源码形式分发以符合 LGPL-3.0 要求。
