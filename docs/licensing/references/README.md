# 非运行时与参考许可资料目录 (`docs/licensing/references/`)

本目录保存从 `licenses/third-party/` 移出的非安装包运行时必需材料与审计参考说明，确保 `setup.iss` 的 `licenses\*` 递归规则**仅向最终用户安装目录复制运行时组件（及 bootloader / runtime hooks）所需许可**。

## 移出归档清单（共 12 份，字节原样保留）

| 文件 | 原位置 | 移出原因（实测核验结论） |
|---|---|---|
| `inno-setup-6.7.3-LICENSE.txt` | `jrsoftware/inno-setup/6.7.3/LICENSE.txt` | 仅安装器编译工具许可（`installer_tool`），未进入运行时目录 |
| `windows-sdk-buildtools-10.0.26100.7175-LICENSE-REFERENCE.md` | `microsoft/windows-sdk-buildtools/10.0.26100.7175/LICENSE-REFERENCE.md` | 仅构建期 SDK 参考（`build_only_reference`），运行时目录为 0 文件 |
| `LGPL-2.1.txt` | `gnu/lgpl/2.1/LICENSE.txt` | 仅对应 `pywin32/adodbapi`，隔离打包目录与 `PYZ-00.pyz` 实测为 0 |
| `LGPL-3.0-gnu-standard.txt` | `gnu/lgpl/3.0/LICENSE.txt` | 已被精确 `pystray 0.19.5` wheel 原文 `COPYING.LGPL` (7,656 B) 与 `COPYING` (35,152 B) 替代 |
| `PSF-2.0-generic.txt` | `python/psf/2.0/LICENSE.txt` | 通用历史摘要；`python/cpython/3.14.5/LICENSE.txt` 已完整涵盖权威 PSF-2.0 |
| `pywin32-311-IDLE-LICENSE-REFERENCE.md` | `python/pywin32/311/IDLE-LICENSE-REFERENCE.md` | 未随运行时打包（0 IDLE 文件）且属纯参考文件 |
| `pywin32-311-MAPIStubLibrary-LICENSE.txt` | `python/pywin32/311/MAPIStubLibrary-LICENSE.txt` | `win32comext/mapi` 未随运行时打包（0 文件） |
| `pywin32-311-README.md` | `python/pywin32/311/README.md` | 仓库自编组件说明，非上游版权许可文本 |
| `pywin32-311-Scintilla-License.txt` | `python/pywin32/311/Scintilla-License.txt` | `Pythonwin/Scintilla` 未随运行时打包（0 文件），且与上游 `b311` 差 1B |
| `pywin32-311-adodbapi-LICENSE.txt` | `python/pywin32/311/adodbapi-LICENSE.txt` | `adodbapi` 未随运行时打包（0 文件） |
| `pywin32-311-adodbapi-readme.txt` | `python/pywin32/311/adodbapi-readme.txt` | `adodbapi` README，未随运行时打包 |
| `pywin32-311-pythonwin-License.txt` | `python/pywin32/311/pythonwin-License.txt` | `Knock.spec` 已排除 `pywin`/`win32ui`，合并包内 `win32ui.pyd`/`mfc140u.dll` 为 0 |

## 审计与合规参考草案

- [pystray-repackaging-guide-draft.md](pystray-repackaging-guide-draft.md)：面向最终用户的 `pystray`（LGPL-3.0）模块替换与洁净环境重打包说明草案（待法律审查）。
- [vcruntime-ucrt-redist-audit.md](vcruntime-ucrt-redist-audit.md)：`VCRUNTIME140.dll`、`VCRUNTIME140_1.dll`、`ucrtbase.dll` 与 `api-ms-win-*.dll` 的版本、签名、本机来源及 Visual Studio REDIST 合规缺口记录。
