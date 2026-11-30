"""Reuse CRB's bounded local facilities inside the disposable test profile."""
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from types import SimpleNamespace
import json
from urllib.parse import urlsplit, unquote
from crb.codex.agent import HostAgent
from crb.codex.native_features import NativeFeatures
from crb.codex.native_sidebar import NativeSidebar

class CDPSidebar(NativeSidebar):

    def snapshot(self, call):
        state, raw = super().snapshot(call)
        state['capabilities'] = {'mixedOrdering': self.agent.bridge.native.sections_enabled(), 'forkMapping': True, 'liveOutput': True, 'historyEdit': True, 'threadEmoji': False}
        return (state, raw)

    def execute(self, action, tid, payload):
        if payload.get('operation') != 'sidebar_reorder_items':
            return super().execute(action, tid, payload)
        with self.connection(tid) as call:
            state, raw = self.snapshot(call)
            sid = payload.get('sectionId')
            row = next((r for r in state['sections'] if r['id'] == sid and r['custom']), None)
            ids = payload.get('projectIds')
            if action != 'native_action' or state['revision'] != payload.get('revision') or (not row) or (not isinstance(ids, list)) or (len(ids) != len(set(ids))) or (set(ids) != set(row['projectIds'])):
                raise ValueError('分区项目已变化，请刷新')
            before = next((r['itemKeys'] for r in raw if r['sectionId'] == sid))
            owned = {'codex:project:' + state['projectNativeIds'][pid] for pid in ids}
            iterator = iter(('codex:project:' + state['projectNativeIds'][pid] for pid in ids))
            after = [next(iterator) if key in owned else key for key in before]
            self.agent.bridge.native.reorder_section_keys(sid, before, after)
            return {'ok': True, 'sidebar': self.snapshot(call)[0]}

class CDPFeatures(NativeFeatures):

    def _execute(self, action, tid, payload):
        if str(payload.get('operation', '')).startswith('sidebar'):
            return CDPSidebar(self.agent).execute(action, tid, payload)
        return super()._execute(action, tid, payload)

    def definitions(self):
        rows = self.agent.bridge.service('localAutomations', 'list')['items']
        return {row['id']: row for row in rows}

class LocalServices(HostAgent):

    def __init__(self, bridge):
        self.bridge = bridge
        owner = bridge.agent
        for name in ('lock', 'terminal_lock', 'terminals', 'assets', 'paths', 'states', 'catalog', 'projects', 'models', 'home', 'upload_dir'):
            setattr(self, name, getattr(owner, name))
        self.native_identity_key = str(bridge.profile)
        self.appserver = SimpleNamespace(request=lambda method, params, **kw: bridge.rpc(method, params))
        self.ipc = SimpleNamespace(connected=True, queue_desktop=True, owner=self.appserver, desktop_tools={'list_threads', 'list_projects', 'set_thread_read_state'}, desktop_tool=self.desktop_tool)

    def sync_context(self, tid):
        self.native_identity_key = str(self.bridge.profile) + ':' + self.bridge.identity
        self.catalog, self.projects = self.bridge.catalog()
        if tid:
            self.states[tid] = {'state': self.bridge.state(tid)}

    def register_asset(self, tid, source, kind=None, name=None):
        value = str(source or '')
        parsed = urlsplit(value)
        if parsed.scheme not in ('http', 'https', 'data'):
            path = Path(unquote(parsed.path if parsed.scheme == 'file' else value.split('#', 1)[0]))
            if not path.is_absolute():
                cwd = self.states.get(tid, {}).get('state', {}).get('cwd')
                if not cwd:
                    return None
                path = Path(cwd) / path
            source = str(path)
        return super().register_asset(tid, source, kind, name)

    def desktop_tool(self, name, args, caller=None, **kwargs):
        api = self.bridge.native
        if name == 'list_threads':
            result = api.sidebar()
        elif name == 'list_projects':
            result = api.projects()
        elif name in ('set_thread_read_state', 'set_thread_title', 'set_thread_archived', 'set_thread_pinned'):
            operation = {'set_thread_read_state': 'read', 'set_thread_title': 'rename', 'set_thread_archived': 'archive', 'set_thread_pinned': 'pin'}[name]
            result = api.chat_action(operation, dict(args, hostId='local'))
        elif name in ('create_sidebar_section', 'rename_sidebar_section', 'delete_sidebar_section', 'move_thread_to_sidebar_section', 'move_project_to_sidebar_section', 'reorder_sidebar_sections'):
            operation = {'create_sidebar_section': 'create', 'rename_sidebar_section': 'rename', 'delete_sidebar_section': 'delete', 'move_thread_to_sidebar_section': 'move_thread', 'move_project_to_sidebar_section': 'move_project', 'reorder_sidebar_sections': 'reorder_sections'}[name]
            result = api.section_action(operation, args)
        elif name == 'update_sidebar_preferences':
            result = api.preferences(args)
        elif name == 'reorder_sidebar_projects':
            result = api.reorder_projects(args['projectIds'])
        elif name == 'reorder_section':
            result = api.reorder_threads(args['sectionId'], args['threadIds'])
        elif name == 'automation_update':
            result = api.automation(args)
        elif name == 'share_thread':
            result = api.share(args['threadId'], self.active_command_id)
        elif name == 'open_in_codex' and args.get('target', {}).get('type') == 'review':
            result = api.open_review(args['threadId'], args['target'])
        else:
            raise ValueError('此原 App 操作尚未接入 CDP：' + name)
        return {'success': True, 'contentItems': [{'type': 'inputText', 'text': json.dumps(result)}]}

    @contextmanager
    def native_creation_context(self, caller):
        yield (self.desktop_tool, caller, {'cleanupWarning': None})

    def native_execute(self, action, tid, payload, command_id):
        self.active_command_id = command_id
        self.sync_context(tid)
        return CDPFeatures(self, command_id).execute(action, tid, payload)

    def refresh_thread_snapshot(self, tid):
        return {'ok': True, 'view': self.bridge.snapshot(tid)}

    def file_action(self, action, tid, payload):
        handlers = {'file_read_text': lambda: self.read_text_file(payload), 'file_write_text': lambda: self.write_text_file(payload), 'attach_local_file': lambda: self.attach_local_file(tid, payload), 'upload_asset_chunk': lambda: self.upload_asset_chunk(tid, payload), 'fetch_asset': lambda: self.fetch_asset(tid, payload)}
        return handlers[action]()
