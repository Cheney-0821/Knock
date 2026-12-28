"""Non-blocking R2 manifest check for the headless WinUI host.

This stage intentionally does NOT download or launch an installer. Existing R2
validation and UpdateStateStore remain the sole sources of check semantics.
"""
from __future__ import annotations

import threading
from pathlib import Path

from update_client import fetch_latest_release
from update_state import UpdateStateStore
from version import APP_VERSION, compare_versions


class UpdateCheckService:
    def __init__(self, data_dir: str | Path, *, fetch=fetch_latest_release,
                 store: UpdateStateStore | None = None, current_version: str = APP_VERSION,
                 on_completed=None):
        self.store = store if store is not None else UpdateStateStore(Path(data_dir))
        self._fetch = fetch
        self._version = current_version
        self._lock = threading.Lock()
        self._running = False
        self._on_completed = on_completed
        self.was_upgraded = False
        reconcile = getattr(self.store, 'reconcile_for_version', None)
        if callable(reconcile):
            self.was_upgraded = bool(reconcile(self._version))

    def snapshot(self) -> dict:
        state = self.store.load()
        with self._lock:
            busy = self._running
        # A failed disk write must never re-expose a previous binary's update
        # availability in the current version's in-memory UI snapshot.
        if state.get('current_version', self._version) != self._version:
            state.update(last_check_result='never_checked', latest_version=None,
                         error=None)
        elif state.get('last_check_result') == 'update_available':
            latest = state.get('latest_version')
            try:
                stale = not isinstance(latest, str) or compare_versions(latest, self._version) <= 0
            except (ValueError, TypeError):
                stale = True
            if stale:
                state.update(last_check_result='never_checked', latest_version=None,
                             error=None)
        # Busy must reflect live work, even if a save to disk failed.
        if busy:
            state['last_check_result'] = 'checking'
        elif state.get('last_check_result') == 'checking':
            # A previous process may have exited during a check. The persisted
            # transient state must not leave the WinUI retry button disabled.
            state['last_check_result'] = 'check_failed'
            state['error'] = 'previous_check_interrupted'
        state['current_version'] = self._version
        return {
            'current_version': state.get('current_version', self._version),
            'last_check_result': state.get('last_check_result', 'never_checked'),
            'latest_version': state.get('latest_version'),
            'last_check_at': state.get('last_check_at'),
            'error': state.get('error'),
        }

    def start_check(self) -> bool:
        """Start at most one async check. Never block the RPC owner thread."""
        with self._lock:
            if self._running:
                return False
            self._running = True
        try:
            self.store.record_check_started()
            threading.Thread(target=self._run, name='KnockR2Check', daemon=True).start()
            return True
        except Exception as exc:
            self.store.record_check_failed(exc)
            with self._lock:
                self._running = False
            return False

    def _run(self):
        release = None
        result = 'check_failed'
        try:
            release = self._fetch()
            compared = compare_versions(release.version, self._version)
            result = ('update_available' if compared > 0 else
                      'no_update' if compared == 0 else
                      'current_newer_than_latest')
            self.store.record_check_success(latest_version=release.version,
                                            result=result,
                                            release_url=release.notes_url or release.url)
            if hasattr(self.store, 'record_notice'):
                notice_obj = getattr(release, 'notice', None)
                if notice_obj is not None:
                    self.store.record_notice({
                        'id': notice_obj.id,
                        'title': notice_obj.title,
                        'body': notice_obj.body,
                        'title_en': notice_obj.title_en,
                        'body_en': notice_obj.body_en,
                        'level': notice_obj.level,
                        'url': notice_obj.url,
                        'min_version': notice_obj.min_version,
                        'max_version': notice_obj.max_version,
                    })
                else:
                    self.store.record_notice(None)
        except Exception as exc:
            self.store.record_check_failed(exc)
        finally:
            with self._lock:
                self._running = False
            if self._on_completed is not None:
                try:
                    self._on_completed(result, release)
                except Exception as exc:
                    # An optional scheduler callback must never corrupt the
                    # check worker's already-persisted outcome.
                    self.store.append_log('background_update_callback_failed',
                                          error=type(exc).__name__)
