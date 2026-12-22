"""UI-2D1A: verify real HeadlessCore._shutdown behavior without Win32 dependencies.

Extract the production method's AST to avoid importing desktop-only COM/pystray.
"""
import ast
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_shutdown():
    tree = ast.parse((ROOT / 'src' / 'headless_core.py').read_text(encoding='utf-8'))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'HeadlessCore')
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == '_shutdown')
    ns = {'subprocess': subprocess}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(ROOT / 'src' / 'headless_core.py'), 'exec'), ns)
    return ns['_shutdown']


class FakeProc:
    def __init__(self, stuck=False):
        self.pid = 2417
        self.stuck = stuck
        self.calls = []
        self.killed = False

    def poll(self):
        self.calls.append('poll')
        return None

    def terminate(self):
        self.calls.append('terminate')

    def wait(self, timeout):
        self.calls.append(('wait', timeout))
        if self.stuck and not self.killed:
            raise subprocess.TimeoutExpired('Knock.UI.exe', timeout)
        return 0

    def kill(self):
        self.calls.append('kill')
        self.killed = True


class FakeCore:
    def __init__(self, proc):
        self.monitoring = True
        self._monitor_generation = 0
        self._ui_proc = proc
        self._update_downloader = type('Downloader', (), {'cancel': lambda _self: None})()
        self._ui_bridge = type('Bridge', (), {'stop': lambda _self: None})()
        self.tray = None
        self.events = []
        self._app_log = type('Logger', (), {'record': lambda _self, key, **kw: self.events.append((key, kw))})()


class ShutdownTests(unittest.TestCase):
    def test_waits_for_normal_winui_exit_before_return(self):
        proc = FakeProc()
        load_shutdown()(FakeCore(proc))
        self.assertEqual(proc.calls, ['poll', 'terminate', ('wait', 5)])

    def test_bounded_timeout_for_stuck_frontend(self):
        proc = FakeProc(stuck=True)
        owner = FakeCore(proc)
        load_shutdown()(owner)
        self.assertEqual(proc.calls, ['poll', 'terminate', ('wait', 5), 'kill', ('wait', 3)])
        self.assertIn(('winui_shutdown_timeout', {'pid': proc.pid}), owner.events)


if __name__ == '__main__':
    unittest.main()
