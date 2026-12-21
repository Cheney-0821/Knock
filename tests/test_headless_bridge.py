"""Cross-platform test of Tk-free RPC pumping and owner-thread serialization."""
import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from ui_bridge import UiBridge

class TestHeadlessBridge(unittest.TestCase):
    def test_headless_loopback(self):
        owner = threading.get_ident()
        observed = []
        def dispatch(cmd):
            observed.append(threading.get_ident())
            return {"action": cmd["action"]}
        bridge = UiBridge(None, dispatch)
        answer = []
        try:
            def client():
                req = urllib.request.Request(bridge.url, data=b'{"action":"get_state"}', method='POST',
                    headers={"X-Knock-Token": bridge.token})
                try:
                    with urllib.request.urlopen(req, timeout=4) as response:
                        answer.append(json.load(response))
                except Exception as exc:
                    answer.append(exc)
            thread = threading.Thread(target=client)
            thread.start()
            deadline = time.monotonic() + 4
            while thread.is_alive() and time.monotonic() < deadline:
                bridge.pump_pending()
                time.sleep(.01)
            thread.join(1)
            self.assertFalse(thread.is_alive())
            self.assertEqual(answer[0]["data"]["action"], "get_state")
            self.assertEqual(observed, [owner])
        finally:
            bridge.stop()

if __name__ == '__main__':
    unittest.main()
