"""API exposta ao frontend via window.pywebview.api.* e emissor thread-safe de eventos."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from muon.config import MODEL_DIMENSIONS, AppConfig, ConfigManager
from muon.embeddings.provider import EmbeddingProvider
from muon.graph.query_graph import QueryGraphService
from muon.ingestion.ignore import SearchIgnoreMatcher
from muon.ingestion.pipeline import IngestionPipeline
from muon.ingestion.watcher import FolderWatcherService, IndexerWorker
from muon.models import SearchPayload
from muon.os_integration.launcher import (
    detect_pdf_viewer,
    open_document_detached,
    reveal_in_file_manager_detached,
)
from muon.retrieval.search_engine import SearchEngine
from muon.storage.db import Database
from muon.storage.repositories import ChunkRepo, DocumentRepo, FolderRepo


def emit_event(window: Any, event_suffix: str, payload: dict[str, Any]) -> None:
    """Dispara CustomEvent thread-safe no frontend (namespaces muon:* e nexo:*)."""
    if window is None:
        return
    detail_json = json.dumps(payload, ensure_ascii=False)
    for prefix in ("muon", "nexo"):
        ev_name = json.dumps(f"{prefix}:{event_suffix}")
        js = f"window.dispatchEvent(new CustomEvent({ev_name}, {{ detail: {detail_json} }}));"
        try:
            window.evaluate_js(js)
        except Exception:
            pass


def _ok(data: Any = None) -> dict[str, Any]:
    return {"ok": True, "data": data}


def _err(message: str) -> dict[str, Any]:
    return {"ok": False, "error": message}


class MuonBridgeAPI:
    """Contrato completo da camada de aplicação exposto ao JavaScript."""

    def __init__(
        self,
        config_manager: ConfigManager,
        config: AppConfig,
        db: Database,
        embedder: EmbeddingProvider,
        ignore_matcher: SearchIgnoreMatcher,
        pipeline: IngestionPipeline,
        worker: IndexerWorker,
        watcher: FolderWatcherService,
        search_engine: SearchEngine,
        graph_service: QueryGraphService,
    ) -> None:
        self.config_manager = config_manager
        self.config = config
        self.db = db
        self.embedder = embedder
        self.ignore_matcher = ignore_matcher
        self.pipeline = pipeline
        self.worker = worker
        self.watcher = watcher
        self.search_engine = search_engine
        self.graph_service = graph_service

        self.folders_repo = FolderRepo(db)
        self.docs_repo = DocumentRepo(db)
        self.chunks_repo = ChunkRepo(db)

        self._window: Any = None
        self._is_maximized: bool = False

    def attach_window(self, window: Any) -> None:
        self._window = window

    def notify_progress(self, payload: dict[str, Any]) -> None:
        self.worker.current_file = str(payload.get("current_file", ""))
        self.worker.current_page = int(payload.get("current_page", 0))
        self.worker.total_pages = int(payload.get("total_pages", 0))
        emit_event(self._window, "index-progress", payload)

    def notify_complete(self, payload: dict[str, Any]) -> None:
        emit_event(self._window, "index-complete", payload)

    def notify_model_download(self, payload: dict[str, Any]) -> None:
        emit_event(self._window, "model-download", payload)

    def trigger_quick_search(self) -> None:
        if self._window is not None:
            try:
                self._window.restore()
                self._window.show()
            except Exception:
                pass
        emit_event(self._window, "open-quick-search", {})

    # ------------------------------------------------------------------
    # Métodos chamados pelo Frontend (window.pywebview.api.*)
    # ------------------------------------------------------------------

    def search(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            sp = SearchPayload(
                query=str(payload.get("query", "")),
                mode=str(payload.get("mode", self.config.default_search_mode)),
                min_similarity=float(
                    payload.get("min_similarity", self.config.default_min_similarity)
                ),
                extensions=payload.get("extensions"),
                folder_ids=payload.get("folder_ids"),
                sort_by=str(payload.get("sort_by", "relevance")),
                group_by_file=bool(payload.get("group_by_file", False)),
                limit=int(payload.get("limit", 30)),
            )
            resp = self.search_engine.search(sp)
            return _ok(resp.to_dict())
        except Exception as exc:
            return _err(str(exc))

    def get_chunk_context(self, chunk_id: int) -> dict[str, Any]:
        try:
            ctx = self.search_engine.get_chunk_context(int(chunk_id))
            if ctx is None:
                return _err("Chunk não encontrado no índice local.")
            return _ok(ctx)
        except Exception as exc:
            return _err(str(exc))

    def get_local_graph(self, doc_id: int, min_sim: float = 0.60) -> dict[str, Any]:
        try:
            g = self.graph_service.get_local_graph(int(doc_id), float(min_sim))
            return _ok(g.to_dict())
        except Exception as exc:
            return _err(str(exc))

    def get_query_graph(
        self,
        query: str,
        min_sim: float = 0.72,
        limit: int = 24,
        group_by_folder: bool = True,
    ) -> dict[str, Any]:
        try:
            g = self.graph_service.get_query_graph(
                str(query),
                min_sim=float(min_sim),
                limit=int(limit),
                group_by_folder=bool(group_by_folder),
            )
            return _ok(g.to_dict())
        except Exception as exc:
            return _err(str(exc))

    def get_global_graph(
        self,
        min_sim: float = 0.74,
        group_by_folder: bool = True,
        hide_orphans: bool = False,
    ) -> dict[str, Any]:
        try:
            g = self.graph_service.get_global_graph(
                min_sim=float(min_sim),
                group_by_folder=bool(group_by_folder),
                hide_orphans=bool(hide_orphans),
            )
            return _ok(g.to_dict())
        except Exception as exc:
            return _err(str(exc))

    def open_document(
        self, file_path: str, page_number: Optional[int] = None
    ) -> dict[str, Any]:
        try:
            pg = int(page_number) if page_number is not None else None
            cmd = open_document_detached(
                str(file_path),
                page_number=pg,
                preferred_viewer=self.config.preferred_pdf_viewer,
            )
            return _ok({"command": cmd})
        except Exception as exc:
            return _err(str(exc))

    def reveal_in_file_manager(self, file_path: str) -> dict[str, Any]:
        try:
            cmd = reveal_in_file_manager_detached(str(file_path))
            return _ok({"command": cmd})
        except Exception as exc:
            return _err(str(exc))

    def pick_folder_dialog(self) -> dict[str, Any]:
        try:
            if self._window is None:
                return _err("Janela nativa não inicializada.")
            import webview

            selected = self._window.create_file_dialog(webview.FOLDER_DIALOG)
            if not selected:
                return _ok({"path": None})
            chosen = selected[0] if isinstance(selected, (list, tuple)) else str(selected)
            return _ok({"path": chosen})
        except Exception as exc:
            return _err(str(exc))

    def add_watched_folder(self, path: str) -> dict[str, Any]:
        try:
            target = Path(path).expanduser().resolve()
            if not target.is_dir():
                return _err(f"Diretório inválido ou inexistente: {target}")
            folder = self.folders_repo.add_folder(str(target))
            self.watcher.sync_folders(self.folders_repo.list_folders())
            self.worker.enqueue_folder_scan(int(folder["id"]), force_reindex=False)
            return _ok(folder)
        except Exception as exc:
            return _err(str(exc))

    def toggle_watched_folder(self, folder_id: int, enabled: bool) -> dict[str, Any]:
        try:
            fid = int(folder_id)
            en = bool(enabled)
            self.folders_repo.toggle_folder(fid, en)
            self.watcher.sync_folders(self.folders_repo.list_folders())
            if en:
                self.worker.enqueue_folder_scan(fid, force_reindex=False)
            return _ok({"folder_id": fid, "enabled": en})
        except Exception as exc:
            return _err(str(exc))

    def remove_watched_folder(self, folder_id: int) -> dict[str, Any]:
        try:
            fid = int(folder_id)
            removed_docs = self.folders_repo.remove_folder(fid)
            self.watcher.sync_folders(self.folders_repo.list_folders())
            return _ok({"folder_id": fid, "removed_docs": removed_docs})
        except Exception as exc:
            return _err(str(exc))

    def control_indexer(self, action: str) -> dict[str, Any]:
        try:
            act = str(action).lower()
            if act == "pause":
                self.worker.pause()
            elif act == "resume":
                self.worker.resume()
            elif act == "reindex_all":
                if self.db.model_mismatch:
                    self.db.reset_for_new_model(
                        self.config.embedding_model, self.config.embedding_dim
                    )
                self.worker.resume()
                for folder in self.folders_repo.list_folders():
                    if int(folder["enabled"]) == 1:
                        self.worker.enqueue_folder_scan(
                            int(folder["id"]), force_reindex=True
                        )
            else:
                return _err(f"Ação desconhecida: {action}")
            return _ok({"status": self.worker.current_status, "paused": self.worker.is_paused})
        except Exception as exc:
            return _err(str(exc))

    def get_index_stats(self) -> dict[str, Any]:
        try:
            stats = self.chunks_repo.total_indexed_stats()
            folders = self.folders_repo.list_folders()
            ext_counts = self.docs_repo.count_by_extension()
            return _ok(
                {
                    "total_docs": stats["total_docs"],
                    "needs_ocr_docs": stats["needs_ocr_docs"],
                    "error_docs": stats["error_docs"],
                    "total_chunks": stats["total_chunks"],
                    "db_size_bytes": self.db.db_size_bytes(),
                    "db_path": self.db.db_path,
                    "model_name": self.config.embedding_model,
                    "model_dim": self.config.embedding_dim,
                    "model_loaded": self.embedder.is_loaded,
                    "model_mismatch": self.db.model_mismatch,
                    "watcher_active": self.watcher.is_running,
                    "indexer_status": self.worker.current_status,
                    "indexer_paused": self.worker.is_paused,
                    "current_file": self.worker.current_file,
                    "current_page": self.worker.current_page,
                    "total_pages": self.worker.total_pages,
                    "queue_remaining": self.worker.queue_size,
                    "ext_counts": ext_counts,
                    "pdf_viewer": detect_pdf_viewer(self.config.preferred_pdf_viewer),
                    "folders": folders,
                    "supported_models": [
                        {"id": m, "dim": d} for m, d in MODEL_DIMENSIONS.items()
                    ],
                }
            )
        except Exception as exc:
            return _err(str(exc))

    def get_searchignore(self) -> dict[str, Any]:
        try:
            text = self.config_manager.read_searchignore()
            return _ok({"text": text, "path": str(self.config_manager.paths.searchignore_path)})
        except Exception as exc:
            return _err(str(exc))

    def save_searchignore(self, text: str) -> dict[str, Any]:
        try:
            self.config_manager.write_searchignore(str(text))
            self.ignore_matcher.global_lines = SearchIgnoreMatcher._clean_lines(
                str(text).splitlines()
            )
            purged = self.pipeline.purge_newly_ignored_across_all_folders()
            return _ok({"purged_docs": purged})
        except Exception as exc:
            return _err(str(exc))

    def window_action(self, action: str) -> dict[str, Any]:
        try:
            if self._window is None:
                return _ok({"action": action, "headless": True})
            act = str(action).lower()
            if act == "minimize":
                self._window.minimize()
            elif act == "toggle_maximize":
                if self._is_maximized:
                    self._window.restore()
                    self._is_maximized = False
                else:
                    self._window.maximize()
                    self._is_maximized = True
            elif act == "close":
                self._window.destroy()
            else:
                return _err(f"Ação de janela inválida: {action}")
            return _ok({"action": act, "maximized": self._is_maximized})
        except Exception as exc:
            return _err(str(exc))
