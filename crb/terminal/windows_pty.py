"""A private ConPTY session, without allocating a console for the GUI parent."""
import ctypes
from ctypes import wintypes as w
import importlib.util
import os
import re
import shutil
import subprocess
import threading
import time

class COORD(ctypes.Structure):
    _fields_ = [('X', w.SHORT), ('Y', w.SHORT)]

class STARTUPINFO(ctypes.Structure):
    _fields_ = [('cb', w.DWORD), ('lpReserved', w.LPWSTR), ('lpDesktop', w.LPWSTR), ('lpTitle', w.LPWSTR), ('dwX', w.DWORD), ('dwY', w.DWORD), ('dwXSize', w.DWORD), ('dwYSize', w.DWORD), ('dwXCountChars', w.DWORD), ('dwYCountChars', w.DWORD), ('dwFillAttribute', w.DWORD), ('dwFlags', w.DWORD), ('wShowWindow', w.WORD), ('cbReserved2', w.WORD), ('lpReserved2', ctypes.POINTER(w.BYTE)), ('hStdInput', w.HANDLE), ('hStdOutput', w.HANDLE), ('hStdError', w.HANDLE)]

class STARTUPINFOEX(ctypes.Structure):
    _fields_ = [('StartupInfo', STARTUPINFO), ('lpAttributeList', w.LPVOID)]

class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [('hProcess', w.HANDLE), ('hThread', w.HANDLE), ('dwProcessId', w.DWORD), ('dwThreadId', w.DWORD)]

def _api():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    definitions = {'CreatePipe': ([ctypes.POINTER(w.HANDLE), ctypes.POINTER(w.HANDLE), w.LPVOID, w.DWORD], w.BOOL), 'CloseHandle': ([w.HANDLE], w.BOOL), 'InitializeProcThreadAttributeList': ([w.LPVOID, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.c_size_t)], w.BOOL), 'UpdateProcThreadAttribute': ([w.LPVOID, w.DWORD, ctypes.c_size_t, w.LPVOID, ctypes.c_size_t, w.LPVOID, w.LPVOID], w.BOOL), 'DeleteProcThreadAttributeList': ([w.LPVOID], None), 'CreateProcessW': ([w.LPCWSTR, w.LPWSTR, w.LPVOID, w.LPVOID, w.BOOL, w.DWORD, w.LPVOID, w.LPCWSTR, ctypes.POINTER(STARTUPINFOEX), ctypes.POINTER(PROCESS_INFORMATION)], w.BOOL), 'ReadFile': ([w.HANDLE, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD), w.LPVOID], w.BOOL), 'WriteFile': ([w.HANDLE, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD), w.LPVOID], w.BOOL), 'GetExitCodeProcess': ([w.HANDLE, ctypes.POINTER(w.DWORD)], w.BOOL), 'TerminateProcess': ([w.HANDLE, w.UINT], w.BOOL), 'WaitForSingleObject': ([w.HANDLE, w.DWORD], w.DWORD)}
    for name, (args, result) in definitions.items():
        function = getattr(kernel, name)
        function.argtypes, function.restype = (args, result)
    spec = importlib.util.find_spec('winpty')
    if spec is None or not spec.origin:
        raise ImportError('The Windows terminal runtime is unavailable')
    console = ctypes.WinDLL(os.path.join(os.path.dirname(spec.origin), 'conpty.dll'), use_last_error=True)
    console.ConptyCreatePseudoConsole.argtypes = [COORD, w.HANDLE, w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
    console.ConptyCreatePseudoConsole.restype = ctypes.c_long
    console.ConptyResizePseudoConsole.argtypes = [w.HANDLE, COORD]
    console.ConptyResizePseudoConsole.restype = ctypes.c_long
    console.ConptyClosePseudoConsole.argtypes = [w.HANDLE]
    console.ConptyClosePseudoConsole.restype = None
    return (kernel, console)

class WindowsPtyProcess:

    def __init__(self, argv, rows, cols, *, cwd=None, env=None):
        self.args = list(argv)
        environment = dict(os.environ if env is None else env)
        command = shutil.which(self.args[0], path=environment.get('PATH'))
        if not command:
            raise FileNotFoundError(self.args[0])
        self._kernel, self._console = _api()
        self._lock = threading.RLock()
        self._condition = threading.Condition()
        self._buffer = bytearray()
        self._eof = False
        self._closed = False
        self._exit_code = None
        self._process = None
        self._input = w.HANDLE()
        self._hpc = w.HANDLE()
        self._pump = None
        self._waiter_started = False
        self._prompt_ready = False
        self._startup_output = b''
        arguments = {a.lower() for a in self.args[1:]}
        self._wait_for_prompt = os.path.basename(command).lower() in ('pwsh.exe', 'powershell.exe') and {'-noprofile', '-noexit'} <= arguments
        input_read, output_write, output_read = (w.HANDLE(), w.HANDLE(), w.HANDLE())
        attributes = None
        info = PROCESS_INFORMATION()
        try:
            self._check(self._kernel.CreatePipe(ctypes.byref(input_read), ctypes.byref(self._input), None, 65536))
            self._check(self._kernel.CreatePipe(ctypes.byref(output_read), ctypes.byref(output_write), None, 65536))
            self._hresult(self._console.ConptyCreatePseudoConsole(COORD(cols, rows), input_read, output_write, 0, ctypes.byref(self._hpc)))
            self._pump = threading.Thread(target=self._drain, args=(output_read,), name='crb-conpty-output', daemon=True)
            self._pump.start()
            output_read = w.HANDLE()
            size = ctypes.c_size_t()
            self._kernel.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
            if not size.value:
                raise ctypes.WinError(ctypes.get_last_error())
            storage = ctypes.create_string_buffer(size.value)
            self._check(self._kernel.InitializeProcThreadAttributeList(storage, 1, 0, ctypes.byref(size)))
            attributes = ctypes.cast(storage, w.LPVOID)
            self._check(self._kernel.UpdateProcThreadAttribute(attributes, 0, 131094, self._hpc, ctypes.sizeof(w.HANDLE), None, None))
            startup = STARTUPINFOEX()
            startup.StartupInfo.cb = ctypes.sizeof(startup)
            startup.StartupInfo.dwFlags = 256
            startup.lpAttributeList = attributes
            cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline([command, *self.args[1:]]))
            envblock = ctypes.create_unicode_buffer('\x00'.join((k + '=' + v for k, v in sorted(environment.items(), key=lambda pair: pair[0].upper()))) + '\x00\x00')
            self._check(self._kernel.CreateProcessW(command, cmdline, None, None, False, 524288 | 1024, envblock, os.fspath(cwd or os.getcwd()), ctypes.byref(startup), ctypes.byref(info)))
            self.pid = info.dwProcessId
            self._process = info.hProcess
            self._kernel.CloseHandle(info.hThread)
            self._kernel.CloseHandle(input_read)
            self._kernel.CloseHandle(output_write)
            input_read, output_write = (w.HANDLE(), w.HANDLE())
            self._waiter = threading.Thread(target=self._observe_exit, args=(self._process,), name='crb-conpty-exit', daemon=True)
            self._waiter.start()
            self._waiter_started = True
            if self._wait_for_prompt:
                with self._condition:
                    self._condition.wait_for(lambda: self._prompt_ready or self._eof, 20)
                    if not self._prompt_ready:
                        raise TimeoutError('PowerShell did not become ready within 20 seconds')
        except BaseException:
            for handle in (input_read, output_write):
                if handle:
                    self._kernel.CloseHandle(handle)
            input_read, output_write = (w.HANDLE(), w.HANDLE())
            self._shutdown()
            if self._process and (not self._waiter_started):
                self._kernel.CloseHandle(self._process)
                self._process = None
            raise
        finally:
            if attributes:
                self._kernel.DeleteProcThreadAttributeList(attributes)
            for handle in (input_read, output_write, output_read):
                if handle:
                    self._kernel.CloseHandle(handle)

    @staticmethod
    def _check(ok):
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    @staticmethod
    def _hresult(value):
        if value < 0:
            raise OSError('ConPTY failed: 0x%08x' % (value & 4294967295))

    def _drain(self, handle):
        block = ctypes.create_string_buffer(65536)
        count = w.DWORD()
        try:
            while self._kernel.ReadFile(handle, block, len(block), ctypes.byref(count), None) and count.value:
                with self._condition:
                    chunk = block.raw[:count.value]
                    self._buffer.extend(chunk)
                    if self._wait_for_prompt and (not self._prompt_ready):
                        self._startup_output = (self._startup_output + chunk)[-8192:]
                        plain = re.sub(b'\\x1b\\[[0-?]*[ -/]*[@-~]', b'', self._startup_output)
                        self._prompt_ready = re.search(b'PS [^\\r\\n]*>', plain) is not None
                        if self._prompt_ready:
                            self._startup_output = b''
                    del self._buffer[:-2 * 1024 * 1024]
                    self._condition.notify_all()
        finally:
            self._kernel.CloseHandle(handle)
            with self._condition:
                self._eof = True
                self._condition.notify_all()

    def _observe_exit(self, handle):
        try:
            self._kernel.WaitForSingleObject(handle, 4294967295)
            with self._lock:
                code = w.DWORD()
                if self._kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                    self._exit_code = code.value
                self._shutdown()
        finally:
            with self._lock:
                self._kernel.CloseHandle(handle)
                self._process = None

    def read(self):
        with self._condition:
            self._condition.wait_for(lambda: self._buffer or self._eof)
            if not self._buffer:
                raise EOFError('ConPTY closed')
            data = bytes(self._buffer[:65536])
            del self._buffer[:len(data)]
            return data

    def write(self, data):
        with self._lock:
            if self._closed:
                raise EOFError('ConPTY closed')
            sent = 0
            while sent < len(data):
                chunk = data[sent:sent + 65536]
                count = w.DWORD()
                self._check(self._kernel.WriteFile(self._input, chunk, len(chunk), ctypes.byref(count), None))
                if not count.value:
                    raise EOFError('ConPTY input closed')
                sent += count.value
            return sent

    def resize(self, rows, cols):
        with self._lock:
            if not self._closed:
                self._hresult(self._console.ConptyResizePseudoConsole(self._hpc, COORD(cols, rows)))

    def poll(self):
        with self._lock:
            if self._process:
                code = w.DWORD()
                self._check(self._kernel.GetExitCodeProcess(self._process, ctypes.byref(code)))
                if code.value == 259:
                    return None
                self._exit_code = code.value
            return self._exit_code

    def wait(self, timeout=None):
        end = None if timeout is None else time.monotonic() + timeout
        while self.poll() is None:
            if end is not None and time.monotonic() >= end:
                raise subprocess.TimeoutExpired(self.args, timeout)
            time.sleep(0.02)
        return self.poll()

    def _shutdown(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._process and self.poll() is None:
                self._kernel.TerminateProcess(self._process, 1)
            if self._hpc:
                self._console.ConptyClosePseudoConsole(self._hpc)
                self._hpc = w.HANDLE()
            if self._input:
                self._kernel.CloseHandle(self._input)
                self._input = w.HANDLE()
            if self._pump:
                self._pump.join(5)

    def terminate(self):
        self._shutdown()
    kill = terminate
