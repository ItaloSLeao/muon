"""Interface abstrata de embeddings e utilitários de normalização L2."""

from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from typing import Sequence

import numpy as np


def l2_normalize(vectors: np.ndarray) -> np.ndarray:
    """Garante norma unitária (||v||_2 = 1) em float32 para distância de cosseno exata."""
    arr = np.asarray(vectors, dtype=np.float32)
    if arr.ndim == 1:
        norm = float(np.linalg.norm(arr))
        return arr / norm if norm > 1e-12 else arr
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms > 1e-12, norms, 1.0)
    return (arr / norms).astype(np.float32)


def compute_document_centroid(chunk_embeddings: np.ndarray) -> np.ndarray | None:
    """Calcula o centróide médio de N chunks e re-normaliza em L2."""
    if chunk_embeddings.size == 0:
        return None
    mean_vec = np.mean(np.asarray(chunk_embeddings, dtype=np.float32), axis=0)
    return l2_normalize(mean_vec)


class EmbeddingProvider(ABC):
    """Contrato abstrato para motores de embedding locais."""

    @property
    @abstractmethod
    def model_name(self) -> str: ...

    @property
    @abstractmethod
    def dimension(self) -> int: ...

    @property
    @abstractmethod
    def is_loaded(self) -> bool: ...

    @abstractmethod
    def embed_passages(self, texts: Sequence[str], batch_size: int = 24) -> np.ndarray: ...

    @abstractmethod
    def embed_query(self, query: str) -> np.ndarray: ...

    @abstractmethod
    def unload(self) -> None: ...


class DeterministicHashProvider(EmbeddingProvider):
    """Provedor leve determinístico baseado em n-gramas (ideal para testes unitários offline)."""

    def __init__(self, dim: int = 64, name: str = "test/deterministic-hash") -> None:
        self._dim = dim
        self._name = name
        self._loaded = True

    @property
    def model_name(self) -> str:
        return self._name

    @property
    def dimension(self) -> int:
        return self._dim

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def _encode_one(self, text: str) -> np.ndarray:
        vec = np.zeros(self._dim, dtype=np.float32)
        tokens = re.findall(r"\w+", text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec
        for tok in tokens:
            # Token + character 3-grams for morphological similarity in tests
            grams = [tok] + [tok[i : i + 3] for i in range(max(0, len(tok) - 2))]
            for g in grams:
                digest = hashlib.blake2b(g.encode("utf-8"), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "little") % self._dim
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[idx] += sign
        return l2_normalize(vec)

    def embed_passages(self, texts: Sequence[str], batch_size: int = 24) -> np.ndarray:
        self._loaded = True
        if not texts:
            return np.zeros((0, self._dim), dtype=np.float32)
        mat = np.vstack([self._encode_one(t) for t in texts])
        return l2_normalize(mat)

    def embed_query(self, query: str) -> np.ndarray:
        self._loaded = True
        return self._encode_one(query)

    def unload(self) -> None:
        self._loaded = False
