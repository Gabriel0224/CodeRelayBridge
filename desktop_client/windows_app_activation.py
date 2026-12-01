"""Activate a registered MSIX App with arguments through Windows, without a shell."""
import ctypes
from ctypes import wintypes
import subprocess
import uuid

def activate_packaged_app(app_id, arguments):
    """Use the OS activation broker, keeping the App outside CRB's lifetime.

    CLSCTX_LOCAL_SERVER keeps argument servicing out of the short-lived caller.
    AO_NOERRORUI reports failures to CRB instead of opening an OS error window.
    """
    from desktop_client.backend import ClientError
    ole = ctypes.WinDLL('ole32')
    hresult = ctypes.c_long
    guid = ctypes.c_ubyte * 16
    clsid = guid.from_buffer_copy(uuid.UUID('45ba127d-10a8-46ea-8ab7-56ea9078943c').bytes_le)
    iid = guid.from_buffer_copy(uuid.UUID('2e941141-7f97-4756-ba1d-9decde894a3d').bytes_le)
    ole.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole.CoInitializeEx.restype = hresult
    ole.CoCreateInstance.argtypes = [ctypes.POINTER(guid), ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(guid), ctypes.POINTER(ctypes.c_void_p)]
    ole.CoCreateInstance.restype = hresult
    ole.CoUninitialize.argtypes = []
    init = ole.CoInitializeEx(None, 2)
    if init < 0 and init & 4294967295 != 2147549446:
        raise ClientError(f'Windows 应用启动初始化失败（0x{init & 4294967295:08X}）。')
    pointer = ctypes.c_void_p()
    try:
        result = ole.CoCreateInstance(ctypes.byref(clsid), None, 4, ctypes.byref(iid), ctypes.byref(pointer))
        if result < 0:
            raise ClientError(f'Windows 应用启动接口不可用（0x{result & 4294967295:08X}）。')
        table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        activate = ctypes.WINFUNCTYPE(hresult, ctypes.c_void_p, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))(table[3])
        pid = wintypes.DWORD()
        result = activate(pointer, app_id, subprocess.list2cmdline(list(arguments)), 2, ctypes.byref(pid))
        if result < 0 or not pid.value:
            raise ClientError(f'Windows 未能启动 Codex（0x{result & 4294967295:08X}）。')
        return pid.value
    finally:
        if pointer.value:
            table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(table[2])(pointer)
        if init >= 0:
            ole.CoUninitialize()
