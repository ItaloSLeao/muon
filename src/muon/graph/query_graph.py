"""Montagem dos 3 modos do Mapa de Grafos: Local, Busca Atual e Global + detecção de clusters."""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from muon.models import GraphCluster, GraphData, GraphEdge, GraphNode, SearchPayload
from muon.retrieval.search_engine import SearchEngine
from muon.storage.db import Database
from muon.storage.repositories import ChunkRepo, DocumentRepo, FolderRepo, GraphRepo


def _detect_connected_clusters(
    nodes: list[GraphNode],
    edges: list[GraphEdge],
    group_by_folder: bool = True,
) -> list[GraphCluster]:
    """Gera clusters rotulados em caixa alta por pasta ou por componentes conexos."""
    doc_nodes = [n for n in nodes if n.file_ext != "query"]
    if not doc_nodes:
        return []

    if group_by_folder:
        by_folder: dict[str, list[GraphNode]] = defaultdict(list)
        for n in doc_nodes:
            key = (n.folder_name or "BIBLIOTECA").upper().replace("_", " ")
            by_folder[key].append(n)

        clusters: list[GraphCluster] = []
        for idx, (label, group) in enumerate(
            sorted(by_folder.items(), key=lambda kv: -len(kv[1]))
        ):
            cid = f"cluster-{idx}"
            for n in group:
                n.cluster_id = cid
            clusters.append(
                GraphCluster(id=cid, label=label, node_ids=[n.id for n in group])
            )
        return clusters

    # Connected components sobre arestas documento <-> documento
    adj: dict[str, set[str]] = {n.id: set() for n in doc_nodes}
    for e in edges:
        if e.is_query_edge or e.source == "query" or e.target == "query":
            continue
        if e.source in adj and e.target in adj:
            adj[e.source].add(e.target)
            adj[e.target].add(e.source)

    visited: set[str] = set()
    node_map = {n.id: n for n in doc_nodes}
    clusters = []
    comp_idx = 0

    for n in doc_nodes:
        if n.id in visited:
            continue
        stack = [n.id]
        comp_ids: list[str] = []
        while stack:
            cur = stack.pop()
            if cur in visited:
                continue
            visited.add(cur)
            comp_ids.append(cur)
            stack.extend(adj[cur] - visited)

        if len(comp_ids) < 2 and len(doc_nodes) > 4:
            continue

        # Nomeia cluster pelos termos mais frequentes dos títulos dos documentos
        words: Counter[str] = Counter()
        for nid in comp_ids:
            stem = Path(node_map[nid].label).stem.replace("_", " ").replace("-", " ")
            for w in stem.split():
                if len(w) >= 4 and not w.isdigit():
                    words[w.upper()] += 1
        top_words = [w for w, _ in words.most_common(2)]
        label = " · ".join(top_words) if top_words else f"CLUSTER {comp_idx + 1}"
        cid = f"cluster-{comp_idx}"
        comp_idx += 1
        for nid in comp_ids:
            node_map[nid].cluster_id = cid
        clusters.append(GraphCluster(id=cid, label=label, node_ids=comp_ids))

    return clusters


class QueryGraphService:
    """Constrói payloads de grafo prontos para renderização no Canvas 2D (force-graph)."""

    def __init__(self, db: Database, search_engine: SearchEngine) -> None:
        self.db = db
        self.search_engine = search_engine
        self.docs = DocumentRepo(db)
        self.folders = FolderRepo(db)
        self.chunks = ChunkRepo(db)
        self.graph_repo = GraphRepo(db)

    def _folder_name_map(self) -> dict[int, str]:
        return {
            int(f["id"]): Path(str(f["path"])).name or str(f["path"])
            for f in self.folders.list_folders()
        }

    def get_local_graph(self, doc_id: int, min_sim: float = 0.60) -> GraphData:
        """Grafo Local (Painel Direito): documento selecionado + top 6–8 vizinhos."""
        center_doc = self.docs.get_by_id(doc_id)
        if not center_doc:
            return GraphData(nodes=[], edges=[], clusters=[])

        folder_names = self._folder_name_map()
        raw_neighbors = self.graph_repo.get_local_neighbors(
            doc_id, min_similarity=max(0.55, min_sim), limit=7
        )

        all_doc_ids = [doc_id] + [int(r["neighbor_id"]) for r in raw_neighbors]
        first_chunks = self.chunks.get_first_chunk_for_docs(all_doc_ids)

        nodes: list[GraphNode] = []
        edges: list[GraphEdge] = []

        c_first = first_chunks.get(doc_id, {})
        nodes.append(
            GraphNode(
                id=f"doc-{doc_id}",
                document_id=doc_id,
                label=center_doc["file_name"],
                file_ext=center_doc["file_ext"],
                file_path=center_doc["file_path"],
                folder_id=int(center_doc["folder_id"]),
                folder_name=folder_names.get(int(center_doc["folder_id"])),
                similarity=1.0,
                chunk_count=int(center_doc["chunk_count"]),
                best_page=c_first.get("page_number"),
                best_snippet=(c_first.get("content") or "")[:240],
            )
        )

        for nb in raw_neighbors:
            nid = int(nb["neighbor_id"])
            ndoc = self.docs.get_by_id(nid)
            if not ndoc:
                continue
            sim = round(float(nb["similarity"]), 4)
            n_first = first_chunks.get(nid, {})
            nodes.append(
                GraphNode(
                    id=f"doc-{nid}",
                    document_id=nid,
                    label=ndoc["file_name"],
                    file_ext=ndoc["file_ext"],
                    file_path=ndoc["file_path"],
                    folder_id=int(ndoc["folder_id"]),
                    folder_name=folder_names.get(int(ndoc["folder_id"])),
                    similarity=sim,
                    chunk_count=int(ndoc["chunk_count"]),
                    best_page=n_first.get("page_number"),
                    best_snippet=(n_first.get("content") or "")[:240],
                )
            )
            edges.append(
                GraphEdge(
                    source=f"doc-{doc_id}",
                    target=f"doc-{nid}",
                    similarity=sim,
                    is_query_edge=False,
                )
            )

        return GraphData(nodes=nodes, edges=edges, clusters=[])

    def get_query_graph(
        self,
        query: str,
        min_sim: float = 0.70,
        limit: int = 24,
        group_by_folder: bool = True,
    ) -> GraphData:
        """Grafo da Busca Atual: nó sintético 'query' + top documentos + arestas mútuas."""
        clean_q = (query or "").strip()
        if not clean_q:
            return self.get_global_graph(min_sim=min_sim, group_by_folder=group_by_folder)

        # Busca com piso suave (0.55) para poder exibir nós abaixo do slider como esmaecidos ou filtrados
        resp = self.search_engine.search(
            SearchPayload(
                query=clean_q,
                mode="hybrid",
                min_similarity=min(0.58, min_sim),
                group_by_file=True,
                limit=limit,
            )
        )
        if not resp.results:
            return GraphData(nodes=[], edges=[], clusters=[])

        folder_names = self._folder_name_map()
        short_q = clean_q if len(clean_q) <= 34 else f"{clean_q[:31]}..."
        nodes: list[GraphNode] = [
            GraphNode(
                id="query",
                document_id=None,
                label=f'Busca: "{short_q}"',
                file_ext="query",
                similarity=1.0,
            )
        ]
        edges: list[GraphEdge] = []
        selected_doc_ids: list[int] = []

        for item in resp.results:
            doc_id = item.document_id
            selected_doc_ids.append(doc_id)
            nid = f"doc-{doc_id}"
            nodes.append(
                GraphNode(
                    id=nid,
                    document_id=doc_id,
                    label=item.file_name,
                    file_ext=item.file_ext,
                    file_path=item.file_path,
                    folder_id=item.folder_id,
                    folder_name=folder_names.get(item.folder_id),
                    similarity=item.similarity,
                    chunk_count=item.extra_matches_count + 1,
                    best_page=item.page_number,
                    best_snippet=item.content[:260],
                )
            )
            if item.similarity >= min_sim:
                edges.append(
                    GraphEdge(
                        source="query",
                        target=nid,
                        similarity=item.similarity,
                        is_query_edge=True,
                    )
                )

        doc_edges = self.graph_repo.get_edges_among_docs(
            selected_doc_ids, min_similarity=min_sim
        )
        for de in doc_edges:
            edges.append(
                GraphEdge(
                    source=f"doc-{de['source_doc_id']}",
                    target=f"doc-{de['target_doc_id']}",
                    similarity=round(float(de["similarity"]), 4),
                    is_query_edge=False,
                )
            )

        clusters = _detect_connected_clusters(nodes, edges, group_by_folder=group_by_folder)
        return GraphData(nodes=nodes, edges=edges, clusters=clusters)

    def get_global_graph(
        self,
        min_sim: float = 0.72,
        group_by_folder: bool = True,
        hide_orphans: bool = False,
    ) -> GraphData:
        """Grafo Global da Biblioteca: todos os documentos indexados e arestas >= min_sim."""
        all_docs = self.docs.list_all_indexed(enabled_folders_only=True)
        if not all_docs:
            return GraphData(nodes=[], edges=[], clusters=[])

        raw_edges = self.graph_repo.get_all_edges(min_similarity=min_sim)
        connected_ids: set[int] = set()
        edges: list[GraphEdge] = []
        for re_row in raw_edges:
            s_id = int(re_row["source_doc_id"])
            t_id = int(re_row["target_doc_id"])
            connected_ids.add(s_id)
            connected_ids.add(t_id)
            edges.append(
                GraphEdge(
                    source=f"doc-{s_id}",
                    target=f"doc-{t_id}",
                    similarity=round(float(re_row["similarity"]), 4),
                    is_query_edge=False,
                )
            )

        if hide_orphans and connected_ids:
            filtered_docs = [d for d in all_docs if int(d["id"]) in connected_ids]
        else:
            filtered_docs = all_docs

        doc_ids = [int(d["id"]) for d in filtered_docs]
        first_chunks = self.chunks.get_first_chunk_for_docs(doc_ids)
        folder_names = self._folder_name_map()

        nodes: list[GraphNode] = []
        for d in filtered_docs:
            did = int(d["id"])
            fc = first_chunks.get(did, {})
            nodes.append(
                GraphNode(
                    id=f"doc-{did}",
                    document_id=did,
                    label=d["file_name"],
                    file_ext=d["file_ext"],
                    file_path=d["file_path"],
                    folder_id=int(d["folder_id"]),
                    folder_name=folder_names.get(int(d["folder_id"])),
                    similarity=1.0 if did in connected_ids else 0.5,
                    chunk_count=int(d["chunk_count"]),
                    best_page=fc.get("page_number"),
                    best_snippet=(fc.get("content") or "")[:240],
                )
            )

        clusters = _detect_connected_clusters(nodes, edges, group_by_folder=group_by_folder)
        return GraphData(nodes=nodes, edges=edges, clusters=clusters)
