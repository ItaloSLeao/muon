"""Testes unitários da fusão determinística Reciprocal Rank Fusion (RRF)."""

from __future__ import annotations

from muon.retrieval.search_engine import compute_rrf_scores


def test_rrf_boosts_consensus_hits_and_prioritizes_semantic_weight() -> None:
    # Chunk 10 aparece em 2º no vetorial e 1º no lexical -> deve vencer ambos os isolados
    vec_ranked = [20, 10, 30]
    fts_ranked = [10, 40, 30]

    scores = compute_rrf_scores(vec_ranked, fts_ranked, k=60, w_vec=0.70, w_fts=0.30)
    ordered = sorted(scores.keys(), key=lambda cid: (-scores[cid], cid))

    assert ordered[0] == 10
    # Chunk 20 (1º apenas no vetorial, peso 0.70) deve superar Chunk 40 (2º apenas no lexical, peso 0.30)
    assert scores[20] > scores[40]
    # Chunk 30 aparece em ambos (3º e 3º), superando Chunk 20 (1º apenas no vetorial)
    assert scores[30] > scores[20]
