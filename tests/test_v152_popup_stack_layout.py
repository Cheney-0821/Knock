"""Portable geometry regression; Python native runtime is Windows-specific."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / 'src' if (ROOT / 'src').is_dir() else ROOT
sys.path.insert(0, str(SOURCE_ROOT))
from popup_stack_layout import anchor_position, slot_position


class TestThreeSlotLayout(unittest.TestCase):
    WORK = (0, 0, 1920, 1040)
    IMG = (520, 176)
    CARD = (40, 36, 440, 96)

    def test_latest_has_inset_card(self):
        x, y = anchor_position('右上', *self.IMG, self.CARD,
                               self.WORK, 1.0)
        self.assertEqual((x, y), (1920 - 56 - 480, 64 - 36))
        self.assertEqual((1920 - (x + 480), y + 36), (56, 64))

    def test_three_slots_move_inward_and_never_clip(self):
        x, y = anchor_position('右上', *self.IMG, self.CARD,
                               self.WORK, 1.0)
        slots = [slot_position(x, y, depth, '右上', 1,
                  work_rect=self.WORK, image_size=self.IMG)
                 for depth in range(3)]
        self.assertEqual(slots, [(x, y), (x - 12, y + 12),
                                 (x - 24, y + 24)])
        for px, py in slots:
            self.assertGreaterEqual(px, 0)
            self.assertGreaterEqual(py, 0)
            self.assertLessEqual(px + 520, 1920)

    def test_negative_origin_secondary_monitor(self):
        work = (-1920, -100, 0, 940)
        x, y = anchor_position('右上', *self.IMG, self.CARD, work, 1.5)
        self.assertEqual((x, y), (-84 - 480, -100 + 96 - 36))
        for depth in range(3):
            px, py = slot_position(x, y, depth, '右上', 1.5,
                       work_rect=work, image_size=self.IMG)
            self.assertGreaterEqual(px, work[0])
            self.assertGreaterEqual(py, work[1])
            self.assertLessEqual(px + self.IMG[0], work[2])
            self.assertLessEqual(py + self.IMG[1], work[3])

    def test_low_resolution_clamps_image_and_shadow(self):
        rect = (0, 0, 700, 280)
        x, y = anchor_position('右上', *self.IMG, self.CARD, rect, 1.5)
        for depth in range(3):
            px, py = slot_position(x, y, depth, '右上', 1.5,
                      work_rect=rect, image_size=self.IMG)
            self.assertTrue(0 <= px <= 180)
            self.assertTrue(0 <= py <= 104)

    def test_other_corners_remain_supported(self):
        for position in ('左上','左下','右下'):
            x,y=anchor_position(position,*self.IMG,self.CARD,self.WORK,1)
            px,py=slot_position(x,y,2,position,1,
                    work_rect=self.WORK,image_size=self.IMG)
            self.assertTrue(0<=px<=1400)
            self.assertTrue(0<=py<=864)

    def test_depth_is_capped_at_two(self):
        p=lambda n:slot_position(1300,70,n,'右上',1,
                work_rect=self.WORK,image_size=self.IMG)
        self.assertEqual(p(2),p(200))


class TestCodeInvariants(unittest.TestCase):
    def test_exactly_three_active_hwnd_and_bounded_pending(self):
        src=(SOURCE_ROOT/'popup_native.py').read_text(encoding='utf-8')
        self.assertIn('MAX_VISIBLE_POPUPS      = 3',src)
        self.assertIn('collections.deque(maxlen=MAX_PENDING_POPUPS)',src)
        self.assertIn('if self._waiting and len(self._stack) >= MAX_VISIBLE_POPUPS:',src)
        self.assertNotIn('_start_group_fade(',src)
        self.assertIn('self._start_fade(self._stack[0])',src)
        self.assertIn('REFLOW_TIMER_ID',src)


if __name__ == '__main__':
    unittest.main()

class TestNativeAdmission(unittest.TestCase):
    """Execute the actual native admission method with fake HWND creation.

    Works on Linux; Windows itself is still required for animation/UI testing.
    """
    def test_burst_cap_keeps_only_recent_pending(self):
        import ast
        import collections
        source = (SOURCE_ROOT / 'popup_native.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        cls = next(x for x in tree.body if isinstance(x, ast.ClassDef)
                   and x.name == 'NativePopupBackend')
        fn = next(x for x in cls.body if isinstance(x, ast.FunctionDef)
                  and x.name == '_pump_waiting')
        compiled = compile(ast.Module(body=[fn], type_ignores=[]), '<native>', 'exec')
        ns = {'MAX_VISIBLE_POPUPS': 3}
        exec(compiled, ns)

        class FakeBackend:
            _pump_waiting = ns['_pump_waiting']

            def __init__(self):
                self._waiting = collections.deque(maxlen=3)
                self._stack = []
                self._windows = {}
                self.created = []
                self.fading = []

            def _create_window(self, item):
                hwnd = item['seq']
                self.created.append(hwnd)
                self._windows[hwnd] = item
                self._stack.append(hwnd)

            def _start_fade(self, hwnd):
                if hwnd not in self.fading:
                    self.fading.append(hwnd)

            def finish_fade(self):
                hwnd = self.fading.pop(0)
                self._windows.pop(hwnd)
                self._stack.remove(hwnd)
                self._pump_waiting()

        b = FakeBackend()
        for seq in range(10):
            b._waiting.append({'seq': seq})
            b._pump_waiting()
            self.assertLessEqual(len(b._stack), 3)
            self.assertLessEqual(len(b._waiting), 3)
        self.assertEqual([n['seq'] for n in b._waiting], [7, 8, 9])
        for _ in range(8):
            if not b.fading:
                break
            b.finish_fade()
        self.assertEqual(b._stack, [7, 8, 9])
        self.assertEqual(len(b._waiting), 0)


if __name__ == '__main__':
    unittest.main()


class TestPrimaryMonitorSelection(unittest.TestCase):
    """Test actual _monitor_geometry body without importing Win32 on Linux."""

    def test_primary_selected_even_if_foreground_is_on_secondary(self):
        import ast
        import ctypes
        source = (SOURCE_ROOT / 'popup_native.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        fn = next(node for node in tree.body
                  if isinstance(node, ast.FunctionDef)
                  and node.name == '_monitor_geometry')

        class Point(ctypes.Structure):
            _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]

        class Rect(ctypes.Structure):
            _fields_ = [('left', ctypes.c_long), ('top', ctypes.c_long),
                        ('right', ctypes.c_long), ('bottom', ctypes.c_long)]

        class MonitorInfo(ctypes.Structure):
            _fields_ = [('cbSize', ctypes.c_uint32), ('rcMonitor', Rect),
                        ('rcWork', Rect), ('dwFlags', ctypes.c_uint32)]

        class FakeUser32:
            def __init__(self):
                self.point = None
                self.flags = None

            def GetForegroundWindow(self):
                raise AssertionError('must never consult foreground window')

            def MonitorFromWindow(self, *_):
                raise AssertionError('must never choose by window')

            def MonitorFromPoint(self, point, flags):
                self.point = (point.x, point.y)
                self.flags = flags
                return 11  # primary handle; secondary handle would be 22

            def GetMonitorInfoW(self, monitor, ptr):
                if monitor != 11:
                    raise AssertionError('not primary')
                ptr._obj.rcWork = Rect(0, 40, 1920, 1040)
                ptr._obj.dwFlags = 1
                return True

        user32 = FakeUser32()
        namespace = dict(ctypes=ctypes, POINT=Point, RECT=Rect,
                         MONITORINFO=MonitorInfo, UINT=ctypes.c_uint32,
                         MONITOR_DEFAULTTOPRIMARY=1, user32=user32,
                         _shcore=None, SPI_GETWORKAREA=0)
        exec(compile(ast.Module(body=[fn], type_ignores=[]), '<geometry>', 'exec'), namespace)
        work, scale = namespace['_monitor_geometry']()
        self.assertEqual(user32.point, (0, 0))
        self.assertEqual(user32.flags, 1)
        self.assertEqual(work, (0, 40, 1920, 1040))
        self.assertEqual(scale, 1.0)
