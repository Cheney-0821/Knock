"""UI-1A RPC actions mapped to existing SettingsApp business behavior.

All handle() calls run on the Python runtime owner thread via UiBridge.pump_pending().
No direct WinUI writes to settings.json. No simulated success responses.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import time

import popup
from core_settings import get_equivalent_process_names
from i18n import (
    ALLOWED_PREFERENCES,
    normalize_preference,
    resolve_language,
    resolve_popup_message,
    set_language_preference,
)
from version import APP_VERSION

_VALID_TIME = re.compile(r'^(?:[01]\d|2[0-3]):[0-5]\d$')
_POSITION = {'左上', '右上', '左下', '右下'}
_ALLOWED_KEYS = {'position', 'duration', 'sound_enabled', 'pin_until_click',
                 'dnd_enabled', 'dnd_start', 'dnd_end', 'dnd_days'}


class SettingsBridgeAdapter:
    def __init__(self, app, save_settings):
        self.app = app
        self.save_settings = save_settings
        self._running_cache = (0.0, set())

    def _running_process_names(self):
        # Snapshot is polled by WinUI; cap psutil enumeration to once / 3 sec.
        stamp, names = self._running_cache
        if time.monotonic() - stamp < 3.0:
            return names
        names = set()
        try:
            import psutil
            names = {p.info['name'].casefold() for p in psutil.process_iter(['name'])
                     if p.info.get('name')}
        except Exception:
            pass
        self._running_cache = (time.monotonic(), names)
        return names

    def snapshot(self):
        cfg = self.app.cfg
        disabled = {s.casefold() for s in cfg.get('disabled_targets', []) if isinstance(s, str)}
        checker = getattr(self.app, '_update_checker', None)
        update = checker.snapshot() if checker is not None else {
            'current_version': APP_VERSION,
            'last_check_result': 'unavailable',
        }
        downloader = getattr(self.app, '_update_downloader', None)
        if downloader is not None:
            update = {**update, **downloader.snapshot()}
        update['auto_download_updates'] = bool(cfg.get('auto_download_updates', True))
        icons = cfg.get('icons', {})
        chars = cfg.get('icon_chars', {})
        colors = cfg.get('icon_colors', {})
        paths = cfg.get('app_paths', {})
        audio = getattr(self.app, '_audio_session_processes', set())
        running = self._running_process_names() if cfg.get('targets') else set()
        targets = []
        for name, proc in cfg.get('targets', {}).items():
            proc_lower = proc.casefold()
            eq_names = get_equivalent_process_names(proc_lower)
            active = not any(n in disabled for n in eq_names)
            if not active or not bool(self.app.monitoring):
                status = 'paused'
            elif any(n in audio for n in eq_names):
                # 'audio_session' indicates a matching non-expired WASAPI session
                # object exists in AudioUtilities.GetAllSessions() (State 0=Inactive
                # or State 1=Active); it does not imply audio is playing right now.
                status = 'audio_session'
            elif any(n in running for n in eq_names):
                status = 'running'
            else:
                status = 'not_running'
            path = icons.get(name)
            source_info = paths.get(name, {})
            if not isinstance(source_info, dict):
                source_info = {}
            targets.append({
                'display_name': name,
                'process_name': proc,
                'enabled': active,
                'icon_path': path if isinstance(path, str) and os.path.isfile(path) else None,
                'icon_char': chars.get(name, ''),
                'icon_color': colors.get(name, '#636366'),
                'status': status,
                'resolution': source_info.get('resolution', 'legacy'),
            })
        return {
            'update': update,
            'monitoring': bool(self.app.monitoring),
            'targets': targets,
            'position': cfg.get('position', '右下'),
            'duration': cfg.get('duration', 5),
            'sound_enabled': cfg.get('sound_enabled', False),
            'pin_until_click': cfg.get('pin_until_click', False),
            'dnd_enabled': cfg.get('dnd_enabled', False),
            'dnd_start': cfg.get('dnd_start', '09:00'),
            'dnd_end': cfg.get('dnd_end', '18:00'),
            'dnd_days': list(cfg.get('dnd_days', list(range(7)))),
            'language': normalize_preference(cfg.get('language', 'auto')),
            'resolved_language': resolve_language(cfg.get('language', 'auto')),
        }

    def handle(self, request):
        action = request.get('action')
        if action == 'get_state':
            return self.snapshot()
        if action == 'list_running_apps':
            from app_registration import list_running_desktop_apps
            state = self.snapshot()
            monitored = {
                item.get('process_name', '')
                for item in state.get('targets', [])
                if isinstance(item, dict)
            }
            extra_audio = getattr(self.app, '_audio_session_processes', set())
            state['running_apps'] = list_running_desktop_apps(
                monitored_processes=monitored,
                extra_audio_processes=extra_audio,
                language=state.get('resolved_language', 'zh-CN'),
            )
            return state
        if action == 'resolve_app_preview':
            from app_registration import resolve_app_file
            candidate = resolve_app_file(request.get('path'))
            state = self.snapshot()
            state['resolved_candidate'] = {
                'display_name': candidate.display_name,
                'process_name': candidate.process_name,
                'executable_path': candidate.executable_path,
                'source_path': candidate.source_path,
                'icon_location': candidate.icon_location,
                'resolution': candidate.resolution,
            }
            return state
        if action == 'get_diagnostics':
            # Generate only on an authenticated, explicit user request. Reuse
            # the snapshot envelope so existing CoreClient contracts are stable.
            from diagnostics_report import build_diagnostic_report
            from update_state import get_app_data_dir
            log = getattr(self.app, '_app_log', None)
            data_dir = getattr(log, 'data_dir', None) or get_app_data_dir()
            state = self.snapshot()
            apps = state.get('targets', [])
            state['diagnostic_text'] = build_diagnostic_report(
                data_dir, version=APP_VERSION,
                monitoring=state['monitoring'], total_apps=len(apps),
                enabled_apps=sum(bool(app.get('enabled')) for app in apps),
                update_status=state['update'].get('last_check_result', 'unknown'))
            return state
        if action == 'generate_diagnostic_bundle':
            from diagnostic_bundle import create_diagnostic_bundle
            from update_state import get_app_data_dir
            log = getattr(self.app, '_app_log', None)
            data_dir = getattr(log, 'data_dir', None) or get_app_data_dir()
            state = self.snapshot()
            bundle_path = create_diagnostic_bundle(
                data_dir, version=APP_VERSION,
                monitoring=state['monitoring'],
                update_status=state['update'].get('last_check_result', 'unknown'),
                targets=state.get('targets', []),
            )
            state['diagnostic_bundle_path'] = str(bundle_path)
            return state
        if action == 'check_updates':
            checker = getattr(self.app, '_update_checker', None)
            if checker is None:
                raise ValueError('update_checker_unavailable')
            if checker.start_check():
                downloader = getattr(self.app, '_update_downloader', None)
                if downloader is not None:
                    downloader.clear_finished_for_recheck()
            return self.snapshot()
        if action in ('download_update', 'cancel_update_download', 'install_update'):
            downloader = getattr(self.app, '_update_downloader', None)
            if downloader is None:
                raise ValueError('update_downloader_unavailable')
            if action == 'download_update':
                if not downloader.start_download():
                    raise ValueError('update_download_already_running')
            elif action == 'cancel_update_download':
                downloader.cancel()
            else:
                self.app.queue_update_install()
            return self.snapshot()
        if action == 'set_auto_download_updates':
            enabled = request.get('enabled')
            self._boolean(enabled)
            self.app.set_auto_download_updates(enabled)
            return self.snapshot()
        if action == 'set_language':
            lang = request.get('language')
            if not isinstance(lang, str) or lang.strip() not in ALLOWED_PREFERENCES:
                raise ValueError('invalid_language')
            cleaned = lang.strip()
            setter = getattr(self.app, 'set_language', None)
            if callable(setter):
                setter(cleaned)
            else:
                self.app.cfg['language'] = cleaned
                self.save_settings(self.app.cfg)
                set_language_preference(cleaned)
            return self.snapshot()
        if action == 'set_monitoring':
            self._boolean(request.get('enabled'))
            self.app.set_monitoring_from_ui(request['enabled'])
            return self.snapshot()
        if action == 'patch_settings':
            values = request.get('values')
            if not isinstance(values, dict) or not values or set(values) - _ALLOWED_KEYS:
                raise ValueError('unsupported_settings')
            for key, value in values.items():
                self._validate_setting(key, value)
            self.app.cfg.update(values)
            self.save_settings(self.app.cfg)
            return self.snapshot()
        if action == 'add_app':
            from app_registration import resolve_app_file
            from app_icons import extract_local_avatar
            candidate = resolve_app_file(request.get('path'))
            targets = self.app.cfg.setdefault('targets', {})
            cand_eq = get_equivalent_process_names(candidate.process_name)
            if any(p.casefold() in cand_eq for p in targets.values()):
                raise ValueError('already_monitored')
            name = candidate.display_name
            if name in targets:
                suffix = 2
                while f'{name} ({suffix})' in targets:
                    suffix += 1
                name = f'{name} ({suffix})'
            # Resolve before committing the settings; icon errors are nonfatal.
            icon_path = None
            try:
                icon_path = extract_local_avatar(name, candidate.executable_path,
                                                candidate.icon_location)
            except Exception:
                pass
            targets[name] = candidate.process_name
            if icon_path:
                self.app.cfg.setdefault('icons', {})[name] = icon_path
            self.app.cfg.setdefault('app_paths', {})[name] = {
                'executable_path': candidate.executable_path,
                'source_path': candidate.source_path,
                'icon_location': candidate.icon_location,
                'resolution': candidate.resolution,
            }
            self.save_settings(self.app.cfg)
            return self.snapshot()
        if action == 'add_app_process':
            from app_registration import validate_process_name
            proc = validate_process_name(request.get('process_name'))
            name = request.get('display_name', '')
            if not isinstance(name, str) or not (1 <= len(name.strip()) <= 48):
                raise ValueError('invalid_display_name')
            name = name.strip()
            targets = self.app.cfg.setdefault('targets', {})
            proc_eq = get_equivalent_process_names(proc)
            if name in targets or any(x.casefold() in proc_eq for x in targets.values()):
                raise ValueError('already_monitored')
            exe_path = request.get('executable_path')
            valid_exe = (
                os.path.abspath(exe_path)
                if isinstance(exe_path, str) and exe_path.strip() and os.path.isfile(exe_path.strip())
                else ''
            )
            icon_path = None
            if valid_exe:
                try:
                    from app_icons import extract_local_avatar
                    icon_path = extract_local_avatar(name, valid_exe, '')
                except Exception:
                    pass
            targets[name] = proc
            if icon_path:
                self.app.cfg.setdefault('icons', {})[name] = icon_path
            if valid_exe:
                self.app.cfg.setdefault('app_paths', {})[name] = {
                    'executable_path': valid_exe,
                    'source_path': valid_exe,
                    'icon_location': '',
                    'resolution': 'direct',
                }
            else:
                self.app.cfg.setdefault('app_paths', {})[name] = {'resolution': 'manual'}
            self.save_settings(self.app.cfg)
            return self.snapshot()
        if action == 'set_app_icon':
            from app_icons import import_avatar
            name = self._find_display_name(request.get('process_name'))
            avatar = import_avatar(name, request.get('path', ''))
            self.app.cfg.setdefault('icons', {})[name] = avatar
            self.save_settings(self.app.cfg)
            return self.snapshot()
        if action == 'reset_app_icon':
            from app_icons import extract_local_avatar
            name = self._find_display_name(request.get('process_name'))
            meta = self.app.cfg.get('app_paths', {}).get(name, {})
            if not isinstance(meta, dict):
                meta = {}
            meta = dict(meta)  # Do not mutate settings before extraction succeeds.
            chosen = request.get('path')
            if chosen is not None:
                # Legacy v1.5.0 targets have no stored executable_path.
                # A user-selected .lnk/.exe lets them relink without deleting
                # the existing monitoring rule or its custom avatar.
                from app_registration import resolve_app_file
                candidate = resolve_app_file(chosen)
                actual = self.app.cfg['targets'][name]
                if candidate.process_name.casefold() not in get_equivalent_process_names(actual):
                    raise ValueError('avatar_source_process_mismatch')
                exe = candidate.executable_path
                location = candidate.icon_location
                meta.update({
                    'executable_path': exe,
                    'source_path': candidate.source_path,
                    'icon_location': location,
                    'resolution': candidate.resolution,
                })
            else:
                exe = meta.get('executable_path', '')
                if not isinstance(exe, str) or not exe or not os.path.isfile(exe):
                    raise ValueError('avatar_source_missing_select_shortcut')
                location = meta.get('icon_location', '')
                source = meta.get('source_path', '')
                if (not location and isinstance(source, str) and
                        source.lower().endswith('.lnk') and os.path.isfile(source)):
                    try:
                        from app_registration import _read_shortcut
                        target, location = _read_shortcut(source)
                        if os.path.normcase(os.path.abspath(target)) != os.path.normcase(os.path.abspath(exe)):
                            location = ''
                    except ValueError:
                        location = ''
            avatar = extract_local_avatar(name, exe, location or '')
            if not avatar:
                raise ValueError('avatar_extract_failed_try_custom_image')
            # Commit metadata and avatar only after extraction succeeds.
            meta['icon_location'] = location or ''
            self.app.cfg.setdefault('icons', {})[name] = avatar
            self.app.cfg.setdefault('app_paths', {})[name] = meta
            self.save_settings(self.app.cfg)
            return self.snapshot()
        if action == 'edit_app':
            from app_registration import validate_process_name
            old = self._find_display_name(request.get('old_process_name'))
            proc = validate_process_name(request.get('process_name'))
            name = request.get('display_name')
            if (not isinstance(name, str) or not (1 <= len(name.strip()) <= 48)
                    or any(ord(ch) < 32 for ch in name)):
                raise ValueError('invalid_display_name')
            name = name.strip()
            char = request.get('icon_char', '')
            color = request.get('icon_color', '#636366')
            if not isinstance(char, str) or len(char) > 2 or any(ord(ch) < 32 for ch in char):
                raise ValueError('invalid_avatar_character')
            if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                raise ValueError('invalid_avatar_color')
            targets = self.app.cfg.setdefault('targets', {})
            if name != old and name in targets:
                raise ValueError('duplicate_display_name')
            proc_eq = get_equivalent_process_names(proc)
            if any(dn != old and pn.casefold() in proc_eq for dn, pn in targets.items()):
                raise ValueError('already_monitored')
            previous_proc = targets[old]
            # Preserve ordering when renaming.
            self.app.cfg['targets'] = {(name if dn == old else dn):
                                       (proc if dn == old else pn)
                                       for dn, pn in targets.items()}
            for field in ('icons', 'icon_chars', 'icon_colors', 'app_paths'):
                values = self.app.cfg.setdefault(field, {})
                if name != old and old in values:
                    values[name] = values.pop(old)
            self.app.cfg['icon_chars'][name] = char
            self.app.cfg['icon_colors'][name] = color
            if request.get('clear_icon') is True:
                self.app.cfg.setdefault('icons', {}).pop(name, None)
            exe_path = request.get('executable_path')
            if isinstance(exe_path, str) and exe_path.strip() and os.path.isfile(exe_path.strip()):
                meta = self.app.cfg.setdefault('app_paths', {}).get(name, {})
                if not isinstance(meta, dict):
                    meta = {}
                meta = dict(meta)
                meta['executable_path'] = os.path.abspath(exe_path.strip())
                meta.setdefault('source_path', meta['executable_path'])
                meta['resolution'] = 'direct'
                self.app.cfg['app_paths'][name] = meta
            disabled = {x.casefold() for x in self.app.cfg.get('disabled_targets', [])}
            if previous_proc.casefold() in disabled:
                disabled.discard(previous_proc.casefold())
                disabled.add(proc.casefold())
            self.app.cfg['disabled_targets'] = sorted(disabled)
            self.save_settings(self.app.cfg)
            return self.snapshot()
        if action in ('remove_app', 'set_app_enabled'):
            proc = request.get('process_name')
            if not isinstance(proc, str):
                raise ValueError('invalid_process')
            targets = self.app.cfg.setdefault('targets', {})
            entry = next(((dn, pn) for dn, pn in targets.items() if pn.casefold() == proc.casefold()), None)
            if entry is None:
                proc_eq = get_equivalent_process_names(proc)
                entry = next(((dn, pn) for dn, pn in targets.items() if pn.casefold() in proc_eq), None)
            if entry is None:
                raise ValueError('not_monitored')
            actual_proc = entry[1]
            disabled = {s.casefold() for s in self.app.cfg.get('disabled_targets', []) if isinstance(s, str)}
            if action == 'remove_app':
                del targets[entry[0]]
                disabled.discard(actual_proc.casefold())
                for field in ('icons', 'icon_chars', 'icon_colors', 'app_paths'):
                    self.app.cfg.setdefault(field, {}).pop(entry[0], None)
            else:
                enabled = request.get('enabled')
                self._boolean(enabled)
                if enabled:
                    disabled.discard(actual_proc.casefold())
                else:
                    disabled.add(actual_proc.casefold())
            self.app.cfg['disabled_targets'] = sorted(disabled)
            self.save_settings(self.app.cfg)
            return self.snapshot()
        if action == 'test_notification':
            s = self.app.cfg
            popup.show_popup('Knock', resolve_popup_message(s.get('custom_message'), lang=s.get('language', 'auto')),
                             s.get('position', '右下'),
                             -1 if s.get('pin_until_click', False) else s.get('duration', 5),
                             s.get('sound_enabled', False),
                             style=s.get('banner_style', 'light'),
                             rounded=s.get('banner_rounded', True), proc_name=None)
            return self.snapshot()
        raise ValueError('unknown_action')

    def _find_display_name(self, proc):
        if not isinstance(proc, str):
            raise ValueError('invalid_process')
        for dn, pn in self.app.cfg.get('targets', {}).items():
            if pn.casefold() == proc.casefold():
                return dn
        proc_eq = get_equivalent_process_names(proc)
        for dn, pn in self.app.cfg.get('targets', {}).items():
            if pn.casefold() in proc_eq:
                return dn
        raise ValueError('not_monitored')

    @staticmethod
    def _boolean(x):
        if type(x) is not bool:
            raise ValueError('expected_boolean')

    def _validate_setting(self, key, value):
        if key == 'position':
            if value not in _POSITION: raise ValueError('invalid_position')
        elif key == 'duration':
            if type(value) is not int or not 1 <= value <= 10: raise ValueError('invalid_duration')
        elif key in ('sound_enabled','pin_until_click','dnd_enabled'):
            self._boolean(value)
        elif key in ('dnd_start','dnd_end'):
            if not isinstance(value,str) or not _VALID_TIME.fullmatch(value): raise ValueError('invalid_time')
        elif key == 'dnd_days':
            if (not isinstance(value,list) or len(value) != len(set(map(repr, value))) or
                any(type(x) is not int or not 0 <= x <= 6 for x in value)):
                raise ValueError('invalid_days')
