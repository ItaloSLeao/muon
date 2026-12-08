import { bridge, type SearchResultItem } from '../lib/bridge';
import { escapeHtml, iconSvg, truncateMiddlePath } from '../lib/icons';
import { formatBreadcrumb } from './ResultCard';

export interface QuickSearchCallbacks {
  onOpenInGraph: (query: string) => void;
  onJumpToMainSearch: (query: string, chunkId: number | null) => void;
}

export class QuickSearchController {
  private dialog: HTMLDialogElement;
  private input!: HTMLInputElement;
  private listEl!: HTMLElement;
  private previewEl!: HTMLElement;
  private latencyEl!: HTMLElement;

  private results: SearchResultItem[] = [];
  private focusedIdx = 0;
  private showPreview = true;
  private requestSeq = 0;
  private debounceTimer: number | null = null;
  private callbacks: QuickSearchCallbacks;

  constructor(callbacks: QuickSearchCallbacks) {
    this.callbacks = callbacks;
    this.dialog = document.createElement('dialog');
    this.dialog.id = 'quick-search-dialog';
    this.dialog.setAttribute('closedby', 'any');
    this.dialog.setAttribute('aria-label', 'Busca Rápida Semântica');
    document.body.appendChild(this.dialog);

    this.buildDom();
    this.attachEvents();
  }

  private buildDom(): void {
    this.dialog.innerHTML = `
      <div class="qs-header">
        <div style="display:flex;align-items:center;gap:12px;flex:1;min-width:0;">
          <span style="color:var(--accent-primary);display:inline-flex;">${iconSvg('search', 19)}</span>
          <input
            type="text"
            class="qs-input"
            id="qs-query-input"
            placeholder="Buscar conceito, cláusula ou parágrafo..."
            autocomplete="off"
            autofocus
          />
        </div>
        <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
          <span class="latency-tag" id="qs-latency-badge">Offline</span>
          <span class="kbd-badge">Alt+Espaço</span>
          <button type="button" class="icon-btn-sm" id="qs-close-btn" aria-label="Fechar busca rápida">
            ${iconSvg('close', 15)}
          </button>
        </div>
      </div>

      <div class="qs-results-list" id="qs-results-host"></div>
      <div class="qs-preview-box" id="qs-preview-host" style="display:none;"></div>

      <footer class="qs-footer">
        <span class="qs-shortcut"><kbd class="kbd-badge">↑↓</kbd> Navegar</span>
        <span class="qs-shortcut"><kbd class="kbd-badge">Enter</kbd> Abrir na pág.</span>
        <span class="qs-shortcut"><kbd class="kbd-badge">Tab</kbd> Preview</span>
        <span class="qs-shortcut"><kbd class="kbd-badge">Ctrl+G</kbd> Ver no Grafo</span>
        <span class="qs-shortcut"><kbd class="kbd-badge">Esc</kbd> Fechar</span>
      </footer>
    `;

    this.input = this.dialog.querySelector('#qs-query-input') as HTMLInputElement;
    this.listEl = this.dialog.querySelector('#qs-results-host') as HTMLElement;
    this.previewEl = this.dialog.querySelector('#qs-preview-host') as HTMLElement;
    this.latencyEl = this.dialog.querySelector('#qs-latency-badge') as HTMLElement;
  }

  private attachEvents(): void {
    // Fallback para WebKit/navegadores sem suporte declarativo a closedby="any" (Modern Web Guidance)
    if (!('closedBy' in HTMLDialogElement.prototype)) {
      let pressedOutside = false;
      const isOutside = (e: PointerEvent) => {
        const r = this.dialog.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      this.dialog.addEventListener('pointerdown', (e) => {
        pressedOutside = isOutside(e);
      });
      this.dialog.addEventListener('pointerup', (e) => {
        if (pressedOutside && isOutside(e)) {
          this.close();
        }
      });
    }

    this.dialog.querySelector('#qs-close-btn')?.addEventListener('click', () => this.close());

    this.input.addEventListener('input', () => {
      if (this.debounceTimer !== null) window.clearTimeout(this.debounceTimer);
      this.debounceTimer = window.setTimeout(() => void this.executeSearch(), 130);
    });

    this.input.addEventListener('paste', () => {
      if (this.debounceTimer !== null) window.clearTimeout(this.debounceTimer);
      window.setTimeout(() => void this.executeSearch(), 10);
    });

    this.dialog.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        if (this.results.length > 0) {
          this.focusedIdx = (this.focusedIdx + 1) % this.results.length;
          this.renderResults();
        }
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        if (this.results.length > 0) {
          this.focusedIdx = (this.focusedIdx - 1 + this.results.length) % this.results.length;
          this.renderResults();
        }
      } else if (e.key === 'Tab') {
        e.preventDefault();
        this.showPreview = !this.showPreview;
        this.renderResults();
      } else if (e.key === 'Enter') {
        e.preventDefault();
        const focused = this.results[this.focusedIdx];
        if (focused) {
          void bridge.openDocument(focused.file_path, focused.page_number);
          this.callbacks.onJumpToMainSearch(this.input.value.trim(), focused.chunk_id);
          this.close();
        }
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'g') {
        e.preventDefault();
        const q = this.input.value.trim();
        this.close();
        this.callbacks.onOpenInGraph(q);
      }
    });
  }

  public open(initialQuery = ''): void {
    if (!this.dialog.open) {
      this.dialog.showModal();
    }
    if (initialQuery) {
      this.input.value = initialQuery;
    }
    this.input.focus();
    this.input.select();
    void this.executeSearch();
  }

  public close(): void {
    if (this.dialog.open) {
      this.dialog.close();
    }
  }

  public get isOpen(): boolean {
    return this.dialog.open;
  }

  private async executeSearch(): Promise<void> {
    const q = this.input.value.trim();
    const seq = ++this.requestSeq;
    if (!q) {
      this.results = [];
      this.latencyEl.textContent = 'Offline';
      this.listEl.innerHTML = `
        <div style="padding:20px;text-align:center;color:var(--text-muted);font-size:12.5px;">
          Digite uma pergunta natural ou cole um parágrafo para buscar nos seus PDFs e notas locais.
        </div>
      `;
      this.previewEl.style.display = 'none';
      return;
    }

    try {
      const resp = await bridge.search({
        query: q,
        mode: 'hybrid',
        min_similarity: 0.62,
        extensions: null,
        folder_ids: null,
        sort_by: 'relevance',
        group_by_file: false,
        limit: 5,
      });
      if (seq !== this.requestSeq) return;
      this.results = resp.results.slice(0, 5);
      this.focusedIdx = 0;
      this.latencyEl.textContent = `${Math.round(resp.elapsed_ms)}ms · local`;
      this.renderResults();
    } catch {
      if (seq !== this.requestSeq) return;
      this.results = [];
      this.renderResults();
    }
  }

  private renderResults(): void {
    if (!this.results.length) {
      this.listEl.innerHTML = `
        <div style="padding:20px;text-align:center;color:var(--text-muted);font-size:12.5px;">
          Nenhum trecho encontrado para esta consulta.
        </div>
      `;
      this.previewEl.style.display = 'none';
      return;
    }

    this.listEl.innerHTML = this.results
      .map((r, idx) => {
        const isFoc = idx === this.focusedIdx;
        const ext = (r.file_ext || 'txt').toLowerCase();
        const loc = formatBreadcrumb(r);
        const pct = Math.round(r.similarity * 100);
        return `
          <div class="qs-row ${isFoc ? 'focused' : ''}" data-qs-idx="${idx}">
            <div style="display:flex;align-items:center;gap:8px;min-width:0;">
              <span class="ext-badge ${escapeHtml(ext)}">.${escapeHtml(ext)}</span>
              <span style="font-size:12.5px;font-weight:${isFoc ? '600' : '500'};color:${isFoc ? 'var(--text-primary)' : 'var(--text-secondary)'};white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
                ${escapeHtml(r.file_name)}
              </span>
              <span class="mono" style="font-size:11px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
                ${escapeHtml(loc)}
              </span>
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-shrink:0;">
              ${
                isFoc && r.page_number
                  ? `<span class="kbd-badge" style="color:var(--text-primary);">${iconSvg('enter', 10)} Pág. ${r.page_number}</span>`
                  : ''
              }
              <span class="similarity-pill" style="${isFoc ? 'background:var(--accent-primary);color:var(--node-query);' : ''}">${pct}%</span>
            </div>
          </div>
        `;
      })
      .join('');

    this.listEl.querySelectorAll<HTMLElement>('[data-qs-idx]').forEach((el) => {
      el.addEventListener('mouseenter', () => {
        this.focusedIdx = Number(el.dataset.qsIdx || 0);
        this.renderResults();
      });
      el.addEventListener('click', () => {
        const idx = Number(el.dataset.qsIdx || 0);
        const target = this.results[idx];
        if (target) {
          void bridge.openDocument(target.file_path, target.page_number);
          this.callbacks.onJumpToMainSearch(this.input.value.trim(), target.chunk_id);
          this.close();
        }
      });
    });

    const focused = this.results[this.focusedIdx];
    if (focused && this.showPreview) {
      this.previewEl.style.display = 'flex';
      this.previewEl.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span class="mono" style="font-size:10.5px;color:var(--accent-primary);">
            LINHA ENCONTRADA · ${escapeHtml(truncateMiddlePath(focused.file_path, 48))}
          </span>
          <span class="mono" style="font-size:10.5px;color:var(--text-muted);">
            chunk #${String(focused.chunk_id).padStart(4, '0')} · cos ${focused.similarity.toFixed(3)}
          </span>
        </div>
        <p style="font-size:12.5px;line-height:19px;color:var(--text-primary);">
          "${escapeHtml(focused.content.slice(0, 240))}${focused.content.length > 240 ? '…' : ''}"
        </p>
      `;
    } else {
      this.previewEl.style.display = 'none';
    }
  }
}
