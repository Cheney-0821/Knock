#!/usr/bin/env python3
"""Verify the committed third-party license archive and installer inclusion rules.

Default mode verifies archive coverage and SHA-256 integrity. Use
--require-provenance for a release-readiness check after every bundled runtime
license/notice member and runtime redistributable has been independently verified.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_RELATIVE = Path("licenses") / "third-party"
MANIFEST_NAME = "SOURCES.json"
INDEX_NAME = "SOURCES.md"
VERIFIED_PROVENANCE = {
    "verified_from_exact_nupkg",
    "verified_from_upstream_source",
    "verified_from_official_standard",
}
DISALLOWED_INSTALLER_SCOPES = {
    "reference_only",
    "build_only_reference",
    "installer_tool",
    "not_bundled",
    "not_bundled_in_current_dist",
    "archive_reference_note",
}



def verify_external_runtime_prerequisites(
    setup_text: str,
    prerequisites: list[dict[str, Any]],
    *,
    require_provenance: bool = False,
) -> list[str]:
    """Verify that declared external runtime prerequisites have an installer guard.

    This validates installer/source consistency, not Microsoft's legal terms.
    """
    if not prerequisites:
        return []

    errors: list[str] = []
    code_match = re.search(r"(?ims)^\[Code\]\s*(.*?)(?=^\[|\Z)", setup_text)
    delete_match = re.search(r"(?ims)^\[InstallDelete\]\s*(.*?)(?=^\[|\Z)", setup_text)
    code_text = code_match.group(1) if code_match else ""
    delete_text = delete_match.group(1) if delete_match else ""

    for index, item in enumerate(prerequisites):
        if not isinstance(item, dict):
            errors.append(f"external_runtime_prerequisites[{index}] must be an object")
            continue

        component = item.get("component", f"external prerequisite {index}")
        status = item.get("status", "pending")
        if require_provenance and status != "verified_external_prerequisite":
            errors.append(f"external runtime prerequisite is not verified: {component} ({status})")

        required_code = (
            "function InitializeSetup(): Boolean;",
            "function HasRequiredVC14Runtime(): Boolean;",
            r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64",
            "14.42.34438.0",
            "https://aka.ms/vc14/vc_redist.x64.exe",
            "https://aka.ms/VCRedistLicense",
            "HKLM64",
            "function EnsureVC14Runtime(var NeedsRestart: Boolean): String;",
            "Result := EnsureVC14Runtime(NeedsRestart);",
            "VC14DownloadPage.Add(VC14PayloadUrl, VC14PayloadName, VC14PayloadSHA256)",
            "Exec(PayloadPath, '/install /passive /norestart'",
        )
        for marker in required_code:
            if marker not in code_text:
                errors.append(f"setup.iss missing external runtime prerequisite guard for {component}: {marker}")

        # Pin a versioned Microsoft payload, never the mutable aka.ms alias.
        for key, constant, pattern in (
            ("payload_url", "VC14PayloadUrl", r"https://download\.visualstudio\.microsoft\.com/download/pr/[^'\s]+/VC_redist\.x64\.exe"),
            ("payload_sha256", "VC14PayloadSHA256", r"[A-Fa-f0-9]{64}"),
        ):
            value = item.get(key)
            if not isinstance(value, str) or not re.fullmatch(pattern, value, re.IGNORECASE):
                errors.append(f"invalid pinned external runtime {key}: {component}")
            elif f"{constant} = '{value}';" not in code_text:
                errors.append(f"setup.iss external runtime pin differs: {key}")

        expected_cleanup = item.get("legacy_cleanup_filenames", [])
        if not isinstance(expected_cleanup, list) or not expected_cleanup:
            errors.append(f"external runtime prerequisite has no exact legacy cleanup list: {component}")
            continue

        actual_cleanup = {
            match.casefold()
            for match in re.findall(
                r'Name:\s*"\{app\}\\_internal\\([^"]+)"',
                delete_text,
                flags=re.IGNORECASE,
            )
        }
        expected = {str(name).casefold() for name in expected_cleanup}
        if expected - actual_cleanup:
            missing = ", ".join(sorted(expected - actual_cleanup))
            errors.append(f"setup.iss missing exact legacy runtime cleanup for {component}: {missing}")
    return errors

def verify_archive(root: Path, *, require_provenance: bool = False) -> tuple[list[str], dict[str, Any]]:
    errors: list[str] = []
    archive_root = root / ARCHIVE_RELATIVE
    manifest_path = archive_root / MANIFEST_NAME
    index_path = archive_root / INDEX_NAME

    for required in (root / "LICENSE", root / "THIRD_PARTY_NOTICES.md", manifest_path, index_path):
        if not required.is_file():
            errors.append(f"missing required file: {required.relative_to(root).as_posix()}")

    licenses_root = root / "licenses"
    if licenses_root.is_dir():
        legacy_files = sorted(
            path.relative_to(root).as_posix()
            for path in licenses_root.rglob("*")
            if path.is_file() and path.resolve().parent != archive_root.resolve() and archive_root not in path.parents
        )
        for legacy in legacy_files:
            errors.append(f"legacy or non-third-party file inside installer licenses directory: {legacy}")

    setup_path = root / "packaging" / "setup.iss"
    setup_text = ""
    if not setup_path.is_file():
        errors.append("missing required installer source: packaging/setup.iss")
    else:
        setup_text = setup_path.read_text(encoding="utf-8-sig", errors="replace")
        setup_lines = [" ".join(line.split()) for line in setup_text.splitlines()]
        if not any(line.startswith('Source: "LICENSE"; DestDir: "{app}"') for line in setup_lines):
            errors.append("setup.iss is missing the root LICENSE copy rule")
        if not any(line.startswith('Source: "THIRD_PARTY_NOTICES.md"; DestDir: "{app}"') for line in setup_lines):
            errors.append("setup.iss is missing the THIRD_PARTY_NOTICES copy rule")
        if not any(
            line.startswith('Source: "licenses\\*"; DestDir: "{app}\\licenses"')
            and "recursesubdirs" in line.lower()
            and "createallsubdirs" in line.lower()
            for line in setup_lines
        ):
            errors.append("setup.iss is missing the recursive license archive copy rule")

    build_script_path = root / "scripts" / "build_installer.py"
    if not build_script_path.is_file():
        errors.append("missing installer build script: scripts/build_installer.py")
    else:
        build_text = build_script_path.read_text(encoding="utf-8", errors="replace")
        if "verify_license_archive.py" not in build_text or "--require-provenance" not in build_text:
            errors.append("installer build script must enforce verify_license_archive.py --require-provenance")

    if not manifest_path.is_file():
        return errors, {"entries": 0, "verified_hashes": 0, "pending_provenance": 0, "unresolved_runtime": 0}

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"invalid SOURCES.json: {exc}")
        return errors, {"entries": 0, "verified_hashes": 0, "pending_provenance": 0, "unresolved_runtime": 0}

    if manifest.get("schema_version") != 1:
        errors.append("unsupported SOURCES.json schema_version")
    entries = manifest.get("entries")
    if not isinstance(entries, list):
        errors.append("SOURCES.json entries must be an array")
        return errors, {"entries": 0, "verified_hashes": 0, "pending_provenance": 0, "unresolved_runtime": 0}

    recorded: dict[str, dict[str, Any]] = {}
    verified_hashes = 0
    pending_provenance = 0
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            errors.append(f"entry {index} is not an object")
            continue
        relative = entry.get("path")
        digest = entry.get("sha256")
        status = entry.get("provenance_status")
        scope = entry.get("distribution_scope")
        if not isinstance(relative, str):
            errors.append(f"entry {index} has no string path")
            continue
        posix = PurePosixPath(relative)
        if posix.is_absolute() or ".." in posix.parts or not relative.startswith("licenses/third-party/"):
            errors.append(f"unsafe or out-of-scope archive path: {relative}")
            continue
        if relative in recorded:
            errors.append(f"duplicate archive path: {relative}")
            continue
        recorded[relative] = entry
        if not isinstance(digest, str) or not re.fullmatch(r"[A-Fa-f0-9]{64}", digest):
            errors.append(f"invalid SHA-256 for {relative}")
            continue
        target = root.joinpath(*posix.parts)
        try:
            target.resolve().relative_to(root.resolve())
        except ValueError:
            errors.append(f"archive path escapes repository root: {relative}")
            continue
        if not target.is_file():
            errors.append(f"indexed archive file is missing: {relative}")
            continue
        actual = hashlib.sha256(target.read_bytes()).hexdigest().upper()
        if actual != digest.upper():
            errors.append(f"SHA-256 mismatch: {relative}")
            continue
        verified_hashes += 1

        is_disallowed_nonruntime = (status == "reference_only") or (
            isinstance(scope, str) and scope in DISALLOWED_INSTALLER_SCOPES
        )
        if status not in VERIFIED_PROVENANCE or is_disallowed_nonruntime:
            pending_provenance += 1
            if require_provenance:
                if is_disallowed_nonruntime:
                    errors.append(
                        f"non-runtime or reference-only entry must not remain in installer archive: {relative} ({status}/{scope})"
                    )
                else:
                    errors.append(f"upstream provenance is not verified: {relative} ({status})")

    unresolved_runtime = manifest.get("unresolved_runtime_components") or []
    unresolved_count = 0
    if isinstance(unresolved_runtime, list):
        for item in unresolved_runtime:
            unresolved_count += 1
            if require_provenance:
                comp_label = item.get("component", item) if isinstance(item, dict) else str(item)
                reason = item.get("status", "unresolved") if isinstance(item, dict) else "unresolved"
                errors.append(f"bundled runtime binary license/redist unresolved: {comp_label} ({reason})")

    external_prerequisites = manifest.get("external_runtime_prerequisites") or []
    if not isinstance(external_prerequisites, list):
        errors.append("SOURCES.json external_runtime_prerequisites must be an array")
    else:
        errors.extend(
            verify_external_runtime_prerequisites(
                setup_text,
                external_prerequisites,
                require_provenance=require_provenance,
            )
        )

    if archive_root.is_dir():
        actual_files = {
            path.relative_to(root).as_posix()
            for path in archive_root.rglob("*")
            if path.is_file() and path.name not in {MANIFEST_NAME, INDEX_NAME}
        }
        recorded_files = set(recorded)
        for missing in sorted(actual_files - recorded_files):
            errors.append(f"unindexed file in third-party archive: {missing}")

    if index_path.is_file():
        index_text = index_path.read_text(encoding="utf-8", errors="replace")
        index_rows: dict[str, str] = {}
        for line in index_text.splitlines():
            if not line.startswith("| `licenses/third-party/"):
                continue
            cells = line.split("|")
            if len(cells) < 7:
                continue
            path_match = re.search(r"`(licenses/third-party/[^`]+)`", line)
            hash_match = re.search(r"\b([A-Fa-f0-9]{64})\b", line)
            if path_match and hash_match:
                index_rows[path_match.group(1)] = hash_match.group(1).upper()
        if set(index_rows) != set(recorded):
            errors.append("SOURCES.md path coverage does not match SOURCES.json")
        for path, entry in recorded.items():
            if index_rows.get(path) != str(entry.get("sha256", "")).upper():
                errors.append(f"SOURCES.md hash differs from SOURCES.json: {path}")

    notices_path = root / "THIRD_PARTY_NOTICES.md"
    if notices_path.is_file():
        notices = notices_path.read_text(encoding="utf-8", errors="replace")
        if "licenses/third-party/SOURCES.md" not in notices:
            errors.append("THIRD_PARTY_NOTICES.md does not link to the source/hash index")
        for relative in sorted(set(re.findall(r"`(licenses/third-party/[^`]+)`", notices))):
            target = root / relative.rstrip("/")
            if not target.is_file() and not target.is_dir():
                errors.append(f"THIRD_PARTY_NOTICES.md references a missing archive path: {relative}")

    return errors, {
        "entries": len(recorded),
        "verified_hashes": verified_hashes,
        "pending_provenance": pending_provenance,
        "unresolved_runtime": unresolved_count,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root (defaults to this script's parent repository)")
    parser.add_argument("--require-provenance", action="store_true", help="fail unless every runtime source member is independently verified and runtime coverage is complete")
    args = parser.parse_args(argv)

    errors, summary = verify_archive(args.root.resolve(), require_provenance=args.require_provenance)
    print(
        "LICENSE_ARCHIVE:",
        f"entries={summary['entries']}",
        f"sha256_ok={summary['verified_hashes']}",
        f"provenance_pending={summary['pending_provenance']}",
        f"unresolved_runtime={summary['unresolved_runtime']}",
    )
    if errors:
        for error in errors:
            print("[FAIL]", error, file=sys.stderr)
        return 1
    print("[OK] Third-party license archive and installer source rules are consistent.")
    if summary["pending_provenance"] or summary["unresolved_runtime"]:
        print("[INFO] Some source origins or runtime binary coverage remain unresolved; public-release provenance review is still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
