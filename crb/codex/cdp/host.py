"""CDP transport inside the normal paired CRB client, with optional provider unchanged."""
import gzip
import json
import threading
import time
from types import SimpleNamespace
import urllib.request
from crb.codex.agent import HostAgent
from .bridge import Bridge

class CDPHostAgent(HostAgent):

    def __init__(self, config):
        super().__init__(config)
        self.stop = threading.Event()
        self.native_lock = threading.RLock()
        self.foreground = {}
        self.sent_revisions = {}
        self.ipc = SimpleNamespace(connected=False)
        self.transport_error = ''
        self.appserver = None
        self.native_failures = 0

    def execute(self, command):
        action = command['action']
        if action in ('software_check', 'secure_software_update'):
            return super().execute(command)
        with self.native_lock:
            if not isinstance(self.ipc, Bridge) or not self.ipc.connected:
                raise ConnectionError('原 Codex 尚未连接；请先从系统入口打开已配置的 Codex')
            if action == 'refresh_thread':
                self.foreground[command['thread']] = time.monotonic() + 10
                return {'ok': True, 'view': self.ipc.snapshot(command['thread'])}
            result = self.ipc.execute(command)
            if action in ('new_thread', 'fork_thread') and result.get('ok', True):
                try:
                    catalog, projects = self.ipc.catalog()
                    with self.lock:
                        self.catalog, self.projects = (catalog, projects)
                except (ConnectionError, ValueError, RuntimeError):
                    result = dict(result, catalogRefreshPending=True)
            with self.lock:
                for tid, deadline in self.ipc.watch.items():
                    self.foreground[tid] = max(deadline, self.foreground.get(tid, 0))
            return result

    def native_loop(self):
        while not self.stop.is_set():
            try:
                with self.native_lock:
                    if not self.ipc.connected:
                        if isinstance(self.ipc, Bridge):
                            self.ipc.reconnect()
                        else:
                            self.ipc = Bridge(self)
                        self.ipc.connected = True
                        self.sent_revisions.clear()
                        self.appserver = self.ipc.local.appserver
                    bridge = self.ipc
                    identity = bridge.account_identity()
                    if identity != bridge.identity:
                        bridge.reconnect()
                        with self.lock:
                            self.states.clear()
                            self.last_sent.clear()
                            self.catalog = []
                            self.projects = []
                            self.models = []
                            self.assets.clear()
                            self.paths.clear()
                        self.foreground.clear()
                        bridge.watch.clear()
                        self.sent_revisions.clear()
                    catalog, projects = bridge.catalog()
                    models = bridge.models()
                    self.native_identity_key = bridge.identity
                    with self.lock:
                        self.catalog, self.projects, self.models = (catalog, projects, models)
                    bridge.poll_projects()
                    now = time.monotonic()
                    with self.lock:
                        active = [tid for tid, until in self.foreground.items() if until > now]
                        self.foreground = {tid: until for tid, until in self.foreground.items() if until > now}
                    for tid in active[:40]:
                        try:
                            view = bridge.snapshot(tid)
                        except (ValueError, RuntimeError):
                            continue
                        if self.sent_revisions.get(tid) != view['revision']:
                            with self.lock:
                                self.last_sent[tid] = view
                            self.sent_revisions[tid] = view['revision']
                    self.transport_error = ''
                    self.native_failures = 0
            except Exception as exc:
                self.transport_error = type(exc).__name__
                self.ipc.connected = False
                self.native_failures += 1
                delay = min(60, 3 * 2 ** min(self.native_failures - 1, 5))
                if self.stop.wait(delay):
                    return
            self.stop.wait(0.6)

    def run(self):
        lanes = (self.commands, self.watch_commands, self.read_commands, self.review_commands, self.attach_commands, self.read_state_commands)
        for lane in lanes:
            threading.Thread(target=self.command_loop, args=(lane,), daemon=True).start()
        threading.Thread(target=self.native_loop, daemon=True, name='codex-cdp').start()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while not self.stop.is_set():
            try:
                self.reap_terminals()
                with self.lock:
                    connected = bool(self.ipc and self.ipc.connected)
                    actions = list(Bridge.actions) + ['project_delete', 'project_update_roots', 'move_project', 'continue_turn', 'refresh_thread', 'software_check', 'secure_software_update']
                    views = dict(list(self.last_sent.items())[:1])
                    results = {}
                    size = 0
                    for cid, value in list(self.results.items())[:12]:
                        length = len(json.dumps(value).encode())
                        if results and size + length > 3 * 1024 * 1024:
                            break
                        results[cid] = value
                        size += length
                    payload = {'host': self.cfg['host_id'], 'label': self.cfg['label'], 'desktopConnected': connected, 'terminal': self.terminal_info, 'catalog': list(self.catalog), 'projects': self.projects, 'models': self.models, 'views': views, 'results': results, 'capabilities': {'actions': actions, 'desktopTransport': 'cdp', 'desktopQueue': True, 'queueResume': True, 'nativeSidebar': True, 'nativeReadCache': True, 'nativeReadCacheScope': self.native_identity_key, 'sideWorkbench': connected, 'foregroundThreadWatch': True, 'nativeLiveOutput': connected, 'editHistory': True, 'newThreadSettings': True, 'historicalWorktreeFork': True, 'softwarePackages': ['codex']}}
                body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode()
                headers = {'Authorization': 'Bearer ' + self.cfg['agent_token'], 'Content-Type': 'application/json'}
                if len(body) >= 64 * 1024:
                    body = gzip.compress(body, compresslevel=5)
                    headers['Content-Encoding'] = 'gzip'
                request = urllib.request.Request(self.cfg['relay_url'].rstrip('/') + '/agent/sync', data=body, headers=headers)
                with opener.open(request, timeout=60) as response:
                    reply = json.load(response)
                with self.lock:
                    for tid, value in views.items():
                        if self.last_sent.get(tid) is value:
                            self.last_sent.pop(tid)
                    for cid, value in results.items():
                        if self.results.get(cid) is value:
                            self.results.pop(cid)
                    for tid in reply.get('foregroundThreads', []):
                        if isinstance(tid, str):
                            self.foreground[tid] = time.monotonic() + 10
                    if reply.get('generation') != self.relay_generation:
                        self.relay_generation = reply.get('generation')
                        self.sent_revisions.clear()
                    for command in reply.get('commands', []):
                        if command['id'] not in self.inflight:
                            self.inflight.add(command['id'])
                            self.queue_command(command)
                self.last_error = self.transport_error
            except Exception as exc:
                self.last_error = type(exc).__name__
            self.stop.wait(0.6)

    def close(self):
        self.stop.set()
        if isinstance(self.ipc, Bridge):
            self.ipc.c.close()
        self.close_all_terminals()
