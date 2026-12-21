"""Regression: custom two-character avatar fallback must not break notifications.

No toast is shown and no sound is played: exercise both image renderers directly.
"""
import sys
import unittest


@unittest.skipUnless(sys.platform == "win32", "Windows popup renderer only")
class PopupAvatarFallbackTests(unittest.TestCase):
    def test_two_character_avatar_renders_native_and_legacy(self):
        import popup

        for characters in ("企微", "字😀"):
            with self.subTest(characters=characters):
                image = popup._render_native_card(
                    "测试应用", "可能有新消息", "light", True,
                    characters, None, "#FF9500")
                self.assertEqual((520, 176), image.size)
                legacy, _ = popup._render_banner(
                    "测试应用", "可能有新消息", "light", True,
                    characters, None, "#FF9500")
                self.assertEqual((476, 132), legacy.size)

    def test_single_character_avatar_still_renders(self):
        import popup

        image = popup._render_native_card(
            "测试应用", "可能有新消息", "light", True,
            "工", None, "#FF9500")
        self.assertEqual((520, 176), image.size)


if __name__ == "__main__":
    unittest.main()
