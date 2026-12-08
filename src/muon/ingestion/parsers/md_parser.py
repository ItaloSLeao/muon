"""Parser hierárquico de Markdown com extração de frontmatter YAML e pilha de headings."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from muon.models import ParsedDocument, ParsedSection

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^(`{3,}|~{3,})")


def _parse_simple_frontmatter(raw_yaml: str) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    for line in raw_yaml.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        key = k.strip().lower()
        val = v.strip().strip("\"'")
        if key == "title" and val:
            meta["title"] = val
        elif key == "tags" and val:
            if val.startswith("[") and val.endswith("]"):
                meta["tags"] = [t.strip().strip("\"'") for t in val[1:-1].split(",") if t.strip()]
            else:
                meta["tags"] = [t.strip() for t in val.split(",") if t.strip()]
    return meta


def parse_markdown(file_path: Path) -> ParsedDocument:
    """Lê Markdown preservando blocos de código cercados e breadcrumbs de seções."""
    try:
        raw = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw = file_path.read_text(encoding="latin-1", errors="replace")

    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    metadata: dict[str, Any] = {}
    fm_match = _FRONTMATTER_RE.match(raw)
    if fm_match:
        metadata = _parse_simple_frontmatter(fm_match.group(1))
        raw = raw[fm_match.end() :]

    heading_stack: list[tuple[int, str]] = []
    if "title" in metadata:
        heading_stack.append((0, str(metadata["title"])))

    sections: list[ParsedSection] = []
    buffer: list[str] = []
    in_fence = False
    fence_marker = ""

    def flush_buffer() -> None:
        text = "\n".join(buffer).strip()
        buffer.clear()
        if not text:
            return
        breadcrumb = " > ".join(title for _, title in heading_stack) if heading_stack else None
        sections.append(
            ParsedSection(
                text=text,
                page_number=None,
                section_heading=breadcrumb,
            )
        )

    for line in raw.splitlines():
        stripped = line.strip()
        fence_m = _FENCE_RE.match(stripped)
        if fence_m:
            marker_char = fence_m.group(1)[0]
            if not in_fence:
                in_fence = True
                fence_marker = marker_char
            elif marker_char == fence_marker:
                in_fence = False
                fence_marker = ""
            buffer.append(line)
            continue

        if not in_fence:
            h_match = _HEADING_RE.match(line)
            if h_match:
                flush_buffer()
                level = len(h_match.group(1))
                title = h_match.group(2).strip()
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, title))
                continue

        buffer.append(line)

    flush_buffer()

    return ParsedDocument(
        file_path=str(file_path),
        file_name=file_path.name,
        file_ext="md",
        sections=sections,
        page_count=None,
        needs_ocr=False,
        metadata=metadata,
    )
