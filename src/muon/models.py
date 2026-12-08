"""Modelos de domínio serializáveis para ingestão, busca híbrida e grafos semânticos."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass(slots=True)
class ParsedSection:
    text: str
    page_number: Optional[int] = None
    section_heading: Optional[str] = None


@dataclass(slots=True)
class ParsedDocument:
    file_path: str
    file_name: str
    file_ext: str
    sections: list[ParsedSection] = field(default_factory=list)
    page_count: Optional[int] = None
    needs_ocr: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ChunkDraft:
    chunk_index: int
    content: str
    page_number: Optional[int] = None
    section_heading: Optional[str] = None
    char_start: int = 0
    char_end: int = 0
    token_estimate: int = 0


@dataclass(slots=True)
class SearchPayload:
    query: str
    mode: str = "hybrid"  # 'hybrid' | 'semantic' | 'exact'
    min_similarity: float = 0.72
    extensions: Optional[list[str]] = None
    folder_ids: Optional[list[int]] = None
    sort_by: str = "relevance"  # 'relevance' | 'recent'
    group_by_file: bool = False
    limit: int = 30


@dataclass(slots=True)
class SearchResultItem:
    chunk_id: int
    document_id: int
    chunk_index: int
    file_path: str
    file_name: str
    file_ext: str
    folder_id: int
    mtime: float
    page_number: Optional[int]
    section_heading: Optional[str]
    content: str
    similarity: float
    rrf_score: float
    lexical_match: bool = False
    extra_matches_count: int = 0
    extra_matches: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SearchResponse:
    elapsed_ms: float
    total_chunks: int
    total_docs: int
    below_threshold_candidates: int
    max_candidate_similarity: float
    results: list[SearchResultItem]

    def to_dict(self) -> dict[str, Any]:
        return {
            "elapsed_ms": round(self.elapsed_ms, 2),
            "total_chunks": self.total_chunks,
            "total_docs": self.total_docs,
            "below_threshold_candidates": self.below_threshold_candidates,
            "max_candidate_similarity": round(self.max_candidate_similarity, 4),
            "results": [r.to_dict() for r in self.results],
        }


@dataclass(slots=True)
class GraphNode:
    id: str
    document_id: Optional[int]
    label: str
    file_ext: str  # 'pdf' | 'md' | 'txt' | 'query'
    file_path: Optional[str] = None
    folder_id: Optional[int] = None
    folder_name: Optional[str] = None
    similarity: float = 1.0
    chunk_count: int = 0
    best_page: Optional[int] = None
    best_snippet: Optional[str] = None
    cluster_id: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class GraphEdge:
    source: str
    target: str
    similarity: float
    is_query_edge: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class GraphCluster:
    id: str
    label: str
    node_ids: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class GraphData:
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    clusters: list[GraphCluster] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
            "clusters": [c.to_dict() for c in self.clusters],
        }
