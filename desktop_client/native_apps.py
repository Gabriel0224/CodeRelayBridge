"""Launch or request exit of desktop applications, never CLI/bridge engines.

Discovery is local and on demand. Starting an App does not pair it, resume a
paused bridge, restart an existing App, or make it part of the client's lifetime.
"""
from __future__ import annotations
from dataclasses import dataclass
import os
from pathlib import Path
import plistlib
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import tempfile
import time
import psutil
from desktop_client.backend import ClientError, native_app_running, process_rows
from desktop_client.launch_environment import external_app_environment
from crb.codex.launch_args import CODEX_CONNECTION_ARGS
TITLES = {'codex': 'Codex', 'deepseek': 'DeepSeek'}

@dataclass(frozen=True)
class LaunchTarget:
    method: str
    value: str
    args: tuple[str, ...] = ()

def codex_target(method, value, key):
    return LaunchTarget(method, str(value), CODEX_CONNECTION_ARGS if key == 'codex' else ())

def desktop_entry_with_arguments(text, arguments):
    """Prepare a one-shot native launcher while preserving the user's entry."""
    lines = text.splitlines(keepends=True)
    section = None
    found = False
    for index, line in enumerate(lines):
        if line.strip().startswith('['):
            section = line.strip()
        if section != '[Desktop Entry]':
            continue
        if line.startswith('DBusActivatable='):
            lines[index] = 'DBusActivatable=false\n'
        if not line.startswith('Exec='):
            continue
        tokens = shlex.split(line[5:].strip(), posix=True)
        if not tokens:
            raise ClientError('桌面启动项没有可执行程序，未启动。')
        cleaned = []
        skip = False
        for token in tokens:
            if skip:
                skip = False
                continue
            if token in ('--remote-debugging-address', '--remote-debugging-port'):
                skip = True
                continue
            if token.startswith(('--remote-debugging-address=', '--remote-debugging-port=')):
                continue
            cleaned.append(token)
        position = cleaned.index('--') if '--' in cleaned else len(cleaned)
        cleaned[position:position] = arguments

        def quote(value):
            if value in ('%u', '%U', '%f', '%F', '%i', '%c', '%k'):
                return value
            return '"' + ''.join(('\\' + c if c in '\\"$`' else c for c in value)) + '"'
        lines[index] = 'Exec=' + ' '.join((quote(t) for t in cleaned)) + '\n'
        found = True
    if not found:
        raise ClientError('桌面启动项缺少 Exec，未启动。')
    return ''.join(lines)

def windows_codex_id():
    """Use the current user's registered MSIX App identity, not a versioned EXE."""
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:
        folder = win32com.client.Dispatch('Shell.Application').Namespace('shell:AppsFolder')
        if folder is not None:
            for item in folder.Items():
                app_id = str(item.ExtendedProperty('System.AppUserModel.ID') or '')
                if app_id.startswith('OpenAI.Codex_') and '!' in app_id:
                    return app_id
    finally:
        pythoncom.CoUninitialize()
    return None

def find_target(key, platform=None, home=None, local=None):
    if key not in TITLES:
        raise ClientError('该应用尚未支持从客户端启动。')
    platform = platform or sys.platform
    home = Path(home or Path.home())
    if platform == 'win32':
        local = Path(local or os.environ.get('LOCALAPPDATA', home / 'AppData/Local'))
        if key == 'codex':
            app_id = windows_codex_id()
            if app_id:
                return codex_target('windows-app', app_id, key)
            candidates = [local / 'Programs/Codex/Codex.exe', local / 'Programs/Codex/ChatGPT.exe']
        else:
            candidates = [local / 'Programs/DeepSeek Harness/DeepSeek Harness.exe']
            candidates += [Path(os.environ[var]) / 'DeepSeek Harness/DeepSeek Harness.exe' for var in ('PROGRAMFILES', 'PROGRAMFILES(X86)') if os.environ.get(var)]
        for path in candidates:
            if path.is_file():
                return codex_target('executable', path, key)
    elif platform == 'darwin':
        names = ('Codex.app', 'ChatGPT.app') if key == 'codex' else ('DeepSeek Harness.app',)
        for root in (Path('/Applications'), home / 'Applications'):
            for name in names:
                bundle = root / name
                if not bundle.is_dir():
                    continue
                if name == 'ChatGPT.app':
                    try:
                        info = plistlib.loads((bundle / 'Contents/Info.plist').read_bytes())
                    except (OSError, ValueError, plistlib.InvalidFileException):
                        continue
                    if info.get('CFBundleIdentifier') != 'com.openai.codex':
                        continue
                return codex_target('mac-app', bundle, key)
    else:
        names = ('codex.desktop', 'chatgpt.desktop') if key == 'codex' else ('dsh-desktop.desktop', 'deepseek-harness.desktop')
        roots = [Path(os.environ.get('XDG_DATA_HOME', home / '.local/share')) / 'applications']
        roots += [Path(p) / 'applications' for p in os.environ.get('XDG_DATA_DIRS', '/usr/local/share:/usr/share').split(':') if p]
        for root in roots:
            for name in names:
                entry = root / name
                if not entry.is_file():
                    continue
                if name == 'chatgpt.desktop':
                    try:
                        text = entry.read_text(encoding='utf-8')
                    except (OSError, UnicodeError):
                        continue
                    if 'x-scheme-handler/codex' not in text:
                        continue
                if shutil.which('gio'):
                    return codex_target('linux-desktop', entry, key)
        candidates = [home / '.local/bin/dsh-desktop', home / '.local/share/deepseek-harness/dsh-desktop-launcher'] if key == 'deepseek' else []
        for path in candidates:
            if path.is_file() and os.access(path, os.X_OK):
                return LaunchTarget('executable', str(path))
    raise ClientError(f'未找到 {TITLES[key]} 桌面 App。请先安装该应用，再点击启动；配对和桥接未改变。')

def dispatch(target):
    """Use the OS desktop launcher with no shell, console, or bridge ownership."""
    if target.method == 'windows-app':
        if target.args:
            from desktop_client.windows_app_activation import activate_packaged_app
            activate_packaged_app(target.value, target.args)
        else:
            os.startfile('shell:AppsFolder\\' + target.value)
    elif target.method in {'mac-app', 'linux-desktop'}:
        args = ['/usr/bin/open', '-a', target.value] if target.method == 'mac-app' else [shutil.which('gio') or 'gio', 'launch', target.value]
        if target.method == 'mac-app' and target.args:
            args += ['--args', *target.args]
        options = {'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL} if target.method == 'linux-desktop' else {'capture_output': True}

        def run(command):
            return subprocess.run(command, stdin=subprocess.DEVNULL, text=True, timeout=12, start_new_session=True, env=external_app_environment(), **options)
        if target.method == 'linux-desktop' and target.args:
            entry = Path(target.value)
            prepared = desktop_entry_with_arguments(entry.read_text(encoding='utf-8'), target.args)
            with tempfile.TemporaryDirectory(prefix='crb-codex-launch-') as temporary:
                path = Path(temporary) / entry.name
                path.write_text(prepared, encoding='utf-8')
                path.chmod(384)
                result = run([args[0], 'launch', str(path)])
        else:
            result = run(args)
        if result.returncode:
            raise ClientError('系统未能启动桌面 App：' + ((result.stderr or '').strip() or str(result.returncode)))
    elif target.method == 'executable':
        if sys.platform == 'win32' and target.args:
            from desktop_client.independent_launch import launch_independent
            launch_independent([target.value, *target.args], env=external_app_environment())
            return
        options = {'creationflags': subprocess.CREATE_NO_WINDOW} if sys.platform == 'win32' else {'start_new_session': True}
        subprocess.Popen([target.value, *target.args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, env=external_app_environment(), **options)
    else:
        raise ClientError('不支持的桌面 App 启动方式。')

def desktop_roots(key, rows):
    """Only desktop App roots, not their renderer/helper children or Codex CLI."""
    candidates = [row for row in rows if native_app_running(key, [row])]
    pids = {row.get('pid') for row in candidates if row.get('pid')}
    return [row for row in candidates if row.get('ppid') not in pids]

def checked_app_process(key, row):
    """Revalidate PID, image, owner and start time immediately before exit.

Never trust stale telemetry, terminate another user's App, or target a PID that
has been reused. Electron renderers may share the main executable but are not
independent desktop applications.
"""
    try:
        proc = psutil.Process(row['pid'])
        if proc.create_time() != row.get('create_time'):
            return None
        exe = proc.exe()
        expected = str(row.get('exe') or '')
        compare = lambda p: p.replace('\\', '/').casefold() if sys.platform == 'win32' else p
        if not expected or compare(exe) != compare(expected):
            return None
        if not native_app_running(key, [{'name': proc.name(), 'exe': exe}]):
            return None
        if any((arg.startswith('--type=') for arg in proc.cmdline())):
            return None
        owner, current = (proc.username(), psutil.Process().username())
        if owner.casefold() != current.casefold() if sys.platform == 'win32' else owner != current:
            raise ClientError('该桌面 App 属于其他系统用户，未关闭。')
        return proc
    except psutil.NoSuchProcess:
        return None
    except (KeyError, psutil.AccessDenied) as exc:
        raise ClientError('无法核验桌面 App 进程，未关闭：' + str(exc)) from exc

def request_app_close(key, roots):
    """OS-native non-forced exit, scoped to currently verified App processes."""
    return request_verified_app_close(roots, lambda row: checked_app_process(key, row), 'com.openai.codex' if key == 'codex' else None)

def request_verified_app_close(roots, checker, expected_bundle_id=None):
    """Shared OS quit transport; identity verification remains provider-owned."""
    live = [(row, proc) for row in roots if (proc := checker(row)) is not None]
    if not live:
        return
    if sys.platform == 'win32':
        import win32con
        import win32gui
        import win32process
        by_pid = {proc.pid: row for row, proc in live}
        posted = []

        def close_window(hwnd, _):
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid in by_pid and (not win32gui.GetWindow(hwnd, win32con.GW_OWNER)) and (win32gui.IsWindowVisible(hwnd) or win32gui.GetWindowText(hwnd)) and (checker(by_pid[pid]) is not None):
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                posted.append(hwnd)
        win32gui.EnumWindows(close_window, None)
        if not posted:
            raise ClientError('未找到可正常关闭的 App 窗口，未强制结束；请先显示该 App 再试。')
    elif sys.platform == 'darwin':
        bundles = set()
        for row, proc in live:
            bundle = next((p for p in Path(proc.exe()).parents if p.suffix == '.app'), None)
            if not bundle:
                raise ClientError('未找到可核验的桌面 App 包，未关闭。')
            info = plistlib.loads((bundle / 'Contents/Info.plist').read_bytes())
            identity = info.get('CFBundleIdentifier')
            if not isinstance(identity, str) or not identity or (expected_bundle_id and identity != expected_bundle_id):
                raise ClientError('桌面 App 身份不匹配，未关闭。')
            if identity in bundles or checker(row) is None:
                continue
            bundles.add(identity)
            escaped = identity.replace('\\', '\\\\').replace('"', '\\"')
            script = f'if application id "{escaped}" is running then\n tell application id "{escaped}" to quit\nend if'
            result = subprocess.run(['/usr/bin/osascript', '-e', script], capture_output=True, text=True, timeout=12, start_new_session=True)
            if result.returncode:
                raise ClientError('系统未能关闭桌面 App：' + (result.stderr.strip() or str(result.returncode)))
    else:
        for row, _ in live:
            proc = checker(row)
            if proc is not None:
                try:
                    proc.send_signal(signal.SIGTERM)
                except psutil.NoSuchProcess:
                    pass

class DesktopAppLauncher:

    def __init__(self, processes=None, finder=None, start=None, sleep=time.sleep, clock=time.monotonic, stop=None):
        self.processes = processes or process_rows
        self.finder = finder or find_target
        self.start = start or dispatch
        self.stop = stop or request_app_close
        self.sleep, self.clock = (sleep, clock)
        self.lock = threading.Lock()

    def restart_codex(self, timeout=15):
        """Resolve a usable launcher before requesting a non-forced exit."""
        with self.lock:
            target = self.finder('codex')
            if target.args != CODEX_CONNECTION_ARGS:
                raise ClientError('未找到支持面板连接的 Codex 启动项。')
            roots = desktop_roots('codex', self.processes())
            if roots:
                self.stop('codex', roots)
                deadline = self.clock() + timeout
                while native_app_running('codex', self.processes()):
                    if self.clock() >= deadline:
                        raise ClientError('Codex 尚未退出，请检查原窗口。未强制结束。')
                    self.sleep(0.2)
            self.start(target)
            deadline = self.clock() + timeout
            while not native_app_running('codex', self.processes()):
                if self.clock() >= deadline:
                    raise ClientError('未检测到 Codex 启动，请检查原窗口。')
                self.sleep(0.2)
            return 'Codex 已带参数启动，正在检查面板连接。'

    def launch(self, key, timeout=10):
        if key not in TITLES:
            raise ClientError('该应用尚未支持从客户端启动。')
        title = TITLES[key]
        with self.lock:
            if native_app_running(key, self.processes()):
                return f'{title} 桌面 App 已在运行，未重复启动。'
            target = self.finder(key)
            self.start(target)
            deadline = self.clock() + timeout
            while True:
                if native_app_running(key, self.processes()):
                    return f'{title} 桌面 App 已启动；原有配对和桥接开关保持不变。'
                if self.clock() >= deadline:
                    return f'{title} 启动请求已发出，暂未检测到运行；请检查桌面 App 或稍后刷新状态。'
                self.sleep(0.2)

    def close(self, key, timeout=10):
        if key not in TITLES:
            raise ClientError('该应用尚未支持从客户端关闭。')
        title = TITLES[key]
        with self.lock:
            roots = desktop_roots(key, self.processes())
            if not roots:
                return f'{title} 桌面 App 未运行，无需关闭。'
            self.stop(key, roots)
            deadline = self.clock() + timeout
            while True:
                if not native_app_running(key, self.processes()):
                    return f'{title} 桌面 App 已关闭；原有配对和桥接开关保持不变。'
                if self.clock() >= deadline:
                    return f'{title} 关闭请求已发出，但 App 仍在运行；可能需要处理 App 内的确认。未强制结束，请检查后重试。'
                self.sleep(0.2)

def launch_probe(exercise=False):
    launcher = DesktopAppLauncher()
    items = []
    for key, title in TITLES.items():
        row = {'key': key, 'title': title, 'running': native_app_running(key, process_rows())}
        try:
            target = find_target(key)
            row.update(installed=True, method=target.method, target=target.value)
            if exercise:
                row['result'] = launcher.launch(key)
                row['running_after'] = native_app_running(key, process_rows())
        except Exception as exc:
            from desktop_client.backend import redact
            row.update(installed=False, error=redact(str(exc)))
        items.append(row)
    return {'platform': sys.platform, 'exercised': exercise, 'applications': items, 'passed': all((r.get('installed') and (not exercise or r.get('running_after')) for r in items))}

def close_probe():
    """Read-only installed-process validation. Never send a close request."""
    from desktop_client.backend import redact
    items = []
    rows = process_rows()
    for key, title in TITLES.items():
        roots = desktop_roots(key, rows)
        value = {'key': key, 'title': title, 'running': native_app_running(key, rows), 'verifiedRootPids': [], 'method': 'WM_CLOSE' if sys.platform == 'win32' else 'Apple quit event' if sys.platform == 'darwin' else 'SIGTERM'}
        try:
            for row in roots:
                if checked_app_process(key, row) is not None:
                    value['verifiedRootPids'].append(row['pid'])
            value['passed'] = not value['running'] or bool(value['verifiedRootPids'])
        except Exception as exc:
            value.update(passed=False, error=redact(str(exc)))
        items.append(value)
    return {'platform': sys.platform, 'readOnly': True, 'closeRequestsSent': 0, 'applications': items, 'passed': all((row['passed'] for row in items))}
