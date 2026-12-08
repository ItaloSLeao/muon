"""Motor de Busca Híbrida (sqlite-vec + FTS5 + Reciprocal Rank Fusion) e Preview Contextual."""

from __future__ import annotations

import time
from typing import Any, Optional, Sequence

import numpy as np

from muon.embeddings.provider import EmbeddingProvider
from muon.models import SearchPayload, SearchResponse, SearchResultItem
from muon.retrieval.fts_sanitizer import build_fts_query_pair
from muon.storage.db import Database, pack_vector
from muon.storage.repositories import ChunkRepo

RRF_K = 60
WEIGHT_VEC = 0.70
WEIGHT_FTS = 0.30
CANDIDATE_POOL_K = 60


def compute_rrf_scores(
    vec_ranked_ids: Sequence[int],
    fts_ranked_ids: Sequence[int],
    k: int = RRF_K,
    w_vec: float = WEIGHT_VEC,
    w_fts: float = WEIGHT_FTS,
) -> dict[int, float]:
    """Calcula pontuação Reciprocal Rank Fusion determinística para duas listas ranqueadas."""
    scores: dict[int, float] = {}
    for rank_idx, cid in enumerate(vec_ranked_ids, start=1):
        scores[cid] = scores.get(cid, 0.0) + w_vec * (1.0 / (k + rank_idx))
    for rank_idx, cid in enumerate(fts_ranked_ids, start=1):
        scores[cid] = scores.get(cid, 0.0) + w_fts * (1.0 / (k + rank_idx))
    return scores


class SearchEngine:
    """Executa buscas Semântica, Exata (BM25) e Híbrida (RRF) concorrentes sobre SQLite WAL."""

    def __init__(self, db: Database, embedder: EmbeddingProvider) -> None:
        self.db = db
        self.embedder = embedder
        self.chunks_repo = ChunkRepo(db)

    def _resolve_active_folder_ids(self, requested: Optional[list[int]]) -> list[int]:
        conn = self.db.get_connection()
        enabled_rows = conn.execute(
            "SELECT id FROM watched_folders WHERE enabled = 1"
        ).fetchall()
        enabled_ids = [int(r["id"]) for r in enabled_rows]
        if requested is not None:
            req_set = {int(fid) for fid in requested}
            return [fid for fid in enabled_ids if fid in req_set]
        return enabled_ids

    def _vector_search(
        self,
        query_vec: np.ndarray,
        folder_ids: list[int],
        extensions: Optional[list[str]],
        k: int = CANDIDATE_POOL_K,
    ) -> dict[int, float]:
        """Retorna {chunk_id: cosine_similarity} ordenado por maior similaridade."""
        if not folder_ids:
            return {}
        conn = self.db.get_connection()
        clauses = ["embedding MATCH ?", "k = ?"]
        params: list[Any] = [pack_vector(query_vec), k]

        f_ph = ",".join("?" for _ in folder_ids)
        clauses.append(f"folder_id IN ({f_ph})")
        params.extend(folder_ids)

        if extensions:
            norm_exts = [e.lower().lstrip(".") for e in extensions]
            e_ph = ",".join("?" for _ in norm_exts)
            clauses.append(f"file_ext IN ({e_ph})")
            params.extend(norm_exts)

        sql = f"""
            SELECT chunk_id, distance
            FROM chunks_vec
            WHERE {' AND '.join(clauses)}
        """
        rows = conn.execute(sql, tuple(params)).fetchall()
        results: dict[int, float] = {}
        for r in rows:
            dist = float(r["distance"])
            sim = max(0.0, min(1.0, 1.0 - dist))
            results[int(r["chunk_id"])] = sim
        return results

    def _lexical_search(
        self,
        query_text: str,
        folder_ids: list[int],
        extensions: Optional[list[str]],
        limit: int = CANDIDATE_POOL_K,
    ) -> dict[int, float]:
        """Executa MATCH no FTS5 ordenando por bm25(chunks_fts, 1.0, 2.0) com fallback AND -> OR."""
        if not folder_ids:
            return {}
        strict_q, broad_q = build_fts_query_pair(query_text)
        if not strict_q:
            return {}

        conn = self.db.get_connection()

        def run_fts(fts_expr: str) -> list[tuple[int, float]]:
            clauses = ["chunks_fts MATCH ?"]
            params: list[Any] = [fts_expr]

            f_ph = ",".join("?" for _ in folder_ids)
            clauses.append(f"d.folder_id IN ({f_ph})")
            params.extend(folder_ids)

            if extensions:
                norm_exts = [e.lower().lstrip(".") for e in extensions]
                e_ph = ",".join("?" for _ in norm_exts)
                clauses.append(f"d.file_ext IN ({e_ph})")
                params.extend(norm_exts)

            params.append(limit)
            sql = f"""
                SELECT
                    chunks_fts.rowid AS chunk_id,
                    bm25(chunks_fts, 1.0, 2.0) AS bm25_raw
                FROM chunks_fts
                JOIN chunks c ON c.id = chunks_fts.rowid
                JOIN documents d ON d.id = c.document_id
                WHERE {' AND '.join(clauses)}
                ORDER BY bm25_raw ASC
                LIMIT ?
            """
            rows = conn.execute(sql, tuple(params)).fetchall()
            # bm25() no SQLite FTS5 retorna valores negativos (mais negativo = melhor match)
            return [(int(r["chunk_id"]), -float(r["bm25_raw"])) for r in rows]

        hits = run_fts(strict_q)
        if len(hits) < 5 and broad_q != strict_q:
            seen = {cid for cid, _ in hits}
            for cid, score in run_fts(broad_q):
                if cid not in seen:
                    hits.append((cid, score * 0.85))
                    seen.add(cid)
                    if len(hits) >= limit:
                        break

        return dict(hits)

    def _compute_similarities_for_ids(
        self, query_vec: np.ndarray, chunk_ids: Sequence[int]
    ) -> dict[int, float]:
        """Calcula similaridade real de cosseno para chunks vindos apenas do FTS5."""
        if not chunk_ids:
            return {}
        conn = self.db.get_connection()
        ph = ",".join("?" for _ in chunk_ids)
        rows = conn.execute(
            f"""
            SELECT chunk_id, vec_distance_cosine(embedding, ?) AS dist
            FROM chunks_vec
            WHERE chunk_id IN ({ph})
            """,
            (pack_vector(query_vec), *chunk_ids),
        ).fetchall()
        return {
            int(r["chunk_id"]): max(0.0, min(1.0, 1.0 - float(r["dist"])))
            for r in rows
            if r["dist"] is not None
        }

    def search(self, payload: SearchPayload) -> SearchResponse:
        t0 = time.perf_counter()
        q = (payload.query or "").strip()
        if not q or self.db.model_mismatch:
            return SearchResponse(
                elapsed_ms=0.0,
                total_chunks=0,
                total_docs=0,
                below_threshold_candidates=0,
                max_candidate_similarity=0.0,
                results=[],
            )

        mode = (payload.mode or "hybrid").lower()
        min_sim = float(payload.min_similarity)
        folder_ids = self._resolve_active_folder_ids(payload.folder_ids)
        if not folder_ids:
            return SearchResponse(
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                total_chunks=0,
                total_docs=0,
                below_threshold_candidates=0,
                max_candidate_similarity=0.0,
                results=[],
            )

        if payload.extensions is not None and len(payload.extensions) == 0:
            return SearchResponse(
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                total_chunks=0,
                total_docs=0,
                below_threshold_candidates=0,
                max_candidate_similarity=0.0,
                results=[],
            )

        vec_hits: dict[int, float] = {}
        fts_hits: dict[int, float] = {}
        query_vec: Optional[np.ndarray] = None

        if mode in ("semantic", "hybrid"):
            query_vec = self.embedder.embed_query(q)
            vec_hits = self._vector_search(
                query_vec, folder_ids, payload.extensions, k=CANDIDATE_POOL_K
            )

        if mode in ("exact", "hybrid"):
            fts_hits = self._lexical_search(
                q, folder_ids, payload.extensions, limit=CANDIDATE_POOL_K
            )

        if mode == "semantic":
            ranked_ids = sorted(vec_hits.keys(), key=lambda cid: (-vec_hits[cid], cid))
            rrf_map = {
                cid: 1.0 / (RRF_K + idx) for idx, cid in enumerate(ranked_ids, start=1)
            }
        elif mode == "exact":
            ranked_ids = list(fts_hits.keys())
            max_bm25 = max(fts_hits.values(), default=1.0) or 1.0
            rrf_map = {
                cid: 1.0 / (RRF_K + idx) for idx, cid in enumerate(ranked_ids, start=1)
            }
            # No modo Exato puro, converte score BM25 relativo para escala [0.65..0.99] sem carregar ONNX
            for cid, raw_s in fts_hits.items():
                vec_hits[cid] = min(0.99, 0.65 + 0.34 * (raw_s / max_bm25))
        else:
            # Hybrid RRF
            vec_order = sorted(vec_hits.keys(), key=lambda cid: (-vec_hits[cid], cid))
            fts_order = list(fts_hits.keys())
            rrf_map = compute_rrf_scores(vec_order, fts_order)

            # Preenche similaridade semântica real para hits exclusivos do FTS5
            missing_vec_ids = [cid for cid in fts_order if cid not in vec_hits]
            if missing_vec_ids and query_vec is not None:
                vec_hits.update(self._compute_similarities_for_ids(query_vec, missing_vec_ids))

            ranked_ids = sorted(
                rrf_map.keys(),
                key=lambda cid: (-rrf_map[cid], -vec_hits.get(cid, 0.0), cid),
            )

        if not ranked_ids:
            return SearchResponse(
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                total_chunks=0,
                total_docs=0,
                below_threshold_candidates=0,
                max_candidate_similarity=0.0,
                results=[],
            )

        # Carrega metadados dos candidatos em uma única query
        conn = self.db.get_connection()
        ph = ",".join("?" for _ in ranked_ids)
        rows = conn.execute(
            f"""
            SELECT
                c.id AS chunk_id,
                c.document_id,
                c.chunk_index,
                c.page_number,
                c.section_heading,
                c.content,
                d.file_path,
                d.file_name,
                d.file_ext,
                d.folder_id,
                d.mtime
            FROM chunks c
            JOIN documents d ON d.id = c.document_id
            WHERE c.id IN ({ph}) AND d.status = 'indexed'
            """,
            tuple(ranked_ids),
        ).fetchall()
        row_by_id = {int(r["chunk_id"]): r for r in rows}

        passed_items: list[SearchResultItem] = []
        below_threshold_count = 0
        max_candidate_sim = 0.0

        for cid in ranked_ids:
            row = row_by_id.get(cid)
            if row is None:
                continue
            sim = float(vec_hits.get(cid, 0.0))
            if sim > max_candidate_sim:
                max_candidate_sim = sim
            is_lex = cid in fts_hits

            if mode != "exact" and sim < min_sim:
                if sim >= 0.55 or is_lex:
                    below_threshold_count += 1
                continue

            passed_items.append(
                SearchResultItem(
                    chunk_id=cid,
                    document_id=int(row["document_id"]),
                    chunk_index=int(row["chunk_index"]),
                    file_path=str(row["file_path"]),
                    file_name=str(row["file_name"]),
                    file_ext=str(row["file_ext"]),
                    folder_id=int(row["folder_id"]),
                    mtime=float(row["mtime"]),
                    page_number=int(row["page_number"]) if row["page_number"] is not None else None,
                    section_heading=row["section_heading"],
                    content=str(row["content"]),
                    similarity=round(sim, 4),
                    rrf_score=round(float(rrf_map.get(cid, 0.0)), 6),
                    lexical_match=is_lex,
                )
            )

        if payload.sort_by == "recent":
            passed_items.sort(key=lambda it: (-it.mtime, -it.rrf_score))

        total_matching_chunks = len(passed_items)
        unique_docs = {it.document_id for it in passed_items}

        if payload.group_by_file and passed_items:
            grouped: list[SearchResultItem] = []
            by_doc: dict[int, SearchResultItem] = {}
            for item in passed_items:
                lead = by_doc.get(item.document_id)
                if lead is None:
                    by_doc[item.document_id] = item
                    grouped.append(item)
                else:
                    lead.extra_matches_count += 1
                    lead.extra_matches.append(
                        {
                            "chunk_id": item.chunk_id,
                            "chunk_index": item.chunk_index,
                            "page_number": item.page_number,
                            "section_heading": item.section_heading,
                            "similarity": item.similarity,
                            "snippet": item.content[:180],
                        }
                    )
            final_items = grouped[: payload.limit]
        else:
            final_items = passed_items[: payload.limit]

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return SearchResponse(
            elapsed_ms=elapsed_ms,
            total_chunks=total_matching_chunks,
            total_docs=len(unique_docs),
            below_threshold_candidates=below_threshold_count,
            max_candidate_similarity=max_candidate_sim,
            results=final_items,
        )

    def get_chunk_context(self, chunk_id: int) -> Optional[dict[str, Any]]:
        """Retorna chunk anterior, chunk atual e chunk seguinte diretamente do SQLite."""
        target = self.chunks_repo.get_chunk_with_document(chunk_id)
        if target is None:
            return None

        doc_id = int(target["document_id"])
        c_idx = int(target["chunk_index"])
        neighbors = self.chunks_repo.get_neighbor_chunks(doc_id, c_idx)

        prev_chunk: Optional[dict[str, Any]] = None
        curr_chunk: Optional[dict[str, Any]] = None
        next_chunk: Optional[dict[str, Any]] = None

        for nb in neighbors:
            idx = int(nb["chunk_index"])
            if idx == c_idx - 1:
                prev_chunk = nb
            elif idx == c_idx:
                curr_chunk = nb
            elif idx == c_idx + 1:
                next_chunk = nb

        return {
            "document_id": doc_id,
            "file_path": target["file_path"],
            "file_name": target["file_name"],
            "file_ext": target["file_ext"],
            "page_number": target["page_number"],
            "page_count": target["page_count"],
            "section_heading": target["section_heading"],
            "prev_chunk": prev_chunk,
            "current_chunk": curr_chunk,
            "next_chunk": next_chunk,
        }
