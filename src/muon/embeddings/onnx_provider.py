"""Provedor FastEmbed / ONNX Runtime CPU com prefixos E5, lazy-load e auto-unload de RAM."""

from __future__ import annotations

import gc
import os
import threading
from pathlib import Path
from typing import Callable, Optional, Sequence

import numpy as np
from fastembed import TextEmbedding
from fastembed.common.model_description import ModelSource, PoolingType

from muon.config import MODEL_DIMENSIONS
from muon.embeddings.provider import EmbeddingProvider, l2_normalize

_CUSTOM_MODELS_REGISTERED = False
_REGISTER_LOCK = threading.Lock()


def ensure_custom_models_registered() -> None:
    """Registra variantes ONNX int8 leves (multilingual-e5-small/base e bge-m3) no FastEmbed."""
    global _CUSTOM_MODELS_REGISTERED
    with _REGISTER_LOCK:
        if _CUSTOM_MODELS_REGISTERED:
            return
        existing = {m["model"] for m in TextEmbedding.list_supported_models()}

        custom_specs = [
            (
                "intfloat/multilingual-e5-small",
                "Xenova/multilingual-e5-small",
                384,
                "onnx/model_quantized.onnx",
                0.12,
            ),
            (
                "intfloat/multilingual-e5-base",
                "Xenova/multilingual-e5-base",
                768,
                "onnx/model_quantized.onnx",
                0.28,
            ),
            (
                "BAAI/bge-m3",
                "Xenova/bge-m3",
                1024,
                "onnx/model_quantized.onnx",
                0.58,
            ),
        ]
        for model_id, hf_repo, dim, onnx_file, size_gb in custom_specs:
            if model_id not in existing:
                TextEmbedding.add_custom_model(
                    model=model_id,
                    pooling=PoolingType.MEAN,
                    normalization=True,
                    sources=ModelSource(hf=hf_repo),
                    dim=dim,
                    model_file=onnx_file,
                    size_in_gb=size_gb,
                )
        _CUSTOM_MODELS_REGISTERED = True


class OnnxEmbeddingProvider(EmbeddingProvider):
    """Executa inferência ONNX int8 em CPU com boot instantâneo e descarga por inatividade."""

    def __init__(
        self,
        model_name: str = "intfloat/multilingual-e5-small",
        cache_dir: Optional[Path] = None,
        idle_unload_seconds: int = 600,
        threads: Optional[int] = None,
        on_model_status: Optional[Callable[[dict], None]] = None,
    ) -> None:
        ensure_custom_models_registered()
        self._model_name = model_name
        self._dim = MODEL_DIMENSIONS.get(model_name, 384)
        self._cache_dir = str(cache_dir) if cache_dir else None
        self._idle_unload_seconds = idle_unload_seconds
        self._threads = threads or max(1, min(8, (os.cpu_count() or 4)))
        self._on_model_status = on_model_status

        self._model: Optional[TextEmbedding] = None
        self._lock = threading.RLock()
        self._idle_timer: Optional[threading.Timer] = None
        self._uses_e5_prefix = "e5" in model_name.lower()

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimension(self) -> int:
        return self._dim

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def _reset_idle_timer(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None
        if self._idle_unload_seconds > 0:
            timer = threading.Timer(self._idle_unload_seconds, self.unload)
            timer.daemon = True
            timer.start()
            self._idle_timer = timer

    def _ensure_loaded(self) -> TextEmbedding:
        with self._lock:
            if self._model is None:
                if self._on_model_status:
                    self._on_model_status(
                        {"progress_pct": 10, "model_name": self._model_name, "status": "loading"}
                    )
                self._model = TextEmbedding(
                    model_name=self._model_name,
                    cache_dir=self._cache_dir,
                    threads=self._threads,
                )
                if self._on_model_status:
                    self._on_model_status(
                        {"progress_pct": 100, "model_name": self._model_name, "status": "ready"}
                    )
            self._reset_idle_timer()
            return self._model

    def _format_passage(self, text: str) -> str:
        if self._uses_e5_prefix and not text.startswith("passage: "):
            return f"passage: {text}"
        return text

    def _format_query(self, query: str) -> str:
        if self._uses_e5_prefix and not query.startswith("query: "):
            return f"query: {query}"
        return query

    def embed_passages(self, texts: Sequence[str], batch_size: int = 24) -> np.ndarray:
        if not texts:
            return np.zeros((0, self._dim), dtype=np.float32)
        formatted = [self._format_passage(t) for t in texts]
        with self._lock:
            model = self._ensure_loaded()
            vecs = list(model.embed(formatted, batch_size=batch_size))
            self._reset_idle_timer()
        arr = np.asarray(vecs, dtype=np.float32)
        return l2_normalize(arr)

    def embed_query(self, query: str) -> np.ndarray:
        formatted = self._format_query(query.strip())
        with self._lock:
            model = self._ensure_loaded()
            vec = next(iter(model.embed([formatted], batch_size=1)))
            self._reset_idle_timer()
        return l2_normalize(np.asarray(vec, dtype=np.float32))

    def unload(self) -> None:
        """Libera sessão ONNX da memória RAM em segundo plano."""
        with self._lock:
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None
            if self._model is not None:
                del self._model
                self._model = None
                gc.collect()
