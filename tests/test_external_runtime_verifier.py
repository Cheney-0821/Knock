import unittest

from scripts.verify_license_archive import verify_external_runtime_prerequisites


VALID_SETUP = r"""
[InstallDelete]
Type: files; Name: "{app}\_internal\VCRUNTIME140.dll"
Type: files; Name: "{app}\_internal\VCRUNTIME140_1.dll"

[Code]
function InitializeSetup(): Boolean;
function HasRequiredVC14Runtime(): Boolean;
const RuntimeKey = 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64';
const RuntimeVersion = '14.42.34438.0';
const DownloadUrl = 'https://aka.ms/vc14/vc_redist.x64.exe';
const LicenseUrl = 'https://aka.ms/VCRedistLicense';
HKLM64
function EnsureVC14Runtime(var NeedsRestart: Boolean): String;
Result := EnsureVC14Runtime(NeedsRestart);
VC14DownloadPage.Add(VC14PayloadUrl, VC14PayloadName, VC14PayloadSHA256)
Exec(PayloadPath, '/install /passive /norestart'
const VC14PayloadUrl = 'https://download.visualstudio.microsoft.com/download/pr/78d061c5-9ef3-42ab-98ed-3309d1095dc4/9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9/VC_redist.x64.exe';
const VC14PayloadSHA256 = '9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9';
"""


class ExternalRuntimeVerifierTests(unittest.TestCase):
    def setUp(self):
        self.prerequisite = {
            "component": "Microsoft Visual C++ v14 Redistributable (x64)",
            "status": "verified_external_prerequisite",
            "payload_url": "https://download.visualstudio.microsoft.com/download/pr/78d061c5-9ef3-42ab-98ed-3309d1095dc4/9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9/VC_redist.x64.exe",
            "payload_sha256": "9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9",
            "legacy_cleanup_filenames": [
                "VCRUNTIME140.dll",
                "VCRUNTIME140_1.dll",
            ],
        }

    def test_verified_prerequisite_with_guard_and_cleanup_passes(self):
        self.assertEqual(
            verify_external_runtime_prerequisites(
                VALID_SETUP, [self.prerequisite], require_provenance=True
            ),
            [],
        )

    def test_pending_prerequisite_blocks_strict_mode(self):
        item = dict(self.prerequisite, status="pending")
        errors = verify_external_runtime_prerequisites(
            VALID_SETUP, [item], require_provenance=True
        )
        self.assertTrue(any("not verified" in error for error in errors))

    def test_missing_installer_guard_fails(self):
        errors = verify_external_runtime_prerequisites(
            "[Code]\nfunction InitializeSetup(): Boolean;\n",
            [self.prerequisite],
            require_provenance=False,
        )
        self.assertTrue(any("missing external runtime prerequisite guard" in error for error in errors))

    def test_mismatched_payload_pin_fails(self):
        item = dict(self.prerequisite, payload_sha256="0" * 64)
        errors = verify_external_runtime_prerequisites(VALID_SETUP, [item])
        self.assertTrue(any("pin differs" in error for error in errors))

    def test_missing_legacy_cleanup_fails(self):
        setup = VALID_SETUP.replace(
            'Type: files; Name: "{app}\\_internal\\VCRUNTIME140_1.dll"\n', ""
        )
        errors = verify_external_runtime_prerequisites(
            setup, [self.prerequisite], require_provenance=True
        )
        self.assertTrue(any("missing exact legacy runtime cleanup" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
