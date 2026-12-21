# -*- coding: utf-8 -*-
"""
tests/test_update_client.py — Comprehensive offline unit tests for update_client.py.

All tests are deterministic and offline. No real network or Cloudflare calls.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch

import update_client
from update_client import (
    MAX_MANIFEST_BYTES,
    MIN_INSTALLER_SIZE,
    NoRedirectHandler,
    ReleaseInfo,
    UpdateCancelledError,
    UpdateChecksumError,
    UpdateDownloadError,
    UpdateManifestError,
    download_installer,
    fetch_latest_release,
    parse_manifest,
    validate_installer_url,
    validate_manifest_url,
    verified_installer_path,
    verify_installer,
)
from version import APP_VERSION, compare_versions


def _make_dummy_installer(size: int = 1_000_005) -> bytes:
    """Create a dummy PE payload starting with MZ."""
    assert size >= 2
    body = b"X" * (size - 2)
    return b"MZ" + body


class TestUpdateClientManifest(unittest.TestCase):
    """Tests 1, 2, 3: Manifest parsing and URL validation."""

    def setUp(self) -> None:
        self.valid_payload = _make_dummy_installer()
        self.valid_sha256 = hashlib.sha256(self.valid_payload).hexdigest()
        self.valid_size = len(self.valid_payload)
        self.valid_manifest_dict = {
            "version": "1.5.0",
            "url": "https://dl.cheneylab.cn/releases/v1.5.0/MsgNotifierSetup.exe",
            "sha256": self.valid_sha256,
            "size": self.valid_size,
            "notes": "v1.5.0 测试更新说明",
            "notes_url": "https://msg.cheneylab.cn/#changelog",
        }

    def test_01_valid_manifest_parse(self) -> None:
        """Requirement 1: Valid R2 manifest parses and fields map correctly."""
        raw = json.dumps(self.valid_manifest_dict).encode("utf-8")
        info = parse_manifest(raw)
        self.assertEqual(info.version, "1.5.0")
        self.assertEqual(info.url, "https://dl.cheneylab.cn/releases/v1.5.0/MsgNotifierSetup.exe")
        self.assertEqual(info.sha256, self.valid_sha256)
        self.assertEqual(info.size, self.valid_size)
        self.assertEqual(info.notes, "v1.5.0 测试更新说明")
        self.assertEqual(info.notes_url, "https://msg.cheneylab.cn/#changelog")

    def test_02_reject_invalid_and_missing_fields(self) -> None:
        """Requirement 2: Reject invalid/missing version/url/sha256/size, bool size, oversize, wrong types."""
        # Non-dict JSON
        with self.assertRaises(UpdateManifestError):
            parse_manifest(b"[\"1.5.0\"]")

        # Missing version
        d = dict(self.valid_manifest_dict)
        del d["version"]
        with self.assertRaises(UpdateManifestError):
            parse_manifest(json.dumps(d).encode("utf-8"))

        # Invalid version string (e.g. non-numeric or empty)
        d = dict(self.valid_manifest_dict, version="v1.5.0-beta")
        with self.assertRaises(UpdateManifestError):
            parse_manifest(json.dumps(d).encode("utf-8"))

        # Bool size (must be rejected!)
        d = dict(self.valid_manifest_dict, size=True)
        with self.assertRaises(UpdateManifestError):
            parse_manifest(json.dumps(d).encode("utf-8"))

        # String size
        d = dict(self.valid_manifest_dict, size=str(self.valid_size))
        with self.assertRaises(UpdateManifestError):
            parse_manifest(json.dumps(d).encode("utf-8"))

        # Size too small (< 1MB)
        d = dict(self.valid_manifest_dict, size=500)
        with self.assertRaises(UpdateManifestError):
            parse_manifest(json.dumps(d).encode("utf-8"))

        # Invalid SHA-256 (wrong length or characters)
        d = dict(self.valid_manifest_dict, sha256="not_a_sha256")
        with self.assertRaises(UpdateManifestError):
            parse_manifest(json.dumps(d).encode("utf-8"))

        # Invalid SHA-256 (63 chars)
        d = dict(self.valid_manifest_dict, sha256=self.valid_sha256[:63])
        with self.assertRaises(UpdateManifestError):
            parse_manifest(json.dumps(d).encode("utf-8"))

        # Oversize JSON (> 64 KiB)
        oversize_data = dict(self.valid_manifest_dict, notes="A" * (MAX_MANIFEST_BYTES + 100))
        with self.assertRaises(UpdateManifestError):
            parse_manifest(json.dumps(oversize_data).encode("utf-8"))

        # Invalid UTF-8
        with self.assertRaises(UpdateManifestError):
            parse_manifest(b"\xff\xfe\x00\x00")

        # HTML challenge instead of JSON
        html_page = b"<!DOCTYPE html><html><body>Just a moment...</body></html>"
        with self.assertRaises(UpdateManifestError):
            parse_manifest(html_page)

    def test_03_reject_invalid_urls(self) -> None:
        """Requirement 3: Reject HTTP, wrong host, userinfo, non-default port, wrong version path, query/fragment."""
        # Manifest URL validations
        with self.assertRaises(UpdateManifestError):
            validate_manifest_url("http://dl.cheneylab.cn/stable/latest.json")
        with self.assertRaises(UpdateManifestError):
            validate_manifest_url("https://malicious.com/stable/latest.json")
        with self.assertRaises(UpdateManifestError):
            validate_manifest_url("https://user:pass@dl.cheneylab.cn/stable/latest.json")
        with self.assertRaises(UpdateManifestError):
            validate_manifest_url("https://dl.cheneylab.cn:8080/stable/latest.json")
        with self.assertRaises(UpdateManifestError):
            validate_manifest_url("https://dl.cheneylab.cn/stable/latest.json?token=123")
        with self.assertRaises(UpdateManifestError):
            validate_manifest_url("https://dl.cheneylab.cn/stable/latest.json#sec")

        # Installer URL validations
        with self.assertRaises(UpdateManifestError):
            validate_installer_url("http://dl.cheneylab.cn/releases/v1.5.0/MsgNotifierSetup.exe", "1.5.0")
        with self.assertRaises(UpdateManifestError):
            validate_installer_url("https://evil.org/releases/v1.5.0/MsgNotifierSetup.exe", "1.5.0")
        with self.assertRaises(UpdateManifestError):
            validate_installer_url("https://dl.cheneylab.cn/releases/v1.5.0/malware.exe", "1.5.0")
        with self.assertRaises(UpdateManifestError):
            # Version in path does not match expected version
            validate_installer_url("https://dl.cheneylab.cn/releases/v1.4.0/MsgNotifierSetup.exe", "1.5.0")
        with self.assertRaises(UpdateManifestError):
            validate_installer_url("https://dl.cheneylab.cn/releases/v1.5.0/MsgNotifierSetup.exe?dl=1", "1.5.0")
        with self.assertRaises(UpdateManifestError):
            validate_installer_url("https://dl.cheneylab.cn/releases/v1.5.0/MsgNotifierSetup.exe#frag", "1.5.0")

    def test_04_reject_redirects_in_handler(self) -> None:
        """Requirement 4: Reject malicious cross-host or any HTTP redirect before following it."""
        handler = NoRedirectHandler()
        req = urllib.request.Request("https://dl.cheneylab.cn/stable/latest.json")
        headers = {"Location": "https://attacker.com/evil.json"}
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            handler.http_error_302(req, None, 302, "Found", headers)
        self.assertIn("Redirect not permitted", str(ctx.exception))
        ctx.exception.close()


class TestUpdateClientCacheAndDownload(unittest.TestCase):
    """Tests 5, 6, 7, 8: Cache validation and streaming download."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.cache_dir = Path(self.temp_dir.name)

        self.valid_payload = _make_dummy_installer()
        self.valid_sha256 = hashlib.sha256(self.valid_payload).hexdigest()
        self.valid_size = len(self.valid_payload)
        self.release = ReleaseInfo(
            version="1.5.0",
            url="https://dl.cheneylab.cn/releases/v1.5.0/MsgNotifierSetup.exe",
            sha256=self.valid_sha256,
            size=self.valid_size,
            notes="测试更新",
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_05_cache_validation_scenarios(self) -> None:
        """Requirement 5: Cache: exact version+size+hash MZ accepted; bad hash/size/stale rejected."""
        final_path = verified_installer_path(self.release, self.cache_dir)
        self.assertFalse(verify_installer(final_path, self.release))

        # 1. Non-existent file
        self.assertFalse(verify_installer(final_path, self.release))

        # 2. File with same size and MZ header, but corrupted content (bad hash)
        bad_payload = b"MZ" + b"Y" * (self.valid_size - 2)
        final_path.write_bytes(bad_payload)
        self.assertFalse(verify_installer(final_path, self.release))

        # 3. File missing MZ header
        no_mz_payload = b"AB" + b"X" * (self.valid_size - 2)
        final_path.write_bytes(no_mz_payload)
        self.assertFalse(verify_installer(final_path, self.release))

        # 4. File with wrong size
        final_path.write_bytes(self.valid_payload[:500_000])
        self.assertFalse(verify_installer(final_path, self.release))

        # 5. Perfect file matching exact size, MZ, and SHA-256
        final_path.write_bytes(self.valid_payload)
        self.assertTrue(verify_installer(final_path, self.release))

        # 6. Stale version: release v1.6.0 does not accept v1.5.0 cache file
        rel_160 = ReleaseInfo(
            version="1.6.0",
            url="https://dl.cheneylab.cn/releases/v1.6.0/MsgNotifierSetup.exe",
            sha256=self.valid_sha256,
            size=self.valid_size,
        )
        self.assertEqual(verified_installer_path(rel_160, self.cache_dir).name, "Knock_Update-v1.6.0.exe")
        self.assertFalse(verify_installer(verified_installer_path(rel_160, self.cache_dir), rel_160))

    def test_06_successful_streamed_download(self) -> None:
        """Requirement 6: Streamed download produces correct digest/size, commits verified .part atomically."""
        mock_resp = MagicMock()
        mock_resp.headers = {"Content-Length": str(self.valid_size)}
        mock_resp.read.side_effect = [
            self.valid_payload[:500_000],
            self.valid_payload[500_000:],
            b"",
        ]
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = None

        mock_opener = MagicMock()
        mock_opener.open.return_value = mock_resp

        progress_calls = []

        def progress_cb(dl: int, tot: int) -> None:
            progress_calls.append((dl, tot))

        with patch("update_client._build_opener", return_value=mock_opener):
            saved_path = download_installer(
                self.release,
                base_dir=self.cache_dir,
                progress=progress_cb,
            )

        self.assertTrue(saved_path.is_file())
        self.assertEqual(saved_path.name, "Knock_Update-v1.5.0.exe")
        self.assertEqual(saved_path.stat().st_size, self.valid_size)
        self.assertTrue(verify_installer(saved_path, self.release))
        self.assertTrue(len(progress_calls) > 0)
        self.assertEqual(progress_calls[-1], (self.valid_size, self.valid_size))

        # Ensure no dangling .part files
        part_files = list(self.cache_dir.glob("*.part"))
        self.assertEqual(len(part_files), 0)

    def test_07_corrupted_truncated_oversized_download_cleanup(self) -> None:
        """Requirement 7: Truncated/mismatched/oversized downloads fail; no surviving invalid final artifact."""
        # Case A: Truncated download (fewer bytes than size)
        mock_resp_trunc = MagicMock()
        mock_resp_trunc.headers = {"Content-Length": str(self.valid_size)}
        mock_resp_trunc.read.side_effect = [self.valid_payload[:500_000], b""]
        mock_resp_trunc.__enter__.return_value = mock_resp_trunc
        mock_resp_trunc.__exit__.return_value = None

        mock_opener = MagicMock()
        mock_opener.open.return_value = mock_resp_trunc

        with patch("update_client._build_opener", return_value=mock_opener):
            with self.assertRaises(UpdateChecksumError):
                download_installer(self.release, base_dir=self.cache_dir)

        final_path = verified_installer_path(self.release, self.cache_dir)
        self.assertFalse(final_path.exists())
        self.assertEqual(len(list(self.cache_dir.glob("*.part"))), 0)

        # Case B: SHA-256 hash mismatch
        bad_payload = b"MZ" + b"Z" * (self.valid_size - 2)
        mock_resp_bad_hash = MagicMock()
        mock_resp_bad_hash.headers = {"Content-Length": str(self.valid_size)}
        mock_resp_bad_hash.read.side_effect = [bad_payload, b""]
        mock_resp_bad_hash.__enter__.return_value = mock_resp_bad_hash
        mock_resp_bad_hash.__exit__.return_value = None

        mock_opener.open.return_value = mock_resp_bad_hash
        with patch("update_client._build_opener", return_value=mock_opener):
            with self.assertRaises(UpdateChecksumError):
                download_installer(self.release, base_dir=self.cache_dir)

        self.assertFalse(final_path.exists())
        self.assertEqual(len(list(self.cache_dir.glob("*.part"))), 0)

        # Case C: Oversized download (more bytes than manifest)
        oversized = self.valid_payload + b"EXTRA_BYTES"
        mock_resp_over = MagicMock()
        mock_resp_over.headers = {}
        mock_resp_over.read.side_effect = [oversized, b""]
        mock_resp_over.__enter__.return_value = mock_resp_over
        mock_resp_over.__exit__.return_value = None

        mock_opener.open.return_value = mock_resp_over
        with patch("update_client._build_opener", return_value=mock_opener):
            with self.assertRaises(UpdateDownloadError):
                download_installer(self.release, base_dir=self.cache_dir)

        self.assertFalse(final_path.exists())
        self.assertEqual(len(list(self.cache_dir.glob("*.part"))), 0)

    def test_08_cancel_cleans_own_part_leaves_existing_cache(self) -> None:
        """Requirement 8: Cancel midway cleans its own .part, leaves existing verified cache untouched."""
        final_path = verified_installer_path(self.release, self.cache_dir)
        # Pre-seed with valid cache
        final_path.write_bytes(self.valid_payload)
        self.assertTrue(verify_installer(final_path, self.release))

        # Now simulate a second download where cancel flag triggers
        cancel_flag = [True]
        mock_resp = MagicMock()
        mock_resp.headers = {"Content-Length": str(self.valid_size)}
        mock_resp.read.side_effect = [self.valid_payload[:100_000], b""]
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = None

        mock_opener = MagicMock()
        mock_opener.open.return_value = mock_resp

        # Force download by bypassing existing file check temporarily
        with patch("update_client.verify_installer", side_effect=[False, True]):
            with patch("update_client._build_opener", return_value=mock_opener):
                with self.assertRaises(UpdateCancelledError):
                    download_installer(self.release, base_dir=self.cache_dir, cancel=cancel_flag)

        # The existing verified final cache remains intact!
        self.assertTrue(final_path.exists())
        self.assertEqual(final_path.stat().st_size, self.valid_size)
        self.assertEqual(len(list(self.cache_dir.glob("*.part"))), 0)


class TestUpdateLogicAndIntegration(unittest.TestCase):
    """Tests 9, 10, 11, 12: Comparison, error handling, handoff, and UI scheduling."""

    def test_09_version_comparison_parity(self) -> None:
        """Requirement 9: compare_versions() semantics: 1.4.7 vs 1.4.7 = 0; 1.5.0 = 1; 1.4.6 = -1."""
        current = "1.4.7"
        self.assertEqual(compare_versions("1.4.7", current), 0)
        self.assertEqual(compare_versions("1.5.0", current), 1)
        self.assertEqual(compare_versions("1.4.6", current), -1)
        self.assertEqual(compare_versions("2.0.0", current), 1)
        self.assertEqual(compare_versions("1.4.7.1", current), 1)

    def test_10_fetch_failure_handling_and_no_silent_fallback(self) -> None:
        """Requirement 10: Timeout, HTTP 403, HTML challenge -> failure (NOT 'no update', NOT GitHub fallback)."""
        # HTTP 403
        err = urllib.error.HTTPError("url", 403, "Forbidden", {}, io.BytesIO())
        try:
            with patch("urllib.request.OpenerDirector.open", side_effect=err):
                with self.assertRaises(UpdateManifestError):
                    fetch_latest_release()
        finally:
            err.close()

        # Timeout
        with patch("urllib.request.OpenerDirector.open", side_effect=urllib.error.URLError("timed out")):
            with self.assertRaises(UpdateManifestError):
                fetch_latest_release()

        # HTML challenge response
        mock_resp = MagicMock()
        mock_resp.read.return_value = b"<!DOCTYPE html><html><body>Cloudflare Challenge</body></html>"
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = None

        with patch("update_client._build_opener") as mock_bo:
            mock_bo.return_value.open.return_value = mock_resp
            with self.assertRaises(UpdateManifestError):
                fetch_latest_release()

    def test_11_target_version_success_marker_and_dev_mode_guard(self) -> None:
        """Requirement 11: Success marker writes target release.version; dev/non-frozen skips execution."""
        from settings_app import SettingsApp

        # In dev mode (not frozen), _run_installer must not execute batch or kill app
        app = SettingsApp.__new__(SettingsApp)
        app._update_state_store = MagicMock()
        app.win = MagicMock()

        dummy_installer = _make_dummy_installer()
        with tempfile.NamedTemporaryFile(suffix=".exe", delete=False) as tmp:
            tmp.write(dummy_installer)
            tmp_path = Path(tmp.name)

        try:
            # sys.frozen is False in unittest
            with patch("sys.frozen", False, create=True):
                app._run_installer(tmp_path, target_version="1.5.0")
                # Mutex / batch should NOT be executed
                flag = Path(tempfile.gettempdir()) / "Knock_Updated"
                self.assertFalse(flag.exists())

            # When simulated as frozen, target_version "1.5.0" must be written to flag file
            with patch("sys.frozen", True, create=True):
                with patch("subprocess.Popen") as mock_popen:
                    app._run_installer(tmp_path, target_version="1.5.0")
                    flag = Path(tempfile.gettempdir()) / "Knock_Updated"
                    self.assertTrue(flag.exists())
                    self.assertEqual(flag.read_text(encoding="utf-8").strip(), "1.5.0")
                    flag.unlink()
                    mock_popen.assert_called_once()
        finally:
            if tmp_path.exists():
                tmp_path.unlink()

    def test_12_check_update_ui_scheduling_on_main_thread(self) -> None:
        """Requirement 12: _check_update schedules dialog/label on Tk main thread via self.win.after()."""
        from settings_app import SettingsApp

        app = SettingsApp.__new__(SettingsApp)
        app._update_state_store = MagicMock()
        app._update_btn = MagicMock()
        app.win = MagicMock()

        valid_payload = _make_dummy_installer()
        valid_sha = hashlib.sha256(valid_payload).hexdigest()
        release_150 = ReleaseInfo(
            version="1.5.0",
            url="https://dl.cheneylab.cn/releases/v1.5.0/MsgNotifierSetup.exe",
            sha256=valid_sha,
            size=len(valid_payload),
            notes="新版功能",
        )

        with patch("settings_app.fetch_latest_release", return_value=release_150):
            app._check_update(silent=False)

        # win.after() must have been called to schedule UI work on main thread
        self.assertTrue(app.win.after.called)
        after_calls = [call[0] for call in app.win.after.call_args_list]
        self.assertTrue(any(c[0] == 0 for c in after_calls))


class TestUpdateDialogCancellationAndFlow(unittest.TestCase):
    """CF-1 R1 Regression tests: cancellation lifecycle, retry token freshness, dismissal, and cache handoff."""

    def setUp(self) -> None:
        self.payload = _make_dummy_installer()
        self.release = ReleaseInfo(
            version="1.5.0",
            url="https://dl.cheneylab.cn/releases/v1.5.0/MsgNotifierSetup.exe",
            sha256=hashlib.sha256(self.payload).hexdigest(),
            size=len(self.payload),
            notes="测试说明",
        )

    def test_13_cancel_active_download_no_installer_handoff(self) -> None:
        """1. Cancel an active download -> no installer handoff."""
        from settings_app import SettingsApp

        app = SettingsApp.__new__(SettingsApp)
        app._update_state_store = MagicMock()
        app.win = MagicMock()
        mock_run = MagicMock()
        app._run_installer = mock_run

        cancel_flag = [True]
        finish_called = [False]

        def finish_cb(cancelled=False):
            finish_called[0] = cancelled

        with patch("settings_app.download_installer", side_effect=UpdateCancelledError("Cancelled")):
            app._download_install(self.release, MagicMock(), MagicMock(), None, cancel_flag, on_finish=finish_cb)

        # No installer handoff!
        mock_run.assert_not_called()
        # Verify win.after scheduled on_finish(cancelled=True)
        for call_args in app.win.after.call_args_list:
            call_args[0][1]()
        self.assertTrue(finish_called[0])

    def test_14_handoff_queued_on_tk_main_thread_not_called_immediately(self) -> None:
        """1. download_installer returns verified path and queues Tk handoff; before callback runs, _run_installer is NOT called."""
        from settings_app import SettingsApp

        app = SettingsApp.__new__(SettingsApp)
        app._update_state_store = MagicMock()
        app.win = MagicMock()
        mock_run = MagicMock()
        app._run_installer = mock_run

        mock_dlg = MagicMock()
        mock_dlg.winfo_exists.return_value = True
        mock_status = MagicMock()
        mock_bar = MagicMock()
        cancel_flag = [False]
        finish_events = []

        fake_path = Path("fake_verified_installer.exe")

        with patch("settings_app.download_installer", return_value=fake_path):
            app._download_install(
                self.release,
                mock_status,
                mock_dlg,
                mock_bar,
                cancel_flag,
                on_finish=lambda cancelled=False: finish_events.append(cancelled),
            )

        # Worker queued exactly one callback via self.win.after(0, ...)
        app.win.after.assert_called_once()
        self.assertEqual(app.win.after.call_args[0][0], 0)

        # Before queued callback runs, _run_installer is NOT called!
        mock_run.assert_not_called()
        self.assertEqual(finish_events, [])

    def test_15_cancel_after_download_before_handoff_callback_prevents_install(self) -> None:
        """2. Mark token cancelled after download returned but before queued handoff callback executes -> _run_installer is NOT called."""
        from settings_app import SettingsApp

        app = SettingsApp.__new__(SettingsApp)
        app._update_state_store = MagicMock()
        app.win = MagicMock()
        mock_run = MagicMock()
        app._run_installer = mock_run

        mock_dlg = MagicMock()
        mock_dlg.winfo_exists.return_value = True
        mock_status = MagicMock()
        mock_bar = MagicMock()
        cancel_flag = [False]
        finish_events = []

        fake_path = Path("fake_verified_installer.exe")

        with patch("settings_app.download_installer", return_value=fake_path):
            app._download_install(
                self.release,
                mock_status,
                mock_dlg,
                mock_bar,
                cancel_flag,
                on_finish=lambda cancelled=False: finish_events.append(cancelled),
            )

        # Capture the queued callback
        handoff_cb = app.win.after.call_args[0][1]

        # User dismisses / cancels after download completed, before Tk executes callback
        cancel_flag[0] = True

        # Now Tk main thread executes the queued handoff callback
        handoff_cb()

        # Authoritative check prevented installation
        mock_run.assert_not_called()
        self.assertEqual(finish_events, [True])
        app._update_state_store.append_log.assert_any_call(
            "download_cancelled",
            url=self.release.url,
            version=self.release.version,
            reason="dismissed_before_handoff",
        )

    def test_16_dialog_destroyed_before_handoff_callback_prevents_install(self) -> None:
        """3. Dialog destroyed (winfo_exists=False) when queued callback runs -> _run_installer is NOT called."""
        from settings_app import SettingsApp

        app = SettingsApp.__new__(SettingsApp)
        app._update_state_store = MagicMock()
        app.win = MagicMock()
        mock_run = MagicMock()
        app._run_installer = mock_run

        mock_dlg = MagicMock()
        mock_dlg.winfo_exists.return_value = True
        mock_status = MagicMock()
        mock_bar = MagicMock()
        cancel_flag = [False]
        finish_events = []

        fake_path = Path("fake_verified_installer.exe")

        with patch("settings_app.download_installer", return_value=fake_path):
            app._download_install(
                self.release,
                mock_status,
                mock_dlg,
                mock_bar,
                cancel_flag,
                on_finish=lambda cancelled=False: finish_events.append(cancelled),
            )

        handoff_cb = app.win.after.call_args[0][1]

        # Dialog was destroyed (e.g. window closed via OS or WM_DELETE_WINDOW)
        mock_dlg.winfo_exists.return_value = False

        # Execute queued callback
        handoff_cb()

        # Must not install!
        mock_run.assert_not_called()
        self.assertEqual(finish_events, [True])
        app._update_state_store.append_log.assert_any_call(
            "download_cancelled",
            url=self.release.url,
            version=self.release.version,
            reason="dismissed_before_handoff",
        )

    def test_16b_valid_handoff_executes_installer_exactly_once(self) -> None:
        """4. No cancellation and dialog exists -> executing queued callback calls _run_installer exactly once."""
        from settings_app import SettingsApp

        app = SettingsApp.__new__(SettingsApp)
        app._update_state_store = MagicMock()
        app.win = MagicMock()
        mock_run = MagicMock()
        app._run_installer = mock_run

        mock_dlg = MagicMock()
        mock_dlg.winfo_exists.return_value = True
        mock_status = MagicMock()
        mock_bar = MagicMock()
        cancel_flag = [False]
        finish_events = []

        fake_path = Path("fake_verified_installer.exe")

        with patch("settings_app.download_installer", return_value=fake_path):
            app._download_install(
                self.release,
                mock_status,
                mock_dlg,
                mock_bar,
                cancel_flag,
                on_finish=lambda cancelled=False: finish_events.append(cancelled),
            )

        handoff_cb = app.win.after.call_args[0][1]
        mock_run.assert_not_called()

        # Execute queued callback
        handoff_cb()

        mock_run.assert_called_once_with(fake_path, target_version=self.release.version)
        self.assertEqual(finish_events, [False])
        mock_status.configure.assert_called_with(text="安装中，请稍候...")
        mock_bar.configure.assert_called_with(value=100)

    def test_16c_retry_after_cancelled_attempt_starts_fresh_token_production_flow(self) -> None:
        """5. Cancelled attempt resets active and permits fresh-token Retry via production callbacks."""
        import tkinter as tk
        from settings_app import SettingsApp

        root = tk.Tk()
        root.withdraw()
        try:
            app = SettingsApp.__new__(SettingsApp)
            app.win = root
            app._update_state_store = MagicMock()

            download_calls = []

            def fake_download_install(release, status, dlg, bar=None, cancel_flag=None, on_finish=None):
                download_calls.append({
                    "release": release,
                    "cancel_flag": cancel_flag,
                    "on_finish": on_finish,
                })

            app._download_install = fake_download_install

            with patch("settings_app.verify_installer", return_value=False):
                # 1. Open dialog in production code
                app._show_update_dialog(self.release, cached=False)

                # 2. User clicks "立即更新"
                app._upg_btn.invoke()

                self.assertEqual(len(download_calls), 1)
                token1 = download_calls[0]["cancel_flag"]
                on_finish1 = download_calls[0]["on_finish"]
                self.assertFalse(token1[0])

                # 3. User clicks "取消"
                app._cancel_btn.invoke()
                self.assertTrue(token1[0])

                # 4. Attempt 1 completes with cancellation
                on_finish1(cancelled=True)

                # UI was reset: button now says "重新下载"
                self.assertEqual(app._upg_btn.cget("text"), "重新下载")

                # 5. User clicks "重新下载" (Retry)
                app._upg_btn.invoke()

                self.assertEqual(len(download_calls), 2)
                token2 = download_calls[1]["cancel_flag"]
                self.assertIsNot(token2, token1)
                self.assertFalse(token2[0])
        finally:
            root.destroy()

    def test_16d_dialog_dismissal_cancels_active_token_production_flow(self) -> None:
        """6. Closing dialog marks active attempt token cancelled in production code."""
        import tkinter as tk
        from settings_app import SettingsApp

        root = tk.Tk()
        root.withdraw()
        try:
            app = SettingsApp.__new__(SettingsApp)
            app.win = root
            app._update_state_store = MagicMock()

            download_calls = []

            def fake_download_install(release, status, dlg, bar=None, cancel_flag=None, on_finish=None):
                download_calls.append({
                    "cancel_flag": cancel_flag,
                    "on_finish": on_finish,
                })

            app._download_install = fake_download_install

            with patch("settings_app.verify_installer", return_value=False):
                app._show_update_dialog(self.release, cached=False)
                app._upg_btn.invoke()

                self.assertEqual(len(download_calls), 1)
                token = download_calls[0]["cancel_flag"]
                self.assertFalse(token[0])

                # Dismiss dialog via WM_DELETE_WINDOW protocol
                toplevels = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
                self.assertEqual(len(toplevels), 1)
                dlg = toplevels[0]
                close_cmd = dlg.wm_protocol("WM_DELETE_WINDOW")
                root.tk.call(close_cmd)

                # Active token is cancelled and window is destroyed
                self.assertTrue(token[0])
                self.assertFalse(dlg.winfo_exists())
        finally:
            root.destroy()

    def test_17_cache_install_path_verified_target_version(self) -> None:
        """5. Existing cache/install path still uses the verified target version."""
        from settings_app import SettingsApp

        app = SettingsApp.__new__(SettingsApp)
        app._update_state_store = MagicMock()
        app.win = MagicMock()

        with tempfile.TemporaryDirectory() as td:
            cache_path = Path(td) / "Knock_Update-v1.5.0.exe"
            cache_path.write_bytes(self.payload)

            with patch("settings_app.verified_installer_path", return_value=cache_path):
                with patch("settings_app.verify_installer", return_value=True):
                    with patch("sys.frozen", True, create=True):
                        with patch("subprocess.Popen"):
                            app._run_installer(cache_path, target_version=self.release.version)
                            flag = Path(tempfile.gettempdir()) / "Knock_Updated"
                            self.assertTrue(flag.exists())
                            self.assertEqual(flag.read_text(encoding="utf-8").strip(), "1.5.0")
                            flag.unlink()

    def test_18_dialog_signature_and_no_fake_release_fallback(self) -> None:
        """6. Dialog accepts a real ReleaseInfo; old fake compatibility path is gone."""
        import inspect
        import settings_app
        from settings_app import SettingsApp

        sig = inspect.signature(SettingsApp._show_update_dialog)
        params = list(sig.parameters.keys())
        self.assertEqual(params, ["self", "release", "cached"])
        # Ensure UPDATE_DOWNLOAD_HOST is not in settings_app
        self.assertFalse(hasattr(settings_app, "UPDATE_DOWNLOAD_HOST"))


if __name__ == "__main__":
    unittest.main()
