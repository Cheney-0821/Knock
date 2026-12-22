"""Focused update scheduler, predownload and upgrade-notice regression tests."""
from __future__ import annotations

import ast
import pathlib
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

from background_update import initial_delay, next_delay
from update_client import ReleaseInfo
from update_check_service import UpdateCheckService
from update_delivery_service import UpdateDeliveryService
from update_handoff import build_handoff_script
from update_state import UpdateStateStore

ROOT = pathlib.Path(__file__).resolve().parents[1]


def r(version='1.5.1'):
    return ReleaseInfo(version=version,
                       url=f'https://dl.cheneylab.cn/releases/v{version}/MsgNotifierSetup.exe',
                       sha256='a' * 64, size=1200000)


def await_status(svc, wanted, timeout=1):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if svc.snapshot()['download_status'] == wanted:
            return
        time.sleep(.005)
    raise AssertionError(f'expected {wanted}, found {svc.snapshot()}')


class BackgroundUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.exe = self.root/'setup.exe'
        self.exe.write_bytes(b'MZ' + b'0'*20)

    def test_startup_first_check_after_90_seconds(self):
        self.assertEqual(initial_delay(None), 90)

    def test_recent_check_does_not_refetch_immediately(self):
        now = datetime(2026,10,16,9,0,0)
        self.assertEqual(initial_delay((now-timedelta(hours=2)).strftime('%Y-%m-%d %H:%M:%S'), now=now), 36000)

    def test_recent_failed_check_retries_after_one_hour_not_twelve(self):
        now = datetime(2026, 10, 16, 9, 0)
        then = (now - timedelta(minutes=10)).strftime('%Y-%m-%d %H:%M:%S')
        self.assertEqual(initial_delay(then, failed=True, now=now), 3000)

    def test_cache_pending_update_revalidates_after_start(self):
        self.assertEqual(initial_delay('2026-10-16 08:00:00', available=True), 90)

    def test_clock_change_and_invalid_timestamp(self):
        now = datetime(2026,10,16,9,0)
        self.assertEqual(initial_delay('garbage', now=now), 90)
        self.assertEqual(initial_delay((now+timedelta(days=1)).strftime('%Y-%m-%d %H:%M:%S'), now=now), 90)

    def test_jitter_and_backoff(self):
        self.assertEqual(next_delay(failed=False, jitter_seconds=100), 12*3600+100)
        self.assertEqual(next_delay(failed=True, jitter_seconds=2000), 3600+900)
        self.assertEqual(next_delay(failed=True, jitter_seconds=-20), 3600)

    def test_real_check_completion_callback(self):
        done = threading.Event()
        got = []
        check = UpdateCheckService(self.root, current_version='1.5.0',
            fetch=lambda: r(), on_completed=lambda result, rel: (got.append((result, rel.version)),done.set()))
        self.assertTrue(check.start_check())
        self.assertTrue(done.wait(1))
        self.assertEqual(got, [('update_available', '1.5.1')])

    def test_failed_check_completion_callback_without_release(self):
        done = threading.Event()
        got = []
        def broken(): raise RuntimeError('network error')
        check = UpdateCheckService(self.root, current_version='1.5.0',
            fetch=broken, on_completed=lambda result, rel: (got.append((result, rel)),done.set()))
        self.assertTrue(check.start_check())
        self.assertTrue(done.wait(1))
        self.assertEqual(got, [('check_failed', None)])

    def test_download_from_verified_check_release_without_refetch(self):
        called = []
        done = threading.Event()
        svc = UpdateDeliveryService(self.root, current_version='1.5.0',
          fetch=lambda: (_ for _ in ()).throw(AssertionError('extra fetch')),
          download=lambda rel, **kwargs: (called.append(rel.version), self.exe)[1],
          verify=lambda *args: True, on_ready=lambda rel: done.set())
        self.assertTrue(svc.start_background_download(r()))
        self.assertTrue(done.wait(1))
        self.assertEqual(svc.snapshot()['download_status'], 'ready')
        self.assertEqual(called, ['1.5.1'])
        self.assertFalse(svc.start_background_download(r()))
        self.assertEqual(called, ['1.5.1'])

    def test_newer_release_replaces_only_finished_ready_cache(self):
        done = threading.Event()
        svc = UpdateDeliveryService(self.root, current_version='1.5.0',
          download=lambda rel, **kwargs: self.exe,
          verify=lambda *args: True, on_ready=lambda rel: done.set())
        self.assertTrue(svc.start_background_download(r('1.5.1')))
        self.assertTrue(done.wait(1))
        done.clear()
        # The previous worker may not yet have returned; retry once it has.
        time.sleep(.03)
        self.assertTrue(svc.start_background_download(r('1.5.2')))
        self.assertTrue(done.wait(1))
        self.assertEqual(svc.verified_ready_installer()[1].version, '1.5.2')

    def test_ready_survives_recheck_but_new_release_invalidates(self):
        done = threading.Event()
        svc = UpdateDeliveryService(self.root, current_version='1.5.0',
          download=lambda rel, **kwargs: self.exe, verify=lambda *args: True,
          on_ready=lambda rel: done.set())
        chosen = r('1.5.1')
        self.assertTrue(svc.start_background_download(chosen))
        self.assertTrue(done.wait(1))
        time.sleep(.02)
        self.assertFalse(svc.clear_finished_for_recheck())
        self.assertEqual(svc.snapshot()['download_status'], 'ready')
        svc.align_checked_release(chosen)
        self.assertEqual(svc.snapshot()['download_status'], 'ready')
        svc.align_checked_release(r('1.5.2'))
        self.assertEqual(svc.snapshot()['download_status'], 'idle')

    def test_active_download_not_interruptible_by_background(self):
        started, unblock = threading.Event(), threading.Event()
        def download(rel, **kwargs):
            started.set(); unblock.wait(1); return self.exe
        svc = UpdateDeliveryService(self.root, current_version='1.5.0',
              download=download, verify=lambda *args: True)
        self.assertTrue(svc.start_background_download(r()))
        self.assertTrue(started.wait(1))
        self.assertFalse(svc.start_background_download(r('1.5.2')))
        unblock.set();await_status(svc, 'ready')

    def test_version_upgrade_return_once(self):
        store = UpdateStateStore(self.root)
        state = store.load()
        state['current_version'] = '1.4.9'
        store.state_path.write_text(__import__('json').dumps(state),encoding='utf-8')
        self.assertTrue(store.reconcile_for_version('1.5.0'))
        self.assertFalse(store.reconcile_for_version('1.5.0'))

    def test_version_change_opens_winui_without_external_success_dialog(self):
        core = (ROOT / 'src' / 'headless_core.py').read_text(encoding='utf8')
        tree = ast.parse(core)
        self.assertIn('self._launch_initial = self._launch_initial or self._was_upgraded', core)
        self.assertIn('update_completed_after_version_change', core)
        self.assertIn('if self._launch_initial:\n            self._launch_winui()', core)
        self.assertNotIn('MsgNotifierUpdateNotice', core)
        self.assertNotIn('_show_upgrade_notice', core)
        self.assertNotIn('已更新至 v%s', core)
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'HeadlessCore')
        self.assertNotIn('_show_upgrade_notice', {node.name for node in cls.body if isinstance(node, ast.FunctionDef)})

    def test_handoff_shows_real_inno_progress(self):
        script = build_handoff_script(111,self.exe,self.exe,self.exe,'1.5.1')
        self.assertIn("@('/SILENT','/NORESTART','/RESTARTEXITCODE=3010')", script)
        self.assertNotIn('/VERYSILENT',script)
        self.assertNotIn('/SUPPRESSMSGBOXES',script)
        self.assertNotIn('MessageBox]::Show(\n        (\'消息通知助手已更新',script)
        self.assertIn('reboot_required_notice_shown',script)
        self.assertIn('recovery_restart_requested',script)

    def test_metered_detection_never_downloads_unless_unrestricted(self):
        import network_cost
        completed = mock.Mock(return_value=mock.Mock(returncode=0, stdout='Unrestricted\n'))
        with mock.patch.object(network_cost.os, 'name', 'nt'), mock.patch.object(network_cost.subprocess, 'run', completed):
            self.assertTrue(network_cost.allows_background_download())
        completed.return_value.stdout = 'Fixed\n'
        with mock.patch.object(network_cost.os, 'name', 'nt'), mock.patch.object(network_cost.subprocess, 'run', completed):
            self.assertFalse(network_cost.allows_background_download())
        completed.return_value.stdout = 'UNKNOWN\n'
        with mock.patch.object(network_cost.os, 'name', 'nt'), mock.patch.object(network_cost.subprocess, 'run', completed):
            self.assertFalse(network_cost.allows_background_download())

    def test_rpc_auto_download_toggle_persists_boolean(self):
        import importlib.util
        import sys
        import types
        spec = importlib.util.spec_from_file_location('ui2e_test_adapter', ROOT / 'src' / 'ui_bridge_adapter.py')
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {'popup': types.ModuleType('popup')}):
            spec.loader.exec_module(module)
        SettingsBridgeAdapter = module.SettingsBridgeAdapter
        class FakeApp:
            cfg = {'targets': {}, 'auto_download_updates': True}
            monitoring = False
            def set_auto_download_updates(self, enabled):
                self.cfg['auto_download_updates'] = enabled
        fake = FakeApp()
        adapter = SettingsBridgeAdapter(fake, lambda cfg: None)
        self.assertFalse(adapter.handle({'action': 'set_auto_download_updates', 'enabled': False})['update']['auto_download_updates'])
        with self.assertRaises(ValueError):
            adapter.handle({'action': 'set_auto_download_updates', 'enabled': 'false'})

    def test_ui_control_wired(self):
        xaml=(ROOT/'ui_winui/Knock.UI/Pages/AboutPage.xaml').read_text(encoding='utf8')
        cs=(ROOT/'ui_winui/Knock.UI/Pages/AboutPage.xaml.cs').read_text(encoding='utf8')
        client=(ROOT/'ui_winui/Knock.UI/Services/CoreClient.cs').read_text(encoding='utf8')
        self.assertIn('AutoDownloadCheckBox',xaml)
        self.assertIn('set_auto_download_updates',cs)
        self.assertIn('auto_download_updates',client)


if __name__=='__main__':unittest.main()
