"""APP-2: avatar sizing and Windows icon-location regression.

Tests are silent; they do not show notification windows or launch applications.
"""
from __future__ import annotations

from pathlib import Path
import sys
import types
from unittest.mock import patch
import tempfile
import unittest

from PIL import Image, ImageDraw

import app_icons
if sys.platform != 'win32':
    sys.modules.setdefault('popup', types.ModuleType('popup'))
from ui_bridge_adapter import SettingsBridgeAdapter
from app_registration import AppCandidate


class IconQualityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_existing_128px_content_fills_256px_canvas(self):
        old = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
        ImageDraw.Draw(old).ellipse((64, 64, 191, 191), fill='#07c160')
        new = app_icons._avatar_content(old, crop_transparency=True)
        self.assertEqual((256, 256), new.size)
        box = new.getchannel('A').getbbox()
        self.assertGreaterEqual(box[2] - box[0], 235)
        self.assertGreaterEqual(box[3] - box[1], 235)
        self.assertEqual((0, 0, 0, 0), new.getpixel((0, 0)))

    def test_original_small_artwork_is_not_left_as_small_centered_tile(self):
        small = Image.new('RGBA', (128, 128), '#1677FF')
        tile = app_icons._avatar_content(small)
        self.assertEqual((256, 256), tile.size)
        box = tile.getchannel('A').getbbox()
        self.assertGreaterEqual(box[2] - box[0], 245)

    def test_icon_location_resource_id_parsed(self):
        self.assertEqual(('C:/Apps/icons.dll', -101),
                         app_icons._icon_resource('"C:/Apps/icons.dll",-101'))
        self.assertEqual(('C:/Apps/app.exe', 0),
                         app_icons._icon_resource('C:/Apps/app.exe,0'))
        self.assertEqual(('C:/Apps/test.ico', 0),
                         app_icons._icon_resource('C:/Apps/test.ico'))

    def test_shortcut_icon_index_preferred_over_default_exe(self):
        exe = self.root / 'App.exe'
        resource = self.root / 'Icons.dll'
        exe.write_bytes(b'MZ')
        resource.write_bytes(b'MZ')
        calls = []

        def pretend_extract(path, out, *, size, index):
            calls.append((path, size, index))
            Image.new('RGBA', (size, size), '#123456').save(out)
            return True

        with patch.object(app_icons, 'ICONS_DIR', str(self.root / 'cache')):
            with patch('win_utils.extract_icon', side_effect=pretend_extract):
                avatar = app_icons.extract_local_avatar(
                    'App', str(exe), str(resource) + ',-28')
        self.assertIsNotNone(avatar)
        self.assertTrue(Path(avatar).exists())
        self.assertEqual([(str(resource), 256, -28)], calls)

    @unittest.skipUnless(__import__('sys').platform == 'win32',
                         'Windows popup PIL renderer only')
    def test_old_cached_icon_is_full_size_in_native_popup(self):
        import popup
        png = self.root / 'legacy.png'
        image = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
        ImageDraw.Draw(image).rectangle((64, 64, 191, 191), fill='#07c160')
        image.save(png)
        native_avatar = popup._popup_avatar_from_cache(str(png), 192)
        self.assertGreaterEqual(native_avatar.getchannel('A').getbbox()[2], 180)

    def test_user_custom_avatar_maintains_nontransparent_rectangle(self):
        src = self.root / 'custom.png'
        Image.new('RGBA', (80, 30), (12, 34, 56, 255)).save(src)
        with patch.object(app_icons, 'ICONS_DIR', str(self.root / 'cache')):
            path = app_icons.import_avatar('User selected', str(src))
        with Image.open(path) as im:
            self.assertEqual((256, 256), im.size)
            self.assertEqual((12, 34, 56), im.getpixel((128, 128))[:3])

    def test_legacy_target_relink_preserves_monitoring_rule(self):
        name = '微信'
        initial = {'targets': {name: 'Weixin.exe'},
                   'icons': {name: 'C:/old/manual-image.png'},
                   'disabled_targets': ['weixin.exe']}
        app = type('FakeApp', (), {'cfg': initial, 'monitoring': True,
                                   '_audio_session_processes': set()})()
        saved = []
        adapter = SettingsBridgeAdapter(app, lambda cfg: saved.append(dict(cfg)))
        choice = AppCandidate(name, 'Weixin.exe', str(self.root/'Weixin.exe'),
                              str(self.root/'微信.lnk'), '', 'direct')
        with patch('app_registration.resolve_app_file', return_value=choice), \
             patch('app_icons.extract_local_avatar', return_value='C:/cache/high-res.png'):
            adapter.handle({'action': 'reset_app_icon', 'process_name': 'Weixin.exe',
                            'path': str(self.root/'微信.lnk')})
        self.assertEqual({name: 'Weixin.exe'}, app.cfg['targets'])
        self.assertEqual(['weixin.exe'], app.cfg['disabled_targets'])
        self.assertEqual('C:/cache/high-res.png', app.cfg['icons'][name])
        self.assertEqual(str(self.root/'Weixin.exe'),
                         app.cfg['app_paths'][name]['executable_path'])
        self.assertEqual('direct', app.cfg['app_paths'][name]['resolution'])
        self.assertEqual(1, len(saved))

    def test_legacy_relink_rejects_wrong_exe_without_changing_avatar(self):
        initial = {'targets': {'微信': 'Weixin.exe'},
                   'icons': {'微信': 'C:/old/custom.png'}}
        app = type('FakeApp', (), {'cfg': initial, 'monitoring': True,
                                   '_audio_session_processes': set()})()
        saved = []
        adapter = SettingsBridgeAdapter(app, lambda cfg: saved.append(dict(cfg)))
        wrong = AppCandidate('QQ', 'QQ.exe', str(self.root/'QQ.exe'),
                             str(self.root/'QQ.lnk'), '', 'direct')
        with patch('app_registration.resolve_app_file', return_value=wrong), \
             patch('app_icons.extract_local_avatar') as extract:
            with self.assertRaisesRegex(ValueError, 'avatar_source_process_mismatch'):
                adapter.handle({'action': 'reset_app_icon', 'process_name': 'Weixin.exe',
                                'path': str(self.root/'QQ.lnk')})
            extract.assert_not_called()
        self.assertEqual('C:/old/custom.png', app.cfg['icons']['微信'])
        self.assertNotIn('app_paths', app.cfg)
        self.assertEqual([], saved)

    def test_legacy_without_path_requires_relink_and_keeps_avatar(self):
        initial = {'targets': {'微信': 'Weixin.exe'},
                   'icons': {'微信': 'C:/old/avatar.png'}}
        app = type('FakeApp', (), {'cfg': initial, 'monitoring': True,
                                   '_audio_session_processes': set()})()
        adapter = SettingsBridgeAdapter(app, lambda cfg: self.fail('saved unexpectedly'))
        with self.assertRaisesRegex(ValueError, 'avatar_source_missing_select_shortcut'):
            adapter.handle({'action': 'reset_app_icon', 'process_name': 'Weixin.exe'})
        self.assertEqual('C:/old/avatar.png', app.cfg['icons']['微信'])


if __name__ == '__main__':
    unittest.main()
