"""Parser de PDF via PyMuPDF com ordenação de colunas, limpeza de cabeçalho e detecção de scan."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Callable, Optional

import pymupdf

from muon.models import ParsedDocument, ParsedSection

_HYPHEN_BREAK_RE = re.compile(r"(\w)-\n(\w)")
_SINGLE_NEWLINE_RE = re.compile(r"(?<!\n)\n(?!\n)")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_MULTI_BLANK_RE = re.compile(r"\n{3,}")
_PAGE_NUM_STRIP_RE = re.compile(r"\b\d+\b")


def _normalize_header_footer_candidate(line: str) -> str:
    s = _PAGE_NUM_STRIP_RE.sub("", line).strip().lower()
    return re.sub(r"\s+", " ", s)


def _clean_block_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = _HYPHEN_BREAK_RE.sub(r"\1\2", text)
    text = _SINGLE_NEWLINE_RE.sub(" ", text)
    text = _MULTI_SPACE_RE.sub(" ", text)
    return text.strip()


def parse_pdf(
    file_path: Path,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> ParsedDocument:
    """Extrai texto página a página respeitando colunas e detectando PDFs escaneados."""
    raw_pages: list[list[str]] = []
    with pymupdf.open(str(file_path)) as doc:
        page_count = len(doc)
        for idx, page in enumerate(doc):
            blocks = page.get_text("blocks", sort=True)
            lines_in_page: list[str] = []
            for blk in blocks:
                # blk: (x0, y0, x1, y1, text, block_no, block_type)
                if len(blk) >= 7 and blk[6] != 0:
                    continue
                cleaned = _clean_block_text(str(blk[4]))
                if cleaned:
                    lines_in_page.append(cleaned)
            raw_pages.append(lines_in_page)
            if progress_cb and (idx % 4 == 0 or idx + 1 == page_count):
                progress_cb(idx + 1, page_count)

    if page_count == 0:
        return ParsedDocument(
            file_path=str(file_path),
            file_name=file_path.name,
            file_ext="pdf",
            sections=[],
            page_count=0,
            needs_ocr=False,
        )

    # Detecção de cabeçalho/rodapé repetitivo em > 70% das páginas (mínimo 3 páginas)
    repeated_first: Optional[str] = None
    repeated_last: Optional[str] = None
    if page_count >= 3:
        first_counter: Counter[str] = Counter()
        last_counter: Counter[str] = Counter()
        for p_blocks in raw_pages:
            if p_blocks:
                c_first = _normalize_header_footer_candidate(p_blocks[0])
                if 2 <= len(c_first) <= 120:
                    first_counter[c_first] += 1
                if len(p_blocks) > 1:
                    c_last = _normalize_header_footer_candidate(p_blocks[-1])
                    if 2 <= len(c_last) <= 120:
                        last_counter[c_last] += 1
        threshold = 0.70 * page_count
        if first_counter:
            cand, count = first_counter.most_common(1)[0]
            if count > threshold:
                repeated_first = cand
        if last_counter:
            cand, count = last_counter.most_common(1)[0]
            if count > threshold:
                repeated_last = cand

    sections: list[ParsedSection] = []
    total_chars = 0

    for idx, p_blocks in enumerate(raw_pages):
        filtered = list(p_blocks)
        if filtered and repeated_first is not None:
            if _normalize_header_footer_candidate(filtered[0]) == repeated_first:
                filtered = filtered[1:]
        if filtered and repeated_last is not None:
            if _normalize_header_footer_candidate(filtered[-1]) == repeated_last:
                filtered = filtered[:-1]

        # Descarta número de página isolado no rodapé
        if filtered and filtered[-1].strip().isdigit():
            filtered = filtered[:-1]

        page_text = _MULTI_BLANK_RE.sub("\n\n", "\n\n".join(filtered)).strip()
        total_chars += len(page_text)
        if page_text:
            sections.append(
                ParsedSection(
                    text=page_text,
                    page_number=idx + 1,
                    section_heading=f"Pág. {idx + 1}",
                )
            )

    avg_chars = total_chars / max(1, page_count)
    needs_ocr = avg_chars < 30

    return ParsedDocument(
        file_path=str(file_path),
        file_name=file_path.name,
        file_ext="pdf",
        sections=[] if needs_ocr else sections,
        page_count=page_count,
        needs_ocr=needs_ocr,
    )
