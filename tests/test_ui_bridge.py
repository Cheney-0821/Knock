"""Fast integration-contract tests. Run after copying product/*.py into the repo.

Python-only tests; no Tk root, desktop, or network outside 127.0.0.1.
"""
import copy
import json
from pathlib import Path
import tempfile
import threading
import time
import types
import unittest
import urllib.request
from unittest.mock import patch
import sys

sys.modules.setdefault('popup', types.SimpleNamespace(show_popup=lambda *args, **kw: None))
from ui_bridge_adapter import SettingsBridgeAdapter
from ui_bridge import UiBridge


class FakeApp:
    def __init__(self):
        self.cfg = {
            'targets': {'微信': 'Weixin.exe', 'QQ': 'QQ.exe'},
            'position': '右下', 'duration': 5, 'sound_enabled': False,
            'pin_until_click': False, 'dnd_enabled': False,
            'dnd_start': '09:00', 'dnd_end': '18:00', 'dnd_days': list(range(7)),
            'disabled_targets': []
        }
        self.monitoring = True

    def set_monitoring_from_ui(self, enabled):
        self.monitoring = enabled


class FakeRoot:
    def after(self, delay, fn):
        pass
    def winfo_exists(self):
        return 0


class TestAdapter(unittest.TestCase):
    def setUp(self):
        self.app = FakeApp()
        self.saves = []
        self.adapter = SettingsBridgeAdapter(self.app, lambda cfg: self.saves.append(copy.deepcopy(cfg)))

    def test_snapshot(self):
        s = self.adapter.handle({'action':'get_state'})
        self.assertEqual(len(s['targets']), 2)
        self.assertEqual(s['position'], '右下')

    def test_patch_keeps_unrelated_fields(self):
        self.adapter.handle({'action':'patch_settings','values':{'position':'左下', 'duration':7}})
        self.assertEqual(self.app.cfg['targets']['QQ'], 'QQ.exe')
        self.assertEqual(self.saves[-1]['duration'],7)

    def test_reject_invalid_day(self):
        with self.assertRaises(ValueError):
            self.adapter.handle({'action':'patch_settings','values':{'dnd_days':[0,7]}})

    def test_reject_bad_type(self):
        with self.assertRaises(ValueError):
            self.adapter.handle({'action':'patch_settings','values':{'duration':True}})

    def test_persist_enable_and_remove(self):
        result=self.adapter.handle({'action':'set_app_enabled','process_name':'qq.EXE','enabled':False})
        self.assertFalse(next(x for x in result['targets'] if x['process_name']=='QQ.exe')['enabled'])
        self.adapter.handle({'action':'remove_app','process_name':'QQ.exe'})
        self.assertNotIn('QQ',self.app.cfg['targets'])
        self.assertNotIn('qq.exe',self.app.cfg['disabled_targets'])

    def test_monitoring(self):
        self.assertFalse(self.adapter.handle({'action':'set_monitoring','enabled':False})['monitoring'])
        self.assertTrue(self.adapter.handle({'action':'set_monitoring','enabled':True})['monitoring'])

    def test_add_exe(self):
        # Stub legacy name map dependency for cross-platform contract testing.
        orig_settings_app = sys.modules.get('settings_app')
        try:
            sys.modules['settings_app'] = types.SimpleNamespace(EXE_TO_NAME={})
            with tempfile.TemporaryDirectory() as tmp:
                exe = Path(tmp) / 'CustomChat.exe'; exe.write_bytes(b'')
                s = self.adapter.handle({'action': 'add_app', 'path': str(exe)})
                self.assertTrue(any(x['process_name'] == 'CustomChat.exe' for x in s['targets']))
                with self.assertRaises(ValueError):
                    self.adapter.handle({'action': 'add_app', 'path': str(exe)})
        finally:
            if orig_settings_app is not None:
                sys.modules['settings_app'] = orig_settings_app
            else:
                sys.modules.pop('settings_app', None)


class TestLoopback(unittest.TestCase):
    def test_authorized_rpc_and_denied_rpc(self):
        b=UiBridge(FakeRoot(),lambda c: {'echo':c['action']})
        try:
            try:
                urllib.request.urlopen(urllib.request.Request(b.url, data=b'{}',method='POST'),timeout=2)
                self.fail('unauthenticated request accepted')
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code,403)
            result=[]
            def call():
                req=urllib.request.Request(b.url,data=b'{"action":"get_state"}',method='POST',
                    headers={'X-Knock-Token':b.token,'Content-Type':'application/json'})
                with urllib.request.urlopen(req,timeout=5) as response:
                    result.append(json.loads(response.read()))
            t=threading.Thread(target=call);t.start()
            for _ in range(60):
                b._pump()
                if result:break
                time.sleep(.025)
            t.join(3)
            self.assertTrue(result and result[0]['ok'])
        finally:
            b.stop()

if __name__=='__main__': unittest.main()
