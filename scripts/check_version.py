# scripts/check_version.py
"""
Check version consistency before packaging/release.

This script verifies that:
1. version.py APP_VERSION exists.
2. setup.iss AppVersion matches APP_VERSION.
3. setup.iss AppVerName contains APP_VERSION.

Usage:
    python scripts/check_version.py
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "src" / "version.py"
SETUP_ISS = ROOT / "packaging" / "setup.iss"


def load_app_metadata() -> tuple[str, str]:
    if not VERSION_FILE.exists():
        raise FileNotFoundError(f"Missing version file: {VERSION_FILE}")

    spec = importlib.util.spec_from_file_location("app_version", VERSION_FILE)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load version module from: {VERSION_FILE}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    name = getattr(module, "APP_NAME", None)
    if not isinstance(name, str) or not name.strip():
        raise RuntimeError("version.py must define non-empty APP_NAME")

    version = getattr(module, "APP_VERSION", None)
    if not isinstance(version, str) or not version.strip():
        raise RuntimeError("version.py must define non-empty APP_VERSION")

    return name.strip(), version.strip()


def load_app_version() -> str:
    return load_app_metadata()[1]


def read_setup_iss() -> str:
    if not SETUP_ISS.exists():
        raise FileNotFoundError(f"Missing setup.iss: {SETUP_ISS}")

    return SETUP_ISS.read_text(encoding="utf-8-sig")


def extract_setup_value(text: str, key: str) -> str | None:
    pattern = rf"^\s*{re.escape(key)}\s*=\s*(.+?)\s*$"
    match = re.search(pattern, text, flags=re.MULTILINE)
    if not match:
        return None
    return match.group(1).strip()


def main() -> int:
    errors: list[str] = []

    try:
        app_name, app_version = load_app_metadata()
    except Exception as exc:
        print(f"[FAIL] Failed to load APP_NAME/APP_VERSION: {exc}")
        return 1

    try:
        setup_text = read_setup_iss()
    except Exception as exc:
        print(f"[FAIL] Failed to read setup.iss: {exc}")
        return 1

    setup_app_version = extract_setup_value(setup_text, "AppVersion")
    setup_app_ver_name = extract_setup_value(setup_text, "AppVerName")
    setup_output_base = extract_setup_value(setup_text, "OutputBaseFilename")

    if setup_app_version is None:
        errors.append("setup.iss is missing AppVersion")
    elif setup_app_version != app_version:
        errors.append(
            f"AppVersion mismatch: setup.iss={setup_app_version!r}, "
            f"version.py={app_version!r}"
        )

    if setup_app_ver_name is None:
        errors.append("setup.iss is missing AppVerName")
    elif app_version not in setup_app_ver_name:
        errors.append(
            f"AppVerName does not contain APP_VERSION: "
            f"AppVerName={setup_app_ver_name!r}, APP_VERSION={app_version!r}"
        )

    if setup_output_base is None:
        errors.append("setup.iss is missing OutputBaseFilename")
    else:
        if app_version not in setup_output_base:
            errors.append(
                f"OutputBaseFilename does not contain APP_VERSION: {setup_output_base!r}"
            )
        for forbidden in ("RC", "WIP", "LOCAL-TEST"):
            if forbidden in setup_output_base:
                errors.append(
                    f"OutputBaseFilename contains forbidden token {forbidden!r}: {setup_output_base!r}"
                )

    # Check PE VersionInfo resource directives in setup.iss
    setup_version_info_ver = extract_setup_value(setup_text, "VersionInfoVersion")
    setup_version_info_text = extract_setup_value(setup_text, "VersionInfoTextVersion")
    setup_version_info_prod = extract_setup_value(setup_text, "VersionInfoProductVersion")
    setup_version_info_comp = extract_setup_value(setup_text, "VersionInfoCompany")
    setup_version_info_prod_name = extract_setup_value(setup_text, "VersionInfoProductName")
    setup_version_info_orig_file = extract_setup_value(setup_text, "VersionInfoOriginalFileName")

    expected_raw_ver = f"{app_version}.0"
    if setup_version_info_ver != expected_raw_ver:
        errors.append(
            f"VersionInfoVersion mismatch: setup.iss={setup_version_info_ver!r}, "
            f"expected={expected_raw_ver!r}"
        )

    if setup_version_info_text != app_version:
        errors.append(
            f"VersionInfoTextVersion mismatch: setup.iss={setup_version_info_text!r}, "
            f"expected={app_version!r}"
        )

    if setup_version_info_prod != app_version:
        errors.append(
            f"VersionInfoProductVersion mismatch: setup.iss={setup_version_info_prod!r}, "
            f"expected={app_version!r}"
        )

    if setup_version_info_comp != "Cheney":
        errors.append(
            f"VersionInfoCompany mismatch: setup.iss={setup_version_info_comp!r}, "
            f"expected='Cheney'"
        )

    if setup_version_info_prod_name != app_name:
        errors.append(
            f"VersionInfoProductName mismatch: setup.iss={setup_version_info_prod_name!r}, "
            f"expected={app_name!r}"
        )

    expected_orig_file = f"{app_name}_v{app_version}_Setup.exe"
    if setup_version_info_orig_file != expected_orig_file:
        errors.append(
            f"VersionInfoOriginalFileName mismatch: setup.iss={setup_version_info_orig_file!r}, "
            f"expected={expected_orig_file!r}"
        )

    if errors:
        print("[FAIL] Version consistency check failed:")
        for item in errors:
            print(f"  - {item}")
        return 1

    print(f"[OK] Version consistency check passed: {app_version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
