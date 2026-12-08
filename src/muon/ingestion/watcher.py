"""Worker de indexação em background (PriorityQueue) e File Watcher (watchdog + debounce)."""

from __future__ import annotations

import itertools
import os
import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from muon.ingestion.pipeline import IngestionPipeline


@dataclass(order=True)
class IndexJob:
    priority: int
    seq: int
    action: str = field(compare=False)  # 'file_upsert' | 'file_delete' | 'scan_folder' | 'stop'
    folder_id: int = field(default=0, compare=False)
    file_path: str = field(default="", compare=False)
    root_folder: str = field(default="", compare=False)
    force_reindex: bool = field(default=False, compare=False)


class IndexerWorker:
    """Consome fila de indexação em thread dedicada sem bloquear a Main Thread GTK."""

    def __init__(
        self,
        pipeline: IngestionPipeline,
        on_complete: Optional[Callable[[dict], None]] = None,
    ) -> None:
        self.pipeline = pipeline
        self.on_complete = on_complete
        self._queue: queue.PriorityQueue[IndexJob] = queue.PriorityQueue()
        self._counter = itertools.count()
        self._pause_event = threading.Event()
        self._pause_event.set()  # Inicia despausado
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.current_status: str = "idle"
        self.current_file: str = ""
        self.current_page: int = 0
        self.total_pages: int = 0

    @property
    def is_paused(self) -> bool:
        return not self._pause_event.is_set()

    @property
    def queue_size(self) -> int:
        return self._queue.qsize()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="MuonIndexerWorker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._pause_event.set()
        self._queue.put(IndexJob(priority=0, seq=next(self._counter), action="stop"))
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def pause(self) -> None:
        self._pause_event.clear()
        self.current_status = "paused"

    def resume(self) -> None:
        self._pause_event.set()
        if self.current_status == "paused":
            self.current_status = "idle"

    def enqueue_folder_scan(self, folder_id: int, force_reindex: bool = False) -> None:
        self._queue.put(
            IndexJob(
                priority=20,
                seq=next(self._counter),
                action="scan_folder",
                folder_id=folder_id,
                force_reindex=force_reindex,
            )
        )

    def enqueue_file_upsert(self, folder_id: int, file_path: str, root_folder: str) -> None:
        self._queue.put(
            IndexJob(
                priority=10,
                seq=next(self._counter),
                action="file_upsert",
                folder_id=folder_id,
                file_path=file_path,
                root_folder=root_folder,
            )
        )

    def enqueue_file_delete(self, file_path: str) -> None:
        self._queue.put(
            IndexJob(
                priority=5,
                seq=next(self._counter),
                action="file_delete",
                file_path=file_path,
            )
        )

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            self._pause_event.wait()
            try:
                job = self._queue.get(timeout=0.4)
            except queue.Empty:
                continue

            if job.action == "stop":
                self._queue.task_done()
                break

            try:
                self.current_status = "indexing"
                if job.action == "file_delete":
                    self.pipeline.docs.delete_by_path(job.file_path)
                elif job.action == "file_upsert":
                    self.current_file = Path(job.file_path).name
                    self.pipeline.ingest_file(
                        Path(job.file_path),
                        folder_id=job.folder_id,
                        root_folder=Path(job.root_folder) if job.root_folder else None,
                        queue_remaining=self._queue.qsize(),
                        force_reindex=job.force_reindex,
                    )
                elif job.action == "scan_folder":
                    self.pipeline.scan_folder(job.folder_id, force_reindex=job.force_reindex)
            finally:
                self._queue.task_done()
                if self._queue.empty():
                    self.current_status = "paused" if self.is_paused else "idle"
                    self.current_file = ""
                    self.current_page = 0
                    self.total_pages = 0
                    if self.on_complete:
                        stats = self.pipeline.chunks_repo.total_indexed_stats()
                        self.on_complete(
                            {
                                "total_docs": stats["total_docs"],
                                "total_chunks": stats["total_chunks"],
                                "db_size_bytes": self.pipeline.db.db_size_bytes(),
                            }
                        )


class _DebouncedEventHandler(FileSystemEventHandler):
    def __init__(
        self,
        folder_id: int,
        root_folder: Path,
        worker: IndexerWorker,
        debounce_seconds: float = 1.6,
    ) -> None:
        super().__init__()
        self.folder_id = folder_id
        self.root_folder = root_folder
        self.worker = worker
        self.debounce_seconds = debounce_seconds
        self._timers: dict[str, threading.Timer] = {}
        self._lock = threading.Lock()

    def _schedule(self, path_str: str, is_delete: bool) -> None:
        with self._lock:
            existing = self._timers.pop(path_str, None)
            if existing:
                existing.cancel()
            timer = threading.Timer(
                self.debounce_seconds,
                self._fire,
                args=(path_str, is_delete),
            )
            timer.daemon = True
            self._timers[path_str] = timer
            timer.start()

    def _fire(self, path_str: str, is_delete: bool) -> None:
        with self._lock:
            self._timers.pop(path_str, None)
        if is_delete or not Path(path_str).exists():
            self.worker.enqueue_file_delete(path_str)
        else:
            self.worker.enqueue_file_upsert(
                self.folder_id, path_str, str(self.root_folder)
            )

    def cancel_all(self) -> None:
        with self._lock:
            for t in self._timers.values():
                t.cancel()
            self._timers.clear()

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(str(Path(os.fsdecode(event.src_path)).resolve()), is_delete=False)

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(str(Path(os.fsdecode(event.src_path)).resolve()), is_delete=False)

    def on_deleted(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(str(Path(os.fsdecode(event.src_path)).resolve()), is_delete=True)

    def on_moved(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(str(Path(os.fsdecode(event.src_path)).resolve()), is_delete=True)
            dest = getattr(event, "dest_path", None)
            if dest:
                self._schedule(str(Path(os.fsdecode(dest)).resolve()), is_delete=False)


class FolderWatcherService:
    """Gerencia observadores inotify (watchdog) sobre todas as pastas ativas."""

    def __init__(self, worker: IndexerWorker, debounce_seconds: float = 1.6) -> None:
        self.worker = worker
        self.debounce_seconds = debounce_seconds
        self._observer: Optional[Observer] = None
        self._watches: dict[int, tuple[object, _DebouncedEventHandler]] = {}
        self._lock = threading.Lock()

    @property
    def is_running(self) -> bool:
        return bool(self._observer and self._observer.is_alive())

    def start(self) -> None:
        with self._lock:
            if self._observer is None or not self._observer.is_alive():
                self._observer = Observer()
                self._observer.daemon = True
                self._observer.start()

    def stop(self) -> None:
        with self._lock:
            for _, handler in self._watches.values():
                handler.cancel_all()
            self._watches.clear()
            if self._observer is not None:
                self._observer.stop()
                self._observer.join(timeout=2.0)
                self._observer = None

    def sync_folders(self, folders: list[dict]) -> None:
        """Sincroniza watches ativos conforme lista retornada por FolderRepo.list_folders()."""
        self.start()
        with self._lock:
            assert self._observer is not None
            desired_ids = {
                int(f["id"])
                for f in folders
                if int(f.get("enabled", 1)) == 1 and Path(f["path"]).is_dir()
            }
            # Remove watches desativados ou deletados
            for fid in list(self._watches.keys()):
                if fid not in desired_ids:
                    watch, handler = self._watches.pop(fid)
                    handler.cancel_all()
                    try:
                        self._observer.unschedule(watch)
                    except Exception:
                        pass

            # Adiciona novos watches
            for f in folders:
                fid = int(f["id"])
                if fid in desired_ids and fid not in self._watches:
                    root = Path(f["path"]).resolve()
                    handler = _DebouncedEventHandler(
                        folder_id=fid,
                        root_folder=root,
                        worker=self.worker,
                        debounce_seconds=self.debounce_seconds,
                    )
                    try:
                        watch = self._observer.schedule(handler, str(root), recursive=True)
                        self._watches[fid] = (watch, handler)
                    except OSError:
                        pass
