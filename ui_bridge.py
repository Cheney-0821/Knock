"""Experimental WinUI companion bridge; stdlib-only HTTP over authenticated loopback.

The host owner thread remains the sole writer of app.cfg/settings.json.
Do not expose this API beyond 127.0.0.1. Do not enable in legacy mode.
"""
from __future__ import annotations

import hmac
import json
import queue
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from concurrent.futures import Future

_MAX_BODY = 32768
_RPC_VALIDATION_ERRORS = frozenset({
    'shortcut_requires_process_selection', 'select_shortcut_or_exe',
    'shortcut_not_resolved', 'invalid_application_file',
    'invalid_process_name', 'already_monitored',
    'avatar_source_process_mismatch', 'avatar_source_missing_select_shortcut',
    'avatar_extract_failed_try_custom_image', 'invalid_avatar_image',
    'invalid_avatar_format', 'invalid_avatar_file',
    'avatar_image_too_large', 'invalid_display_name',
    'not_monitored', 'duplicate_display_name',
})


class UiBridge:
    def __init__(self, tkinter_root, dispatcher):
        self._root = tkinter_root
        self._dispatcher = dispatcher
        self._pending = queue.Queue()
        self.token = secrets.token_urlsafe(32)
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                # Never log auth headers, URLs, payloads or the token.
                return

            def do_POST(self):
                try:
                    size = int(self.headers.get('Content-Length', '0'))
                except (ValueError, TypeError):
                    size = 0
                if self.path != '/rpc':
                    if 0 < size <= _MAX_BODY:
                        try: self.rfile.read(size)
                        except Exception: pass
                    return self._reply(404, {'ok': False, 'error': 'not_found'})
                provided = self.headers.get('X-Knock-Token', '')
                if not hmac.compare_digest(provided, bridge.token):
                    if 0 < size <= _MAX_BODY:
                        try: self.rfile.read(size)
                        except Exception: pass
                    return self._reply(403, {'ok': False, 'error': 'not_authorized'})
                try:
                    size = int(self.headers.get('Content-Length', '0'))
                    if size < 1 or size > _MAX_BODY:
                        return self._reply(413, {'ok': False, 'error': 'invalid_request_size'})
                    try:
                        command = json.loads(self.rfile.read(size).decode('utf-8'))
                    except (UnicodeError, json.JSONDecodeError):
                        return self._reply(400, {'ok': False, 'error': 'invalid_json'})
                    if not isinstance(command, dict) or not isinstance(command.get('action'), str):
                        return self._reply(400, {'ok': False, 'error': 'invalid_request'})
                    future = Future()
                    bridge._pending.put((command, future))
                    result = future.result(timeout=4.0)
                    return self._reply(200, {'ok': True, 'data': result})
                except TimeoutError:
                    return self._reply(503, {'ok': False, 'error': 'backend_busy'})
                except ValueError as exc:
                    # Validation failures from registered RPC actions are not
                    # malformed JSON. Pass only fixed, safe error identifiers.
                    code = str(exc)
                    if code not in _RPC_VALIDATION_ERRORS:
                        code = 'invalid_request'
                    return self._reply(400, {'ok': False, 'error': code})
                except Exception as exc:
                    # UI-safe error; avoid surfacing private paths or tracebacks to front-end.
                    return self._reply(400, {'ok': False, 'error': str(exc)[:180]})

            def _reply(self, status, body):
                payload = json.dumps(body, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self._server.daemon_threads = True
        self.url = f'http://127.0.0.1:{self._server.server_port}/rpc'
        self._worker = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._worker.start()
        if self._root is not None:
            self._root.after(40, self._pump)

    def pump_pending(self):
        """Drain RPC work from the sole owner thread; never from HTTP workers."""
        for _ in range(32):
            try:
                request, future = self._pending.get_nowait()
            except queue.Empty:
                break
            if not future.done():
                try:
                    future.set_result(self._dispatcher(request))
                except Exception as exc:
                    future.set_exception(exc)

    def _pump(self):
        """Legacy Tk test/host compatibility; headless calls pump_pending itself."""
        self.pump_pending()
        if self._root is None:
            return
        try:
            if self._root.winfo_exists():
                self._root.after(40, self._pump)
        except Exception:
            return

    def stop(self):
        self._server.shutdown()
        self._server.server_close()
