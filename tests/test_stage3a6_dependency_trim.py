from __future__ import annotations

import hashlib
import json
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui_winui" / "Knock.UI"


class Stage3A6DependencyTrimTests(unittest.TestCase):
    def test_project_uses_only_the_intended_direct_ui_packages(self) -> None:
        project = ET.parse(UI / "Knock.UI.csproj").getroot()
        refs = {
            node.attrib["Include"]: node.attrib["Version"]
            for node in project.findall(".//PackageReference")
        }
        self.assertEqual(
            refs,
            {
                "Microsoft.WindowsAppSDK.WinUI": "2.3.9",
                "Microsoft.Windows.SDK.BuildTools": "10.0.26100.7175",
            },
        )

    def test_locked_graph_contains_only_variant_a_packages(self) -> None:
        lock = json.loads((UI / "packages.lock.json").read_text(encoding="utf-8"))
        target = lock["dependencies"]["net10.0-windows10.0.26100"]
        self.assertEqual(
            {name for name, item in target.items() if item["type"] == "Direct"},
            {"Microsoft.WindowsAppSDK.WinUI", "Microsoft.Windows.SDK.BuildTools"},
        )
        self.assertEqual(target["Microsoft.WindowsAppSDK.WinUI"]["resolved"], "2.3.9")
        forbidden = (
            "CommunityToolkit",
            "Microsoft.WindowsAppSDK.AI",
            "Microsoft.WindowsAppSDK.ML",
            "Microsoft.WindowsAppSDK.Search",
            "Microsoft.WindowsAppSDK.Widgets",
            "Microsoft.WindowsAppSDK.DWrite",
            "Microsoft.Windows.AI.MachineLearning",
            "System.Numerics.Tensors",
        )
        self.assertFalse([name for name in target if any(token in name for token in forbidden)])
        self.assertIn("Microsoft.WindowsAppSDK.Base", target)
        self.assertIn("Microsoft.WindowsAppSDK.Foundation", target)
        self.assertIn("Microsoft.WindowsAppSDK.InteractiveExperiences", target)
        self.assertIn("Microsoft.Web.WebView2", target)

    def test_all_eleven_settings_cards_use_the_local_control(self) -> None:
        pages = (
            "OverviewPage.xaml",
            "AppearancePage.xaml",
            "QuietPage.xaml",
            "AboutPage.xaml",
        )
        total = 0
        for name in pages:
            root = ET.parse(UI / "Pages" / name).getroot()
            text = (UI / "Pages" / name).read_text(encoding="utf-8-sig")
            self.assertNotIn("CommunityToolkit.WinUI.Controls", text)
            self.assertNotIn("<controls:SettingsCard", text)
            self.assertNotIn("</controls:SettingsCard>", text)
            self.assertIn("using:Knock.UI.Controls", text)
            total += text.count("<controls:LocalSettingsCard")
        self.assertEqual(total, 12)

    def test_local_card_exposes_header_description_and_content(self) -> None:
        xaml = ET.parse(UI / "Controls" / "LocalSettingsCard.xaml").getroot()
        code = (UI / "Controls" / "LocalSettingsCard.xaml.cs").read_text(encoding="utf-8")
        self.assertEqual(xaml.attrib.get("{http://schemas.microsoft.com/winfx/2006/xaml}Class"),
                         "Knock.UI.Controls.LocalSettingsCard")
        for token in (
            "[ContentProperty(Name = nameof(CardContent))]",
            "HeaderProperty",
            "DescriptionProperty",
            "CardContentProperty",
            "OnDescriptionChanged",
            "UpdateDescriptionVisibility",
        ):
            self.assertIn(token, code)
        self.assertIn("{x:Bind Description, Mode=OneWay}", (UI / "Controls" / "LocalSettingsCard.xaml").read_text(encoding="utf-8"))

    def test_license_inventory_matches_variant_a(self) -> None:
        licenses = ROOT / "licenses"
        expected_hashes = {
            "third-party/microsoft/windows-app-sdk/shared-eula/2.3.9/LICENSE.txt": "5b11e6347756e40fe0274bc08c97f89201b94f0d50181a09a00f1f4740840501",
            "third-party/microsoft/windows-app-sdk/base/2.0.4/NOTICE.txt": "572b43d41dea717dae7dc5de69acb20a74df025e8f5a3c0aa6f7bca02615e23c",
            "third-party/microsoft/windows-app-sdk/winui/2.3.9/NOTICE.txt": "e25393c0d340a1821827b093fa4dbbfcccd8feb7bf769e7fa773e3955cd5314b",
        }
        for name, digest in expected_hashes.items():
            self.assertEqual(
                hashlib.sha256((licenses / name).read_bytes()).hexdigest(),
                digest,
            )
        legacy_root_files = [
            path.name for path in licenses.iterdir() if path.is_file()
        ]
        self.assertEqual(legacy_root_files, [])
        self.assertFalse((licenses / "pywin32").exists())
        removed = (
            "CommunityToolkit-MIT.txt",
            "CommunityToolkit-Common-ThirdPartyNotices.txt",
            "Microsoft-CommunityToolkit-SOURCE.md",
            "Microsoft-Windows-AI-MachineLearning-2.1.74-license.txt",
            "Microsoft-Windows-AI-MachineLearning-2.1.74-ThirdPartyNotices.txt",
            "System-Numerics-Tensors-9.0.0-LICENSE.txt",
            "System-Numerics-Tensors-9.0.0-THIRD-PARTY-NOTICES.txt",
        )
        self.assertFalse([name for name in removed if (licenses / name).exists()])


if __name__ == "__main__":
    unittest.main()
