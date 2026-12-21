"""Direct worker liveness and regression test for MonitorCoreMixin._run_mon.

Verifies:
1. monitor_core imports both load_settings and DEFAULTS.
2. Both HeadlessCore and SettingsApp share MonitorCoreMixin._run_mon.
3. The real MonitorCoreMixin._run_mon loop executes continuously on a background
   thread without NameError or thread crash.
4. AudioUtilities.GetAllSessions is called repeatedly while monitoring=True.
5. The worker terminates cleanly when monitoring is set to False.
"""
from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import core_settings
import monitor_core
from headless_core import HeadlessCore
from settings_app import SettingsApp


class MinimalMonitorHost(monitor_core.MonitorCoreMixin):
    """Minimal test host subclassing MonitorCoreMixin without UI."""

    def __init__(self) -> None:
        self.monitoring = False
        self._monitor_generation = 0


class TestMonitorCore(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="msgnotifier_dev_data_")
        self.dev_data_path = self.temp_dir.name
        self.prev_dev_data = os.environ.get("MSGNOTIFIER_DEV_DATA_DIR")
        os.environ["MSGNOTIFIER_DEV_DATA_DIR"] = self.dev_data_path

    def tearDown(self) -> None:
        if self.prev_dev_data is not None:
            os.environ["MSGNOTIFIER_DEV_DATA_DIR"] = self.prev_dev_data
        else:
            os.environ.pop("MSGNOTIFIER_DEV_DATA_DIR", None)
        self.temp_dir.cleanup()

    def test_monitor_core_exports_and_imports(self) -> None:
        """Requirement: monitor_core.load_settings and monitor_core.DEFAULTS must exist."""
        self.assertTrue(
            hasattr(monitor_core, "load_settings"),
            "monitor_core must import load_settings from core_settings",
        )
        self.assertTrue(
            callable(monitor_core.load_settings),
            "monitor_core.load_settings must be callable",
        )
        self.assertTrue(
            hasattr(monitor_core, "DEFAULTS"),
            "monitor_core must import DEFAULTS from core_settings",
        )
        self.assertIsInstance(monitor_core.DEFAULTS, dict)
        self.assertIn("targets", monitor_core.DEFAULTS)

    def test_hosts_share_exact_mixin_implementation(self) -> None:
        """Demonstrates that both headless and legacy Tk hosts use MonitorCoreMixin."""
        self.assertTrue(issubclass(HeadlessCore, monitor_core.MonitorCoreMixin))
        self.assertTrue(issubclass(SettingsApp, monitor_core.MonitorCoreMixin))
        self.assertIs(
            HeadlessCore._run_mon,
            monitor_core.MonitorCoreMixin._run_mon,
            "HeadlessCore must use the extracted MonitorCoreMixin._run_mon",
        )
        self.assertIs(
            SettingsApp._run_mon,
            monitor_core.MonitorCoreMixin._run_mon,
            "SettingsApp must use the extracted MonitorCoreMixin._run_mon",
        )

    def _execute_liveness_test(self, host: monitor_core.MonitorCoreMixin) -> int:
        """Run real _run_mon on background thread, assert liveness and clean exit."""
        # Pre-condition check: symbols required by _run_mon must exist in monitor_core
        self.assertTrue(hasattr(monitor_core, "load_settings"))
        self.assertTrue(hasattr(monitor_core, "DEFAULTS"))

        calls: list[float] = []

        def fake_get_all_sessions() -> list:
            calls.append(time.monotonic())
            return []

        worker_exceptions: list[Exception] = []

        def thread_target() -> None:
            try:
                host._run_mon(1)
            except Exception as exc:
                worker_exceptions.append(exc)

        host.monitoring = True
        host._monitor_generation = 1
        worker = threading.Thread(target=thread_target, daemon=True)

        isolated_stats = os.path.join(self.dev_data_path, "stats.json")
        isolated_settings = os.path.join(self.dev_data_path, "settings.json")

        with patch.object(
            monitor_core.AudioUtilities, "GetAllSessions", side_effect=fake_get_all_sessions
        ), patch.object(
            monitor_core, "STATS_FILE", isolated_stats
        ), patch.object(
            core_settings, "SETTINGS_FILE", isolated_settings
        ):
            try:
                worker.start()
                # Observe worker for at least ~0.55s (covers multiple 0.2s sleep cycles)
                time.sleep(0.55)

                self.assertTrue(
                    worker.is_alive(),
                    "Worker thread must remain alive during the observation interval",
                )
                self.assertEqual(
                    worker_exceptions,
                    [],
                    f"Worker thread failed with exception: {worker_exceptions}",
                )
                self.assertGreaterEqual(
                    len(calls),
                    2,
                    f"GetAllSessions should have been invoked at least twice, got {len(calls)}",
                )
            finally:
                # Always clean up worker even if an assertion failed
                host.monitoring = False
                worker.join(timeout=2.0)
                self.assertFalse(
                    worker.is_alive(),
                    "Worker thread must exit cleanly within timeout after monitoring=False",
                )

        return len(calls)

    def test_run_mon_liveness_direct_mixin_host(self) -> None:
        """Exercises actual _run_mon on a direct MonitorCoreMixin subclass."""
        host = MinimalMonitorHost()
        call_count = self._execute_liveness_test(host)
        self.assertGreaterEqual(call_count, 2)

    def test_run_mon_liveness_legacy_settings_app(self) -> None:
        """Exercises actual _run_mon on a legacy SettingsApp instance without GUI setup."""
        legacy = SettingsApp.__new__(SettingsApp)
        legacy.monitoring = False
        legacy._monitor_generation = 0
        call_count = self._execute_liveness_test(legacy)
        self.assertGreaterEqual(call_count, 2)

    def test_run_mon_liveness_headless_core(self) -> None:
        """Exercises actual _run_mon on a HeadlessCore instance."""
        headless = HeadlessCore.__new__(HeadlessCore)
        headless.monitoring = False
        headless._monitor_generation = 0
        call_count = self._execute_liveness_test(headless)
        self.assertGreaterEqual(call_count, 2)


if __name__ == "__main__":
    unittest.main()
