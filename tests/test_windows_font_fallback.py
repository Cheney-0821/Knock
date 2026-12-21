"""Unit tests for Windows system-font discovery and Pillow fallback behavior."""
from __future__ import annotations

import os
import unittest
from unittest import mock

from win_utils import load_windows_font


class WindowsFontFallbackTests(unittest.TestCase):
    def _assert_first_font_candidate(self, options: dict, expected_name: str) -> None:
        marker = object()
        font_dir = r"C:\Windows\Fonts"

        with (
            mock.patch("win_utils._windows_font_dirs", return_value=[font_dir]),
            mock.patch("win_utils.os.path.isfile", return_value=True),
            mock.patch("PIL.ImageFont.truetype", return_value=marker) as truetype,
        ):
            result = load_windows_font(16, **options)

        self.assertIs(result, marker)
        truetype.assert_called_once_with(os.path.join(font_dir, expected_name), 16)

    def test_regular_font_prefers_microsoft_cjk_candidate(self):
        self._assert_first_font_candidate({}, "msyh.ttc")

    def test_bold_font_prefers_bold_candidate(self):
        self._assert_first_font_candidate({"bold": True}, "msyhbd.ttc")

    def test_emoji_font_prefers_segoe_emoji_candidate(self):
        self._assert_first_font_candidate({"emoji": True}, "seguiemj.ttf")

    def test_falls_back_to_pillow_default_when_no_system_font_loads(self):
        marker = object()
        with (
            mock.patch("win_utils._windows_font_dirs", return_value=[]),
            mock.patch("PIL.ImageFont.truetype", side_effect=OSError("font unavailable")),
            mock.patch("PIL.ImageFont.load_default", return_value=marker) as load_default,
        ):
            result = load_windows_font(14)

        self.assertIs(result, marker)
        load_default.assert_called_once_with(size=14)

    def test_supports_pillow_default_without_size_parameter(self):
        marker = object()
        with (
            mock.patch("win_utils._windows_font_dirs", return_value=[]),
            mock.patch("PIL.ImageFont.truetype", side_effect=OSError("font unavailable")),
            mock.patch(
                "PIL.ImageFont.load_default",
                side_effect=[TypeError("size is unsupported"), marker],
            ) as load_default,
        ):
            result = load_windows_font(18)

        self.assertIs(result, marker)
        self.assertEqual(
            load_default.call_args_list,
            [mock.call(size=18), mock.call()],
        )


if __name__ == "__main__":
    unittest.main()
