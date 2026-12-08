"""Repositórios encapsulados para documentos, pastas, chunks, vetores e arestas."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np

from muon.models import ChunkDraft
from muon.storage.db import Database, pack_vector


class FolderRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add_folder(self, path: str) -> dict[str, Any]:
        norm_path = str(Path(path).expanduser().resolve())
        with self.db.write_transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO watched_folders(path, enabled) VALUES (?, 1)",
                (norm_path,),
            )
            row = conn.execute(
                "SELECT * FROM watched_folders WHERE path = ?", (norm_path,)
            ).fetchone()
        return dict(row)

    def list_folders(self) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        rows = conn.execute(
            """
            SELECT
                wf.id,
                wf.path,
                wf.enabled,
                wf.created_at,
                wf.last_scan_at,
                COUNT(d.id) AS doc_count,
                COALESCE(SUM(d.chunk_count), 0) AS chunk_count,
                COALESCE(SUM(CASE WHEN d.status = 'needs_ocr' THEN 1 ELSE 0 END), 0) AS ocr_count
            FROM watched_folders wf
            LEFT JOIN documents d ON d.folder_id = wf.id
            GROUP BY wf.id
            ORDER BY wf.id ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]

    def get_folder(self, folder_id: int) -> Optional[dict[str, Any]]:
        row = (
            self.db.get_connection()
            .execute("SELECT * FROM watched_folders WHERE id = ?", (folder_id,))
            .fetchone()
        )
        return dict(row) if row else None

    def toggle_folder(self, folder_id: int, enabled: bool) -> None:
        with self.db.write_transaction() as conn:
            conn.execute(
                "UPDATE watched_folders SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, folder_id),
            )

    def touch_last_scan(self, folder_id: int) -> None:
        with self.db.write_transaction() as conn:
            conn.execute(
                "UPDATE watched_folders SET last_scan_at = datetime('now') WHERE id = ?",
                (folder_id,),
            )

    def remove_folder(self, folder_id: int) -> int:
        """Remove pasta e limpa explicitamente tabelas virtuais vec0 antes do CASCADE."""
        with self.db.write_transaction() as conn:
            doc_rows = conn.execute(
                "SELECT id FROM documents WHERE folder_id = ?", (folder_id,)
            ).fetchall()
            doc_ids = [r["id"] for r in doc_rows]
            DocumentRepo.delete_documents_in_tx(conn, doc_ids)
            conn.execute("DELETE FROM watched_folders WHERE id = ?", (folder_id,))
            return len(doc_ids)


class DocumentRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def delete_documents_in_tx(conn: sqlite3.Connection, doc_ids: Sequence[int]) -> None:
        """Remove vetores das tabelas virtuais vec0 e deleta documentos em transação atômica."""
        if not doc_ids:
            return
        placeholders = ",".join("?" for _ in doc_ids)
        chunk_rows = conn.execute(
            f"SELECT id FROM chunks WHERE document_id IN ({placeholders})",
            tuple(doc_ids),
        ).fetchall()
        chunk_ids = [r["id"] for r in chunk_rows]

        if chunk_ids:
            # Batch delete from chunks_vec in slices of 500 parameters
            for i in range(0, len(chunk_ids), 500):
                batch = chunk_ids[i : i + 500]
                ph = ",".join("?" for _ in batch)
                conn.execute(
                    f"DELETE FROM chunks_vec WHERE chunk_id IN ({ph})",
                    tuple(batch),
                )

        for i in range(0, len(doc_ids), 500):
            batch = doc_ids[i : i + 500]
            ph = ",".join("?" for _ in batch)
            conn.execute(f"DELETE FROM doc_vec WHERE document_id IN ({ph})", tuple(batch))
            conn.execute(f"DELETE FROM documents WHERE id IN ({ph})", tuple(batch))

    def get_by_path(self, file_path: str) -> Optional[dict[str, Any]]:
        row = (
            self.db.get_connection()
            .execute("SELECT * FROM documents WHERE file_path = ?", (file_path,))
            .fetchone()
        )
        return dict(row) if row else None

    def get_by_id(self, doc_id: int) -> Optional[dict[str, Any]]:
        row = (
            self.db.get_connection()
            .execute("SELECT * FROM documents WHERE id = ?", (doc_id,))
            .fetchone()
        )
        return dict(row) if row else None

    def list_by_folder(self, folder_id: int) -> list[dict[str, Any]]:
        rows = (
            self.db.get_connection()
            .execute("SELECT * FROM documents WHERE folder_id = ?", (folder_id,))
            .fetchall()
        )
        return [dict(r) for r in rows]

    def list_all_indexed(self, enabled_folders_only: bool = True) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        if enabled_folders_only:
            rows = conn.execute(
                """
                SELECT d.*, wf.path AS folder_path
                FROM documents d
                JOIN watched_folders wf ON wf.id = d.folder_id
                WHERE wf.enabled = 1 AND d.status = 'indexed'
                ORDER BY d.id ASC
                """
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT d.*, wf.path AS folder_path
                FROM documents d
                JOIN watched_folders wf ON wf.id = d.folder_id
                ORDER BY d.id ASC
                """
            ).fetchall()
        return [dict(r) for r in rows]

    def update_mtime(self, doc_id: int, mtime: float) -> None:
        with self.db.write_transaction() as conn:
            conn.execute(
                "UPDATE documents SET mtime = ? WHERE id = ?",
                (mtime, doc_id),
            )

    def delete_by_path(self, file_path: str) -> bool:
        with self.db.write_transaction() as conn:
            row = conn.execute(
                "SELECT id FROM documents WHERE file_path = ?", (file_path,)
            ).fetchone()
            if not row:
                return False
            self.delete_documents_in_tx(conn, [row["id"]])
            return True

    def delete_by_id(self, doc_id: int) -> None:
        with self.db.write_transaction() as conn:
            self.delete_documents_in_tx(conn, [doc_id])

    def upsert_non_indexed_document(
        self,
        *,
        folder_id: int,
        file_path: str,
        file_name: str,
        file_ext: str,
        file_hash: str,
        file_size: int,
        mtime: float,
        page_count: Optional[int],
        status: str,
        error_message: Optional[str] = None,
    ) -> int:
        """Grava documentos com status 'needs_ocr' ou 'error' limpando chunks anteriores."""
        with self.db.write_transaction() as conn:
            existing = conn.execute(
                "SELECT id FROM documents WHERE file_path = ?", (file_path,)
            ).fetchone()
            if existing:
                self.delete_documents_in_tx(conn, [existing["id"]])
            cur = conn.execute(
                """
                INSERT INTO documents(
                    folder_id, file_path, file_name, file_ext, file_hash,
                    file_size, mtime, page_count, chunk_count, status, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    folder_id,
                    file_path,
                    file_name,
                    file_ext,
                    file_hash,
                    file_size,
                    mtime,
                    page_count,
                    status,
                    error_message,
                ),
            )
            return int(cur.lastrowid)

    def save_indexed_document(
        self,
        *,
        folder_id: int,
        file_path: str,
        file_name: str,
        file_ext: str,
        file_hash: str,
        file_size: int,
        mtime: float,
        page_count: Optional[int],
        chunks: Sequence[ChunkDraft],
        embeddings: np.ndarray,
        centroid: Optional[np.ndarray],
    ) -> int:
        """Persiste documento, chunks, FTS5 triggers, vetores de chunks e centróide atomicamente."""
        with self.db.write_transaction() as conn:
            existing = conn.execute(
                "SELECT id FROM documents WHERE file_path = ?", (file_path,)
            ).fetchone()
            if existing:
                self.delete_documents_in_tx(conn, [existing["id"]])

            cur = conn.execute(
                """
                INSERT INTO documents(
                    folder_id, file_path, file_name, file_ext, file_hash,
                    file_size, mtime, page_count, chunk_count, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'indexed')
                """,
                (
                    folder_id,
                    file_path,
                    file_name,
                    file_ext,
                    file_hash,
                    file_size,
                    mtime,
                    page_count,
                    len(chunks),
                ),
            )
            doc_id = int(cur.lastrowid)

            vec_rows: list[tuple[int, bytes, str, int]] = []
            for idx, ch in enumerate(chunks):
                ch_cur = conn.execute(
                    """
                    INSERT INTO chunks(
                        document_id, chunk_index, page_number, section_heading,
                        content, char_start, char_end, token_estimate
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc_id,
                        ch.chunk_index,
                        ch.page_number,
                        ch.section_heading,
                        ch.content,
                        ch.char_start,
                        ch.char_end,
                        ch.token_estimate,
                    ),
                )
                chunk_id = int(ch_cur.lastrowid)
                vec_rows.append((chunk_id, pack_vector(embeddings[idx]), file_ext, folder_id))

            if vec_rows:
                conn.executemany(
                    "INSERT INTO chunks_vec(chunk_id, embedding, file_ext, folder_id) VALUES (?, ?, ?, ?)",
                    vec_rows,
                )

            if centroid is not None:
                conn.execute(
                    "INSERT INTO doc_vec(document_id, embedding) VALUES (?, ?)",
                    (doc_id, pack_vector(centroid)),
                )

            return doc_id

    def count_by_extension(self) -> dict[str, int]:
        rows = (
            self.db.get_connection()
            .execute(
                """
                SELECT d.file_ext, COUNT(*) AS cnt
                FROM documents d
                JOIN watched_folders wf ON wf.id = d.folder_id
                WHERE wf.enabled = 1 AND d.status = 'indexed'
                GROUP BY d.file_ext
                """
            )
            .fetchall()
        )
        counts = {"pdf": 0, "md": 0, "txt": 0}
        for r in rows:
            counts[r["file_ext"]] = int(r["cnt"])
        return counts


class ChunkRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get_chunk_with_document(self, chunk_id: int) -> Optional[dict[str, Any]]:
        row = (
            self.db.get_connection()
            .execute(
                """
                SELECT
                    c.*,
                    d.file_path,
                    d.file_name,
                    d.file_ext,
                    d.folder_id,
                    d.mtime,
                    d.page_count
                FROM chunks c
                JOIN documents d ON d.id = c.document_id
                WHERE c.id = ?
                """,
                (chunk_id,),
            )
            .fetchone()
        )
        return dict(row) if row else None

    def get_neighbor_chunks(self, document_id: int, chunk_index: int) -> list[dict[str, Any]]:
        rows = (
            self.db.get_connection()
            .execute(
                """
                SELECT id, chunk_index, content, page_number, section_heading
                FROM chunks
                WHERE document_id = ?
                  AND chunk_index BETWEEN ? - 1 AND ? + 1
                ORDER BY chunk_index ASC
                """,
                (document_id, chunk_index, chunk_index),
            )
            .fetchall()
        )
        return [dict(r) for r in rows]

    def get_first_chunk_for_docs(self, doc_ids: Sequence[int]) -> dict[int, dict[str, Any]]:
        if not doc_ids:
            return {}
        ph = ",".join("?" for _ in doc_ids)
        rows = (
            self.db.get_connection()
            .execute(
                f"""
                SELECT document_id, content, page_number, section_heading
                FROM chunks
                WHERE document_id IN ({ph}) AND chunk_index = 0
                """,
                tuple(doc_ids),
            )
            .fetchall()
        )
        return {int(r["document_id"]): dict(r) for r in rows}

    def total_indexed_stats(self) -> dict[str, int]:
        conn = self.db.get_connection()
        doc_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM documents WHERE status = 'indexed'"
        ).fetchone()
        ocr_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM documents WHERE status = 'needs_ocr'"
        ).fetchone()
        err_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM documents WHERE status = 'error'"
        ).fetchone()
        chunk_row = conn.execute("SELECT COUNT(*) AS cnt FROM chunks").fetchone()
        return {
            "total_docs": int(doc_row["cnt"]),
            "needs_ocr_docs": int(ocr_row["cnt"]),
            "error_docs": int(err_row["cnt"]),
            "total_chunks": int(chunk_row["cnt"]),
        }


class GraphRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    def knn_documents(self, centroid: np.ndarray, k: int = 13) -> list[tuple[int, float]]:
        conn = self.db.get_connection()
        rows = conn.execute(
            """
            SELECT document_id, distance
            FROM doc_vec
            WHERE embedding MATCH ? AND k = ?
            """,
            (pack_vector(centroid), k),
        ).fetchall()
        return [
            (int(r["document_id"]), max(0.0, 1.0 - float(r["distance"])))
            for r in rows
        ]

    def upsert_edges(self, edges: Sequence[tuple[int, int, float]]) -> None:
        if not edges:
            return
        normalized: list[tuple[int, int, float]] = []
        for a, b, sim in edges:
            if a == b:
                continue
            src, tgt = (a, b) if a < b else (b, a)
            normalized.append((src, tgt, float(sim)))
        if not normalized:
            return
        with self.db.write_transaction() as conn:
            conn.executemany(
                """
                INSERT INTO document_edges(source_doc_id, target_doc_id, similarity)
                VALUES (?, ?, ?)
                ON CONFLICT(source_doc_id, target_doc_id)
                DO UPDATE SET similarity = excluded.similarity
                """,
                normalized,
            )

    def get_local_neighbors(
        self, doc_id: int, min_similarity: float = 0.55, limit: int = 7
    ) -> list[dict[str, Any]]:
        rows = (
            self.db.get_connection()
            .execute(
                """
                SELECT
                    CASE WHEN e.source_doc_id = ? THEN e.target_doc_id ELSE e.source_doc_id END AS neighbor_id,
                    e.similarity
                FROM document_edges e
                JOIN documents d1 ON d1.id = e.source_doc_id
                JOIN documents d2 ON d2.id = e.target_doc_id
                JOIN watched_folders wf1 ON wf1.id = d1.folder_id
                JOIN watched_folders wf2 ON wf2.id = d2.folder_id
                WHERE (e.source_doc_id = ? OR e.target_doc_id = ?)
                  AND e.similarity >= ?
                  AND wf1.enabled = 1 AND wf2.enabled = 1
                ORDER BY e.similarity DESC
                LIMIT ?
                """,
                (doc_id, doc_id, doc_id, min_similarity, limit),
            )
            .fetchall()
        )
        return [dict(r) for r in rows]

    def get_edges_among_docs(
        self, doc_ids: Sequence[int], min_similarity: float
    ) -> list[dict[str, Any]]:
        if len(doc_ids) < 2:
            return []
        ph = ",".join("?" for _ in doc_ids)
        params = (*doc_ids, *doc_ids, min_similarity)
        rows = (
            self.db.get_connection()
            .execute(
                f"""
                SELECT source_doc_id, target_doc_id, similarity
                FROM document_edges
                WHERE source_doc_id IN ({ph})
                  AND target_doc_id IN ({ph})
                  AND similarity >= ?
                ORDER BY similarity DESC
                """,
                params,
            )
            .fetchall()
        )
        return [dict(r) for r in rows]

    def get_all_edges(self, min_similarity: float) -> list[dict[str, Any]]:
        rows = (
            self.db.get_connection()
            .execute(
                """
                SELECT e.source_doc_id, e.target_doc_id, e.similarity
                FROM document_edges e
                JOIN documents d1 ON d1.id = e.source_doc_id
                JOIN documents d2 ON d2.id = e.target_doc_id
                JOIN watched_folders wf1 ON wf1.id = d1.folder_id
                JOIN watched_folders wf2 ON wf2.id = d2.folder_id
                WHERE e.similarity >= ?
                  AND wf1.enabled = 1 AND wf2.enabled = 1
                ORDER BY e.similarity DESC
                """,
                (min_similarity,),
            )
            .fetchall()
        )
        return [dict(r) for r in rows]
