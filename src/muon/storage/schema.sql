-- 1. Metadados do sistema e trava de consistência do modelo de embedding
CREATE TABLE IF NOT EXISTS app_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- 2. Pastas monitoradas configuradas pelo usuário
CREATE TABLE IF NOT EXISTS watched_folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT UNIQUE NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    last_scan_at TEXT
);

-- 3. Registro mestre de arquivos indexados
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    folder_id INTEGER NOT NULL,
    file_path TEXT UNIQUE NOT NULL,
    file_name TEXT NOT NULL,
    file_ext TEXT NOT NULL,                 -- 'pdf', 'md', 'txt'
    file_hash TEXT NOT NULL,                -- SHA-256 para detecção incremental
    file_size INTEGER NOT NULL,
    mtime REAL NOT NULL,                    -- Timestamp de modificação no OS
    page_count INTEGER,                     -- Total de páginas (PDF)
    chunk_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'indexed', -- 'indexed', 'needs_ocr', 'error'
    error_message TEXT,
    indexed_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (folder_id) REFERENCES watched_folders(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_documents_ext ON documents(file_ext);
CREATE INDEX IF NOT EXISTS idx_documents_folder ON documents(folder_id);
CREATE INDEX IF NOT EXISTS idx_documents_mtime ON documents(mtime DESC);

-- 4. Trechos (chunks) com localização exata para preview e abertura de página
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    chunk_index INTEGER NOT NULL,
    page_number INTEGER,
    section_heading TEXT,
    content TEXT NOT NULL,
    char_start INTEGER,
    char_end INTEGER,
    token_estimate INTEGER,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_chunks_doc_order ON chunks(document_id, chunk_index);

-- 5. Índice Lexical FTS5 (BM25) sincronizado automaticamente por triggers
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    content,
    section_heading,
    content='chunks',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS trg_chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, content, section_heading)
    VALUES (new.id, new.content, COALESCE(new.section_heading, ''));
END;

CREATE TRIGGER IF NOT EXISTS trg_chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, content, section_heading)
    VALUES ('delete', old.id, old.content, COALESCE(old.section_heading, ''));
END;

CREATE TRIGGER IF NOT EXISTS trg_chunks_au AFTER UPDATE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, content, section_heading)
    VALUES ('delete', old.id, old.content, COALESCE(old.section_heading, ''));
    INSERT INTO chunks_fts(rowid, content, section_heading)
    VALUES (new.id, new.content, COALESCE(new.section_heading, ''));
END;

-- 6. Índice Vetorial de Chunks via sqlite-vec
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0(
    chunk_id INTEGER PRIMARY KEY,
    embedding float[__EMBEDDING_DIM__] distance_metric=cosine,
    file_ext TEXT,
    folder_id INTEGER
);

-- 7. Centróide semântico de cada documento
CREATE VIRTUAL TABLE IF NOT EXISTS doc_vec USING vec0(
    document_id INTEGER PRIMARY KEY,
    embedding float[__EMBEDDING_DIM__] distance_metric=cosine
);

-- 8. Arestas pré-calculadas do Grafo Global (Top-K vizinhos por documento)
CREATE TABLE IF NOT EXISTS document_edges (
    source_doc_id INTEGER NOT NULL,
    target_doc_id INTEGER NOT NULL,
    similarity REAL NOT NULL,
    PRIMARY KEY (source_doc_id, target_doc_id),
    CHECK (source_doc_id < target_doc_id),
    FOREIGN KEY (source_doc_id) REFERENCES documents(id) ON DELETE CASCADE,
    FOREIGN KEY (target_doc_id) REFERENCES documents(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_edges_similarity ON document_edges(similarity DESC);
CREATE INDEX IF NOT EXISTS idx_edges_target ON document_edges(target_doc_id);
