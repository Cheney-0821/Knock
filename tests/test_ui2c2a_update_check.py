import threading
import json
import tempfile
from pathlib import Path
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from update_check_service import UpdateCheckService
from update_state import UpdateStateStore
from version import APP_VERSION


class UpdateCheckTests(unittest.TestCase):
    def build(self, fetch, version='1.4.7'):
        store = MagicMock()
        state = {'last_check_result': 'never_checked'}
        def started(): state['last_check_result'] = 'checking'
        def success(**kw): state.update(kw); state['last_check_result'] = kw['result']
        def failure(error): state['last_check_result'] = 'check_failed'; state['error'] = str(error)
        store.load.side_effect = lambda: dict(state)
        store.record_check_started.side_effect = started
        store.record_check_success.side_effect = success
        store.record_check_failed.side_effect = failure
        return UpdateCheckService('.', fetch=fetch, store=store, current_version=version), store

    def wait(self, service):
        end = time.monotonic() + 3
        while service.snapshot()['last_check_result'] == 'checking' and time.monotonic() < end:
            time.sleep(.01)
        self.assertNotEqual(service.snapshot()['last_check_result'], 'checking')

    def test_version_upgrade_clears_stale_available_state_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / 'update_state.json'
            state_file.write_text(json.dumps({
                'current_version': '1.4.9', 'last_check_result': 'update_available',
                'latest_version': '1.5.0', 'last_check_at': '2026-10-15 14:02:34',
                'error': None
            }), encoding='utf-8')
            store = UpdateStateStore(Path(tmp))
            service = UpdateCheckService(tmp, store=store, current_version=APP_VERSION)
            self.assertEqual(service.snapshot()['last_check_result'], 'never_checked')
            persisted = json.loads(state_file.read_text(encoding='utf-8'))
            self.assertEqual(persisted['current_version'], APP_VERSION)
            self.assertIsNone(persisted['latest_version'])
            self.assertEqual(persisted['last_check_result'], 'never_checked')
            self.assertTrue((Path(tmp) / 'update.log').exists())

    def test_equal_version_with_stale_available_is_not_downloadable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'update_state.json'
            path.write_text(json.dumps({'current_version':'1.5.0',
                'last_check_result':'update_available', 'latest_version':'1.5.0'}),
                encoding='utf-8')
            svc = UpdateCheckService(tmp, current_version='1.5.0')
            self.assertNotEqual(svc.snapshot()['last_check_result'], 'update_available')

    def test_previous_version_already_newer_than_stored_latest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'update_state.json'
            path.write_text(json.dumps({'current_version':'1.4.7',
                'last_check_result':'update_available', 'latest_version':'1.4.9'}),
                encoding='utf-8')
            svc = UpdateCheckService(tmp, current_version='1.5.0')
            self.assertEqual(svc.snapshot()['last_check_result'], 'never_checked')

    def test_new_version(self):
        svc, store = self.build(lambda: SimpleNamespace(version='1.5.0', notes_url='', url='https://example.test'))
        self.assertTrue(svc.start_check()); self.wait(svc)
        self.assertEqual(svc.snapshot()['last_check_result'], 'update_available')
        store.record_check_success.assert_called_once()

    def test_equal_version(self):
        svc, _ = self.build(lambda: SimpleNamespace(version='1.4.7', notes_url='', url='https://example.test'))
        self.assertTrue(svc.start_check()); self.wait(svc)
        self.assertEqual(svc.snapshot()['last_check_result'], 'no_update')

    def test_online_older(self):
        svc, _ = self.build(lambda: SimpleNamespace(version='1.4.6', notes_url='', url='https://example.test'))
        self.assertTrue(svc.start_check()); self.wait(svc)
        self.assertEqual(svc.snapshot()['last_check_result'], 'current_newer_than_latest')

    def test_exception(self):
        def fail(): raise RuntimeError('offline')
        svc, store = self.build(fail)
        self.assertTrue(svc.start_check()); self.wait(svc)
        self.assertEqual(svc.snapshot()['last_check_result'], 'check_failed')
        store.record_check_failed.assert_called_once()

    def test_previous_process_interrupted_check_can_retry(self):
        svc, store = self.build(lambda: SimpleNamespace(
            version='1.4.7', notes_url='', url='https://example.test'))
        store.record_check_started()  # Persisted by a prior process, no live worker.
        self.assertEqual(svc.snapshot()['last_check_result'], 'check_failed')
        self.assertEqual(svc.snapshot()['error'], 'previous_check_interrupted')
        self.assertTrue(svc.start_check())
        self.wait(svc)
        self.assertEqual(svc.snapshot()['last_check_result'], 'no_update')

    def test_does_not_block_and_deduplicates(self):
        gate=threading.Event()
        svc,_=self.build(lambda: (gate.wait(3), SimpleNamespace(version='1.4.7', notes_url='', url='https://example.test'))[1])
        start=time.monotonic()
        self.assertTrue(svc.start_check())
        self.assertLess(time.monotonic()-start,.5)
        self.assertFalse(svc.start_check())
        gate.set(); self.wait(svc)
        self.assertEqual(svc.snapshot()['last_check_result'],'no_update')

if __name__ == '__main__': unittest.main()
