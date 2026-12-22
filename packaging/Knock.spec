# -*- mode: python ; coding: utf-8 -*-

import os, sys

# tkinterdnd2 is collected by the pinned platform-aware hook from
# pyinstaller-hooks-contrib. Do not collect the whole package data directory.
datas = []

# No bundled third-party application icons or Windows system fonts.
_root = os.path.abspath(os.path.join(SPECPATH, '..'))
_src = os.path.join(_root, 'src')
# 应用图标与多语言词表
ico = os.path.join(_root, 'assets', 'app.ico')
if os.path.exists(ico):
    datas.append((ico, '.'))
locales_dir = os.path.join(_root, 'locales')
if os.path.isdir(locales_dir):
    datas.append((locales_dir, 'locales'))

a = Analysis(
    [os.path.join(_src, 'main.py')],
    pathex=[_src],
    binaries=[],
    datas=datas,
    hiddenimports=[
        'win32com', 'win32com.client',
        'pystray', 'PIL', 'PIL.Image', 'PIL.ImageDraw', 'PIL.ImageFont',
        'comtypes', 'comtypes.client',
        'pycaw', 'pycaw.pycaw',
        'tkinterdnd2',
        'popup_stack_layout',
    ],
    hookspath=[os.path.join(_root, 'packaging', 'hooks')],
    hooksconfig={},
    runtime_hooks=[],
    # Verified via PyInstaller xref: win32com.client uses late-bound WScript.Shell
    # only; pywin/win32ui are solely referenced by unused makepy GUI helpers and
    # otherwise pull Pythonwin/mfc140u.dll into _internal/.
    excludes=['pywin', 'win32ui'],
    noarchive=False,
    optimize=0,
)
# Windows 10+ provides UCRT; VC v14 is installed separately from Microsoft.
# Limit removals to the audited top-level CRT/API-set backend binaries.
sys.path.insert(0, _root)
from scripts.runtime_collection import filter_runtime_binaries
a.binaries, external_runtime_removed = filter_runtime_binaries(a.binaries)
for destination, source, kind in external_runtime_removed:
    print(f"[external-runtime] omitted {destination} ({source})")

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Knock',
    icon=ico,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Knock',
)
