#!/usr/bin/env python3
"""Audit packaged dist output and generate a validated Cloudflare R2 manifest.

Usage:
    py -3.14 scripts/generate_r2_manifest.py \
        --installer Output/Knock_v1.6.0_Setup.exe \
        --version 1.6.0 \
        --audit-dist dist/Knock \
        --changelog CHANGELOG.md \
        --out Output/latest.json \
        --sha256-out Output/Knock_v1.6.0_Setup.exe.sha256 \
        --release-notes-out Output/release-notes.md \
        --commit <git-sha>
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT / "src"), str(ROOT)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from scripts.runtime_collection import EXTERNAL_RUNTIME_NAMES
from update_client import parse_manifest, verify_installer
from version import APP_VERSION, UPDATE_DOWNLOAD_HOST

UNWANTED_DIST_TOKENS = (
    "numpy",
    "pyyaml",
    "charset_normalizer",
    "win32ui",
    "mfc140",
    "onnxruntime",
    "directml",
)


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(128 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def extract_changelog_notes(changelog_path: Path, version: str) -> str:
    """Extract the markdown section for `## [version]` from CHANGELOG.md."""
    if not changelog_path.is_file():
        return ""
    text = changelog_path.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"^##\s+\[{re.escape(version)}\][^\n]*\n(.*?)(?=^##\s+\[|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(text)
    if not match:
        return ""
    return match.group(1).strip()[:4000]


def audit_dist_dir(dist_dir: Path) -> dict[str, int]:
    """Verify packaged dist invariants: 0 CRT DLLs, 0 unwanted pkgs, 12 external pystray .py files."""
    if not dist_dir.is_dir():
        raise FileNotFoundError(f"Dist directory not found: {dist_dir}")

    files = [p for p in dist_dir.rglob("*") if p.is_file()]
    crt_hits = [p.relative_to(dist_dir).as_posix() for p in files if p.name.casefold() in EXTERNAL_RUNTIME_NAMES]
    if crt_hits:
        raise RuntimeError(f"Unexpected CRT/API-set DLLs in dist: {crt_hits}")

    unwanted = [
        p.relative_to(dist_dir).as_posix()
        for p in files
        if any(token in p.as_posix().lower() for token in UNWANTED_DIST_TOKENS)
    ]
    if unwanted:
        raise RuntimeError(f"Unexpected packages in dist: {unwanted}")

    pystray_dir = dist_dir / "_internal" / "pystray"
    pystray_py = list(pystray_dir.rglob("*.py")) if pystray_dir.is_dir() else []
    if len(pystray_py) != 12:
        raise RuntimeError(f"Expected 12 external pystray .py files, found {len(pystray_py)}")

    for rel in (
        "Knock.exe",
        "_internal/app.ico",
        "_internal/release_notes.json",
        "_internal/locales/en-US.json",
        "_internal/locales/zh-CN.json",
        "_internal/ui_winui/Knock.UI/Knock.UI.exe",
        "_internal/ui_winui/Knock.UI/locales/en-US.json",
        "_internal/ui_winui/Knock.UI/locales/zh-CN.json",
    ):
        if not (dist_dir / rel).is_file():
            raise RuntimeError(f"Missing expected dist file: {rel}")

    from PyInstaller.archive.readers import CArchiveReader

    arch = CArchiveReader(str(dist_dir / "Knock.exe"))
    pyz = arch.open_embedded_archive("PYZ.pyz")
    pystray_in_pyz = [k for k in pyz.toc if k == "pystray" or k.startswith("pystray.")]
    if pystray_in_pyz:
        raise RuntimeError(f"pystray must not be inside PYZ.pyz: {pystray_in_pyz}")
    for required_mod in (
        "win_tray_uia", "popup_layout_editor", "popup_glass", "popup_gpu_blur",
        "window_flash_monitor", "changelog_reader", "feedback_history",
        "comtypes.gen.UIAutomationClient",
    ):
        if required_mod not in pyz.toc:
            raise RuntimeError(f"Required module missing from PYZ.pyz: {required_mod}")
    uia_wrappers = [k for k in pyz.toc if k.startswith("comtypes.gen._944DE083_")]
    if not uia_wrappers:
        raise RuntimeError("Missing UIAutomationCore wrapper module in PYZ.pyz (comtypes.gen._944DE083_*)")

    return {"files": len(files), "pystray_external_py": len(pystray_py)}


def build_manifest(
    installer_path: Path,
    version: str,
    *,
    notes: str = "",
    download_host: str = UPDATE_DOWNLOAD_HOST,
    r2_filename: str = "KnockSetup.exe",
) -> dict[str, object]:
    if not installer_path.is_file():
        raise FileNotFoundError(f"Installer not found: {installer_path}")

    size = installer_path.stat().st_size
    sha256 = compute_sha256(installer_path)
    manifest: dict[str, object] = {
        "version": version.strip(),
        "url": f"https://{download_host}/releases/v{version.strip()}/{r2_filename}",
        "sha256": sha256,
        "size": size,
        "notes": notes.strip()[:4000],
    }

    # Strictly validate against the production update_client contract.
    raw = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    info = parse_manifest(raw)
    if not verify_installer(installer_path, info):
        raise RuntimeError("Generated manifest failed verify_installer() check")
    return manifest


def format_github_release_notes(
    *,
    version: str,
    installer_name: str,
    size: int,
    sha256: str,
    changelog_notes: str,
    commit: str = "",
) -> str:
    body_lines = [f"## Knock v{version}", ""]
    if changelog_notes.strip():
        body_lines.extend([changelog_notes.strip(), ""])
    body_lines.append("### 校验信息 / Verification & Checksums")
    if commit.strip():
        body_lines.append(f"- **源码提交 / Source commit:** `{commit.strip()}`")
    body_lines.append(f"- **安装包 / File:** `{installer_name}` (`{size:,}` bytes)")
    body_lines.append(f"- **SHA-256:** `{sha256.upper()}`")
    body_lines.extend([
        "",
        "> **提示 / Note**：当前 Windows 安装包暂未签名，Windows SmartScreen 可能会提示「未知发布者」。建议核对上方 SHA-256 校验值确认文件一致，无需关闭系统安全防护。（This Windows installer is not code-signed; verify the SHA-256 checksum above rather than disabling Windows security protections.）",
        "",
    ])
    return "\n".join(body_lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installer", type=Path, required=True, help="Path to built installer .exe")
    parser.add_argument("--version", default=APP_VERSION, help="Release version (default: version.APP_VERSION)")
    parser.add_argument("--audit-dist", type=Path, help="Optional dist/Knock directory to audit")
    parser.add_argument("--changelog", type=Path, default=ROOT / "CHANGELOG.md", help="Path to CHANGELOG.md")
    parser.add_argument("--notes-file", type=Path, help="Optional explicit release notes file")
    parser.add_argument("--out", type=Path, required=True, help="Output path for latest.json")
    parser.add_argument("--sha256-out", type=Path, help="Optional output path for .sha256 checksum file")
    parser.add_argument("--release-notes-out", type=Path, help="Optional output path for GitHub Release markdown notes")
    parser.add_argument("--commit", default="", help="Optional source commit SHA for GitHub Release notes")
    args = parser.parse_args(argv)

    if args.audit_dist:
        audit = audit_dist_dir(args.audit_dist)
        print(
            f"[OK] Dist audit passed: {audit['files']} files, 0 CRT DLLs, "
            f"{audit['pystray_external_py']} external pystray .py files, 0 in PYZ"
        )

    if args.notes_file and args.notes_file.is_file():
        notes = args.notes_file.read_text(encoding="utf-8").strip()
    else:
        notes = extract_changelog_notes(args.changelog, args.version)

    manifest = build_manifest(args.installer, args.version, notes=notes)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.sha256_out:
        args.sha256_out.parent.mkdir(parents=True, exist_ok=True)
        digest_upper = str(manifest["sha256"]).upper()
        args.sha256_out.write_text(f"{digest_upper}  {args.installer.name}\n", encoding="utf-8")

    if args.release_notes_out:
        args.release_notes_out.parent.mkdir(parents=True, exist_ok=True)
        md = format_github_release_notes(
            version=str(manifest["version"]),
            installer_name=args.installer.name,
            size=int(manifest["size"]),
            sha256=str(manifest["sha256"]),
            changelog_notes=notes,
            commit=args.commit,
        )
        args.release_notes_out.write_text(md, encoding="utf-8")

    print(
        f"[OK] Generated validated R2 manifest: version={manifest['version']} "
        f"size={manifest['size']} sha256={manifest['sha256']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
