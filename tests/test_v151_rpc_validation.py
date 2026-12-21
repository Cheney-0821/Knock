"""RPC UI validation errors and malformed JSON stay distinguishable."""
import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from ui_bridge import UiBridge


class RpcValidationTests(unittest.TestCase):
    def test_validation_error_is_not_invalid_json(self):
        for error in ('shortcut_requires_process_selection',
                      'avatar_source_process_mismatch'):
            with self.subTest(error=error):
                def dispatch(_request):
                    raise ValueError(error)
                bridge = UiBridge(None, dispatch)
                finish = threading.Event()
                def owner():
                    while not finish.is_set():
                        bridge.pump_pending()
                        time.sleep(0.005)
                thread = threading.Thread(target=owner, daemon=True)
                thread.start()
                try:
                    request = urllib.request.Request(
                        bridge.url, data=b'{"action":"add_app"}', method='POST',
                        headers={'X-Knock-Token': bridge.token})
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        urllib.request.urlopen(request, timeout=2)
                    self.assertEqual(400, ctx.exception.code)
                    response = json.load(ctx.exception)
                    self.assertEqual(error, response['error'])
                finally:
                    finish.set()
                    thread.join(1)
                    bridge.stop()

    def test_bad_json_still_reports_invalid_json(self):
        bridge = UiBridge(None, lambda _request: {})
        try:
            request = urllib.request.Request(
                bridge.url, data=b'{broken', method='POST',
                headers={'X-Knock-Token': bridge.token})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(request, timeout=2)
            self.assertEqual('invalid_json', json.load(ctx.exception)['error'])
        finally:
            bridge.stop()


if __name__ == '__main__':
    unittest.main()
