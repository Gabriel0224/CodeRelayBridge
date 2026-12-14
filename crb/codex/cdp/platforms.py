"""Original App identity and profile checks for each supported desktop OS."""
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import psutil

def _windows_profile(path):
    normal = Path(os.environ['APPDATA']) / 'Codex/web/Codex'
    if path != normal or (normal / 'DevToolsActivePort').is_file():
        return path
    local = os.environ.get('LOCALAPPDATA')
    if not local:
        return path
    real = Path(local) / 'Packages' / 'OpenAI.Codex_2p2nqsd0c76g0' / 'LocalCache/Roaming/Codex/web/Codex'
    if (real / 'DevToolsActivePort').is_file():
        return real
    return path

def _profile_arg(value):
    path = Path(value).expanduser()
    return (_windows_profile(path) if sys.platform == 'win32' else path).resolve()

def default_profile():
    if sys.platform == 'win32':
        return _windows_profile(Path(os.environ['APPDATA']) / 'Codex/web/Codex')
    if sys.platform == 'darwin':
        return Path.home() / 'Library/Application Support/Codex'
    return Path.home() / '.config/Codex'

def original_executable(path, configured=None):
    path = Path(path).resolve(strict=True)
    if configured:
        return path == Path(configured).expanduser().resolve(strict=True)
    if sys.platform == 'win32':
        value = str(path).replace('\\', '/').casefold()
        root = (os.environ.get('ProgramW6432') or os.environ.get('PROGRAMFILES', 'C:/Program Files')).replace('\\', '/').rstrip('/').casefold()
        return bool(re.fullmatch(re.escape(root) + '/windowsapps/openai\\.codex_[0-9.]+_(?:x64|arm64)__2p2nqsd0c76g0/app/(?:chatgpt|codex)\\.exe', value))
    if sys.platform == 'darwin':
        for base in (Path('/Applications'), Path.home() / 'Applications'):
            for name in ('Codex.app', 'ChatGPT.app'):
                bundle = base / name
                try:
                    info = plistlib.loads((bundle / 'Contents/Info.plist').read_bytes())
                    if info.get('CFBundleIdentifier') == 'com.openai.codex' and path == (bundle / 'Contents/MacOS' / info['CFBundleExecutable']).resolve(strict=True):
                        return True
                except (OSError, KeyError, ValueError, plistlib.InvalidFileException):
                    pass
        return False
    return path == Path('/usr/lib/chatgpt/ChatGPT').resolve(strict=True)

def process_fields():
    return ['pid', 'exe', 'cmdline', 'create_time', 'username' if sys.platform == 'win32' else 'uids']

def same_user(process):
    if sys.platform == 'win32':
        return (process.info.get('username') or '').casefold() == psutil.Process().username().casefold()
    return process.info['uids'].real == os.getuid()

def marker_owned_by_user(marker):
    if sys.platform != 'win32':
        return marker.stat().st_uid == os.getuid()
    import win32api
    import win32security
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
    try:
        user = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        owner = win32security.GetFileSecurity(str(marker), win32security.OWNER_SECURITY_INFORMATION).GetSecurityDescriptorOwner()
        default_owner = win32security.GetTokenInformation(token, win32security.TokenOwner)
        sid = win32security.ConvertSidToStringSid
        return sid(owner) in {sid(user), sid(default_owner)}
    finally:
        token.Close()

def process_profiles(process, args):
    explicit = [a.split('=', 1)[1] for a in args if a.startswith('--user-data-dir=')]
    if explicit:
        return {_profile_arg(p) for p in explicit}
    candidates = set()
    for child in process.children(recursive=True):
        try:
            if sys.platform == 'win32' and child.username().casefold() != psutil.Process().username().casefold():
                continue
            candidates.update((_profile_arg(a.split('=', 1)[1]) for a in child.cmdline() if a.startswith('--user-data-dir=')))
        except (psutil.Error, OSError):
            pass
    return candidates or {default_profile().resolve()}

def owns_loopback_listener(process, port):
    try:
        rows = [c for c in process.net_connections('tcp') if c.status == psutil.CONN_LISTEN and c.laddr.port == port]
        return len(rows) == 1 and rows[0].laddr.ip == '127.0.0.1'
    except psutil.AccessDenied:
        if sys.platform != 'darwin':
            return False
        result = subprocess.run(['/usr/sbin/lsof', '-nP', '-a', '-p', str(process.pid), '-iTCP', '-sTCP:LISTEN', '-F', 'pn'], capture_output=True, text=True, timeout=5)
        lines = result.stdout.splitlines()
        listeners = [line[1:] for line in lines if line.startswith('n') and line.rsplit(':', 1)[-1] == str(port)]
        return result.returncode == 0 and f'p{process.pid}' in lines and (listeners == [f'127.0.0.1:{port}'])
