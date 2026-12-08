"""Testes unitários do launcher Linux de PDFs na página exata e Unix Domain Socket IPC."""

from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import patch

from muon.os_integration.ipc import SingleInstanceIPCServer, send_ipc_command
from muon.os_integration.launcher import build_open_document_command


def test_pdf_launcher_page_arguments() -> None:
    with patch("shutil.which", side_effect=lambda b: f"/usr/bin/{b}" if b == "zathura" else None):
        cmd = build_open_document_command("/livros/tanenbaum.pdf", page_number=142)
        assert cmd == ["zathura", "-P", "142", "/livros/tanenbaum.pdf"]

    with patch("shutil.which", side_effect=lambda b: f"/usr/bin/{b}" if b == "evince" else None):
        cmd = build_open_document_command("/livros/tanenbaum.pdf", page_number=88)
        assert cmd == ["evince", "-i", "88", "/livros/tanenbaum.pdf"]

    with patch("shutil.which", side_effect=lambda b: f"/usr/bin/{b}" if b == "okular" else None):
        cmd = build_open_document_command("/livros/tanenbaum.pdf", page_number=14)
        assert cmd == ["okular", "-p", "14", "/livros/tanenbaum.pdf"]

    # Markdown sempre usa xdg-open
    cmd_md = build_open_document_command("/vault/notas.md", page_number=None)
    assert cmd_md == ["xdg-open", "/vault/notas.md"]


def test_unix_socket_ipc_roundtrip_under_50ms(tmp_path: Path) -> None:
    sock_path = tmp_path / "muon_test.sock"
    received: list[str] = []

    server = SingleInstanceIPCServer(sock_path, on_command=lambda cmd: received.append(cmd))
    server.start()
    try:
        t0 = time.perf_counter()
        ok = send_ipc_command(sock_path, "SHOW_QUICK_SEARCH")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert ok is True
        assert elapsed_ms < 50.0
        # Aguarda callback da thread de accept
        deadline = time.time() + 1.0
        while not received and time.time() < deadline:
            time.sleep(0.01)
        assert received == ["SHOW_QUICK_SEARCH"]
    finally:
        server.stop()
