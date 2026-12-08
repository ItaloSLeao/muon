"""Testes de integridade da camada SQLite (WAL, FTS5 triggers, vec0 e delete cascade)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from muon.models import ChunkDraft
from muon.storage.db import Database
from muon.storage.repositories import ChunkRepo, DocumentRepo, FolderRepo, GraphRepo


def test_sqlite_wal_fts5_and_vec0_cascade(tmp_path: Path) -> None:
    db_file = tmp_path / "test_muon.db"
    db = Database(db_file, embedding_model="intfloat/multilingual-e5-small", embedding_dim=4)
    conn = db.get_connection()

    mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert mode.lower() == "wal"
    fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
    assert fk == 1

    folders = FolderRepo(db)
    docs = DocumentRepo(db)
    chunks_repo = ChunkRepo(db)
    graphs = GraphRepo(db)

    folder = folders.add_folder(str(tmp_path))
    chunks = [
        ChunkDraft(chunk_index=0, content="Algoritmo de consenso distribuído tolerante a falhas", page_number=1),
        ChunkDraft(chunk_index=1, content="Replicação de máquina de estados com quórum majoritário", page_number=2),
    ]
    embs = np.array([[1.0, 0.0, 0.0, 0.0], [0.8, 0.6, 0.0, 0.0]], dtype=np.float32)
    centroid = np.array([0.9, 0.43589, 0.0, 0.0], dtype=np.float32)

    doc1_id = docs.save_indexed_document(
        folder_id=folder["id"],
        file_path=str(tmp_path / "raft.pdf"),
        file_name="raft.pdf",
        file_ext="pdf",
        file_hash="abc123",
        file_size=1024,
        mtime=100.0,
        page_count=2,
        chunks=chunks,
        embeddings=embs,
        centroid=centroid,
    )

    doc2_id = docs.save_indexed_document(
        folder_id=folder["id"],
        file_path=str(tmp_path / "cap.md"),
        file_name="cap.md",
        file_ext="md",
        file_hash="def456",
        file_size=512,
        mtime=105.0,
        page_count=None,
        chunks=[ChunkDraft(chunk_index=0, content="Teorema CAP e partições de rede", section_heading="CAP")],
        embeddings=np.array([[0.85, 0.52678, 0.0, 0.0]], dtype=np.float32),
        centroid=np.array([0.85, 0.52678, 0.0, 0.0], dtype=np.float32),
    )

    graphs.upsert_edges([(doc1_id, doc2_id, 0.91)])

    # Verifica busca insensível a acentos no FTS5 ("distribuido" acha "distribuído")
    fts_hits = conn.execute(
        "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH 'distribuido'"
    ).fetchall()
    assert len(fts_hits) == 1

    # Remove doc1 e garante zero órfãos em chunks, chunks_fts, chunks_vec, doc_vec e document_edges
    docs.delete_by_id(doc1_id)
    assert conn.execute("SELECT COUNT(*) FROM chunks WHERE document_id = ?", (doc1_id,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH 'distribuido'").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM chunks_vec").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM doc_vec WHERE document_id = ?", (doc1_id,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM document_edges").fetchone()[0] == 0

    # Remove pasta inteira e garante limpeza completa
    folders.remove_folder(folder["id"])
    assert chunks_repo.total_indexed_stats()["total_chunks"] == 0
    assert conn.execute("SELECT COUNT(*) FROM chunks_vec").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM doc_vec").fetchone()[0] == 0
    db.close()


def test_model_mismatch_detection_and_reset(tmp_path: Path) -> None:
    db_file = tmp_path / "mismatch.db"
    db1 = Database(db_file, embedding_model="intfloat/multilingual-e5-small", embedding_dim=384)
    assert not db1.model_mismatch
    db1.close()

    db2 = Database(db_file, embedding_model="BAAI/bge-m3", embedding_dim=1024)
    assert db2.model_mismatch is True
    db2.reset_for_new_model("BAAI/bge-m3", 1024)
    assert db2.model_mismatch is False
    assert db2.db_embedding_dim == 1024
    db2.close()
