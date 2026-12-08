export interface ApiResult<T> {
  ok: boolean;
  data?: T;
  error?: string;
}

export interface SearchRequestPayload {
  query: string;
  mode: 'hybrid' | 'semantic' | 'exact';
  min_similarity: number;
  extensions: string[] | null;
  folder_ids: number[] | null;
  sort_by: 'relevance' | 'recent';
  group_by_file: boolean;
  limit?: number;
}

export interface SearchResultItem {
  chunk_id: number;
  document_id: number;
  chunk_index: number;
  file_path: string;
  file_name: string;
  file_ext: 'pdf' | 'md' | 'txt' | string;
  folder_id: number;
  mtime: number;
  page_number: number | null;
  section_heading: string | null;
  content: string;
  similarity: number;
  rrf_score: number;
  lexical_match: boolean;
  extra_matches_count: number;
  extra_matches: Array<{
    chunk_id: number;
    chunk_index: number;
    page_number: number | null;
    section_heading: string | null;
    similarity: number;
    snippet: string;
  }>;
}

export interface SearchResponseData {
  elapsed_ms: number;
  total_chunks: number;
  total_docs: number;
  below_threshold_candidates: number;
  max_candidate_similarity: number;
  results: SearchResultItem[];
}

export interface NeighborChunk {
  id: number;
  chunk_index: number;
  content: string;
  page_number: number | null;
  section_heading: string | null;
}

export interface ChunkContextData {
  document_id: number;
  file_path: string;
  file_name: string;
  file_ext: string;
  page_number: number | null;
  page_count: number | null;
  section_heading: string | null;
  prev_chunk: NeighborChunk | null;
  current_chunk: NeighborChunk | null;
  next_chunk: NeighborChunk | null;
}

export interface GraphNodeDTO {
  id: string;
  document_id: number | null;
  label: string;
  file_ext: 'pdf' | 'md' | 'txt' | 'query' | string;
  file_path?: string | null;
  folder_id?: number | null;
  folder_name?: string | null;
  similarity: number;
  chunk_count: number;
  best_page?: number | null;
  best_snippet?: string | null;
  cluster_id?: string | null;
}

export interface GraphEdgeDTO {
  source: string;
  target: string;
  similarity: number;
  is_query_edge: boolean;
}

export interface GraphClusterDTO {
  id: string;
  label: string;
  node_ids: string[];
}

export interface GraphDataDTO {
  nodes: GraphNodeDTO[];
  edges: GraphEdgeDTO[];
  clusters: GraphClusterDTO[];
}

export interface WatchedFolderDTO {
  id: number;
  path: string;
  enabled: number;
  created_at: string;
  last_scan_at: string | null;
  doc_count: number;
  chunk_count: number;
  ocr_count: number;
}

export interface IndexStatsDTO {
  total_docs: number;
  needs_ocr_docs: number;
  error_docs: number;
  total_chunks: number;
  db_size_bytes: number;
  db_path: string;
  model_name: string;
  model_dim: number;
  model_loaded: boolean;
  model_mismatch: boolean;
  watcher_active: boolean;
  indexer_status: string;
  indexer_paused: boolean;
  current_file: string;
  current_page: number;
  total_pages: number;
  queue_remaining: number;
  ext_counts: Record<string, number>;
  pdf_viewer: string;
  folders: WatchedFolderDTO[];
}

interface PywebviewBridge {
  search(payload: SearchRequestPayload): Promise<ApiResult<SearchResponseData>>;
  get_chunk_context(chunk_id: number): Promise<ApiResult<ChunkContextData>>;
  get_local_graph(doc_id: number, min_sim: number): Promise<ApiResult<GraphDataDTO>>;
  get_query_graph(query: string, min_sim: number, limit: number, group_by_folder: boolean): Promise<ApiResult<GraphDataDTO>>;
  get_global_graph(min_sim: number, group_by_folder: boolean, hide_orphans: boolean): Promise<ApiResult<GraphDataDTO>>;
  open_document(file_path: string, page_number: number | null): Promise<ApiResult<{ command: string[] }>>;
  reveal_in_file_manager(file_path: string): Promise<ApiResult<{ command: string[] }>>;
  pick_folder_dialog(): Promise<ApiResult<{ path: string | null }>>;
  add_watched_folder(path: string): Promise<ApiResult<WatchedFolderDTO>>;
  toggle_watched_folder(folder_id: number, enabled: boolean): Promise<ApiResult<{ folder_id: number; enabled: boolean }>>;
  remove_watched_folder(folder_id: number): Promise<ApiResult<{ folder_id: number; removed_docs: number }>>;
  control_indexer(action: 'pause' | 'resume' | 'reindex_all'): Promise<ApiResult<{ status: string; paused: boolean }>>;
  get_index_stats(): Promise<ApiResult<IndexStatsDTO>>;
  get_searchignore(): Promise<ApiResult<{ text: string; path: string }>>;
  save_searchignore(text: string): Promise<ApiResult<{ purged_docs: number }>>;
  window_action(action: 'minimize' | 'toggle_maximize' | 'close'): Promise<ApiResult<{ action: string }>>;
}

declare global {
  interface Window {
    pywebview?: {
      api?: PywebviewBridge;
    };
  }
}

let bridgeReadyPromise: Promise<PywebviewBridge | null> | null = null;

function getNativeApi(): Promise<PywebviewBridge | null> {
  if (window.pywebview?.api) {
    return Promise.resolve(window.pywebview.api);
  }
  if (!bridgeReadyPromise) {
    bridgeReadyPromise = new Promise((resolve) => {
      const timeout = window.setTimeout(() => resolve(window.pywebview?.api ?? null), 450);
      window.addEventListener(
        'pywebviewready',
        () => {
          window.clearTimeout(timeout);
          resolve(window.pywebview?.api ?? null);
        },
        { once: true }
      );
    });
  }
  return bridgeReadyPromise;
}

async function callApi<T>(fn: (raw: PywebviewBridge) => Promise<ApiResult<T>>, fallback: () => T): Promise<T> {
  const native = await getNativeApi();
  if (!native) {
    return fallback();
  }
  const res = await fn(native);
  if (!res.ok) {
    throw new Error(res.error || 'Erro interno na bridge Python.');
  }
  return res.data as T;
}

export const bridge = {
  isNativeAvailable: async (): Promise<boolean> => (await getNativeApi()) !== null,

  search: (payload: SearchRequestPayload) =>
    callApi((raw) => raw.search(payload), () => ({
      elapsed_ms: 0,
      total_chunks: 0,
      total_docs: 0,
      below_threshold_candidates: 0,
      max_candidate_similarity: 0,
      results: [],
    })),

  getChunkContext: (chunkId: number) =>
    callApi((raw) => raw.get_chunk_context(chunkId), () => ({
      document_id: 0,
      file_path: '',
      file_name: '',
      file_ext: 'txt',
      page_number: null,
      page_count: null,
      section_heading: null,
      prev_chunk: null,
      current_chunk: null,
      next_chunk: null,
    })),

  getLocalGraph: (docId: number, minSim = 0.58) =>
    callApi((raw) => raw.get_local_graph(docId, minSim), () => ({ nodes: [], edges: [], clusters: [] })),

  getQueryGraph: (query: string, minSim = 0.72, limit = 24, groupByFolder = true) =>
    callApi((raw) => raw.get_query_graph(query, minSim, limit, groupByFolder), () => ({ nodes: [], edges: [], clusters: [] })),

  getGlobalGraph: (minSim = 0.74, groupByFolder = true, hideOrphans = false) =>
    callApi((raw) => raw.get_global_graph(minSim, groupByFolder, hideOrphans), () => ({ nodes: [], edges: [], clusters: [] })),

  openDocument: (filePath: string, pageNumber: number | null = null) =>
    callApi((raw) => raw.open_document(filePath, pageNumber), () => ({ command: ['xdg-open', filePath] })),

  revealInFileManager: (filePath: string) =>
    callApi((raw) => raw.reveal_in_file_manager(filePath), () => ({ command: ['xdg-open', filePath] })),

  pickFolderDialog: () =>
    callApi((raw) => raw.pick_folder_dialog(), () => ({ path: null })),

  addWatchedFolder: (path: string) =>
    callApi((raw) => raw.add_watched_folder(path), () => ({
      id: 1,
      path,
      enabled: 1,
      created_at: new Date().toISOString(),
      last_scan_at: null,
      doc_count: 0,
      chunk_count: 0,
      ocr_count: 0,
    })),

  toggleWatchedFolder: (folderId: number, enabled: boolean) =>
    callApi((raw) => raw.toggle_watched_folder(folderId, enabled), () => ({ folder_id: folderId, enabled })),

  removeWatchedFolder: (folderId: number) =>
    callApi((raw) => raw.remove_watched_folder(folderId), () => ({ folder_id: folderId, removed_docs: 0 })),

  controlIndexer: (action: 'pause' | 'resume' | 'reindex_all') =>
    callApi((raw) => raw.control_indexer(action), () => ({ status: action, paused: action === 'pause' })),

  getIndexStats: () =>
    callApi((raw) => raw.get_index_stats(), () => ({
      total_docs: 0,
      needs_ocr_docs: 0,
      error_docs: 0,
      total_chunks: 0,
      db_size_bytes: 0,
      db_path: '~/.local/share/muon/muon.db',
      model_name: 'intfloat/multilingual-e5-small',
      model_dim: 384,
      model_loaded: false,
      model_mismatch: false,
      watcher_active: false,
      indexer_status: 'idle',
      indexer_paused: false,
      current_file: '',
      current_page: 0,
      total_pages: 0,
      queue_remaining: 0,
      ext_counts: { pdf: 0, md: 0, txt: 0 },
      pdf_viewer: 'Sistema',
      folders: [],
    })),

  getSearchIgnore: () =>
    callApi((raw) => raw.get_searchignore(), () => ({ text: '*.env\nFinanceiro/\nSenhas/\nnode_modules/\n', path: '~/.config/muon/.searchignore' })),

  saveSearchIgnore: (text: string) =>
    callApi((raw) => raw.save_searchignore(text), () => ({ purged_docs: 0 })),

  windowAction: (action: 'minimize' | 'toggle_maximize' | 'close') =>
    callApi((raw) => raw.window_action(action), () => ({ action })),
};
