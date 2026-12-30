from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts.generate_r2_manifest import (
    build_manifest,
    extract_changelog_notes,
    format_github_release_notes,
    main,
)
from update_client import parse_manifest, verify_installer

ROOT = Path(__file__).resolve().parents[1]


class R2ManifestTests(unittest.TestCase):
    def _make_dummy_installer(self, folder: Path, name: str = "Knock_v1.6.0_Setup.exe") -> Path:
        path = folder / name
        # Must start with MZ header and exceed MIN_INSTALLER_SIZE (1,000,000 bytes).
        payload = b"MZ" + (b"\x00" * 1_050_000)
        path.write_bytes(payload)
        return path

    def test_build_manifest_passes_update_client_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe = self._make_dummy_installer(Path(tmp))
            manifest = build_manifest(exe, "1.6.0", notes="Initial release")
            self.assertEqual(manifest["version"], "1.6.0")
            self.assertEqual(manifest["url"], "https://dl.cheneylab.cn/releases/v1.6.0/KnockSetup.exe")
            self.assertEqual(manifest["size"], exe.stat().st_size)
            self.assertEqual(manifest["sha256"], hashlib.sha256(exe.read_bytes()).hexdigest())
            raw = json.dumps(manifest).encode("utf-8")
            info = parse_manifest(raw)
            self.assertTrue(verify_installer(exe, info))

    def test_extract_changelog_notes_reads_matching_version(self) -> None:
        notes = extract_changelog_notes(ROOT / "CHANGELOG.md", "1.6.0")
        self.assertIn("First public open-source release", notes)
        notes_164 = extract_changelog_notes(ROOT / "CHANGELOG.md", "1.6.4")
        self.assertIn("高分屏清晰渲染", notes_164)
        self.assertIn("<summary>English</summary>", notes_164)
        notes_170 = extract_changelog_notes(ROOT / "CHANGELOG.md", "1.7.0")
        self.assertIn("实时 GPU 透明磨砂效果", notes_170)
        self.assertIn("<summary>English</summary>", notes_170)
        self.assertLessEqual(len(notes_170), 4000)
        notes_171 = extract_changelog_notes(ROOT / "CHANGELOG.md", "1.7.1")
        self.assertIn("支持关闭软件提示音时照常弹窗", notes_171)
        self.assertIn("<summary>English</summary>", notes_171)
        self.assertLessEqual(len(notes_171), 4000)
        notes_172 = extract_changelog_notes(ROOT / "CHANGELOG.md", "1.7.2")
        self.assertIn("弹窗动画自动适配高刷新率屏幕", notes_172)
        self.assertIn("<summary>English</summary>", notes_172)
        self.assertLessEqual(len(notes_172), 4000)
        notes_180 = extract_changelog_notes(ROOT / "CHANGELOG.md", "1.8.0")
        self.assertIn("更新说明与日志", notes_180)
        self.assertIn("<summary>English</summary>", notes_180)
        self.assertLessEqual(len(notes_180), 4000)
        notes_181 = extract_changelog_notes(ROOT / "CHANGELOG.md", "1.8.1")
        self.assertIn("精简软件内更新日志", notes_181)
        self.assertIn("<summary>English</summary>", notes_181)
        self.assertLessEqual(len(notes_181), 4000)
        self.assertEqual(extract_changelog_notes(ROOT / "CHANGELOG.md", "9.9.9"), "")

    def test_cli_writes_manifest_sha256_and_release_notes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            exe = self._make_dummy_installer(base)
            out_json = base / "latest.json"
            out_sha = base / "Knock_v1.6.0_Setup.exe.sha256"
            out_md = base / "release-notes.md"
            rc = main([
                "--installer", str(exe),
                "--version", "1.6.0",
                "--changelog", str(ROOT / "CHANGELOG.md"),
                "--out", str(out_json),
                "--sha256-out", str(out_sha),
                "--release-notes-out", str(out_md),
                "--commit", "deadbeef",
            ])
            self.assertEqual(rc, 0)
            info = parse_manifest(out_json.read_bytes())
            self.assertEqual(info.version, "1.6.0")
            self.assertTrue(verify_installer(exe, info))
            sha_text = out_sha.read_text(encoding="utf-8").strip()
            self.assertEqual(sha_text, f"{info.sha256.upper()}  {exe.name}")
            md_text = out_md.read_text(encoding="utf-8")
            self.assertIn("deadbeef", md_text)
            self.assertIn(info.sha256.upper(), md_text)

    def test_format_github_release_notes(self) -> None:
        text = format_github_release_notes(
            version="1.6.0",
            installer_name="Knock_v1.6.0_Setup.exe",
            size=61459553,
            sha256="ab" * 32,
            changelog_notes="- Added feature",
            commit="1234567",
        )
        self.assertIn("## Knock v1.6.0", text)
        self.assertIn("`1234567`", text)
        self.assertIn("`61,459,553` bytes", text)
        self.assertIn(("AB" * 32), text)

    def test_github_workflows_exist_and_reference_expected_gates(self) -> None:
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        rel = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("verify_license_archive.py --require-provenance", ci)
        self.assertIn("check_version.py", ci)
        self.assertIn("dotnet restore", ci)
        self.assertIn("scripts/build_installer.py", rel)
        self.assertIn("scripts/generate_r2_manifest.py", rel)
        self.assertIn("releases/v$ver/KnockSetup.exe", rel)
        self.assertIn("stable/latest.json", rel)
        self.assertIn("AWS_REQUEST_CHECKSUM_CALCULATION: when_required", rel)


if __name__ == "__main__":
    unittest.main()
