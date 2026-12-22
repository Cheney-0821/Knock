"""UI-2C2B: download and verify an R2 installer without touching Tk or WinUI.

The caller must explicitly authorize handoff; merely checking/downloading never
executes the installer. The legacy authenticated R2 client owns integrity rules.
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Callable

from update_client import (ReleaseInfo, UpdateCancelledError, UpdateError,
                           download_installer, fetch_latest_release,
                           verify_installer)
from update_state import UpdateStateStore
from version import APP_VERSION, compare_versions


class UpdateDeliveryService:
    def __init__(self, data_dir: str | Path, *, fetch: Callable = fetch_latest_release,
                 download: Callable = download_installer,
                 verify: Callable = verify_installer,
                 store: UpdateStateStore | None = None,
                 current_version: str = APP_VERSION, on_ready=None):
        self.store = store or UpdateStateStore(Path(data_dir))
        self._fetch, self._download, self._verify = fetch, download, verify
        self._version = current_version
        self._on_ready = on_ready
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._worker: threading.Thread | None = None
        self._status = 'idle'
        self._error: str | None = None
        self._done = 0
        self._total = 0
        self._release: ReleaseInfo | None = None
        self._path: Path | None = None

    def snapshot(self) -> dict:
        with self._lock:
            return {
                'download_status': self._status,
                'downloaded_bytes': self._done,
                'download_total_bytes': self._total,
                'download_error': self._error,
                'ready_to_install': self._status == 'ready',
                'can_install': bool(getattr(sys, 'frozen', False)),
            }

    def clear_finished_for_recheck(self) -> bool:
        """Drop old download UI after an explicit new version check.

        Never clear a live worker, active download or installer handoff.
        """
        with self._lock:
            if self._status in ('preparing', 'downloading', 'installing', 'ready'):
                return False
            if self._worker is not None and self._worker.is_alive():
                return False
            self._status, self._error = 'idle', None
            self._done, self._total = 0, 0
            self._release, self._path = None, None
            return True

    def align_checked_release(self, release: ReleaseInfo | None) -> None:
        """Drop a finished ready state only when a newer check supersedes it.

        A manual version check must not erase a correctly cached installer,
        and a new manifest must never leave a stale 'Install' action visible.
        """
        with self._lock:
            if self._status != 'ready' or self._release is None:
                return
            if release is not None and self._release == release:
                return
            self._status, self._error = 'idle', None
            self._done, self._total = 0, 0
            self._release, self._path = None, None

    def start_download(self, *, release: ReleaseInfo | None = None) -> bool:
        with self._lock:
            if self._status in ('preparing', 'downloading', 'installing'):
                return False
            if self._status == 'ready':
                # Never throw away a verified cache for the same or older release.
                if release is None or (self._release is not None and
                                       compare_versions(release.version, self._release.version) <= 0):
                    return False
            if self._worker is not None and self._worker.is_alive():
                return False
            self._cancel = threading.Event()
            self._status, self._error = 'preparing', None
            self._done, self._total = 0, 0
            self._path, self._release = None, None
            try:
                worker = threading.Thread(target=self._run, args=(self._cancel, release),
                                          name='KnockR2Download', daemon=True)
                worker.start()
                self._worker = worker
                return True
            except Exception as exc:
                self._status = 'failed'
                self._error = f'{type(exc).__name__}: {exc}'
                return False

    def start_background_download(self, release: ReleaseInfo) -> bool:
        """Do not re-download a ready installer or interrupt an active worker."""
        if compare_versions(release.version, self._version) <= 0:
            return False
        return self.start_download(release=release)

    def cancel(self) -> bool:
        with self._lock:
            if self._status not in ('preparing', 'downloading'):
                return False
            self._cancel.set()
            return True

    def _on_progress(self, done: int, total: int, cancel: threading.Event):
        if cancel.is_set():
            raise UpdateCancelledError('Cancelled')
        with self._lock:
            self._status = 'downloading'
            self._done = done
            self._total = total

    def _run(self, cancel: threading.Event, release: ReleaseInfo | None = None):
        try:
            release = release if release is not None else self._fetch()
            if cancel.is_set():
                raise UpdateCancelledError('Cancelled')
            if compare_versions(release.version, self._version) <= 0:
                raise UpdateError('The R2 manifest does not contain a newer version')
            with self._lock:
                self._total = release.size
                self._status = 'downloading'
            path = Path(self._download(release, cancel=cancel.is_set,
                                       progress=lambda d, t: self._on_progress(d, t, cancel)))
            if cancel.is_set():
                raise UpdateCancelledError('Cancelled')
            # The downloader validates in flight (and on cached hits), but
            # also reject a test double or a replaced file before declaring ready.
            if not self._verify(path, release):
                raise UpdateError('Downloaded installer failed final verification')
            with self._lock:
                if cancel.is_set():
                    raise UpdateCancelledError('Cancelled')
                self._release, self._path = release, path
                self._done, self._total = release.size, release.size
                self._status = 'ready'
            self.store.append_log('r2_download_verified', version=release.version,
                                  bytes=release.size)
            if self._on_ready is not None:
                try:
                    self._on_ready(release)
                except Exception:
                    pass
        except UpdateCancelledError:
            with self._lock:
                self._status, self._error = 'cancelled', None
            self.store.append_log('r2_download_cancelled')
        except Exception as exc:
            with self._lock:
                self._status = 'failed'
                self._error = f'{type(exc).__name__}: {exc}'[:180]
            self.store.append_log('r2_download_failed', error=type(exc).__name__)

    def verified_ready_installer(self) -> tuple[Path, ReleaseInfo]:
        """Only for an explicit user-approved install action."""
        with self._lock:
            if self._status != 'ready' or self._release is None or self._path is None:
                raise ValueError('verified_installer_not_ready')
            release, path = self._release, self._path
        if compare_versions(release.version, self._version) <= 0 or not self._verify(path, release):
            with self._lock:
                self._status, self._error = 'failed', 'installer_verification_failed'
            raise ValueError('installer_verification_failed')
        return path, release

    def fail_install(self, error: str):
        with self._lock:
            self._status, self._error = 'failed', str(error)[:180]

    def mark_installing(self):
        with self._lock:
            if self._status != 'ready':
                raise ValueError('installer_not_ready')
            self._status = 'installing'
