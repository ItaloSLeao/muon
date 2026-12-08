"""Gerenciador de conexões SQLite com WAL, sqlite-vec e serialização de escritas."""

from __future__ import annotations

import sqlite3
import struct
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence, Union

import numpy as np
import sqlite_vec

SCHEMA_VERSION = "1"
SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def pack_vector(vec: Union[np.ndarray, Sequence[float]]) -> bytes:
    """Empacota vetor float32 em bytes binários compatíveis com sqlite-vec (vec0)."""
    if isinstance(vec, np.ndarray):
        arr = np.asarray(vec, dtype=np.float32)
        return arr.tobytes()
    return struct.pack(f"{len(vec)}f", *vec)


def unpack_vector(blob: bytes) -> np.ndarray:
    """Desempacota blob float32 do sqlite-vec em numpy.ndarray."""
    return np.frombuffer(blob, dtype=np.float32).copy()


class Database:
    """Gerencia pool thread-local de leitura e lock global de escrita sobre SQLite WAL."""

    def __init__(
        self,
        db_path: Union[str, Path],
        embedding_model: str = "intfloat/multilingual-e5-small",
        embedding_dim: int = 384,
    ) -> None:
        self.db_path = str(db_path)
        self._is_memory = self.db_path == ":memory:" or self.db_path.startswith("file::memory:")
        self.configured_model = embedding_model
        self.configured_dim = int(embedding_dim)
        self.write_lock = threading.RLock()
        self._local = threading.local()
        self._shared_mem_conn: sqlite3.Connection | None = None
        self._all_conns: list[sqlite3.Connection] = []
        self.model_mismatch = False
        self.db_embedding_model = embedding_model
        self.db_embedding_dim = int(embedding_dim)

        self._initialize_schema()

    def _create_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)

        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        conn.execute("PRAGMA cache_size = -32000;")
        self._all_conns.append(conn)
        return conn

    def get_connection(self) -> sqlite3.Connection:
        if self._is_memory:
            if self._shared_mem_conn is None:
                self._shared_mem_conn = self._create_connection()
            return self._shared_mem_conn
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._create_connection()
            self._local.conn = conn
        return conn

    @contextmanager
    def write_transaction(self) -> Iterator[sqlite3.Connection]:
        with self.write_lock:
            conn = self.get_connection()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                yield conn
                conn.commit()
            except Exception:
                if conn.in_transaction:
                    conn.rollback()
                raise

    def _initialize_schema(self) -> None:
        raw_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        conn = self.get_connection()

        # Check if app_metadata already exists to preserve existing vec0 dimension
        existing_dim = self.configured_dim
        has_meta = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='app_metadata'"
        ).fetchone()
        if has_meta:
            row_dim = conn.execute(
                "SELECT value FROM app_metadata WHERE key = 'embedding_dim'"
            ).fetchone()
            if row_dim:
                existing_dim = int(row_dim["value"])

        ddl = raw_sql.replace("__EMBEDDING_DIM__", str(existing_dim))
        with self.write_lock:
            conn.executescript(ddl)
            # Re-enable foreign keys after executescript (SQLite resets transaction state)
            conn.execute("PRAGMA foreign_keys = ON;")

            meta_rows = {
                r["key"]: r["value"]
                for r in conn.execute("SELECT key, value FROM app_metadata").fetchall()
            }
            if "schema_version" not in meta_rows:
                conn.executemany(
                    "INSERT OR REPLACE INTO app_metadata(key, value) VALUES (?, ?)",
                    [
                        ("schema_version", SCHEMA_VERSION),
                        ("embedding_model", self.configured_model),
                        ("embedding_dim", str(self.configured_dim)),
                    ],
                )
                conn.commit()
                self.db_embedding_model = self.configured_model
                self.db_embedding_dim = self.configured_dim
                self.model_mismatch = False
            else:
                self.db_embedding_model = meta_rows.get("embedding_model", self.configured_model)
                self.db_embedding_dim = int(meta_rows.get("embedding_dim", self.configured_dim))
                self.model_mismatch = (
                    self.db_embedding_model != self.configured_model
                    or self.db_embedding_dim != self.configured_dim
                )

    def reset_for_new_model(self, new_model: str, new_dim: int) -> None:
        """Recria índices vetoriais e limpa documentos para reindexação com novo modelo."""
        with self.write_transaction() as conn:
            conn.execute("DROP TABLE IF EXISTS chunks_vec;")
            conn.execute("DROP TABLE IF EXISTS doc_vec;")
            conn.execute("DELETE FROM document_edges;")
            conn.execute("DELETE FROM documents;")
            conn.execute(
                f"""
                CREATE VIRTUAL TABLE chunks_vec USING vec0(
                    chunk_id INTEGER PRIMARY KEY,
                    embedding float[{int(new_dim)}] distance_metric=cosine,
                    file_ext TEXT,
                    folder_id INTEGER
                );
                """
            )
            conn.execute(
                f"""
                CREATE VIRTUAL TABLE doc_vec USING vec0(
                    document_id INTEGER PRIMARY KEY,
                    embedding float[{int(new_dim)}] distance_metric=cosine
                );
                """
            )
            conn.executemany(
                "INSERT OR REPLACE INTO app_metadata(key, value) VALUES (?, ?)",
                [
                    ("embedding_model", new_model),
                    ("embedding_dim", str(int(new_dim))),
                ],
            )
        self.configured_model = new_model
        self.configured_dim = int(new_dim)
        self.db_embedding_model = new_model
        self.db_embedding_dim = int(new_dim)
        self.model_mismatch = False

    def db_size_bytes(self) -> int:
        if self._is_memory:
            return 0
        total = 0
        base = Path(self.db_path)
        for suffix in ("", "-wal", "-shm"):
            p = Path(f"{base}{suffix}")
            if p.exists():
                total += p.stat().st_size
        return total

    def close(self) -> None:
        for conn in self._all_conns:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._all_conns.clear()
        self._shared_mem_conn = None
        if hasattr(self._local, "conn"):
            delattr(self._local, "conn")
