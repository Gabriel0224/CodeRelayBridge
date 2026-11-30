"""Connect only to the selected, same-user original App's loopback debugger."""
import json
import os
from pathlib import Path
import threading
import urllib.request
from urllib.parse import urlsplit
import psutil
import websocket
from .platforms import default_profile, original_executable, process_fields, same_user, marker_owned_by_user, process_profiles, owns_loopback_listener

class CDP:

    def __init__(self, config, connect_timeout=25):
        self.profile = Path(config.get('cdp_profile') or default_profile()).expanduser().resolve(strict=True)
        self.lock = threading.RLock()
        self.i = 0
        self.events = []
        self.state = {'fixtureProvider': config.get('cdp_fixture_provider')}
        marker = self.profile / 'DevToolsActivePort'
        configured_executable = config.get('cdp_executable')
        owners = []
        for process in psutil.process_iter(process_fields()):
            try:
                info = process.info
                if not same_user(process) or not info['exe'] or (not original_executable(info['exe'], configured_executable)):
                    continue
                args = info['cmdline'] or []
                if any((a.startswith('--type=') for a in args)):
                    continue
                if '--remote-debugging-address=127.0.0.1' not in args or not any((a.startswith('--remote-debugging-port=') for a in args)):
                    continue
                if self.profile not in process_profiles(process, args):
                    continue
                port = int(next((a.split('=', 1)[1] for a in args if a.startswith('--remote-debugging-port='))))
                if port == 0:
                    if not marker_owned_by_user(marker):
                        raise ConnectionError('Codex 调试端口不属于当前用户')
                    port = int(marker.read_text().splitlines()[0])
                if not 1 <= port <= 65535:
                    continue
                if owns_loopback_listener(process, port):
                    owners.append((process.pid, info['create_time'], port))
            except (psutil.Error, OSError, ValueError, IndexError):
                continue
        if len(owners) != 1:
            raise ConnectionError('没有找到此配置对应的原 Codex 本机调试接口')
        self.process_identity = owners[0][:2]
        port = owners[0][2]
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f'http://127.0.0.1:{port}/json/list', timeout=min(5, connect_timeout)) as response:
            targets = json.load(response)
        pages = [r for r in targets if r.get('type') == 'page' and urlsplit(r.get('url', '')).scheme == 'app' and (urlsplit(r.get('url', '')).netloc == '-') and (urlsplit(r.get('url', '')).path == '/index.html')]
        if len(pages) != 1:
            raise ConnectionError('等待原 Codex 主页面就绪')
        endpoint = urlsplit(pages[0]['webSocketDebuggerUrl'])
        if endpoint.scheme != 'ws' or endpoint.hostname != '127.0.0.1' or endpoint.port != port:
            raise ConnectionError('Codex 调试端点与所选配置不一致')
        self.ws = websocket.create_connection(endpoint.geturl(), timeout=connect_timeout, suppress_origin=True, http_no_proxy=['127.0.0.1'])

    def call(self, method, params=None):
        with self.lock:
            self.i += 1
            self.ws.send(json.dumps({'id': self.i, 'method': method, 'params': params or {}}))
            while True:
                try:
                    raw = self.ws.recv()
                    if not raw:
                        raise ConnectionError('原 Codex 调试连接已关闭')
                    value = json.loads(raw)
                except (websocket.WebSocketException, OSError) as exc:
                    raise ConnectionError('原 Codex 调试连接中断；不会自动重放写入') from exc
                if value.get('id') != self.i:
                    continue
                if 'error' in value:
                    raise RuntimeError(str(value['error']))
                return value['result']

    def eval(self, expression):
        result = self.call('Runtime.evaluate', {'expression': expression, 'awaitPromise': True, 'returnByValue': True})
        if result.get('exceptionDetails'):
            details = result['exceptionDetails']
            description = (details.get('exception') or {}).get('description') or details.get('text') or '原 App 接口调用失败'
            error = RuntimeError(description.splitlines()[0])
            error.details = details
            raise error
        return result.get('result', {}).get('value')

    def close(self):
        self.ws.close()
