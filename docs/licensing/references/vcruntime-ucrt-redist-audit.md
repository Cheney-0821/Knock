# MSVC Runtime 与 Universal CRT（UCRT）打包审计与外部先决条件记录

**适用基线：** Knock v1.6.0（隔离构建已移除 41 个顶层 CRT/API-set DLL）  
**状态：** UCRT/API-Set（39 项）由 Windows 10 `10.0.17763`+ 原生提供；VC++ v14 运行库（`VCRUNTIME140.dll`、`VCRUNTIME140_1.dll`，2 项）不再随包分发，改为由 `setup.iss` 在安装阶段检测并按需直连微软官方 CDN 下载、校验 SHA-256 后自动安装，并在覆盖升级时清理旧版遗留的 `41` 个运行库文件。

## 1. 审计背景：PyInstaller 默认收集的 41 个微软 CRT/API-set 二进制

在未做运行时过滤前，WinUI / `.NET 10.0.9`（`_internal\ui_winui\Knock.UI\`）内部**不含** `vcruntime*` 或 `ucrtbase*`（`0` 文件）；以下 41 个微软 CRT 二进制原本由 PyInstaller 自动收集至 `_internal\`：

| 二进制 / 集合 | 文件数 | 实测 PE 版本 | 数字签名 | 原始来源 |
|---|---:|---|---|---|
| `_internal/VCRUNTIME140.dll` | 1 | `14.42.34438.0` | `Valid` — Microsoft Corporation (`IsOS=False`) | CPython 3.14.5 官方 Windows 发行目录 |
| `_internal/VCRUNTIME140_1.dll` | 1 | `14.42.34438.0` | `Valid` — Microsoft Corporation (`IsOS=False`) | CPython 3.14.5 官方 Windows 发行目录 |
| `_internal/ucrtbase.dll` | 1 | `10.0.26100.8521` | `Valid` — Microsoft Windows (`IsOS=True`) | `C:\Windows\System32\ucrtbase.dll` |
| `_internal/api-ms-win-core-*.dll` (25) + `api-ms-win-crt-*.dll` (13) | 38 | `10.0.10586.15` | `Valid` — Microsoft Corporation (`IsOS=False`) | `C:\Windows\System32\api-ms-win-*.dll` |

> 附注：`msvcp140*.dll` 在合并目录中实测为 `0` 文件。

## 2. 为什么选择移除随包 CRT 并改用外部先决条件

依据微软官方文档：
1. **Visual Studio REDIST 再分发边界**（[Redistributing Visual C++ files](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files)、[Visual Studio 2022 REDIST](https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution)）：`VCRUNTIME140.dll` 与 `VCRUNTIME140_1.dll` 属于受微软许可条款约束的 Visual C++ 可再发行文件，不直接打入本项目安装包更清晰合规。
2. **Windows 10+ 系统内置 UCRT**：本项目最低支持 Windows 10 `10.0.17763`（`setup.iss` `MinVersion=10.0.17763`），系统已内置 UCRT，无需也应避免随安装包拷贝构建机 `System32\ucrtbase.dll` 与 `api-ms-win-*.dll`。

## 3. 过滤实现与 PE 导入表审计

1. **精确过滤**：`scripts/runtime_collection.py`（`filter_runtime_binaries`）与 `Knock.spec` 仅过滤 `Analysis.binaries` 中 `39` 个顶层 OS UCRT/API-set 文件 + `2` 个 VC v14 文件（精确匹配 `41` 项，不触及 WinUI / 子目录 / 其他 DLL）。
2. **PE 导入表全量审计（289 个二进制）**：
   - `ucrtbase.dll` 直接导入：**`0`** 个二进制；非 WinUI 二进制均通过 `api-ms-win-crt-*.dll`（82 个）/ `api-ms-win-core-*.dll`（29 个）走系统 UCRT，WinUI 前端仅含 `42` 个 `api-ms-win-*` 依赖、`0` `VCRUNTIME140*` 导入；
   - `VCRUNTIME140.dll` 导入：**`40`** 个非 WinUI 二进制（含 `python314.dll`、`tcl86t.dll`、`tk86t.dll`、`_tkinter.pyd`、`libcrypto-3.dll`、`PIL/*.pyd`、`psutil`、`pywin32`）；`VCRUNTIME140_1.dll` 导入：**`6`** 个（`_wmi.pyd`、`pythoncom314.dll`、`pywintypes314.dll`、`win32api/gui/process.pyd`）；
   - 除 Windows 系统 DLL 与 `VCRUNTIME140.dll`/`VCRUNTIME140_1.dll` 外，缺失非 OS DLL 为 **`0`**。
3. **隔离加载验证**：剥离 Python 安装目录 `PATH` 后，独立 Win32 `DllProbe`（`SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS)` + `AddDllDirectory(_internal)`）加载全部 `29` 个关键原生二进制均成功（`Failures: 0`），直接解析至系统 `System32` 下的 `VCRUNTIME140.dll`、`VCRUNTIME140_1.dll` 与 `ucrtbase.dll`。

## 4. 安装器外部运行库引导与干净 Win10 VM 验证

1. **安装器实现（`setup.iss` / `scripts/verify_license_archive.py`）**：
   - `HasRequiredVC14Runtime()` 查询 `HKLM64\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64`（`Installed = 1` 且版本号 `>= 14.42.34438.0`）。
   - 若系统已安装满足版本，直接离线跳过；
   - 若缺失且处于 `/VERYSILENT` / `/SUPPRESSMSGBOXES` 无人值守模式，直接安全退出（返回非零码）；
   - 若缺失且处于交互向导模式，在准备安装页（`UpdateReadyMemo`）告知将从微软官方自动下载安装并展示许可条款链接 `https://aka.ms/VCRedistLicense`；用户点击安装后通过 Inno `TDownloadWizardPage` 直连微软官方 CDN 下载固定版本 `14.52.37029.0`（`18,863,624` B，SHA-256 `9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9`，Authenticode `Valid` — `Microsoft Corporation`），强校验 SHA-256 后以 `/install /passive /norestart` 自动进度条安装，随后无缝续装 Knock（若返回 `3010`/`1641` 则标记需重启并安全阻断）。
   - `[InstallDelete]` 精确列出 `41` 个旧版 `_internal` 运行库文件名（无宽泛通配符），覆盖安装时自动清理旧残留并保留用户配置。
2. **干净 Windows 10 Pro 22H2 x64（Build 19045）虚拟机实测结果**：
   - **已有运行库 + 断网 / `/SILENT`**：GUI 安装完全跳过下载与 VC 界面并正常启动；`/SILENT` 返回 `ExitCode: 0`，未强行覆盖已有更高/合规版本运行库。
   - **缺失运行库 + 无人值守 / 取消拦截**：卸载 VC++ 后，`/VERYSILENT /SUPPRESSMSGBOXES` 返回 `7` 安全中止；交互取消同样返回 `7` 且不改动原安装文件或注册表。
   - **缺失运行库 + `/passive` 自动安装与二次跳过**：无 VC++ 联网环境下，准备安装页正确展示说明与 `https://aka.ms/VCRedistLicense`；点击安装后自动下载 `14.52.37029.0` 并以自动进度条完成安装，随后无缝完成应用安装；二次运行同一安装包直接跳过运行库检测。
   - **41 项覆盖清理**：在 `_internal\` 预置精确 `41` 个同名测试文件并写入用户数据校验标记，覆盖安装后 `Remaining 41 in _internal: 0 / 41`、`Remaining 41 anywhere: 0`，用户数据与日志完好保留。
   - **冻结实机运行**：默认 WinUI 3 + `headless` Python + `pystray` 与 `--legacy-tk` 模式均正常启动、拖入添加程序、托盘交互并干净退出（`Remaining processes: 0`）。
