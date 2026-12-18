"""Bounded WebIO request-header tracing for import-triggered SteamID sync."""
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path
import base64
import os
import re
import struct
import subprocess
import time
import uuid

from winhttp_result_trace import properties, api, GUID, FILTER, ENABLE_PARAMS

WEBIO = "50b3e73c-9370-461d-bb9f-26f32d68887d"
REQUEST_EVENT = 100
SESSION_PREFIX = "NRImportSteamHeader-"
KEYWORDS = 0xFFFFFFFFFFFFFFFF
LEVEL = 5
SESSION_SUFFIX = re.compile(r'^(?:\d+-)?[0-9a-f]{32}$')
ACTIVE_SESSION = re.compile(rb'NRImportSteamHeader-(?:\d+-)?[0-9a-f]{32}\b')


class RequestHeaderTrace:
    """File-mode ETW session containing only WebIO request-header events."""

    def __init__(self, path, game_pid):
        self.path = Path(path).resolve()
        self.pid = int(game_pid)
        self.name = SESSION_PREFIX + str(os.getpid()) + '-' + uuid.uuid4().hex
        self.buffer, self.prop = properties(self.name, self.path, realtime=False)
        self.prop.MaximumFileSize = 8
        self.handle = C.c_uint64(0)
        self.lib = api()
        self.running = False
        self.filters = None
        self.params = None
        self._keepalive = None

    def start(self, enable=True):
        status = self.lib.StartTraceW(C.byref(self.handle), self.name, C.byref(self.prop))
        if status:
            if status == 5:
                raise PermissionError("需要管理员权限启动 WebIO 请求头跟踪")
            raise OSError(status, "StartTrace failed (error %d)" % status)
        self.running = True
        if enable:
            try:
                self.enable()
            except BaseException:
                self.stop()
                raise
        return self

    def enable(self):
        pid_data = (W.ULONG * 1)(self.pid)
        packed = struct.pack("<BBHH", 1, 0, 1, REQUEST_EVENT)
        event_data = C.create_string_buffer(packed, len(packed))
        self.filters = (FILTER * 2)(
            FILTER(C.addressof(pid_data), C.sizeof(pid_data), 0x80000004),
            FILTER(C.addressof(event_data), len(packed), 0x80000200),
        )
        self._keepalive = (pid_data, event_data)
        self.params = ENABLE_PARAMS()
        self.params.Version = 2
        self.params.EnableFilterDesc = self.filters
        self.params.FilterDescCount = 2
        provider = GUID.from_text(WEBIO)
        status = self.lib.EnableTraceEx2(
            self.handle, C.byref(provider), 1, LEVEL, KEYWORDS, 0, 0,
            C.byref(self.params),
        )
        if status:
            raise OSError(status, "EnableTraceEx2 failed (error %d)" % status)

    def stop(self):
        if not self.running:
            return None
        self.running = False
        status = self.lib.ControlTraceW(self.handle, self.name, C.byref(self.prop), 1)
        if status not in (0, 4201):
            raise OSError(status, "ControlTrace failed (error %d)" % status)
        return {
            "eventsLost": self.prop.EventsLost,
            "buffersWritten": self.prop.BuffersWritten,
            "bufferLoss": self.prop.LogBuffersLost + self.prop.RealTimeBuffersLost,
        }


def stop_named_session(name):
    suffix = name.removeprefix(SESSION_PREFIX)
    if (
        not name.startswith(SESSION_PREFIX)
        or not SESSION_SUFFIX.fullmatch(suffix)
    ):
        raise ValueError("拒绝停止非本模块的 ETW 会话")
    _buffer, prop = properties(name, Path.cwd() / "unused.etl", realtime=False)
    status = api().ControlTraceW(0, name, C.byref(prop), 1)
    if status not in (0, 4201):
        raise OSError(status, "ControlTrace failed (error %d)" % status)


def _process_alive(pid):
    kernel = C.windll.kernel32
    kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    kernel.OpenProcess.restype = W.HANDLE
    kernel.GetExitCodeProcess.argtypes = [W.HANDLE, C.POINTER(W.DWORD)]
    kernel.CloseHandle.argtypes = [W.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return kernel.GetLastError() == 5
    try:
        code = W.DWORD()
        return bool(kernel.GetExitCodeProcess(handle, C.byref(code)) and code.value == 259)
    finally:
        kernel.CloseHandle(handle)


def active_sessions():
    try:
        result = subprocess.run(
            ['logman', 'query', '-ets'], capture_output=True, timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    output = result.stdout if isinstance(result.stdout, bytes) else str(result.stdout).encode('ascii', 'ignore')
    return sorted({match.decode('ascii') for match in ACTIVE_SESSION.findall(output)})


def cleanup_sessions(prefix=SESSION_PREFIX):
    if not prefix.startswith(SESSION_PREFIX):
        raise ValueError("拒绝清理非本模块的 ETW 会话")
    stopped = []
    for name in active_sessions():
        if not name.startswith(prefix):
            continue
        try:
            stop_named_session(name)
        except (OSError, ValueError):
            continue
        stopped.append(name)
    return stopped


def watch_worker(worker_pid):
    if not isinstance(worker_pid, int) or worker_pid <= 0:
        raise ValueError("worker pid 无效")
    while _process_alive(worker_pid):
        time.sleep(1)
    cleanup_sessions(SESSION_PREFIX + str(worker_pid) + '-')


def decode_headers(etl_path, game_pid):
    """Return the first captured request-header block, or None."""
    script = Path(__file__).with_name("decode_request_headers.ps1")
    result = subprocess.run(
        [
            "powershell.exe", "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-File", str(script),
            str(etl_path), str(int(game_pid)),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    line = (result.stdout or "").strip()
    if not line.startswith("FOUND "):
        return None
    try:
        return base64.b64decode(line[6:].strip(), validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--watch-worker-pid', type=int, required=True)
    arguments = parser.parse_args()
    watch_worker(arguments.watch_worker_pid)
