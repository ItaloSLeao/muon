"""Abertura de documentos e PDFs na página exata em ambientes Linux (Okular, Evince, Papers, Zathura)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Optional

PDF_VIEWERS_ORDER: tuple[tuple[str, str], ...] = (
    ("zathura", "Zathura"),
    ("evince", "Evince"),
    ("papers", "Papers"),
    ("okular", "Okular"),
)


def detect_pdf_viewer(preferred: str = "auto") -> str:
    """Retorna o nome amigável do leitor de PDF detectado no sistema."""
    if preferred and preferred != "auto":
        if shutil.which(preferred):
            return preferred.capitalize()
    for binary, label in PDF_VIEWERS_ORDER:
        if shutil.which(binary):
            return label
    return "Sistema"


def build_open_document_command(
    file_path: str,
    page_number: Optional[int] = None,
    preferred_viewer: str = "auto",
) -> list[str]:
    """Monta comando não-bloqueante para abrir PDF na página exata ou arquivo via xdg-open."""
    p = Path(file_path)
    is_pdf = p.suffix.lower() == ".pdf"

    if is_pdf and page_number is not None and page_number >= 1:
        candidates: list[str] = []
        if preferred_viewer and preferred_viewer not in ("auto", "xdg-open"):
            candidates.append(preferred_viewer.lower())
        candidates.extend([b for b, _ in PDF_VIEWERS_ORDER if b not in candidates])

        for viewer in candidates:
            if not shutil.which(viewer):
                continue
            if viewer == "okular":
                return ["okular", "-p", str(page_number), str(p)]
            if viewer in ("evince", "papers"):
                return [viewer, "-i", str(page_number), str(p)]
            if viewer == "zathura":
                return ["zathura", "-P", str(page_number), str(p)]

    return ["xdg-open", str(p)]


def open_document_detached(
    file_path: str,
    page_number: Optional[int] = None,
    preferred_viewer: str = "auto",
) -> list[str]:
    """Abre o arquivo em nova sessão de processo sem bloquear a UI do Muòn."""
    target = Path(file_path).expanduser().resolve()
    if not target.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {target}")

    cmd = build_open_document_command(str(target), page_number, preferred_viewer)
    subprocess.Popen(
        cmd,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return cmd


def reveal_in_file_manager_detached(file_path: str) -> list[str]:
    """Abre o diretório no gerenciador de arquivos Linux selecionando o item quando suportado."""
    target = Path(file_path).expanduser().resolve()
    if not target.exists():
        raise FileNotFoundError(f"Caminho não encontrado: {target}")

    if shutil.which("dolphin"):
        cmd = ["dolphin", "--select", str(target)]
    elif shutil.which("nautilus"):
        cmd = ["nautilus", "--select", str(target)]
    elif shutil.which("nemo"):
        cmd = ["nemo", str(target)]
    else:
        folder = target if target.is_dir() else target.parent
        cmd = ["xdg-open", str(folder)]

    subprocess.Popen(
        cmd,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return cmd
