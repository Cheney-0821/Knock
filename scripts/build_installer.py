"""Build a Windows x64 release installer (Python onedir + self-contained WinUI).

Run from the repository root:
    py -3.14 scripts/build_installer.py --iscc "C:\\Program Files (x86)\\Inno Setup 6\\ISCC.exe"
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from version import APP_VERSION

PROJECT = ROOT / 'ui_winui' / 'Knock.UI' / 'Knock.UI.csproj'
SPEC = ROOT / 'packaging' / 'Knock.spec'
ISS = ROOT / 'packaging' / 'setup.iss'
DIST = ROOT / 'dist' / 'Knock'
FRONTEND_RELATIVE = Path('_internal') / 'ui_winui' / 'Knock.UI'
FRONTEND_EXE = 'Knock.UI.exe'
APP_EXE = 'Knock.exe'
OUTPUT_GLOB = f'Knock_v{APP_VERSION}_Setup.exe'


def require(condition: bool, description: str) -> None:
    if not condition:
        raise RuntimeError(description)


def size_tree(path: Path) -> tuple[int, int]:
    files = [p for p in path.rglob('*') if p.is_file()]
    return len(files), sum(p.stat().st_size for p in files)


def verify_winui_publish(folder: Path) -> None:
    """Validate output, not source: require .NET and Windows App SDK local bits."""
    require((folder / FRONTEND_EXE).is_file(), 'WinUI main executable missing')
    require((folder / 'coreclr.dll').is_file(),
            'coreclr.dll missing: .NET is NOT self-contained; stop packaging')
    file_names = {p.name.lower() for p in folder.iterdir() if p.is_file()}
    require('microsoft.ui.xaml.dll' in file_names,
            'Microsoft.UI.Xaml.dll missing: Windows App SDK local payload incomplete')
    require((folder / 'Knock.UI.runtimeconfig.json').is_file(),
            'WinUI runtimeconfig missing')
    # WinUI InitializeComponent resolves ms-appx:/// compiled XAML via app PRI.
    # A normal .NET/WindowsAppSDK runtime payload can exist while these are absent.
    required_resources = (
        'Knock.UI.pri',
        'App.xbf',
        'MainWindow.xbf',
        'Pages/OverviewPage.xbf',
        'Pages/AppsPage.xbf',
        'Pages/AppearancePage.xbf',
        'Pages/QuietPage.xbf',
        'Pages/AboutPage.xbf',
    )
    for relative in required_resources:
        require((folder / relative).is_file(),
                f'WinUI compiled resource missing: {relative}')
    count, _ = size_tree(folder)
    require(count >= 20, f'Suspiciously small WinUI publish: {count} files')


def stage_winui(publish: Path, dist: Path = DIST) -> Path:
    """Only touch the generated staging subtree after fresh PyInstaller build."""
    require((dist / APP_EXE).is_file(), 'PyInstaller output missing app exe')
    require((dist / '_internal').is_dir(), 'PyInstaller onedir output missing _internal')
    verify_winui_publish(publish)
    dest = dist / FRONTEND_RELATIVE
    require(not dest.exists(), f'Stale WinUI stage exists: {dest}; rebuild Python fresh')
    shutil.copytree(publish, dest)
    verify_winui_publish(dest)
    return dest


def cmd_run(args: list[str], cwd: Path = ROOT) -> None:
    print('\n>>>', subprocess.list2cmdline(args), flush=True)
    subprocess.run(args, cwd=cwd, check=True)


def locate_iscc(explicit: str | None) -> Path:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    if os.environ.get('ISCC_EXE'):
        candidates.append(Path(os.environ['ISCC_EXE']))
    on_path = shutil.which('ISCC.exe') or shutil.which('ISCC')
    if on_path:
        candidates.append(Path(on_path))
    candidates.append(Path(r'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'))
    for item in candidates:
        if item.is_file():
            return item.resolve()
    raise RuntimeError('ISCC.exe missing: pass --iscc to the installed Inno Setup 6 compiler')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iscc', help='Full path to Inno Setup ISCC.exe')
    ns = parser.parse_args(argv)
    require(os.name == 'nt', 'Windows-only build: run on your development Windows PC')
    require(PROJECT.is_file() and SPEC.is_file() and ISS.is_file(), 'Wrong project root')
    require(shutil.which('dotnet') is not None, 'dotnet SDK not available')
    require(sys.version_info >= (3, 14), 'Project Python build should use Python 3.14')
    iscc = locate_iscc(ns.iscc)

    # Verify the third-party license archive before building the installer.
    # This checks file coverage, SHA-256 integrity and setup.iss recursive copy
    # rules; it does not claim legal compatibility or complete provenance.
    cmd_run([
        sys.executable,
        str(ROOT / 'scripts' / 'verify_license_archive.py'),
        '--require-provenance',
    ])

    # Run only static and current version checks here. Full tests are separate gates.
    cmd_run([sys.executable, str(ROOT / 'scripts' / 'check_version.py')])
    # Enforce the committed NuGet lock file. Do not silently rewrite it during a
    # release build; dependency drift must be reviewed as a source change.
    cmd_run([
        'dotnet', 'restore', str(PROJECT), '-r', 'win-x64', '--locked-mode'
    ])
    with tempfile.TemporaryDirectory(prefix='knock_winui_publish_') as tmp:
        publish = Path(tmp) / 'winui'
        cmd_run([
            'dotnet', 'publish', str(PROJECT), '-c', 'Release', '-r', 'win-x64',
            '--no-restore', '--self-contained', 'true', '-p:Platform=x64',
            '-p:WindowsAppSDKSelfContained=true',
            '-p:SelfContained=true',
            '-p:PublishSingleFile=false',
            '-p:PublishTrimmed=false',
            f'-p:Version={APP_VERSION}',
            f'-p:AssemblyVersion={APP_VERSION}.0',
            f'-p:FileVersion={APP_VERSION}.0',
            '-o', str(publish),
        ])
        verify_winui_publish(publish)
        print('WinUI publish files/bytes:', size_tree(publish), flush=True)

        # --noconfirm makes PyInstaller replace the previous generated COLLECT folder.
        cmd_run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', str(SPEC)])
        stage = stage_winui(publish)
        print('WinUI staged to:', stage, flush=True)
        print('Total combined onedir files/bytes:', size_tree(DIST), flush=True)
        require((DIST / APP_EXE).is_file(), 'Combined backend exe missing')
        require((DIST / FRONTEND_RELATIVE / FRONTEND_EXE).is_file(), 'Staged WinUI exe missing')
        output_dir = ROOT / 'Output'
        before = {p.resolve() for p in output_dir.glob(OUTPUT_GLOB)} if output_dir.exists() else set()
        cmd_run([str(iscc), str(ISS)])
        after = {p.resolve() for p in output_dir.glob(OUTPUT_GLOB)} if output_dir.exists() else set()
        # An existing test package may be overwritten by compiler; don't require new filename.
        require(after, f'Inno output missing in {output_dir} (pattern {OUTPUT_GLOB})')
        for path in sorted(after):
            print('OFFICIAL RELEASE INSTALLER:', path, 'bytes:', path.stat().st_size)
        print('BUILD COMPLETE.')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print('[BUILD FAILED]', error, file=sys.stderr)
        raise SystemExit(1)
