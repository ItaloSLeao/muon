"""Parser de arquivos texto puro (.txt) com fallback UTF-8 / Latin-1."""

from __future__ import annotations

import re
from pathlib import Path

from muon.models import ParsedDocument, ParsedSection

_MULTI_BLANK_RE = re.compile(r"\n{3,}")


def parse_txt(file_path: Path) -> ParsedDocument:
    try:
        raw = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw = file_path.read_text(encoding="latin-1", errors="replace")

    cleaned = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    cleaned = _MULTI_BLANK_RE.sub("\n\n", cleaned).strip()

    sections: list[ParsedSection] = []
    if cleaned:
        sections.append(
            ParsedSection(
                text=cleaned,
                page_number=None,
                section_heading=None,
            )
        )

    return ParsedDocument(
        file_path=str(file_path),
        file_name=file_path.name,
        file_ext="txt",
        sections=sections,
        page_count=None,
        needs_ocr=False,
    )
