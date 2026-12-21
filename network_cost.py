"""Best-effort Windows metered-network query used ONLY for auto-downloads.

An unknown or metered network is treated conservatively. Manual downloads
never depend on this query. No third-party drivers or native dependencies.
"""
from __future__ import annotations

import os
import subprocess


def allows_background_download() -> bool:
    if os.name != 'nt':
        return False
    # PowerShell 5.1 can access the built-in WinRT connection cost API.
    # Keep this outside the owner loop and use a hard timeout.
    script = (
        'try { '
        '$t=[Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]; '
        '$p=$t::GetInternetConnectionProfile(); '
        'if ($null -eq $p) { "UNKNOWN" } '
        'else { $c=$p.GetConnectionCost(); '
        'if ($c.Roaming -or $c.OverDataLimit -or $c.ApproachingDataLimit -or $c.BackgroundDataUsageRestricted) { "METERED" } '
        'else { [string]$c.NetworkCostType } } '
        '} catch { "UNKNOWN" }'
    )
    try:
        proc = subprocess.run(
            ['powershell.exe', '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', script],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            timeout=8, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0 and proc.stdout.strip().upper() == 'UNRESTRICTED'
