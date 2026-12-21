# `pystray 0.19.5`（LGPL-3.0）外部模块替换与重打包说明

> **状态声明：** 本文档为 `pystray`（LGPL-3.0-or-later）外部模块替换技术说明（Knock 原创代码采用 MIT 许可证），**不构成正式法律意见**。

## 1. 当前技术实现

- `requirements.txt` 固定 `pystray==0.19.5`，随附原文存于安装目录：
  - `licenses/third-party/python/pystray/0.19.5/COPYING.LGPL`（7,656 B，来自精确 PyPI wheel）
  - `licenses/third-party/python/pystray/0.19.5/COPYING`（35,152 B，来自精确 PyPI wheel）
- `hooks/hook-pystray.py` 将 `pystray` 设置为 `module_collection_mode = 'py'`，使全部 12 个 `.py` 源码文件以外部明文文件形式落在 `{app}\_internal\pystray\` 目录中（`PYZ-00.pyz` 中 `pystray` 条目数为 `0`）。
- 冻结包已通过替换 `_internal\pystray\_win32.py` 与移除 `_internal\pystray\` 阴性测试，验证运行期确实从该外部目录动态加载。

## 2. 最终用户替换 / 修改 `pystray` 步骤

1. 关闭正在运行的 `Knock.exe`（确保托盘进程已完全退出）。
2. 进入安装目录下的 `_internal\pystray\` 子目录（默认 `C:\Program Files\Knock\_internal\pystray\` 或所选安装目录）。
3. 可直接编辑或替换任意兼容 `pystray` API 的 `.py` 模块文件（如 `_win32.py`、`_base.py` 等），或将自行修改/升级后的纯 Python `pystray` 包覆盖该目录。
4. 重新启动 `Knock.exe` 即可按 LGPL-3.0 预期加载修改后的库版本。
5. 注：若新替换的 `pystray` 版本额外引入了本安装包当前未包含的第三方原生扩展/新传递依赖，需按标准 Python 路径自行放置依赖或按第 3 节重新构建。

## 3. 从源码洁净重打包复现步骤

若需从开源仓库完整重构建包含修改版 `pystray` 的冻结目录或安装器：

1. 安装 Python `3.14.5`（x64）与 `.NET SDK 10.0.301`（仓库根目录 `global.json` 固定）。
2. 创建隔离虚拟环境，仅安装锁定构建依赖（避免混入 `numpy`/`PyYAML` 等无关包）：
   ```powershell
   py -3.14 -m venv .venv_build
   .venv_build\Scripts\python.exe -m pip install -r requirements-build.txt
   ```
3. 如需使用修改后的 `pystray`，在 `.venv_build` 中以 `--no-deps` 安装目标 `pystray` 版本或源码目录。
4. 以锁定模式还原并发布 WinUI 3 前端与 PyInstaller 后端：
   - 详见 `scripts/build_installer.py`（执行 `dotnet restore --locked-mode` + `dotnet publish --no-restore -p:WindowsAppSDKSelfContained=true` + `PyInstaller`）。
