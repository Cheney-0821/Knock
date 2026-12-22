from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts.verify_license_archive import verify_archive


class LicenseArchiveTests(unittest.TestCase):
    def make_repo(self, root: Path, *, status: str = "verified_from_upstream_source") -> None:
        archive = root / "licenses" / "third-party" / "example" / "1.0"
        archive.mkdir(parents=True)
        payload = b"Example license text\n"
        (archive / "LICENSE.txt").write_bytes(payload)
        relative = "licenses/third-party/example/1.0/LICENSE.txt"
        digest = hashlib.sha256(payload).hexdigest().upper()
        entry = {
            "path": relative,
            "component": "Example",
            "version": "1.0",
            "license": "MIT",
            "distribution_scope": "runtime",
            "source_url": "https://example.invalid/source",
            "source_member": "LICENSE.txt",
            "provenance_status": status,
            "sha256": digest,
            "note": "",
        }
        (root / "LICENSE").write_text("GNU GENERAL PUBLIC LICENSE\nVersion 3\n", encoding="utf-8")
        (root / "THIRD_PARTY_NOTICES.md").write_text(
            "See licenses/third-party/SOURCES.md\n", encoding="utf-8"
        )
        (root / "packaging").mkdir(exist_ok=True)
        (root / "packaging" / "setup.iss").write_text(
            '[Files]\n'
            'Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion\n'
            'Source: "THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion\n'
            'Source: "licenses\\*"; DestDir: "{app}\\licenses"; Flags: ignoreversion recursesubdirs createallsubdirs\n',
            encoding="utf-8",
        )
        build_script = root / "scripts" / "build_installer.py"
        build_script.parent.mkdir(exist_ok=True)
        build_script.write_text(
            "cmd_run([sys.executable, str(ROOT / 'scripts' / 'verify_license_archive.py'), '--require-provenance'])\n",
            encoding="utf-8",
        )
        (root / "licenses" / "third-party" / "SOURCES.json").write_text(
            json.dumps({"schema_version": 1, "entries": [entry], "unresolved_runtime_components": []}),
            encoding="utf-8",
        )
        (root / "licenses" / "third-party" / "SOURCES.md").write_text(
            f"| `{relative}` | Example 1.0 | MIT / runtime | https://example.invalid/source | `{digest}` | verified |\n",
            encoding="utf-8",
        )

    def test_valid_archive_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_repo(root)
            errors, summary = verify_archive(root, require_provenance=True)
            self.assertEqual(errors, [])
            self.assertEqual(summary["entries"], 1)
            self.assertEqual(summary["verified_hashes"], 1)

    def test_official_standard_status_passes_strict_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_repo(root, status="verified_from_official_standard")
            errors, summary = verify_archive(root, require_provenance=True)
            self.assertEqual(errors, [])
            self.assertEqual(summary["pending_provenance"], 0)

    def test_hash_mismatch_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_repo(root)
            file = root / "licenses/third-party/example/1.0/LICENSE.txt"
            file.write_text("tampered\n", encoding="utf-8")
            errors, _ = verify_archive(root)
            self.assertTrue(any("SHA-256 mismatch" in item for item in errors))

    def test_unindexed_archive_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_repo(root)
            extra = root / "licenses/third-party/extra.txt"
            extra.write_text("not indexed\n", encoding="utf-8")
            errors, _ = verify_archive(root)
            self.assertTrue(any("unindexed file" in item for item in errors))

    def test_pending_provenance_only_fails_in_strict_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_repo(root)
            manifest_path = root / "licenses/third-party/SOURCES.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["entries"][0]["provenance_status"] = "hash_only_origin_pending"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            errors_default, _ = verify_archive(root)
            errors_strict, _ = verify_archive(root, require_provenance=True)
            self.assertEqual(errors_default, [])
            self.assertTrue(any("upstream provenance is not verified" in item for item in errors_strict))

    def test_non_runtime_reference_entry_fails_in_strict_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_repo(root, status="reference_only")
            manifest_path = root / "licenses/third-party/SOURCES.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["entries"][0]["distribution_scope"] = "build_only_reference"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            errors_strict, _ = verify_archive(root, require_provenance=True)
            self.assertTrue(any("non-runtime or reference-only" in item for item in errors_strict))

    def test_unresolved_runtime_component_fails_in_strict_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_repo(root)
            manifest_path = root / "licenses/third-party/SOURCES.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["unresolved_runtime_components"] = [{"component": "VCRUNTIME140.dll", "status": "vc_redist_pending"}]
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            errors_default, summary_def = verify_archive(root)
            errors_strict, _ = verify_archive(root, require_provenance=True)
            self.assertEqual(errors_default, [])
            self.assertEqual(summary_def["unresolved_runtime"], 1)
            self.assertTrue(any("runtime binary license/redist unresolved" in item for item in errors_strict))

    def test_legacy_file_in_licenses_root_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_repo(root)
            (root / "licenses" / "Legacy-Flat-License.txt").write_text("old\n", encoding="utf-8")
            errors, _ = verify_archive(root)
            self.assertTrue(any("legacy or non-third-party file" in item for item in errors))

    def test_missing_installer_recursive_copy_rule_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_repo(root)
            (root / "packaging" / "setup.iss").write_text('[Files]\n', encoding="utf-8")
            errors, _ = verify_archive(root)
            self.assertTrue(any("recursive license archive copy" in item for item in errors))

    def test_installer_build_script_requires_strict_provenance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_repo(root)
            (root / "scripts" / "build_installer.py").write_text(
                "cmd_run([sys.executable, str(ROOT / 'scripts' / 'verify_license_archive.py')])\n",
                encoding="utf-8",
            )
            errors, _ = verify_archive(root)
            self.assertTrue(any("--require-provenance" in item for item in errors))

    def test_notice_missing_archive_reference_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_repo(root)
            notice = root / "THIRD_PARTY_NOTICES.md"
            notice.write_text(
                notice.read_text(encoding="utf-8") + "\n`licenses/third-party/missing/1.0/LICENSE.txt`\n",
                encoding="utf-8",
            )
            errors, _ = verify_archive(root)
            self.assertTrue(any("references a missing archive path" in item for item in errors))


if __name__ == "__main__":
    unittest.main()
