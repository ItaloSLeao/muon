"""Fatiamento estrutural recursivo com preservação de blocos de código e overlap sem cortar palavras."""

from __future__ import annotations

import re
from typing import Optional, Sequence

from muon.models import ChunkDraft, ParsedDocument

_FENCED_BLOCK_RE = re.compile(r"(```[\s\S]*?```|~~~[\s\S]*?~~~)")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def format_chunk_for_embedding(
    file_name: str, section_heading: Optional[str], content: str
) -> str:
    """Injeta cabeçalho contextual no texto enviado ao modelo sem sujar chunks.content."""
    sec = section_heading or "Geral"
    return f"Arquivo: {file_name} | Seção: {sec}\n{content}"


def _split_long_unit(unit: str, max_chars: int) -> list[str]:
    """Divide recursivamente: linhas -> sentenças -> palavras (nunca corta palavra ao meio)."""
    if len(unit) <= max_chars:
        return [unit]

    # 1. Tentar por quebras de linha simples
    if "\n" in unit:
        lines = [ln.strip() for ln in unit.split("\n") if ln.strip()]
        if len(lines) > 1:
            return _pack_pieces(lines, max_chars, joiner="\n")

    # 2. Tentar por fronteira de sentença (. / ? / !)
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(unit) if s.strip()]
    if len(sentences) > 1:
        return _pack_pieces(sentences, max_chars, joiner=" ")

    # 3. Fallback seguro em fronteira de palavra (espaço)
    words = unit.split(" ")
    packed: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for w in words:
        if not w:
            continue
        add_len = len(w) + (1 if cur else 0)
        if cur and cur_len + add_len > max_chars:
            packed.append(" ".join(cur))
            cur = [w]
            cur_len = len(w)
        else:
            cur.append(w)
            cur_len += add_len
    if cur:
        packed.append(" ".join(cur))
    return packed


def _pack_pieces(pieces: Sequence[str], max_chars: int, joiner: str) -> list[str]:
    out: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for p in pieces:
        sub_units = _split_long_unit(p, max_chars) if len(p) > max_chars else [p]
        for su in sub_units:
            add_len = len(su) + (len(joiner) if cur else 0)
            if cur and cur_len + add_len > max_chars:
                out.append(joiner.join(cur))
                cur = [su]
                cur_len = len(su)
            else:
                cur.append(su)
                cur_len += add_len
    if cur:
        out.append(joiner.join(cur))
    return out


def _extract_atomic_blocks(text: str, target_chars: int) -> list[str]:
    """Separa parágrafos mantendo blocos de código ``` intactos se <= target_chars."""
    parts = _FENCED_BLOCK_RE.split(text)
    blocks: list[str] = []
    for part in parts:
        if not part.strip():
            continue
        if _FENCED_BLOCK_RE.fullmatch(part.strip()):
            fenced = part.strip()
            if len(fenced) <= target_chars:
                blocks.append(fenced)
            else:
                blocks.extend(_split_long_unit(fenced, target_chars))
        else:
            for para in re.split(r"\n{2,}", part):
                p = para.strip()
                if not p:
                    continue
                if len(p) <= target_chars:
                    blocks.append(p)
                else:
                    blocks.extend(_split_long_unit(p, target_chars))
    return blocks


def _extract_clean_overlap(prev_chunk: str, overlap_chars: int) -> str:
    """Extrai sufixo de sobreposição alinhado estritamente em fronteira de sentença ou palavra."""
    if overlap_chars <= 0 or not prev_chunk:
        return ""
    if len(prev_chunk) <= overlap_chars:
        return prev_chunk.strip()

    # Evitar carregar um bloco de código incompleto no overlap
    if "```" in prev_chunk:
        return ""

    start_pos = len(prev_chunk) - overlap_chars
    # Nunca cortar no meio de uma palavra: se start_pos está em caractere não-espaço e o anterior também é não-espaço, avançar até o próximo espaço
    if start_pos > 0 and not prev_chunk[start_pos].isspace() and not prev_chunk[start_pos - 1].isspace():
        next_ws = re.search(r"\s+", prev_chunk[start_pos:])
        if next_ws:
            start_pos += next_ws.end()
        else:
            return ""

    tail = prev_chunk[start_pos:].strip()
    # Preferir início de sentença dentro do tail se houver e restar tamanho razoável
    sent_match = re.search(r"(?<=[.!?])\s+([A-ZÀ-Ú0-9])", tail)
    if sent_match and len(tail) - sent_match.start(1) >= overlap_chars // 2:
        tail = tail[sent_match.start(1) :].strip()
    return tail


def chunk_document(
    parsed: ParsedDocument,
    target_chars: int = 1200,
    overlap_chars: int = 180,
) -> list[ChunkDraft]:
    """Gera chunks contíguos (0, 1, 2...) com offsets e estimativa de tokens."""
    drafts: list[ChunkDraft] = []
    running_offset = 0

    for sec in parsed.sections:
        blocks = _extract_atomic_blocks(sec.text, target_chars)
        if not blocks:
            continue

        sec_chunks: list[str] = []
        current_parts: list[str] = []
        current_len = 0

        for blk in blocks:
            sep_len = 2 if current_parts else 0
            if current_parts and current_len + sep_len + len(blk) > target_chars:
                emitted = "\n\n".join(current_parts).strip()
                sec_chunks.append(emitted)

                overlap_prefix = _extract_clean_overlap(emitted, overlap_chars)
                if overlap_prefix and len(overlap_prefix) + 2 + len(blk) <= target_chars:
                    current_parts = [overlap_prefix, blk]
                    current_len = len(overlap_prefix) + 2 + len(blk)
                else:
                    current_parts = [blk]
                    current_len = len(blk)
            else:
                current_parts.append(blk)
                current_len += sep_len + len(blk)

        if current_parts:
            sec_chunks.append("\n\n".join(current_parts).strip())

        for ch_text in sec_chunks:
            if not ch_text:
                continue
            c_start = running_offset
            c_end = c_start + len(ch_text)
            running_offset = c_end + 2
            token_est = max(1, round(len(ch_text) / 4.0))
            drafts.append(
                ChunkDraft(
                    chunk_index=len(drafts),
                    content=ch_text,
                    page_number=sec.page_number,
                    section_heading=sec.section_heading,
                    char_start=c_start,
                    char_end=c_end,
                    token_estimate=token_est,
                )
            )

    return drafts
