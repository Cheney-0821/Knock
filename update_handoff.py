"""Detached Windows updater that waits for the installed owner to exit.

The helper is native Windows PowerShell, not the Python executable that Inno
would replace. Do not invoke on development hosts or without a verified file.
"""
from __future__ import annotations

import base64
import os
import subprocess
import sys
from pathlib import Path


def _ps_quote(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def build_handoff_script(owner_pid: int, installer: Path, app_exe: Path,
                         log_file: Path, target_version: str = "") -> str:
    """Return a fail-safe handoff script; escape all dynamic path literals.

    On failure after the owner has exited, best-effort relaunch the installed
    app rather than leaving the user's monitoring silently stopped. Never
    start another copy if the owner has not actually exited. A reboot-needed
    installer result is *not* a completed update.
    """
    if not isinstance(owner_pid, int) or owner_pid <= 0:
        raise ValueError('invalid owner PID')
    from i18n import t
    reboot_body = _ps_quote(t('dialog.reboot_required_body'))
    reboot_title = _ps_quote(t('dialog.reboot_required_title'))
    return f"""$ErrorActionPreference = 'Stop'
$installer = {_ps_quote(str(installer))}
$app = {_ps_quote(str(app_exe))}
$log = {_ps_quote(str(log_file))}
$ownerExited = $false
$targetVersion = {_ps_quote(str(target_version))}
function LogMsg([string]$message) {{
  try {{ Add-Content -LiteralPath $log -Value ((Get-Date -Format o) + ' | ' + $message) -Encoding UTF8 }} catch {{ }}
}}
function RecoverAfterFailure {{
  if (-not $ownerExited) {{
    LogMsg 'recovery_skipped_owner_still_running'
    return
  }}
  if (-not (Test-Path -LiteralPath $app -PathType Leaf)) {{
    LogMsg 'recovery_executable_missing'
    return
  }}
  try {{
    Start-Process -FilePath $app -ArgumentList @('--tray') -ErrorAction Stop
    LogMsg 'recovery_restart_requested'
  }} catch {{
    LogMsg ('recovery_restart_failed: ' + $_.Exception.Message)
  }}
}}
function NotifyRebootRequired {{
  # The WinUI frontend and Python owner have already exited at this point.
  # Notify from this independent helper; never restart Windows automatically.
  try {{
    Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
    [void][System.Windows.Forms.MessageBox]::Show(
      {reboot_body},
      {reboot_title},
      [System.Windows.Forms.MessageBoxButtons]::OK,
      [System.Windows.Forms.MessageBoxIcon]::Information
    )
    LogMsg 'reboot_required_notice_shown'
  }} catch {{
    # Notification failure must not trigger a second install or auto-restart.
    LogMsg ('reboot_required_notice_failed: ' + $_.Exception.Message)
  }}
}}
try {{
  $owner = Get-Process -Id {owner_pid} -ErrorAction SilentlyContinue
  if ($null -ne $owner) {{
    try {{
      Wait-Process -Id {owner_pid} -Timeout 90 -ErrorAction Stop
    }} catch {{
      if (Get-Process -Id {owner_pid} -ErrorAction SilentlyContinue) {{ throw }}
      # The owner exited between Get-Process and Wait-Process.
    }}
  }}
  $ownerExited = $true
  if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) {{ throw 'Installer missing' }}
  LogMsg 'owner_exited; installer_begin'
  $p = Start-Process -FilePath $installer -ArgumentList @('/SILENT','/NORESTART','/RESTARTEXITCODE=3010') -PassThru -Wait -ErrorAction Stop
  LogMsg ('installer_exit=' + $p.ExitCode)
  if ($p.ExitCode -eq 0) {{
    if (-not (Test-Path -LiteralPath $app -PathType Leaf)) {{ throw 'Installed app missing' }}
    # Default launch opens the settings window (instead of silently returning
    # only to the tray), so the user can immediately see the updated version.
    $restarted = Start-Process -FilePath $app -PassThru -ErrorAction Stop
    LogMsg 'restart_visible_requested'
    # New binary owns the version-change notice. The old helper must not
    # generate a duplicate modal dialog or pretend a child PID means ready.
    }} elseif ($p.ExitCode -eq 3010) {{
    LogMsg 'reboot_required_no_automatic_restart'
    NotifyRebootRequired
  }} else {{
    throw ('Installer returned nonzero exit code: ' + $p.ExitCode)
  }}
}} catch {{
  LogMsg ('handoff_failed: ' + $_.Exception.Message)
  RecoverAfterFailure
}}
"""


def launch_update_handoff(*, owner_pid: int, installer: Path,
                          app_exe: Path, log_file: Path,
                          target_version: str = "") -> subprocess.Popen:
    if os.name != 'nt' or not getattr(sys, 'frozen', False):
        raise RuntimeError('Update installation is restricted to frozen Windows builds')
    installer, app_exe = Path(installer), Path(app_exe)
    if not installer.is_file() or not app_exe.is_file():
        raise FileNotFoundError('installer or installed executable missing')
    script = build_handoff_script(owner_pid, installer, app_exe, Path(log_file),
                                  target_version=target_version)
    command = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
    powershell = (Path(os.environ.get('SystemRoot', 'C:\\Windows')) / 'System32' /
                  'WindowsPowerShell' / 'v1.0' / 'powershell.exe')
    if not powershell.is_file():
        raise FileNotFoundError('Windows PowerShell 5.1 executable missing')
    # A frozen PyInstaller process changes the Windows DLL search directory.
    # Restore the system search path while creating the external helper.
    import ctypes
    kernel32 = ctypes.windll.kernel32
    meipass = getattr(sys, '_MEIPASS', None)
    clean_env = os.environ.copy()
    if meipass:
        clean_env['PATH'] = os.pathsep.join(
            segment for segment in clean_env.get('PATH', '').split(os.pathsep)
            if Path(segment).resolve() != Path(meipass).resolve())
    kernel32.SetDllDirectoryW(None)
    try:
        return subprocess.Popen(
            [str(powershell), '-NoLogo', '-NoProfile', '-NonInteractive',
             '-EncodedCommand', command],
            env=clean_env, cwd=str(installer.parent),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) |
                          getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0),
            close_fds=True)
    finally:
        if meipass:
            kernel32.SetDllDirectoryW(str(meipass))
