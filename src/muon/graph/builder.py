"""Cálculo de centróides L2 e construção incremental de arestas Top-K no SQLite."""

from __future__ import annotations

import numpy as np

from muon.embeddings.provider import compute_document_centroid
from muon.storage.db import Database
from muon.storage.repositories import GraphRepo

MIN_STORED_EDGE_SIMILARITY = 0.55
TOP_K_NEIGHBORS = 12


class GraphBuilder:
    """Atualiza incrementalmente as arestas semânticas document_edges a cada ingestão."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.graph_repo = GraphRepo(db)

    @staticmethod
    def calculate_centroid(chunk_embeddings: np.ndarray) -> np.ndarray | None:
        return compute_document_centroid(chunk_embeddings)

    def update_edges_for_document(self, doc_id: int, centroid: np.ndarray | None) -> int:
        """Consulta Top-12 vizinhos em doc_vec e grava arestas com similaridade >= 0.55."""
        if centroid is None:
            return 0
        # k = TOP_K_NEIGHBORS + 1 pois o próprio documento recém-inserido retorna distância 0
        neighbors = self.graph_repo.knn_documents(centroid, k=TOP_K_NEIGHBORS + 1)
        edges_to_upsert: list[tuple[int, int, float]] = []
        for other_id, sim in neighbors:
            if other_id == doc_id:
                continue
            if sim >= MIN_STORED_EDGE_SIMILARITY:
                edges_to_upsert.append((doc_id, other_id, sim))
        self.graph_repo.upsert_edges(edges_to_upsert)
        return len(edges_to_upsert)
