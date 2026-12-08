import {
  bridge,
  type ChunkContextData,
  type GraphDataDTO,
  type IndexStatsDTO,
  type SearchResponseData,
  type SearchResultItem,
} from '../lib/bridge';
import { escapeHtml, iconSvg } from '../lib/icons';
import { renderPreviewPane } from '../components/PreviewPane';
import { renderResultCardHtml } from '../components/ResultCard';

export interface SearchViewState {
  query: string;
  mode: 'hybrid' | 'semantic' | 'exact';
  minSimilarity: number;
  selectedExts: Set<string>;
  selectedFolderIds: Set<number>;
  sortBy: 'relevance' | 'recent';
  groupByFile: boolean;
  sidebarCollapsed: boolean;
}

export interface SearchViewCallbacks {
  onQueryChanged: (q: string) => void;
  onOpenGraphForQuery: (q: string) => void;
  onOpenGraphForDoc: (docName: string) => void;
}

export class SearchViewController {
  private host: HTMLElement;
  private state: SearchViewState;
  private stats: IndexStatsDTO;
  private callbacks: SearchViewCallbacks;

  private response: SearchResponseData | null = null;
  private selectedIndex = 0;
  private selectedContext: ChunkContextData | null = null;
  private localGraph: GraphDataDTO = { nodes: [], edges: [], clusters: [] };
  private requestCounter = 0;
  private contextCounter = 0;
  private debounceId: number | null = null;

  constructor(
    host: HTMLElement,
    initialState: SearchViewState,
    stats: IndexStatsDTO,
    callbacks: SearchViewCallbacks
  ) {
    this.host = host;
    this.state = initialState;
    this.stats = stats;
    this.callbacks = callbacks;
    this.mountSkeleton();
    void this.runSearch();
  }

  public updateStats(nextStats: IndexStatsDTO): void {
    this.stats = nextStats;
    this.renderSidebar();
  }

  public focusSearchInput(): void {
    const ta = this.host.querySelector<HTMLTextAreaElement>('#main-search-textarea');
    ta?.focus();
    ta?.select();
  }

  public setQueryAndSearch(query: string, focusChunkId: number | null = null): void {
    this.state.query = query;
    const ta = this.host.querySelector<HTMLTextAreaElement>('#main-search-textarea');
    if (ta) {
      ta.value = query;
      this.autoResizeTextarea(ta);
    }
    void this.runSearch(focusChunkId);
  }

  public handleArrowNavigation(delta: number): void {
    const items = this.response?.results || [];
    if (!items.length) return;
    this.selectedIndex = Math.max(0, Math.min(items.length - 1, this.selectedIndex + delta));
    this.renderResultsArea();
    void this.loadSelectedContext();
    const card = this.host.querySelector<HTMLElement>(
      `[data-chunk-id="${items[this.selectedIndex].chunk_id}"]`
    );
    card?.scrollIntoView({ block: 'nearest' });
  }

  public openSelectedDocument(): void {
    const item = this.getSelectedItem();
    if (item) {
      void bridge.openDocument(item.file_path, item.page_number);
    }
  }

  private getSelectedItem(): SearchResultItem | null {
    const list = this.response?.results || [];
    return list[this.selectedIndex] ?? null;
  }

  private mountSkeleton(): void {
    this.host.innerHTML = `
      <div id="search-sidebar-host"></div>
      <main class="search-center">
        <div class="search-input-box">
          <div class="search-input-row">
            <button type="button" class="icon-btn-sm" id="btn-toggle-sidebar" title="Alternar barra lateral de filtros">
              ${iconSvg('sliders', 15)}
            </button>
            <span style="color:var(--accent-primary);display:inline-flex;">${iconSvg('search', 18)}</span>
            <textarea
              id="main-search-textarea"
              class="search-textarea"
              rows="1"
              placeholder="Pergunte pelo sentido ou cole um parágrafo técnico..."
            >${escapeHtml(this.state.query)}</textarea>
            <div class="search-controls-right">
              <button type="button" class="icon-btn-sm" id="btn-clear-query" title="Limpar consulta" aria-label="Limpar busca">
                ${iconSvg('close', 14)}
              </button>
              <span class="mode-badge" id="active-mode-pill">Híbrida</span>
              <kbd class="kbd-badge">Ctrl+K</kbd>
            </div>
          </div>
          <div class="expanded-hint-bar" id="expanded-paragraph-bar" style="display:none;">
            <span id="expanded-token-est">Parágrafo semântico detectado</span>
            <span>Shift+Enter quebrar · Enter buscar</span>
          </div>
        </div>

        <div class="results-summary-bar" id="results-summary-host"></div>
        <div class="results-scroll" id="results-cards-host"></div>
      </main>
      <div id="preview-pane-host"></div>
    `;

    this.renderSidebar();
    this.renderModePill();

    const ta = this.host.querySelector<HTMLTextAreaElement>('#main-search-textarea')!;
    this.autoResizeTextarea(ta);

    ta.addEventListener('input', () => {
      this.state.query = ta.value;
      this.callbacks.onQueryChanged(this.state.query);
      this.autoResizeTextarea(ta);
      if (this.debounceId !== null) window.clearTimeout(this.debounceId);
      this.debounceId = window.setTimeout(() => void this.runSearch(), 180);
    });

    ta.addEventListener('paste', () => {
      if (this.debounceId !== null) window.clearTimeout(this.debounceId);
      window.setTimeout(() => {
        this.state.query = ta.value;
        this.callbacks.onQueryChanged(this.state.query);
        this.autoResizeTextarea(ta);
        void this.runSearch();
      }, 10);
    });

    ta.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        if (this.debounceId !== null) window.clearTimeout(this.debounceId);
        void this.runSearch();
      } else if (e.key === 'ArrowDown' && !ta.value.includes('\n')) {
        e.preventDefault();
        this.handleArrowNavigation(1);
      }
    });

    this.host.querySelector('#btn-clear-query')?.addEventListener('click', () => {
      this.state.query = '';
      ta.value = '';
      this.callbacks.onQueryChanged('');
      this.autoResizeTextarea(ta);
      ta.focus();
      void this.runSearch();
    });

    this.host.querySelector('#btn-toggle-sidebar')?.addEventListener('click', () => {
      this.state.sidebarCollapsed = !this.state.sidebarCollapsed;
      this.renderSidebar();
    });
  }

  private autoResizeTextarea(ta: HTMLTextAreaElement): void {
    ta.style.height = 'auto';
    const nextH = Math.min(110, Math.max(22, ta.scrollHeight));
    ta.style.height = `${nextH}px`;
    const expBar = this.host.querySelector<HTMLElement>('#expanded-paragraph-bar');
    const tokEst = this.host.querySelector<HTMLElement>('#expanded-token-est');
    if (expBar && tokEst) {
      const isExpanded = ta.value.length > 95 || ta.value.includes('\n');
      expBar.style.display = isExpanded ? 'flex' : 'none';
      if (isExpanded) {
        const est = Math.max(1, Math.round(ta.value.trim().length / 4));
        tokEst.textContent = `Parágrafo detectado · ~${est} tokens (${this.stats.model_name.split('/').pop()} local)`;
      }
    }
  }

  private renderModePill(): void {
    const pill = this.host.querySelector('#active-mode-pill');
    if (!pill) return;
    const map = { hybrid: 'Híbrida', semantic: 'Semântica', exact: 'Exata' };
    pill.textContent = map[this.state.mode];
  }

  private similarityHint(val: number): string {
    if (val >= 0.82) return 'Alta precisão';
    if (val >= 0.70) return 'Mais estrito';
    return 'Exploratório';
  }

  private renderSidebar(): void {
    const sbHost = this.host.querySelector<HTMLElement>('#search-sidebar-host');
    if (!sbHost) return;

    const simPct = Math.round(this.state.minSimilarity * 100);
    const counts = this.stats.ext_counts || { pdf: 0, md: 0, txt: 0 };
    const activeFolders = this.stats.folders.filter((f) => f.enabled === 1);

    sbHost.innerHTML = `
      <aside class="search-sidebar ${this.state.sidebarCollapsed ? 'collapsed' : ''}">
        <div class="sidebar-sections">
          <div class="sidebar-top-hdr">
            <span class="section-overline muted">EXPLORADOR SEMÂNTICO</span>
            <button type="button" class="icon-btn-sm" id="sb-collapse-btn" title="Recolher filtros">
              ${iconSvg('chevrons-left', 14)}
            </button>
          </div>

          <section class="sidebar-block">
            <span class="section-overline">MODO DE BUSCA</span>
            <div class="segmented-control">
              <button type="button" class="seg-btn ${this.state.mode === 'hybrid' ? 'active' : ''}" data-mode="hybrid">Híbrida</button>
              <button type="button" class="seg-btn ${this.state.mode === 'semantic' ? 'active' : ''}" data-mode="semantic">Semântica</button>
              <button type="button" class="seg-btn ${this.state.mode === 'exact' ? 'active' : ''}" data-mode="exact">Exata</button>
            </div>
            <span class="caption-muted">
              ${
                this.state.mode === 'hybrid'
                  ? 'Combina vetores ONNX + BM25 (FTS5)'
                  : this.state.mode === 'semantic'
                    ? 'Busca puramente pelo sentido vetorial'
                    : 'Correspondência lexical rápida via FTS5'
              }
            </span>
          </section>

          <div class="divider-h"></div>

          <section class="sidebar-block">
            <span class="section-overline">LIMIAR DE SIMILARIDADE</span>
            <div class="slider-head">
              <span class="caption-muted" id="sb-sim-hint">${this.similarityHint(this.state.minSimilarity)}</span>
              <span class="score-pill-sm" id="sb-sim-val">${simPct}%</span>
            </div>
            <input
              type="range"
              class="muon-range"
              id="sb-sim-slider"
              min="60"
              max="95"
              step="1"
              value="${simPct}"
              aria-label="Limiar de similaridade"
            />
            <div class="slider-scale">
              <span>60%</span>
              <span>95%</span>
            </div>
          </section>

          <div class="divider-h"></div>

          <section class="sidebar-block">
            <span class="section-overline">TIPO DE ARQUIVO</span>
            <div class="chips-wrap">
              ${(['pdf', 'md', 'txt'] as const)
                .map((ext) => {
                  const isAct = this.state.selectedExts.has(ext);
                  return `
                    <button type="button" class="filter-chip ${ext} ${isAct ? 'active' : ''}" data-ext="${ext}">
                      <span class="chip-dot"></span>
                      <span>${ext.toUpperCase()} (${counts[ext] ?? 0})</span>
                    </button>
                  `;
                })
                .join('')}
            </div>
          </section>

          <div class="divider-h"></div>

          <section class="sidebar-block">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <span class="section-overline">PASTAS MONITORADAS</span>
              <span class="mono" style="font-size:11px;color:var(--text-muted);">
                ${this.state.selectedFolderIds.size || activeFolders.length}/${activeFolders.length}
              </span>
            </div>
            <div class="folder-tree">
              ${activeFolders
                .map((f) => {
                  const shortName = '/' + (f.path.split('/').filter(Boolean).pop() || f.path);
                  const checked =
                    this.state.selectedFolderIds.size === 0 ||
                    this.state.selectedFolderIds.has(f.id);
                  return `
                    <label class="folder-tree-item" title="${escapeHtml(f.path)}">
                      <span class="folder-tree-left">
                        <input type="checkbox" data-folder-filter="${f.id}" ${checked ? 'checked' : ''} />
                        <span style="color:var(--text-secondary);display:inline-flex;">${iconSvg('folder', 14)}</span>
                        <span class="folder-tree-name">${escapeHtml(shortName)}</span>
                      </span>
                      <span class="folder-tree-count">${f.doc_count}</span>
                    </label>
                  `;
                })
                .join('')}
            </div>
          </section>
        </div>

        <div class="engine-footer-box">
          <span style="color:var(--text-secondary);">sqlite-vec + FTS5 (WAL)</span>
          <span>${escapeHtml(this.stats.model_name.split('/').pop() || 'e5-small')} · ${this.stats.model_dim}d ONNX · CPU</span>
        </div>
      </aside>
    `;

    sbHost.querySelector('#sb-collapse-btn')?.addEventListener('click', () => {
      this.state.sidebarCollapsed = true;
      this.renderSidebar();
    });

    sbHost.querySelectorAll<HTMLButtonElement>('[data-mode]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.state.mode = btn.dataset.mode as 'hybrid' | 'semantic' | 'exact';
        this.renderModePill();
        this.renderSidebar();
        void this.runSearch();
      });
    });

    const slider = sbHost.querySelector<HTMLInputElement>('#sb-sim-slider');
    slider?.addEventListener('input', () => {
      const pct = Number(slider.value);
      this.state.minSimilarity = pct / 100;
      const vEl = sbHost.querySelector('#sb-sim-val');
      const hEl = sbHost.querySelector('#sb-sim-hint');
      if (vEl) vEl.textContent = `${pct}%`;
      if (hEl) hEl.textContent = this.similarityHint(this.state.minSimilarity);
      if (this.debounceId !== null) window.clearTimeout(this.debounceId);
      this.debounceId = window.setTimeout(() => void this.runSearch(), 120);
    });

    sbHost.querySelectorAll<HTMLButtonElement>('[data-ext]').forEach((chip) => {
      chip.addEventListener('click', () => {
        const ext = chip.dataset.ext!;
        if (this.state.selectedExts.has(ext)) {
          if (this.state.selectedExts.size > 1) this.state.selectedExts.delete(ext);
        } else {
          this.state.selectedExts.add(ext);
        }
        this.renderSidebar();
        void this.runSearch();
      });
    });

    sbHost.querySelectorAll<HTMLInputElement>('[data-folder-filter]').forEach((cb) => {
      cb.addEventListener('change', () => {
        const allIds = activeFolders.map((f) => f.id);
        if (this.state.selectedFolderIds.size === 0) {
          allIds.forEach((id) => this.state.selectedFolderIds.add(id));
        }
        const fid = Number(cb.dataset.folderFilter);
        if (cb.checked) {
          this.state.selectedFolderIds.add(fid);
        } else if (this.state.selectedFolderIds.size > 1) {
          this.state.selectedFolderIds.delete(fid);
        } else {
          cb.checked = true;
        }
        void this.runSearch();
      });
    });
  }

  public async runSearch(focusChunkId: number | null = null): Promise<void> {
    const reqId = ++this.requestCounter;
    const q = this.state.query.trim();

    if (!q) {
      this.response = null;
      this.selectedIndex = 0;
      this.selectedContext = null;
      this.localGraph = { nodes: [], edges: [], clusters: [] };
      this.renderResultsArea();
      this.renderRightContext();
      return;
    }

    const folderFilter =
      this.state.selectedFolderIds.size > 0 ? Array.from(this.state.selectedFolderIds) : null;

    const data = await bridge.search({
      query: q,
      mode: this.state.mode,
      min_similarity: this.state.minSimilarity,
      extensions: Array.from(this.state.selectedExts),
      folder_ids: folderFilter,
      sort_by: this.state.sortBy,
      group_by_file: this.state.groupByFile,
      limit: 30,
    });

    if (reqId !== this.requestCounter) return;
    this.response = data;

    if (focusChunkId !== null) {
      const idx = data.results.findIndex((r) => r.chunk_id === focusChunkId);
      this.selectedIndex = idx >= 0 ? idx : 0;
    } else {
      this.selectedIndex = 0;
    }

    this.renderResultsArea();
    await this.loadSelectedContext();
  }

  private async loadSelectedContext(): Promise<void> {
    const item = this.getSelectedItem();
    const cSeq = ++this.contextCounter;
    if (!item) {
      this.selectedContext = null;
      this.localGraph = { nodes: [], edges: [], clusters: [] };
      this.renderRightContext();
      return;
    }

    const [ctx, lg] = await Promise.all([
      bridge.getChunkContext(item.chunk_id),
      bridge.getLocalGraph(item.document_id, 0.56),
    ]);

    if (cSeq !== this.contextCounter) return;
    this.selectedContext = ctx;
    this.localGraph = lg;
    this.renderRightContext();
  }

  private renderResultsArea(): void {
    const sumHost = this.host.querySelector<HTMLElement>('#results-summary-host');
    const cardsHost = this.host.querySelector<HTMLElement>('#results-cards-host');
    if (!sumHost || !cardsHost) return;

    if (!this.state.query.trim()) {
      sumHost.innerHTML = `<span class="caption-muted">Digite uma pergunta, conceito técnico ou cole um parágrafo acima.</span>`;
      cardsHost.innerHTML = `
        <div class="threshold-empty-card" style="margin-top:48px;">
          <span style="color:var(--accent-primary);">${iconSvg('search', 28)}</span>
          <h2 class="page-title">Busca pelo sentido, sem ruído</h2>
          <p style="color:var(--text-secondary);font-size:13.5px;line-height:21px;">
            O Muòn combina vetores semânticos e índice FTS5 local. Use <kbd class="kbd-badge">↑</kbd> <kbd class="kbd-badge">↓</kbd> para navegar entre trechos e <kbd class="kbd-badge">Enter</kbd> para abrir o PDF direto na página exata.
          </p>
        </div>
      `;
      return;
    }

    const resp = this.response;
    if (!resp) return;

    sumHost.innerHTML = `
      <div class="summary-stats">
        <span>${resp.total_chunks} trechos encontrados em ${resp.total_docs} arquivos</span>
        <span style="color:var(--text-muted);">·</span>
        <span class="latency-tag">${Math.round(resp.elapsed_ms)}ms (local)</span>
      </div>
      <div class="sort-controls">
        <button type="button" class="sort-pill ${this.state.sortBy === 'relevance' && !this.state.groupByFile ? 'active' : ''}" data-sort="relevance">Relevância</button>
        <button type="button" class="sort-pill ${this.state.sortBy === 'recent' ? 'active' : ''}" data-sort="recent">Mais recente</button>
        <button type="button" class="sort-pill ${this.state.groupByFile ? 'active' : ''}" data-sort="group">Agrupar por arquivo</button>
      </div>
    `;

    sumHost.querySelectorAll<HTMLButtonElement>('[data-sort]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const s = btn.dataset.sort;
        if (s === 'group') {
          this.state.groupByFile = !this.state.groupByFile;
        } else if (s === 'recent') {
          this.state.sortBy = 'recent';
        } else {
          this.state.sortBy = 'relevance';
          this.state.groupByFile = false;
        }
        void this.runSearch();
      });
    });

    // Estado inteligente: "Nenhum Resultado Acima do Limiar" (Página 03 Flow 3 do Figma)
    if (resp.results.length === 0) {
      const curPct = Math.round(this.state.minSimilarity * 100);
      const maxCandPct = Math.round((resp.max_candidate_similarity || 0) * 100);
      const hasRelaxable = curPct > 65;

      cardsHost.innerHTML = `
        <section class="threshold-empty-card">
          <div style="width:100%;padding:12px 16px;background:var(--bg-base);border:1px solid var(--border-subtle);border-radius:var(--radius-md);">
            <div style="display:flex;justify-content:space-between;font-size:11px;margin-bottom:8px;" class="mono">
              <span style="color:var(--accent-primary);">
                ${resp.below_threshold_candidates > 0 ? `${resp.below_threshold_candidates} candidatos próximos (máx. ${maxCandPct}%)` : 'Nenhum candidato acima do corte'}
              </span>
              <span style="color:var(--status-warning);">Corte atual: ${curPct}%</span>
            </div>
            <svg width="100%" height="28" viewBox="0 0 460 28" fill="none" aria-hidden="true">
              <rect x="0" y="11" width="460" height="6" rx="3" fill="#1C2028"/>
              <rect x="66" y="11" width="240" height="6" rx="3" fill="#8B5CF6" fill-opacity="0.35"/>
              <line x1="66" y1="2" x2="66" y2="26" stroke="#34D399" stroke-width="1.5" stroke-dasharray="3 2"/>
              <line x1="340" y1="2" x2="340" y2="26" stroke="#FBBF24" stroke-width="2"/>
              <circle cx="150" cy="14" r="4" fill="#A78BFA"/>
              <circle cx="220" cy="14" r="4.5" fill="#38BDF8"/>
              <circle cx="285" cy="14" r="5" fill="#8B5CF6" stroke="#F8FAFC" stroke-width="1.5"/>
            </svg>
          </div>

          <h2 class="page-title">Nenhum resultado acima do limiar (${curPct}%)</h2>
          <p style="color:var(--text-secondary);font-size:13.5px;line-height:21px;">
            ${
              resp.below_threshold_candidates > 0
                ? `Encontramos ${resp.below_threshold_candidates} trechos semanticamente relacionados (até ${maxCandPct}%), ocultos pelo filtro estrito atual.`
                : 'Tente relaxar o limiar de similaridade para 65% ou alternar para a busca lexical FTS5.'
            }
          </p>

          <div style="display:flex;gap:10px;flex-wrap:wrap;justify-content:center;">
            ${
              hasRelaxable
                ? `<button type="button" class="btn-primary" id="btn-relax-65">${iconSvg('sliders', 14)}<span>Relaxar similaridade para 65%</span></button>`
                : ''
            }
            <button type="button" class="btn-secondary" id="btn-try-exact">Buscar palavras exatas (FTS5)</button>
          </div>
        </section>
      `;

      cardsHost.querySelector('#btn-relax-65')?.addEventListener('click', () => {
        this.state.minSimilarity = 0.65;
        this.renderSidebar();
        void this.runSearch();
      });

      cardsHost.querySelector('#btn-try-exact')?.addEventListener('click', () => {
        this.state.mode = 'exact';
        this.renderModePill();
        this.renderSidebar();
        void this.runSearch();
      });
      return;
    }

    cardsHost.innerHTML = resp.results
      .map((item, idx) =>
        renderResultCardHtml(item, idx === this.selectedIndex, this.state.query)
      )
      .join('');

    cardsHost.querySelectorAll<HTMLElement>('.result-card').forEach((cardEl, idx) => {
      cardEl.addEventListener('click', (e) => {
        const actBtn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-act]');
        const item = resp.results[idx];
        if (!item) return;

        if (actBtn) {
          e.stopPropagation();
          const act = actBtn.dataset.act;
          if (act === 'open') {
            void bridge.openDocument(item.file_path, item.page_number);
          } else if (act === 'graph') {
            this.callbacks.onOpenGraphForQuery(this.state.query || item.file_name);
          } else if (act === 'copy') {
            void navigator.clipboard?.writeText(item.content);
          }
          return;
        }

        this.selectedIndex = idx;
        this.renderResultsArea();
        void this.loadSelectedContext();
      });
    });
  }

  private renderRightContext(): void {
    const pvHost = this.host.querySelector<HTMLElement>('#preview-pane-host');
    if (!pvHost) return;
    renderPreviewPane(pvHost, {
      selectedItem: this.getSelectedItem(),
      context: this.selectedContext,
      localGraph: this.localGraph,
      pdfViewerName: this.stats.pdf_viewer || 'Sistema',
      onExpandGraph: () => {
        this.callbacks.onOpenGraphForQuery(this.state.query);
      },
      onSelectNeighborDoc: (fileName) => {
        this.callbacks.onOpenGraphForDoc(fileName);
      },
    });
  }
}
