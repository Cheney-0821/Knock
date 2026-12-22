"""Fast isolated delivery/handoff contract tests (no Windows install)."""
from __future__ import annotations

import pathlib
import tempfile
import threading
import time
import unittest
from unittest import mock

from update_client import ReleaseInfo, UpdateCancelledError
from update_delivery_service import UpdateDeliveryService
from update_handoff import build_handoff_script


def release(version='1.5.0'):
    return ReleaseInfo(version=version,
                       url=f'https://dl.cheneylab.cn/releases/v{version}/MsgNotifierSetup.exe',
                       sha256='a' * 64, size=1_100_000)


def wait_final(service, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        status = service.snapshot()['download_status']
        if status not in ('preparing', 'downloading'):
            return status
        time.sleep(0.01)
    raise AssertionError('Worker did not finish')


class UpdateDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = pathlib.Path(self.tmp.name) / 'test.exe'
        self.path.write_bytes(b'MZ' + b'0' * 16)

    def create(self, **kwargs):
        return UpdateDeliveryService(self.tmp.name, current_version='1.4.7', **kwargs)

    def test_verified_download_ready(self):
        service = self.create(fetch=lambda: release(),
                              download=lambda r, **kw: self.path,
                              verify=lambda path, info: path == self.path)
        self.assertTrue(service.start_download())
        self.assertEqual(wait_final(service), 'ready')
        self.assertEqual(service.snapshot()['download_total_bytes'], 1_100_000)
        self.assertEqual(service.verified_ready_installer()[0], self.path)

    def test_no_install_before_verified_ready(self):
        service = self.create(fetch=lambda: release(),
                              download=lambda r, **kw: self.path,
                              verify=lambda *args: False)
        with self.assertRaises(ValueError): service.verified_ready_installer()
        self.assertTrue(service.start_download())
        self.assertEqual(wait_final(service), 'failed')
        with self.assertRaises(ValueError): service.verified_ready_installer()

    def test_never_download_equal_or_older(self):
        downloaded = []
        service = self.create(fetch=lambda: release('1.4.7'),
                              download=lambda r, **kw: downloaded.append(r))
        self.assertTrue(service.start_download())
        self.assertEqual(wait_final(service), 'failed')
        self.assertEqual(downloaded, [])

    def test_cancel(self):
        started = threading.Event()
        def long_download(release, *, cancel, progress):
            started.set()
            while not cancel(): time.sleep(.005)
            raise UpdateCancelledError('cancel')
        service = self.create(fetch=lambda: release(), download=long_download)
        self.assertTrue(service.start_download())
        self.assertTrue(started.wait(1))
        self.assertTrue(service.cancel())
        self.assertEqual(wait_final(service), 'cancelled')
        with self.assertRaises(ValueError): service.verified_ready_installer()

    def test_prevent_simultaneous_download(self):
        gate = threading.Event()
        started = threading.Event()
        def delayed(release, *, cancel, progress):
            started.set();gate.wait(1)
            return self.path
        service = self.create(fetch=lambda: release(), download=delayed,
                              verify=lambda *args: True)
        self.assertTrue(service.start_download())
        self.assertTrue(started.wait(1))
        self.assertFalse(service.start_download())
        gate.set()
        self.assertEqual(wait_final(service), 'ready')
        service.mark_installing()
        self.assertFalse(service.start_download())

    def test_recheck_clears_finished_failure_and_allows_retry(self):
        service = self.create(fetch=lambda: release(),
                              download=lambda release, **kw: self.path,
                              verify=lambda path, info: path == self.path)
        service.fail_install('previous_error')
        self.assertTrue(service.clear_finished_for_recheck())
        self.assertEqual(service.snapshot()['download_status'], 'idle')
        self.assertIsNone(service.snapshot()['download_error'])
        self.assertTrue(service.start_download())
        self.assertEqual(wait_final(service), 'ready')

    def test_recheck_never_discards_active_download_or_installer(self):
        started = threading.Event()
        def download(release, *, cancel, progress):
            started.set()
            while not cancel(): time.sleep(.005)
            raise UpdateCancelledError('cancel')
        service = self.create(fetch=lambda: release(), download=download)
        self.assertTrue(service.start_download())
        self.assertTrue(started.wait(1))
        self.assertFalse(service.clear_finished_for_recheck())
        self.assertEqual(service.snapshot()['download_status'], 'downloading')
        service.cancel()
        self.assertEqual(wait_final(service), 'cancelled')

    def test_installer_success_launches_visible_app_not_silent_tray(self):
        script = build_handoff_script(123, self.path, self.path, self.path,
                                      target_version='1.5.0')
        success = script.split('if ($p.ExitCode -eq 0) {', 1)[1].split('} elseif ($p.ExitCode -eq 3010)', 1)[0]
        self.assertIn('Start-Process -FilePath $app -PassThru', success)
        self.assertNotIn("@('--tray')", success)
        self.assertNotIn('update_success_notice_shown', success)
        self.assertIn('restart_visible_requested', success)
        self.assertIn("$targetVersion = '1.5.0'", script)

    def test_handoff_quotes_paths_and_waits_for_owner(self):
        target = pathlib.Path("C:/a'b/setup.exe")
        expected_quoted = str(target).replace("'", "''")
        script = build_handoff_script(123, target,
                                      pathlib.Path('C:/Program Files/app.exe'),
                                      pathlib.Path('C:/logs/updater.log'))
        self.assertIn(expected_quoted, script)
        self.assertIn('Get-Process -Id 123', script)
        self.assertIn('Wait-Process -Id 123', script)
        self.assertIn("$p.ExitCode -eq 0", script)
        self.assertIn("'--tray'", script)

    def test_handoff_uses_no_dev_install(self):
        from update_handoff import launch_update_handoff
        with self.assertRaises(RuntimeError):
            launch_update_handoff(owner_pid=1, installer=self.path,
                                  app_exe=self.path, log_file=self.path)

    def test_installer_does_not_globally_taskkill(self):
        iss = (pathlib.Path(__file__).resolve().parents[1] / 'packaging' / 'setup.iss').read_text(encoding='utf-8')
        self.assertNotIn("Exec(ExpandConstant('{sys}\\taskkill.exe')", iss)
        self.assertIn('CloseApplications=yes', iss)

    def test_failed_installer_restores_tray_without_rerunning_installer(self):
        script = build_handoff_script(123, self.path, self.path, self.path)
        self.assertIn('function RecoverAfterFailure', script)
        self.assertIn('recovery_restart_requested', script)
        self.assertIn('if (-not $ownerExited)', script)
        self.assertIn('Installer returned nonzero exit code:', script)
        self.assertIn('recovery_executable_missing', script)
        self.assertIn('Wait-Process -Id 123 -Timeout 90', script)
        self.assertIn('RecoverAfterFailure', script.split('} catch {')[-1])

    def test_reboot_required_is_not_treated_as_completed_install(self):
        script = build_handoff_script(123, self.path, self.path, self.path)
        self.assertIn("'/RESTARTEXITCODE=3010'", script)
        self.assertIn('elseif ($p.ExitCode -eq 3010)', script)
        self.assertIn('reboot_required_no_automatic_restart', script)
        self.assertEqual(script.count("LogMsg 'restart_visible_requested'"), 1)

    def test_reboot_required_displays_visible_prompt_without_auto_reboot(self):
        script = build_handoff_script(123, self.path, self.path, self.path)
        notice = script.split('function NotifyRebootRequired {', 1)[1].split('\ntry {\n  $owner', 1)[0]
        self.assertIn('Add-Type -AssemblyName System.Windows.Forms', notice)
        self.assertIn('[System.Windows.Forms.MessageBox]::Show(', notice)
        self.assertIn('请保存工作并手动重启电脑', notice)
        self.assertIn('reboot_required_notice_shown', notice)
        branch = script.split('elseif ($p.ExitCode -eq 3010) {', 1)[1].split('} else {', 1)[0]
        self.assertIn('NotifyRebootRequired', branch)
        self.assertNotIn('Start-Process -FilePath $app', branch)
        self.assertNotIn('Restart-Computer', script)
        self.assertNotIn('shutdown.exe', script.lower())

    def test_reboot_notice_failure_only_logs_and_never_retries_installer(self):
        script = build_handoff_script(123, self.path, self.path, self.path)
        notice = script.split('function NotifyRebootRequired {', 1)[1].split('\ntry {\n  $owner', 1)[0]
        self.assertIn('reboot_required_notice_failed:', notice)
        self.assertNotIn('RecoverAfterFailure', notice)
        self.assertNotIn('Start-Process -FilePath $installer', notice)

    def test_restart_manager_includes_dll_files(self):
        iss = (pathlib.Path(__file__).resolve().parents[1] / 'packaging' / 'setup.iss').read_text(encoding='utf-8')
        self.assertIn('CloseApplicationsFilter=*.exe,*.dll,*.chm', iss)
        self.assertIn('RestartApplications=no', iss)


if __name__ == '__main__': unittest.main()
