"""Platform-neutral unit tests for new app registration, avatar cache and RPC.

Windows IShellLink + WinUI drag events must be tested separately on Windows.
"""
from __future__ import annotations
import json
import os
import sys
import types
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from app_registration import resolve_app_file, validate_process_name
import app_icons
import core_settings
if sys.platform != 'win32':
    # Linux-only source-kit tests: Win32/Tk popup backend is not importable.
    sys.modules.setdefault('popup', types.ModuleType('popup'))
from ui_bridge_adapter import SettingsBridgeAdapter


class FakeApp:
    def __init__(self, cfg):
        self.cfg = cfg
        self.monitoring = True
        self._audio_session_processes = set()


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.exe = self.dir / 'Notepad.exe'
        self.exe.write_bytes(b'MZ test')
        self.link = self.dir / '记事本.lnk'
        self.link.write_bytes(b'fake lnk')

    def test_first_install_is_empty_and_config_dicts_are_not_shared(self):
        with patch.object(core_settings, 'SETTINGS_FILE', str(self.dir / 'missing.json')):
            a = core_settings.load_settings()
            b = core_settings.load_settings()
        self.assertEqual({}, a['targets'])
        a['targets']['x'] = 'x.exe'
        self.assertEqual({}, b['targets'])

    def test_existing_v150_app_list_is_preserved(self):
        path = self.dir / 'settings.json'
        path.write_text(json.dumps({'targets': {'微信': 'Weixin.exe', 'QQ': 'QQ.exe'},
                                    'icons': {'微信': 'C:/old/avatar.png'}}), encoding='utf8')
        with patch.object(core_settings, 'SETTINGS_FILE', str(path)):
            state = core_settings.load_settings()
        self.assertEqual(2, len(state['targets']))
        self.assertEqual('C:/old/avatar.png', state['icons']['微信'])
        with patch.object(core_settings, 'save') as save:
            core_settings.ensure_default_icons(state)
            save.assert_not_called()

    def test_direct_and_lnk_resolve_without_executing(self):
        direct = resolve_app_file(str(self.exe))
        self.assertEqual('Notepad.exe', direct.process_name)
        via_link = resolve_app_file(str(self.link),
                                    read_shortcut=lambda p: (str(self.exe), ''))
        self.assertEqual('记事本', via_link.display_name)
        self.assertEqual('Notepad.exe', via_link.process_name)

    def test_launcher_unknown_is_not_silently_assumed(self):
        launcher = self.dir / 'Update.exe'
        launcher.write_bytes(b'MZ')
        with self.assertRaisesRegex(ValueError, 'shortcut_requires_process_selection'):
            resolve_app_file(str(self.link),
                             read_shortcut=lambda p: (str(launcher), ''))

    def test_known_launcher_explicit_hint_needs_verification(self):
        launcher = self.dir / 'Update.exe'
        launcher.write_bytes(b'MZ')
        shortcut = self.dir / '微信.lnk'
        shortcut.write_bytes(b'lnk')
        result = resolve_app_file(str(shortcut),
                                  read_shortcut=lambda p: (str(launcher), ''))
        self.assertEqual('Weixin.exe', result.process_name)
        self.assertEqual('known_launcher', result.resolution)

    def test_process_name_cannot_be_path_or_shell_command(self):
        for name in ('C:/foo/bar.exe', 'foo.exe /kill', '../foo.exe', 'cmd.exe & whoami',
                     '', 'file.txt'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_process_name(name)

    def test_local_avatar_import_is_cached_not_linked(self):
        icon = self.dir / 'photo.png'
        Image.new('RGB', (120, 80), (20, 40, 60)).save(icon)
        with patch.object(app_icons, 'ICONS_DIR', str(self.dir / 'icons')):
            copied = Path(app_icons.import_avatar('测试', str(icon)))
        with Image.open(copied) as verified:
            self.assertEqual((256, 256), verified.size)
        icon.unlink()
        self.assertTrue(copied.is_file())

    def test_avatar_import_rejects_nonimage_or_huge_files(self):
        bad = self.dir / 'bad.png'; bad.write_text('not a png')
        with self.assertRaises(ValueError):
            app_icons.import_avatar('Bad', str(bad))
        huge = self.dir / 'too_big.png'; huge.write_bytes(b'X' * (app_icons.MAX_IMAGE_BYTES + 1))
        with self.assertRaises(ValueError):
            app_icons.import_avatar('Bad', str(huge))

    def test_adapter_add_edit_remove_and_status(self):
        app = FakeApp(core_settings.load_settings())
        app.cfg['targets'] = {}
        saves = []
        a = SettingsBridgeAdapter(app, lambda cfg: saves.append(json.loads(json.dumps(cfg))))
        with patch('app_icons.extract_local_avatar', return_value=None):
            state = a.handle({'action':'add_app','path':str(self.exe)})
        self.assertEqual('Notepad.exe', state['targets'][0]['process_name'])
        self.assertEqual('not_running', state['targets'][0]['status']) if not a._running_cache[1] else None
        edited = a.handle({'action':'edit_app', 'old_process_name':'Notepad.exe',
                           'process_name':'NewApp.exe', 'display_name':'New App',
                           'icon_char':'新', 'icon_color':'#445566'})
        self.assertEqual('New App', edited['targets'][0]['display_name'])
        self.assertEqual('#445566', app.cfg['icon_colors']['New App'])
        a.handle({'action':'remove_app','process_name':'NewApp.exe'})
        self.assertEqual({}, app.cfg['targets'])
        self.assertEqual({}, app.cfg['app_paths'])
        self.assertGreaterEqual(len(saves), 3)

    def test_manual_add_fallback(self):
        app = FakeApp({'targets': {}, 'icons': {}})
        a = SettingsBridgeAdapter(app, lambda _: None)
        state = a.handle({'action': 'add_app_process',
                          'display_name': '自定义程序', 'process_name': 'Custom.exe'})
        self.assertEqual('manual', state['targets'][0]['resolution'])
        self.assertEqual('Custom.exe', app.cfg['targets']['自定义程序'])

    def test_duplicate_process_is_rejected(self):
        app = FakeApp({'targets':{'Note':'Notepad.exe'}, 'icons':{}})
        a = SettingsBridgeAdapter(app, lambda cfg: None)
        with self.assertRaisesRegex(ValueError,'already_monitored'):
            a.handle({'action':'add_app','path':str(self.exe)})

    def test_active_audio_status_is_not_called_proven_notification(self):
        app = FakeApp({'targets':{'Demo':'demo.exe'}, 'icons':{}})
        app._audio_session_processes = {'demo.exe'}
        a = SettingsBridgeAdapter(app,lambda _:None)
        self.assertEqual('audio_session',a.snapshot()['targets'][0]['status'])


if __name__ == '__main__':
    unittest.main()
