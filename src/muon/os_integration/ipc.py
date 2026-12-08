"""Unix Domain Socket IPC para instância única e atalho global Alt+Espaço (Wayland & X11)."""

from __future__ import annotations

import socket
import threading
from pathlib import Path
from typing import Callable, Optional


def send_ipc_command(socket_path: Path, command: str = "SHOW_QUICK_SEARCH") -> bool:
    """Envia comando à instância em execução em < 15ms. Retorna False se não houver instância ativa."""
    if not socket_path.exists():
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(0.5)
            client.connect(str(socket_path))
            client.sendall(f"{command.strip()}\n".encode("utf-8"))
            resp = client.recv(64)
            return resp.startswith(b"OK")
    except (OSError, ConnectionRefusedError, FileNotFoundError):
        try:
            socket_path.unlink(missing_ok=True)
        except OSError:
            pass
        return False


class SingleInstanceIPCServer:
    """Escuta comandos SHOW_MAIN e SHOW_QUICK_SEARCH em socket Unix local."""

    def __init__(self, socket_path: Path, on_command: Callable[[str], None]) -> None:
        self.socket_path = socket_path
        self.on_command = on_command
        self._server_sock: Optional[socket.socket] = None
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        if self.socket_path.exists():
            self.socket_path.unlink(missing_ok=True)

        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(self.socket_path))
        srv.listen(8)
        srv.settimeout(0.5)
        self._server_sock = srv
        self._stop_event.clear()

        self._thread = threading.Thread(
            target=self._accept_loop, name="MuonIPCServer", daemon=True
        )
        self._thread.start()

    def _accept_loop(self) -> None:
        assert self._server_sock is not None
        while not self._stop_event.is_set():
            try:
                conn, _ = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            with conn:
                try:
                    data = conn.recv(256).decode("utf-8", errors="replace").strip()
                    conn.sendall(b"OK\n")
                    if data:
                        self.on_command(data)
                except OSError:
                    continue

    def stop(self) -> None:
        self._stop_event.set()
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        try:
            self.socket_path.unlink(missing_ok=True)
        except OSError:
            pass
