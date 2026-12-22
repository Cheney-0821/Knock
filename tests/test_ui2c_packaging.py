"""Static/staging checks for UI-2C1; no dotnet/Inno required to run tests."""
from __future__ import annotations
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('installer_builder', ROOT / 'scripts' / 'build_installer.py')
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


class PackagingTests(unittest.TestCase):
    def publish(self, root: Path, coreclr=True):
        root.mkdir(parents=True, exist_ok=True)
        for name in ['Knock.UI.exe', 'Microsoft.ui.xaml.dll',
                     'Knock.UI.runtimeconfig.json'] + (['coreclr.dll'] if coreclr else []):
            (root / name).write_text('test')
        for name in ['Knock.UI.pri', 'App.xbf', 'MainWindow.xbf',
                     'Pages/OverviewPage.xbf', 'Pages/AppsPage.xbf',
                     'Pages/AppearancePage.xbf', 'Pages/QuietPage.xbf',
                     'Pages/AboutPage.xbf']:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('test')
        for i in range(24):
            (root / f'dependency{i}.dll').write_text('test')

    def test_framework_dependent_output_must_be_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'publish'
            self.publish(p, coreclr=False)
            with self.assertRaisesRegex(RuntimeError, 'NOT self-contained'):
                mod.verify_winui_publish(p)

    def test_combined_layout_matches_headless_core_frozen_lookup(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            publish = base / 'publish'
            self.publish(publish)
            dist = base / 'dist'
            (dist / '_internal').mkdir(parents=True)
            (dist / mod.APP_EXE).write_text('test')
            result = mod.stage_winui(publish, dist)
            self.assertEqual(result, dist / '_internal' / 'ui_winui' / 'Knock.UI')
            self.assertTrue((result / 'coreclr.dll').is_file())
            self.assertTrue((result / 'Knock.UI.exe').is_file())

    def test_missing_app_pri_must_block_publish(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'publish'
            self.publish(p)
            (p / 'Knock.UI.pri').unlink()
            with self.assertRaisesRegex(RuntimeError, r'WinUI compiled resource missing: Knock\.UI\.pri'):
                mod.verify_winui_publish(p)

    def test_missing_app_xbf_must_block_publish(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'publish'
            self.publish(p)
            (p / 'App.xbf').unlink()
            with self.assertRaisesRegex(RuntimeError, r'WinUI compiled resource missing: App\.xbf'):
                mod.verify_winui_publish(p)

    def test_missing_nested_page_xbf_must_block_publish(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'publish'
            self.publish(p)
            (p / 'Pages' / 'AppsPage.xbf').unlink()
            with self.assertRaisesRegex(RuntimeError, 'WinUI compiled resource missing: Pages/AppsPage.xbf'):
                mod.verify_winui_publish(p)

    def test_stage_preserves_nested_page_resources(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            publish = base / 'publish'
            self.publish(publish)
            dist = base / 'dist'
            (dist / '_internal').mkdir(parents=True)
            (dist / mod.APP_EXE).write_text('test')
            staged = mod.stage_winui(publish, dist)
            self.assertTrue((staged / 'Knock.UI.pri').is_file())
            self.assertTrue((staged / 'App.xbf').is_file())
            self.assertTrue((staged / 'Pages' / 'AppsPage.xbf').is_file())

    def test_refuse_stale_stage(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            publish = base / 'publish'
            self.publish(publish)
            dist = base / 'dist'
            (dist / '_internal').mkdir(parents=True)
            (dist / mod.APP_EXE).write_text('test')
            mod.stage_winui(publish, dist)
            with self.assertRaisesRegex(RuntimeError, 'Stale WinUI stage'):
                mod.stage_winui(publish, dist)

    def test_setup_keeps_upgrade_identity_and_closes_both(self):
        text = (ROOT / 'packaging' / 'setup.iss').read_text(encoding='utf-8')
        ver = mod.APP_VERSION
        for token in ('AppId=CheneyMsgNotifier', 'UsePreviousAppDir=yes',
                      'AppName=Knock', f'AppVersion={ver}', 'Knock.UI.exe', 'Knock.exe',
                      'MsgNotifier.UI0.exe', '消息通知助手.exe',
                      'Setup', '{userappdata}', f'VersionInfoVersion={ver}.0'):
            self.assertIn(token, text)
        self.assertNotIn('DelTree(ExpandConstant(\'{app}\')', text)

    def test_builder_does_not_change_code_or_release_state(self):
        text = (ROOT / 'scripts' / 'build_installer.py').read_text(encoding='utf-8')
        self.assertIn('--self-contained', text)
        self.assertIn('WindowsAppSDKSelfContained=true', text)
        self.assertNotIn('git push', text)
        self.assertNotIn('latest.json', text)


if __name__ == '__main__':
    unittest.main()
