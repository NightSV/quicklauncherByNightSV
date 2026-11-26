"""Single-instance lock and wakeup IPC using Win32 Named Mutex + loopback socket."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
from typing import Callable

ERROR_ALREADY_EXISTS = 183


def _config_key(config_path: Path | str) -> str:
    resolved = str(Path(config_path).resolve()).lower()
    return hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:16]


class SingleInstanceGuard:
    """Ensures only one QuickLaunch instance runs per config file and wakes existing ones."""

    def __init__(self, config_path: Path | str) -> None:
        self._key = _config_key(config_path)
        self._lock_file = Path(tempfile.gettempdir()) / f"quicklaunch_{self._key}.lock"
        self._mutex_handle: int = 0
        self._server_sock: socket.socket | None = None
        self._listener_thread: threading.Thread | None = None
        self._on_activate: Callable[[], None] | None = None
        self._stopped = False

    def acquire(self, on_activate: Callable[[], None] | None = None) -> bool:
        """Acquire primary lock. If already running, notify it and return False."""
        self._on_activate = on_activate
        if not self._acquire_mutex():
            self._notify_existing_instance()
            return False

        try:
            self._start_ipc_server()
        except OSError:
            # Even if loopback binding fails unexpectedly, mutex keeps single-instance lock
            pass
        return True

    def set_on_activate(self, on_activate: Callable[[], None]) -> None:
        """Update the callback invoked when a secondary launch asks to show the window."""
        self._on_activate = on_activate

    def release(self) -> None:
        """Release IPC socket, lock file, and Win32 mutex."""
        self._stopped = True
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None

        if self._listener_thread and self._listener_thread.is_alive():
            if threading.current_thread() is not self._listener_thread:
                self._listener_thread.join(timeout=0.5)
            self._listener_thread = None

        try:
            if self._lock_file.exists():
                self._lock_file.unlink()
        except OSError:
            pass

        if sys.platform == "win32" and self._mutex_handle:
            try:
                ctypes.windll.kernel32.ReleaseMutex(self._mutex_handle)
            except Exception:
                pass
            try:
                ctypes.windll.kernel32.CloseHandle(self._mutex_handle)
            except Exception:
                pass
            self._mutex_handle = 0

    def _acquire_mutex(self) -> bool:
        if sys.platform != "win32":
            # Fallback for non-Windows test environments: socket/lockfile check
            return not self._lock_file_alive()

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.GetLastError.restype = wintypes.DWORD

        mutex_name = f"Local\\QuickLaunch_{self._key}"
        handle = kernel32.CreateMutexW(None, True, mutex_name)
        last_err = kernel32.GetLastError()
        if not handle:
            return True
        if last_err == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._mutex_handle = handle
        return True

    def _lock_file_alive(self) -> bool:
        if not self._lock_file.exists():
            return False
        port = self._read_port()
        if not port:
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return True
        except OSError:
            return False

    def _read_port(self) -> int | None:
        try:
            data = json.loads(self._lock_file.read_text(encoding="utf-8"))
            port = int(data.get("port") or 0)
            return port if port > 0 else None
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return None

    def _notify_existing_instance(self) -> bool:
        deadline = time.monotonic() + 1.2
        port: int | None = None
        while time.monotonic() < deadline:
            port = self._read_port()
            if port:
                break
            time.sleep(0.05)

        if not port:
            return False

        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1.5) as conn:
                conn.sendall(b"SHOW\n")
                conn.recv(16)
            return True
        except OSError:
            return False

    def _start_ipc_server(self) -> None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(4)
        srv.settimeout(0.5)
        port = srv.getsockname()[1]
        self._server_sock = srv

        payload = json.dumps({"pid": os.getpid(), "port": port})
        self._lock_file.write_text(payload, encoding="utf-8")

        def listen_loop() -> None:
            while not self._stopped and self._server_sock is not None:
                try:
                    conn, _addr = self._server_sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                try:
                    with conn:
                        data = conn.recv(64).decode("utf-8", errors="ignore").strip()
                        if data == "SHOW" and self._on_activate is not None:
                            self._on_activate()
                        conn.sendall(b"OK\n")
                except OSError:
                    pass

        self._listener_thread = threading.Thread(target=listen_loop, daemon=True)
        self._listener_thread.start()
