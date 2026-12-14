"""Read-only checks for Microsoft's centrally serviced Windows C++ runtime."""
import ctypes
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
POLICY_NAME = 'windows-runtime.json'
VC_LIBRARY = re.compile('(?:vcruntime|msvcp|concrt|vcomp|vcamp)140(?:_[a-z0-9]+)?\\.dll', re.I)

def is_runtime_library(name):
    return VC_LIBRARY.fullmatch(Path(name).name) is not None

def version_tuple(value):
    if not isinstance(value, list) or len(value) != 4 or any((type(v) is not int or not 0 <= v <= 65535 for v in value)):
        raise ValueError('Invalid Windows runtime version')
    return tuple(value)

def validate_policy(value):
    if not isinstance(value, dict) or type(value.get('schema')) is not int or value.get('schema') != 1 or (value.get('deployment') != 'microsoft-redist') or (value.get('architecture') != 'x64'):
        raise ValueError('Invalid Windows runtime policy')
    minimum = version_tuple(value.get('minimumVersion'))
    libraries = value.get('libraries')
    if not isinstance(libraries, list) or not 1 <= len(libraries) <= 32 or any((not isinstance(n, str) or Path(n).name != n or (not is_runtime_library(n)) for n in libraries)) or (len({n.casefold() for n in libraries}) != len(libraries)):
        raise ValueError('Invalid Windows runtime library list')
    redist = value.get('redistributable', {})
    url = urlsplit(redist.get('url', ''))
    if url.scheme != 'https' or url.hostname not in {'download.visualstudio.microsoft.com', 'download.microsoft.com'} or url.username or url.password or (url.port not in (None, 443)) or url.fragment or (not url.path.lower().endswith('.exe')) or (not re.fullmatch('[a-f0-9]{64}', redist.get('sha256', ''))) or (type(redist.get('bytes')) is not int) or (not 0 < redist['bytes'] <= 100 * 1024 ** 2) or (version_tuple(redist.get('version')) < minimum):
        raise ValueError('Invalid Microsoft runtime installer identity')
    return value

def load_policy(package):
    path = Path(package) / '_internal' / POLICY_NAME
    if not path.exists():
        return None
    if path.is_symlink() or path.stat().st_size > 16384:
        raise ValueError('Invalid Windows runtime policy file')
    return validate_policy(json.loads(path.read_text(encoding='utf-8')))

def system_directory():
    if sys.platform != 'win32':
        raise RuntimeError('Windows runtime checks require Windows')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetSystemDirectoryW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint]
    kernel.GetSystemDirectoryW.restype = ctypes.c_uint
    value = ctypes.create_unicode_buffer(32768)
    length = kernel.GetSystemDirectoryW(value, len(value))
    if not 0 < length < len(value):
        raise ctypes.WinError(ctypes.get_last_error())
    return Path(value.value)

def file_version(path):
    import win32api
    value = win32api.GetFileVersionInfo(str(path), '\\')
    major, minor = (value['FileVersionMS'] & 4294967295, value['FileVersionLS'] & 4294967295)
    return (major >> 16, major & 65535, minor >> 16, minor & 65535)

def status(policy, *, directory=None, read_version=None):
    policy = validate_policy(policy)
    directory = system_directory() if directory is None else Path(directory)
    read_version = read_version or file_version
    minimum = version_tuple(policy['minimumVersion'])
    missing, outdated = ([], [])
    for name in policy['libraries']:
        path = directory / name
        try:
            actual = tuple(read_version(path))
            if len(actual) != 4 or actual < minimum:
                outdated.append(name)
        except (OSError, ValueError):
            missing.append(name)
    return {'ready': not missing and (not outdated), 'missing': missing, 'outdated': outdated, 'minimumVersion': list(minimum)}

def require_for_package(package):
    policy = load_policy(package)
    if policy is None:
        return None
    result = status(policy)
    if not result['ready']:
        from desktop_client.relay_updates import UpdateError
        raise UpdateError('微软 C++ 运行库缺失或过旧。请运行 Windows 安装器补齐后重试；原程序未改变。')
    return result
