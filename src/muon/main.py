"""Entrypoint principal do Muòn: GUI nativa pywebview, IPC de instância única e CLI."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Optional

from muon.bridge.api import MuonBridgeAPI
from muon.config import ConfigManager, resolve_xdg_paths
from muon.embeddings.onnx_provider import OnnxEmbeddingProvider
from muon.graph.query_graph import QueryGraphService
from muon.ingestion.ignore import SearchIgnoreMatcher
from muon.ingestion.pipeline import IngestionPipeline
from muon.ingestion.watcher import FolderWatcherService, IndexerWorker
from muon.models import SearchPayload
from muon.os_integration.ipc import SingleInstanceIPCServer, send_ipc_command
from muon.retrieval.search_engine import SearchEngine
from muon.storage.db import Database


def _resolve_ui_url(quick_search: bool = False) -> str:
    dev_url = os.environ.get("MUON_DEV_SERVER")
    suffix = "?quick_search=1" if quick_search else ""
    if dev_url:
        return f"{dev_url.rstrip('/')}/{suffix}"

    project_root = Path(__file__).resolve().parents[2]
    dist_index = project_root / "ui" / "dist" / "index.html"
    if dist_index.is_file():
        return f"{dist_index.as_uri()}{suffix}"

    raise FileNotFoundError(
        f"Interface compilada não encontrada em {dist_index}. Execute 'make build-ui' antes de iniciar."
    )


def build_runtime_services(base_xdg_override: Optional[Path] = None) -> MuonBridgeAPI:
    paths = resolve_xdg_paths("muon", base_override=base_xdg_override)
    cfg_mgr = ConfigManager(paths)
    cfg = cfg_mgr.load()

    db = Database(
        db_path=paths.db_path,
        embedding_model=cfg.embedding_model,
        embedding_dim=cfg.embedding_dim,
    )

    api_holder: list[MuonBridgeAPI] = []

    embedder = OnnxEmbeddingProvider(
        model_name=cfg.embedding_model,
        cache_dir=paths.models_cache_dir,
        idle_unload_seconds=cfg.idle_unload_seconds,
        on_model_status=lambda p: api_holder[0].notify_model_download(p) if api_holder else None,
    )

    ignore_matcher = SearchIgnoreMatcher(
        global_ignore_text=cfg_mgr.read_searchignore(),
        supported_extensions=cfg.supported_extensions,
        max_file_size_mb=cfg.max_file_size_mb,
    )

    pipeline = IngestionPipeline(
        db=db,
        embedder=embedder,
        ignore_matcher=ignore_matcher,
        progress_callback=lambda p: api_holder[0].notify_progress(p) if api_holder else None,
    )

    worker = IndexerWorker(
        pipeline=pipeline,
        on_complete=lambda p: api_holder[0].notify_complete(p) if api_holder else None,
    )
    watcher = FolderWatcherService(worker=worker)
    search_engine = SearchEngine(db=db, embedder=embedder)
    graph_service = QueryGraphService(db=db, search_engine=search_engine)

    api = MuonBridgeAPI(
        config_manager=cfg_mgr,
        config=cfg,
        db=db,
        embedder=embedder,
        ignore_matcher=ignore_matcher,
        pipeline=pipeline,
        worker=worker,
        watcher=watcher,
        search_engine=search_engine,
        graph_service=graph_service,
    )
    api_holder.append(api)
    return api


def _run_cli_index(folder_arg: str) -> int:
    target = Path(folder_arg).expanduser().resolve()
    if not target.is_dir():
        print(f"Erro: diretório não encontrado: {target}", file=sys.stderr)
        return 1

    api = build_runtime_services()
    try:
        folder = api.folders_repo.add_folder(str(target))
        print(f"Indexando {target} no SQLite ({api.db.db_path})...")
        summary = api.pipeline.scan_folder(int(folder["id"]), force_reindex=False)
        stats = api.chunks_repo.total_indexed_stats()
        print(
            f"Concluído: {summary['indexed']} indexados, {summary['skipped']} inalterados, "
            f"{summary['needs_ocr']} precisam de OCR | Base: {stats['total_docs']} docs, "
            f"{stats['total_chunks']} chunks."
        )
        return 0
    finally:
        api.embedder.unload()
        api.db.close()


def _run_cli_search(query: str, mode: str, min_sim: float) -> int:
    api = build_runtime_services()
    try:
        resp = api.search_engine.search(
            SearchPayload(query=query, mode=mode, min_similarity=min_sim, limit=10)
        )
        print(
            f"{resp.total_chunks} trechos em {resp.total_docs} arquivos · {resp.elapsed_ms:.1f}ms (local)"
        )
        for idx, item in enumerate(resp.results, start=1):
            loc = f"Pág. {item.page_number}" if item.page_number else (item.section_heading or "Geral")
            print(f"[{idx}] {int(item.similarity * 100)}% | {item.file_name} ({loc})")
            print(f"    {item.content[:180].replace(chr(10), ' ')}...")
        return 0
    finally:
        api.embedder.unload()
        api.db.close()


def _run_desktop_app(quick_search: bool = False) -> int:
    paths = resolve_xdg_paths("muon")
    cmd_name = "SHOW_QUICK_SEARCH" if quick_search else "SHOW_MAIN"
    if send_ipc_command(paths.socket_path, cmd_name):
        return 0

    import webview

    api = build_runtime_services()
    url = _resolve_ui_url(quick_search=quick_search)

    window = webview.create_window(
        title="Muòn",
        url=url,
        js_api=api,
        width=1440,
        height=900,
        min_size=(1024, 680),
        frameless=True,
        easy_drag=False,
        background_color="#0F1115",
    )
    api.attach_window(window)

    def handle_ipc(cmd: str) -> None:
        if cmd == "SHOW_QUICK_SEARCH":
            api.trigger_quick_search()
        elif cmd == "SHOW_MAIN":
            try:
                window.restore()
                window.show()
            except Exception:
                pass

    ipc_server = SingleInstanceIPCServer(paths.socket_path, on_command=handle_ipc)

    def on_started() -> None:
        ipc_server.start()
        api.worker.start()
        folders = api.folders_repo.list_folders()
        api.watcher.sync_folders(folders)
        for f in folders:
            if int(f["enabled"]) == 1:
                api.worker.enqueue_folder_scan(int(f["id"]), force_reindex=False)

    try:
        webview.start(on_started, gui="gtk")
    finally:
        ipc_server.stop()
        api.watcher.stop()
        api.worker.stop()
        api.embedder.unload()
        api.db.close()

    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="muon",
        description="Muòn — Motor de busca semântica e mapa de grafos 100% local para Linux.",
    )
    parser.add_argument(
        "--quick-search",
        action="store_true",
        help="Aciona o modal Quick Search flutuante via Unix Socket (Alt+Espaço).",
    )
    sub = parser.add_subparsers(dest="subcommand")

    p_idx = sub.add_parser("index", help="Indexa uma pasta local via CLI.")
    p_idx.add_argument("folder", help="Caminho da pasta a indexar.")

    p_search = sub.add_parser("search", help="Executa uma busca híbrida/semântica via CLI.")
    p_search.add_argument("query", help="Pergunta ou parágrafo para busca.")
    p_search.add_argument(
        "--mode", choices=["hybrid", "semantic", "exact"], default="hybrid"
    )
    p_search.add_argument("--min-sim", type=float, default=0.65)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.subcommand == "index":
        return _run_cli_index(args.folder)
    if args.subcommand == "search":
        return _run_cli_search(args.query, args.mode, args.min_sim)
    return _run_desktop_app(quick_search=bool(args.quick_search))


if __name__ == "__main__":
    raise SystemExit(main())
