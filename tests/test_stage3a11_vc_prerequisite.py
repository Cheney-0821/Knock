from __future__ import annotations

from pathlib import Path
import re
import unittest

from scripts.runtime_collection import EXTERNAL_RUNTIME_NAMES

ROOT = Path(__file__).resolve().parents[1]
SETUP_PATH = ROOT / "packaging" / "setup.iss"


def section_text(source: str, section_name: str) -> str:
    lines = source.splitlines()
    marker = f"[{section_name}]"
    start = next((i for i, line in enumerate(lines) if line.strip() == marker), None)
    if start is None:
        return ""
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].strip().startswith("[") and lines[i].strip().endswith("]"):
            end = i
            break
    return "\n".join(lines[start + 1:end])


class VCPrerequisiteInstallerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.setup = SETUP_PATH.read_text(encoding="utf-8-sig")
        cls.code = section_text(cls.setup, "Code")
        cls.files = section_text(cls.setup, "Files")
        cls.install_delete = section_text(cls.setup, "InstallDelete")

    def test_vc_runtime_guard_checks_64_bit_registry_and_all_version_parts(self):
        self.assertIn("function InitializeSetup(): Boolean;", self.code)
        self.assertIn("function HasRequiredVC14Runtime(): Boolean;", self.code)
        self.assertIn("HKLM64", self.code)
        self.assertIn(r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64", self.code)
        for value in ("Installed", "Major", "Minor", "Bld", "Rbld"):
            self.assertIn(f"'{value}'", self.code)
        self.assertIn("14.42.34438.0", self.code)

    def test_missing_runtime_is_handled_inside_setup_before_app_shutdown(self):
        self.assertIn("CreateDownloadPage(", self.code)
        self.assertIn("UpdateReadyMemo(", self.code)
        self.assertIn("https://aka.ms/VCRedistLicense", self.code)
        self.assertIn("VC14DownloadPage.Add(VC14PayloadUrl, VC14PayloadName, VC14PayloadSHA256)", self.code)
        self.assertIn("Exec(PayloadPath, '/install /passive /norestart'", self.code)
        self.assertNotIn("ShellExec('open'", self.code)
        self.assertNotRegex(self.code, r"Exec\(PayloadPath,[^\n]*/quiet")
        prepare = self.code.split("function PrepareToInstall(", 1)[1]
        self.assertLess(prepare.index("EnsureVC14Runtime(NeedsRestart)"), prepare.index("SignalHeadlessExit()"))

    def test_already_installed_runtime_skips_download_and_reboot_blocks_install(self):
        ensure = self.code.split("function EnsureVC14Runtime(", 1)[1]
        self.assertLess(ensure.index("if HasRequiredVC14Runtime() then Exit;"), ensure.index("VC14DownloadPage.Download"))
        self.assertIn("if (ExitCode = 3010) or (ExitCode = 1641)", ensure)
        self.assertIn("NeedsRestart := True;", ensure)
        self.assertIn("(ExitCode <> 0) or (not HasRequiredVC14Runtime())", ensure)
        self.assertIn("IsUnattendedInstall()", ensure)

    def test_exact_41_legacy_runtime_files_are_deleted_on_upgrade(self):
        self.assertTrue(self.install_delete, "setup.iss must contain [InstallDelete]")
        actual = re.findall(
            r'Type:\s*files;\s*Name:\s*"\{app\}\\_internal\\([^"\\]+)"',
            self.install_delete,
            flags=re.IGNORECASE,
        )
        self.assertEqual(len(actual), 41)
        self.assertEqual(len({name.casefold() for name in actual}), 41)
        self.assertEqual({name.casefold() for name in actual}, set(EXTERNAL_RUNTIME_NAMES))

    def test_cleanup_is_exact_and_does_not_use_wildcards(self):
        self.assertNotRegex(self.install_delete, r'Name:\s*"[^"]*[\*\?]')
        self.assertNotIn(r"{app}\*", self.install_delete)

    def test_redistributable_installer_is_not_bundled(self):
        self.assertNotIn("vc_redist", self.files.casefold())
        self.assertNotIn("vcredist", self.files.casefold())


if __name__ == "__main__":
    unittest.main()
