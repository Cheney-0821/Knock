"""UI-2B1 single-instance activation tests: no Win32 dependencies required."""
import sys
import types
import unittest
from unittest.mock import patch

import main


class TestActivation(unittest.TestCase):
    def setUp(self):
        main._SINGLE_INSTANCE_MUTEX = None
        main._SHOW_REQUEST_EVENT = None
        main._SHOW_EVENT_PREEXISTED = False

    def test_owner_publishes_event_before_mutex(self):
        order = []
        event = object()
        error = {'value': 0}
        def create_event(*args):
            order.append('event'); error['value'] = 0
            return event
        def create_mutex(*args):
            order.append('mutex'); error['value'] = 0
            return 'mutex'
        win32api = types.SimpleNamespace(GetLastError=lambda: error['value'])
        win32event = types.SimpleNamespace(CreateMutex=create_mutex, CreateEvent=create_event)
        winerror = types.SimpleNamespace(ERROR_ALREADY_EXISTS=183)
        with patch.dict(sys.modules, {'win32api': win32api, 'win32event': win32event,
                                      'winerror': winerror}):
            with patch.object(sys, 'argv', ['main.py']):
                self.assertTrue(main._acquire_single_instance())
        self.assertEqual(order, ['event', 'event', 'mutex'])
        self.assertIs(main._SHOW_REQUEST_EVENT, event)

    def test_duplicate_default_detects_existing_event(self):
        error = {'value': 0}
        win32api = types.SimpleNamespace(GetLastError=lambda: error['value'])
        def create_event(*args):
            error['value'] = 183
            return 'event'
        def create_mutex(*args):
            error['value'] = 183
            return 'mutex'
        win32event = types.SimpleNamespace(CreateMutex=create_mutex, CreateEvent=create_event)
        with patch.dict(sys.modules, {'win32api': win32api, 'win32event': win32event,
                                      'winerror': types.SimpleNamespace(ERROR_ALREADY_EXISTS=183)}):
            with patch.object(sys, 'argv', ['main.py']):
                self.assertFalse(main._acquire_single_instance())
        self.assertTrue(main._SHOW_EVENT_PREEXISTED)

    def test_second_process_never_signals_its_own_new_event(self):
        main._SHOW_REQUEST_EVENT = object()
        main._SHOW_EVENT_PREEXISTED = False
        with patch.object(sys, 'argv', ['main.py']):
            with patch.dict(sys.modules, {'win32event': None, 'win32api': None}):
                self.assertFalse(main._request_existing_winui())

    def test_existing_owner_signal_closes_handle(self):
        operations = []
        handle = object()
        main._SHOW_REQUEST_EVENT = object()
        main._SHOW_EVENT_PREEXISTED = True
        win32event = types.SimpleNamespace(
            OpenEvent=lambda *args: operations.append(('open',args)) or handle,
            SetEvent=lambda h: operations.append(('signal',h)))
        win32api = types.SimpleNamespace(CloseHandle=lambda h: operations.append(('close',h)))
        with patch.dict(sys.modules, {'win32event': win32event, 'win32api': win32api}):
            with patch.object(sys, 'argv', ['main.py']):
                self.assertTrue(main._request_existing_winui())
        self.assertEqual([item[0] for item in operations], ['open','signal','close'])
        self.assertEqual(operations[0][1][0], 0x0002)

    def test_tray_second_launch_does_not_signal_or_show_message(self):
        with patch.object(sys, 'argv', ['main.py','--tray']):
            with patch.object(main, '_acquire_single_instance', return_value=False):
                with patch.object(main, '_request_existing_winui') as activate:
                    with patch.object(main, '_notify_already_running') as notify:
                        self.assertEqual(main.run_application(), 0)
        activate.assert_not_called(); notify.assert_not_called()

    def test_explicit_legacy_owner_does_not_publish_winui_event(self):
        operations = []
        error = {'value': 0}
        win32event = types.SimpleNamespace(
            CreateEvent=lambda *args: self.fail('Legacy mode must not make WinUI event'),
            CreateMutex=lambda *args: operations.append('mutex') or 'mutex')
        win32api = types.SimpleNamespace(GetLastError=lambda: error['value'])
        winerror = types.SimpleNamespace(ERROR_ALREADY_EXISTS=183)
        with patch.dict(sys.modules, {'win32api': win32api, 'win32event': win32event,
                                      'winerror': winerror}):
            with patch.object(sys, 'argv', ['main.py','--legacy-tk']):
                self.assertTrue(main._acquire_single_instance())
        self.assertEqual(operations, ['mutex'])


if __name__ == '__main__':
    unittest.main()
