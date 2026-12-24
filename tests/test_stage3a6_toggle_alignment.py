from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui_winui" / "Knock.UI"
XAML_NS = "{http://schemas.microsoft.com/winfx/2006/xaml/presentation}"


class Stage3A6ToggleAlignmentTests(unittest.TestCase):
    def test_every_toggle_switch_uses_compact_minimum_width(self) -> None:
        pages = (
            "OverviewPage.xaml",
            "AppearancePage.xaml",
            "QuietPage.xaml",
            "AboutPage.xaml",
        )
        toggles = []
        for page in pages:
            root = ET.parse(UI / "Pages" / page).getroot()
            toggles.extend(root.findall(f".//{XAML_NS}ToggleSwitch"))

        self.assertEqual(len(toggles), 6)
        for toggle in toggles:
            with self.subTest(name=toggle.attrib.get(
                "{http://schemas.microsoft.com/winfx/2006/xaml}Name",
                toggle.attrib.get("AutomationProperties.Name", "unnamed"),
            )):
                self.assertEqual(toggle.attrib.get("MinWidth"), "0")


if __name__ == "__main__":
    unittest.main()
