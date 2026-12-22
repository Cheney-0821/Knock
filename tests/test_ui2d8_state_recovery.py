"""Focused RPC check / downloader state lifetime regression tests."""
import importlib.util
import pathlib
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load_adapter():
    spec = importlib.util.spec_from_file_location('testable_update_adapter', ROOT / 'src' / 'ui_bridge_adapter.py')
    module = importlib.util.module_from_spec(spec)
    # No native HWND/COM imports for adapter unit tests; popup is not touched.
    with patch.dict(sys.modules, {'popup': types.ModuleType('popup')}):
        spec.loader.exec_module(module)
    return module.SettingsBridgeAdapter


class BridgeRecheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.Adapter = load_adapter()

    def test_accepting_check_clears_old_failed_feedback(self):
        checker = Mock()
        checker.start_check.return_value = True
        checker.snapshot.return_value = {'last_check_result': 'checking', 'current_version': '1.5.0'}
        downloader = Mock()
        downloader.snapshot.return_value = {'download_status': 'idle'}
        app = types.SimpleNamespace(_update_checker=checker,
                                    _update_downloader=downloader,
                                    cfg={'targets': {}}, monitoring=True)
        result = self.Adapter(app, lambda cfg: None).handle({'action': 'check_updates'})
        downloader.clear_finished_for_recheck.assert_called_once()
        self.assertEqual(result['update']['last_check_result'], 'checking')

    def test_rejected_check_keeps_download_lifetime_unchanged(self):
        checker = Mock()
        checker.start_check.return_value = False
        checker.snapshot.return_value = {'last_check_result': 'checking', 'current_version': '1.5.0'}
        downloader = Mock()
        downloader.snapshot.return_value = {'download_status': 'downloading'}
        app = types.SimpleNamespace(_update_checker=checker,
                                    _update_downloader=downloader,
                                    cfg={'targets': {}}, monitoring=True)
        self.Adapter(app, lambda cfg: None).handle({'action': 'check_updates'})
        downloader.clear_finished_for_recheck.assert_not_called()


if __name__ == '__main__':
    unittest.main()
