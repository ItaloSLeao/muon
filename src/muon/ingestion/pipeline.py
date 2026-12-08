"""Pipeline de ingestão incremental: hash SHA-256 (2 níveis) -> parse -> chunk -> embed -> SQLite."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from muon.embeddings.provider import EmbeddingProvider
from muon.graph.builder import GraphBuilder
from muon.ingestion.chunker import chunk_document, format_chunk_for_embedding
from muon.ingestion.ignore import SearchIgnoreMatcher
from muon.ingestion.parsers.md_parser import parse_markdown
from muon.ingestion.parsers.pdf_parser import parse_pdf
from muon.ingestion.parsers.txt_parser import parse_txt
from muon.models import ParsedDocument
from muon.storage.db import Database
from muon.storage.repositories import ChunkRepo, DocumentRepo, FolderRepo

HASH_BLOCK_SIZE = 65536  # 64 KB


def compute_sha256_streaming(file_path: Path) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        while chunk := f.read(HASH_BLOCK_SIZE):
            h.update(chunk)
    return h.hexdigest()


@dataclass(slots=True)
class IngestFileOutcome:
    file_path: str
    action: str  # 'skipped' | 'touched' | 'indexed' | 'needs_ocr' | 'ignored' | 'error'
    document_id: Optional[int] = None
    chunk_count: int = 0
    error: Optional[str] = None


class IngestionPipeline:
    """Orquestra indexação incremental de diretórios e arquivos individuais."""

    def __init__(
        self,
        db: Database,
        embedder: EmbeddingProvider,
        ignore_matcher: SearchIgnoreMatcher,
        progress_callback: Optional[Callable[[dict], None]] = None,
        batch_size: int = 24,
    ) -> None:
        self.db = db
        self.embedder = embedder
        self.ignore_matcher = ignore_matcher
        self.progress_callback = progress_callback
        self.batch_size = batch_size

        self.folders = FolderRepo(db)
        self.docs = DocumentRepo(db)
        self.chunks_repo = ChunkRepo(db)
        self.graph_builder = GraphBuilder(db)
        self._last_emit_ts = 0.0

    def _emit_progress(
        self,
        *,
        current_file: str,
        current_page: int = 0,
        total_pages: int = 0,
        queue_remaining: int = 0,
        status: str = "indexing",
        force: bool = False,
    ) -> None:
        if not self.progress_callback:
            return
        now = time.monotonic()
        if not force and (now - self._last_emit_ts) < 0.22:
            return
        self._last_emit_ts = now
        self.progress_callback(
            {
                "current_file": current_file,
                "current_page": current_page,
                "total_pages": total_pages,
                "queue_remaining": queue_remaining,
                "status": status,
            }
        )

    def _parse_by_extension(
        self, file_path: Path, ext: str, queue_remaining: int = 0
    ) -> ParsedDocument:
        if ext == "pdf":
            return parse_pdf(
                file_path,
                progress_cb=lambda cur, tot: self._emit_progress(
                    current_file=file_path.name,
                    current_page=cur,
                    total_pages=tot,
                    queue_remaining=queue_remaining,
                    status="indexing",
                ),
            )
        if ext == "md":
            return parse_markdown(file_path)
        return parse_txt(file_path)

    def ingest_file(
        self,
        file_path: Path,
        folder_id: int,
        root_folder: Optional[Path] = None,
        queue_remaining: int = 0,
        force_reindex: bool = False,
    ) -> IngestFileOutcome:
        resolved = file_path.resolve()
        str_path = str(resolved)

        if not resolved.is_file():
            self.docs.delete_by_path(str_path)
            return IngestFileOutcome(file_path=str_path, action="ignored")

        if self.ignore_matcher.is_ignored(resolved, root_folder):
            self.docs.delete_by_path(str_path)
            return IngestFileOutcome(file_path=str_path, action="ignored")

        try:
            stat = resolved.stat()
        except OSError as exc:
            return IngestFileOutcome(file_path=str_path, action="error", error=str(exc))

        mtime = float(stat.st_mtime)
        file_size = int(stat.st_size)
        ext = resolved.suffix.lower().lstrip(".")

        existing = None if force_reindex else self.docs.get_by_path(str_path)
        # Nível 1: (mtime, file_size) idênticos -> custo zero de leitura
        if (
            existing is not None
            and abs(float(existing["mtime"]) - mtime) < 1e-6
            and int(existing["file_size"]) == file_size
        ):
            return IngestFileOutcome(
                file_path=str_path,
                action="skipped",
                document_id=int(existing["id"]),
                chunk_count=int(existing["chunk_count"]),
            )

        # Nível 2: SHA-256 em streaming de 64 KB
        try:
            file_hash = compute_sha256_streaming(resolved)
        except OSError as exc:
            return IngestFileOutcome(file_path=str_path, action="error", error=str(exc))

        if existing is not None and existing["file_hash"] == file_hash:
            self.docs.update_mtime(int(existing["id"]), mtime)
            return IngestFileOutcome(
                file_path=str_path,
                action="touched",
                document_id=int(existing["id"]),
                chunk_count=int(existing["chunk_count"]),
            )

        self._emit_progress(
            current_file=resolved.name,
            current_page=0,
            total_pages=0,
            queue_remaining=queue_remaining,
            status="indexing",
            force=True,
        )

        try:
            parsed = self._parse_by_extension(resolved, ext, queue_remaining=queue_remaining)
        except Exception as exc:
            doc_id = self.docs.upsert_non_indexed_document(
                folder_id=folder_id,
                file_path=str_path,
                file_name=resolved.name,
                file_ext=ext,
                file_hash=file_hash,
                file_size=file_size,
                mtime=mtime,
                page_count=None,
                status="error",
                error_message=str(exc),
            )
            return IngestFileOutcome(
                file_path=str_path, action="error", document_id=doc_id, error=str(exc)
            )

        if parsed.needs_ocr:
            doc_id = self.docs.upsert_non_indexed_document(
                folder_id=folder_id,
                file_path=str_path,
                file_name=resolved.name,
                file_ext=ext,
                file_hash=file_hash,
                file_size=file_size,
                mtime=mtime,
                page_count=parsed.page_count,
                status="needs_ocr",
                error_message="PDF escaneado detectado (< 30 caracteres/página)",
            )
            return IngestFileOutcome(
                file_path=str_path, action="needs_ocr", document_id=doc_id, chunk_count=0
            )

        chunks = chunk_document(parsed)
        if not chunks:
            doc_id = self.docs.save_indexed_document(
                folder_id=folder_id,
                file_path=str_path,
                file_name=resolved.name,
                file_ext=ext,
                file_hash=file_hash,
                file_size=file_size,
                mtime=mtime,
                page_count=parsed.page_count,
                chunks=[],
                embeddings=np.zeros((0, self.embedder.dimension), dtype=np.float32),
                centroid=None,
            )
            return IngestFileOutcome(
                file_path=str_path, action="indexed", document_id=doc_id, chunk_count=0
            )

        contextual_texts = [
            format_chunk_for_embedding(resolved.name, ch.section_heading, ch.content)
            for ch in chunks
        ]
        embeddings = self.embedder.embed_passages(contextual_texts, batch_size=self.batch_size)
        centroid = self.graph_builder.calculate_centroid(embeddings)

        doc_id = self.docs.save_indexed_document(
            folder_id=folder_id,
            file_path=str_path,
            file_name=resolved.name,
            file_ext=ext,
            file_hash=file_hash,
            file_size=file_size,
            mtime=mtime,
            page_count=parsed.page_count,
            chunks=chunks,
            embeddings=embeddings,
            centroid=centroid,
        )
        self.graph_builder.update_edges_for_document(doc_id, centroid)

        return IngestFileOutcome(
            file_path=str_path,
            action="indexed",
            document_id=doc_id,
            chunk_count=len(chunks),
        )

    def scan_folder(
        self, folder_id: int, force_reindex: bool = False
    ) -> dict[str, int]:
        """Sincroniza pasta completa: remove arquivos órfãos/ignorados e indexa novos/alterados."""
        folder = self.folders.get_folder(folder_id)
        if not folder:
            return {"indexed": 0, "skipped": 0, "removed": 0, "needs_ocr": 0, "errors": 0}

        root = Path(folder["path"]).resolve()
        valid_files = self.ignore_matcher.iter_valid_files(root)
        valid_set = {str(p.resolve()) for p in valid_files}

        # Remove do banco arquivos deletados do disco ou recém-adicionados ao .searchignore
        removed = 0
        for existing_doc in self.docs.list_by_folder(folder_id):
            if existing_doc["file_path"] not in valid_set:
                self.docs.delete_by_id(int(existing_doc["id"]))
                removed += 1

        counts = {"indexed": 0, "skipped": 0, "removed": removed, "needs_ocr": 0, "errors": 0}
        total_files = len(valid_files)
        for idx, fpath in enumerate(valid_files):
            remaining = max(0, total_files - idx - 1)
            outcome = self.ingest_file(
                fpath,
                folder_id=folder_id,
                root_folder=root,
                queue_remaining=remaining,
                force_reindex=force_reindex,
            )
            if outcome.action == "indexed":
                counts["indexed"] += 1
            elif outcome.action in ("skipped", "touched"):
                counts["skipped"] += 1
            elif outcome.action == "needs_ocr":
                counts["needs_ocr"] += 1
            elif outcome.action == "error":
                counts["errors"] += 1

        self.folders.touch_last_scan(folder_id)
        return counts

    def purge_newly_ignored_across_all_folders(self) -> int:
        """Varre documentos existentes e remove os que passaram a casar com .searchignore."""
        self.ignore_matcher.invalidate_cache()
        purged = 0
        for folder in self.folders.list_folders():
            root = Path(folder["path"]).resolve()
            for doc in self.docs.list_by_folder(int(folder["id"])):
                p = Path(doc["file_path"])
                if not p.exists() or self.ignore_matcher.is_ignored(p, root):
                    self.docs.delete_by_id(int(doc["id"]))
                    purged += 1
        return purged
