"""Testes unitários do chunker estrutural e parser hierárquico de Markdown."""

from __future__ import annotations

import re
from pathlib import Path

from muon.ingestion.chunker import chunk_document, format_chunk_for_embedding
from muon.ingestion.parsers.md_parser import parse_markdown
from muon.models import ParsedDocument, ParsedSection


def test_chunker_contiguous_indices_and_never_splits_words() -> None:
    words = [
        f"palavra{i}_consenso_distribuido_replicacao." if i % 9 == 0 else f"termo{i}_tolerancia"
        for i in range(1, 280)
    ]
    vocab = set(w.rstrip(".") for w in words)
    long_text = " ".join(words)

    doc = ParsedDocument(
        file_path="/tmp/teste.txt",
        file_name="teste.txt",
        file_ext="txt",
        sections=[ParsedSection(text=long_text, page_number=1, section_heading="Pág. 1")],
    )

    chunks = chunk_document(doc, target_chars=420, overlap_chars=80)
    assert len(chunks) >= 5

    # chunk_index deve ser estritamente contíguo (0, 1, 2...)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))

    # Garante que nenhuma palavra foi cortada ao meio no início ou fim de cada chunk
    for ch in chunks:
        extracted_words = [w.rstrip(".") for w in ch.content.split() if w.strip()]
        for ew in extracted_words:
            assert ew in vocab, f"Palavra cortada detectada no chunk {ch.chunk_index}: {ew}"


def test_markdown_hierarchy_and_fenced_code_preservation(tmp_path: Path) -> None:
    md_content = """---
title: Arquitetura Distribuída
tags: [raft, consenso]
---

# Sistemas Distribuídos

Introdução geral sobre nós falhos.

## Consenso

### Algoritmo Raft

Explicação detalhada sobre eleição de líder:

```python
# Este comentário não é um heading Markdown!
def elect_leader(nodes):
    return len(nodes) // 2 + 1
```

Texto final após o bloco de código.
"""
    md_path = tmp_path / "notas.md"
    md_path.write_text(md_content, encoding="utf-8")

    parsed = parse_markdown(md_path)
    assert parsed.metadata.get("title") == "Arquitetura Distribuída"

    chunks = chunk_document(parsed, target_chars=900, overlap_chars=120)
    assert len(chunks) == 2
    assert chunks[0].section_heading == "Arquitetura Distribuída > Sistemas Distribuídos"
    assert (
        chunks[1].section_heading
        == "Arquitetura Distribuída > Sistemas Distribuídos > Consenso > Algoritmo Raft"
    )
    assert "```python" in chunks[1].content
    assert "def elect_leader(nodes):" in chunks[1].content

    emb_input = format_chunk_for_embedding("notas.md", chunks[1].section_heading, chunks[1].content)
    assert emb_input.startswith("Arquivo: notas.md | Seção: Arquitetura Distribuída >")
