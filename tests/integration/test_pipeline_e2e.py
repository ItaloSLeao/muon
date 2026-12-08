"""Teste de integração ponta a ponta: ingestão de 5 arquivos, busca híbrida, grafos, update e delete."""

from __future__ import annotations

import os
from pathlib import Path

import pymupdf

from muon.embeddings.provider import DeterministicHashProvider
from muon.graph.query_graph import QueryGraphService
from muon.ingestion.ignore import SearchIgnoreMatcher
from muon.ingestion.pipeline import IngestionPipeline
from muon.models import SearchPayload
from muon.retrieval.search_engine import SearchEngine
from muon.storage.db import Database
from muon.storage.repositories import FolderRepo


def _create_real_pdf(path: Path, pages_text: list[str]) -> None:
    doc = pymupdf.open()
    for txt in pages_text:
        page = doc.new_page()
        if txt:
            page.insert_textbox(pymupdf.Rect(50, 50, 540, 780), txt, fontsize=11)
    doc.save(str(path))
    doc.close()


def test_full_ingestion_search_graph_incremental_update_and_delete(tmp_path: Path) -> None:
    docs_dir = tmp_path / "biblioteca"
    docs_dir.mkdir()

    # 1. PDF técnico real com 3 páginas e cabeçalho repetido
    pdf_path = docs_dir / "Sistemas_Distribuidos_Tanenbaum.pdf"
    _create_real_pdf(
        pdf_path,
        [
            "Tanenbaum Sistemas Distribuidos\n\nCapitulo 1: Introducao a arquiteturas descentralizadas e escalabilidade horizontal em clusters Linux.",
            "Tanenbaum Sistemas Distribuidos\n\nCapitulo 8: O algoritmo Raft garante consenso distribuido e replicacao de log com quorum majoritario mesmo sob falhas de rede.",
            "Tanenbaum Sistemas Distribuidos\n\nCapitulo 9: Tolerancia a falhas bizantinas e sincronizacao de relogios logicos de Lamport em topologias assincronas.",
        ],
    )

    # 2. Markdown com hierarquia de títulos
    md_path = docs_dir / "Notas_Arquitetura_Microsservicos.md"
    md_path.write_text(
        """# Arquitetura de Microsserviços

## Teorema CAP

Quando ocorre partição de rede entre nós distribuídos, sistemas CP preservam consistência linearizável sacrificando disponibilidade em sub-redes isoladas.
""",
        encoding="utf-8",
    )

    # 3. TXT técnico
    txt_path = docs_dir / "log_experimento_etcd.txt"
    txt_path.write_text(
        "Relatório de cluster etcd: eleição de líder concluída em 140ms após falha de nó primário com replicação Raft.",
        encoding="utf-8",
    )

    # 4. PDF vazio simulando documento escaneado sem OCR (< 30 caracteres/página)
    scan_pdf_path = docs_dir / "Documento_Escaneado_Antigo.pdf"
    _create_real_pdf(scan_pdf_path, ["", ""])

    # 5. Arquivo ignorado pelo .searchignore
    fin_dir = docs_dir / "Financeiro"
    fin_dir.mkdir()
    ignored_path = fin_dir / "Imposto_Privado.txt"
    ignored_path.write_text("Dados financeiros confidenciais que nunca devem ser indexados.", encoding="utf-8")

    db = Database(tmp_path / "e2e.db", embedding_model="test/deterministic-hash", embedding_dim=128)
    embedder = DeterministicHashProvider(dim=128)
    matcher = SearchIgnoreMatcher(global_ignore_text="Financeiro/\n*.env\n")
    pipeline = IngestionPipeline(db=db, embedder=embedder, ignore_matcher=matcher)
    folders = FolderRepo(db)

    folder = folders.add_folder(str(docs_dir))
    summary1 = pipeline.scan_folder(int(folder["id"]))

    assert summary1["indexed"] == 3
    assert summary1["needs_ocr"] == 1
    assert summary1["errors"] == 0

    conn = db.get_connection()
    # Confirma que arquivo ignorado não entrou no banco e o scan entrou como needs_ocr
    assert conn.execute("SELECT COUNT(*) FROM documents WHERE file_name = 'Imposto_Privado.txt'").fetchone()[0] == 0
    ocr_status = conn.execute(
        "SELECT status FROM documents WHERE file_name = 'Documento_Escaneado_Antigo.pdf'"
    ).fetchone()["status"]
    assert ocr_status == "needs_ocr"

    # Re-scan imediato sem alterações deve pular os 4 arquivos (Nível 1: mtime + size)
    summary_skip = pipeline.scan_folder(int(folder["id"]))
    assert summary_skip["indexed"] == 0
    assert summary_skip["skipped"] == 4

    # Testa Busca Híbrida + Preview Contextual + Mapa de Grafos
    search_engine = SearchEngine(db=db, embedder=embedder)
    resp = search_engine.search(
        SearchPayload(query="algoritmo Raft consenso distribuido quorum", mode="hybrid", min_similarity=0.05)
    )
    assert resp.total_chunks >= 2
    top_hit = resp.results[0]
    assert top_hit.file_name == "Sistemas_Distribuidos_Tanenbaum.pdf"
    assert top_hit.page_number == 2

    ctx = search_engine.get_chunk_context(top_hit.chunk_id)
    assert ctx is not None
    assert ctx["prev_chunk"] is not None
    assert ctx["current_chunk"]["page_number"] == 2
    assert ctx["next_chunk"] is not None

    graph_service = QueryGraphService(db=db, search_engine=search_engine)
    q_graph = graph_service.get_query_graph("consenso Raft partição", min_sim=0.10)
    assert any(n.id == "query" for n in q_graph.nodes)
    assert len(q_graph.nodes) >= 3

    g_global = graph_service.get_global_graph(min_sim=0.10, group_by_folder=True)
    assert len(g_global.nodes) == 3

    # Edita 1 arquivo Markdown e garante reindexação incremental apenas dele
    md_path.write_text(
        "# Arquitetura Atualizada\n\nNovo parágrafo sobre replicação bizantina e protocolo Paxos.",
        encoding="utf-8",
    )
    os.utime(md_path, (md_path.stat().st_atime + 5, md_path.stat().st_mtime + 5))
    summary_edit = pipeline.scan_folder(int(folder["id"]))
    assert summary_edit["indexed"] == 1
    assert summary_edit["skipped"] == 3

    paxos_resp = search_engine.search(
        SearchPayload(query="protocolo Paxos bizantina", mode="exact", min_similarity=0.10)
    )
    assert len(paxos_resp.results) == 1
    assert paxos_resp.results[0].file_name == "Notas_Arquitetura_Microsservicos.md"

    # Deleta o PDF principal e verifica zero registros órfãos em todas as 5 estruturas
    deleted_doc_id = top_hit.document_id
    pdf_path.unlink()
    summary_del = pipeline.scan_folder(int(folder["id"]))
    assert summary_del["removed"] == 1

    remaining_chunk_ids = [
        r[0] for r in conn.execute("SELECT id FROM chunks").fetchall()
    ]
    vec_chunk_ids = [
        r[0] for r in conn.execute("SELECT chunk_id FROM chunks_vec").fetchall()
    ]
    assert sorted(remaining_chunk_ids) == sorted(vec_chunk_ids)
    assert conn.execute("SELECT COUNT(*) FROM chunks WHERE document_id = ?", (deleted_doc_id,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH 'Tanenbaum'").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM doc_vec WHERE document_id = ?", (deleted_doc_id,)).fetchone()[0] == 0
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM document_edges WHERE source_doc_id = ? OR target_doc_id = ?",
            (deleted_doc_id, deleted_doc_id),
        ).fetchone()[0]
        == 0
    )

    db.close()
