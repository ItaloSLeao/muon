"""Script de avaliação de qualidade semântica: mede Recall@5, MRR e latência p95 em CPU."""

from __future__ import annotations

import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

import pymupdf

from muon.config import resolve_xdg_paths
from muon.embeddings.onnx_provider import OnnxEmbeddingProvider
from muon.ingestion.ignore import SearchIgnoreMatcher
from muon.ingestion.pipeline import IngestionPipeline
from muon.models import SearchPayload
from muon.retrieval.search_engine import SearchEngine
from muon.storage.db import Database
from muon.storage.repositories import FolderRepo

DATASET_PATH = Path(__file__).with_name("dataset.json")


def _materialize_corpus(corpus_defs: list[dict], target_dir: Path) -> None:
    for item in corpus_defs:
        fpath = target_dir / item["file_name"]
        if item["type"] == "pdf":
            doc = pymupdf.open()
            for p_txt in item["pages"]:
                page = doc.new_page()
                page.insert_textbox(pymupdf.Rect(50, 50, 540, 780), p_txt, fontsize=11)
            doc.save(str(fpath))
            doc.close()
        else:
            fpath.write_text(item["content"], encoding="utf-8")


def run_evaluation() -> int:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    xdg = resolve_xdg_paths("muon")

    print("=================================================================")
    print(" Muòn Semantic Retrieval Benchmark (intfloat/multilingual-e5-small)")
    print("=================================================================")

    with tempfile.TemporaryDirectory(prefix="muon-eval-") as tmp:
        tmp_root = Path(tmp)
        corpus_dir = tmp_root / "corpus"
        corpus_dir.mkdir()
        _materialize_corpus(dataset["corpus"], corpus_dir)

        db = Database(
            tmp_root / "eval.db",
            embedding_model="intfloat/multilingual-e5-small",
            embedding_dim=384,
        )
        embedder = OnnxEmbeddingProvider(
            model_name="intfloat/multilingual-e5-small",
            cache_dir=xdg.models_cache_dir,
            idle_unload_seconds=0,
        )
        matcher = SearchIgnoreMatcher()
        pipeline = IngestionPipeline(db=db, embedder=embedder, ignore_matcher=matcher)
        folders = FolderRepo(db)

        t_idx0 = time.perf_counter()
        folder = folders.add_folder(str(corpus_dir))
        summary = pipeline.scan_folder(int(folder["id"]))
        idx_ms = (time.perf_counter() - t_idx0) * 1000.0
        print(
            f"Corpus indexado: {summary['indexed']} arquivos em {idx_ms:.0f}ms "
            f"(cache ONNX: {xdg.models_cache_dir})"
        )

        engine = SearchEngine(db=db, embedder=embedder)
        # Warm-up de 1 query para estabilizar sessão ONNX
        engine.search(SearchPayload(query="aquecimento", mode="hybrid", min_similarity=0.1))

        queries = dataset["queries"]
        hits_at_5 = 0
        reciprocal_ranks: list[float] = []
        latencies_ms: list[float] = []
        misses: list[str] = []

        for q_entry in queries:
            q_text = q_entry["query"]
            exp_file = q_entry["expected_file"]
            exp_page = q_entry.get("expected_page")

            t0 = time.perf_counter()
            resp = engine.search(
                SearchPayload(
                    query=q_text,
                    mode="hybrid",
                    min_similarity=0.50,
                    limit=10,
                )
            )
            dt_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(dt_ms)

            found_rank: int | None = None
            for rank_idx, r in enumerate(resp.results, start=1):
                file_ok = r.file_name == exp_file
                page_ok = exp_page is None or r.page_number == exp_page
                if file_ok and page_ok:
                    found_rank = rank_idx
                    break

            if found_rank is not None and found_rank <= 5:
                hits_at_5 += 1
            else:
                top_got = (
                    f"{resp.results[0].file_name} (p.{resp.results[0].page_number})"
                    if resp.results
                    else "vazio"
                )
                misses.append(f"  - '{q_text}' -> esperado {exp_file} p.{exp_page}, top1={top_got}")

            reciprocal_ranks.append(1.0 / found_rank if found_rank is not None else 0.0)

        recall_at_5 = (hits_at_5 / len(queries)) * 100.0
        mrr = statistics.mean(reciprocal_ranks)
        sorted_lat = sorted(latencies_ms)
        p95_idx = min(len(sorted_lat) - 1, int(round(0.95 * (len(sorted_lat) - 1))))
        p95_ms = sorted_lat[p95_idx]
        p50_ms = statistics.median(sorted_lat)

        print("-----------------------------------------------------------------")
        print(f"Consultas avaliadas : {len(queries)}")
        print(f"Recall@5            : {recall_at_5:.1f}%   (meta >= 85.0%)")
        print(f"MRR                 : {mrr:.3f}    (meta >= 0.700)")
        print(f"Latência p50 (CPU)  : {p50_ms:.1f} ms")
        print(f"Latência p95 (CPU)  : {p95_ms:.1f} ms  (meta < 100.0 ms)")
        print("-----------------------------------------------------------------")

        if misses:
            print("Consultas fora do Top 5:")
            for m in misses[:5]:
                print(m)

        embedder.unload()
        db.close()

        if recall_at_5 < 85.0 or mrr < 0.70 or p95_ms >= 100.0:
            print("FALHA: Métricas abaixo da meta mínima.", file=sys.stderr)
            return 1

        print("SUCESSO: Todas as metas de qualidade semântica e latência foram superadas!")
        return 0


if __name__ == "__main__":
    raise SystemExit(run_evaluation())
