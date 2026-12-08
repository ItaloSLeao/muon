import { bridge, type GraphDataDTO, type GraphNodeDTO } from '../lib/bridge';
import { escapeHtml, iconSvg } from '../lib/icons';
import {
  mountFullSemanticGraph,
  type FullGraphController,
} from '../components/GraphCanvas';

export interface GraphViewProps {
  initialQuery: string;
  onQueryChanged: (q: string) => void;
}

export class GraphViewController {
  private host: HTMLElement;
  private mode: 'query' | 'global' = 'query';
  private query: string;
  private minSimilarity = 0.74;
  private showLabels = true;
  private groupByFolder = true;
  private directNeighborsOnly = false;
  private repulsionStrength = 0.68;
  private linkDistance = 140;
  private drawerCollapsed = false;

  private data: GraphDataDTO = { nodes: [], edges: [], clusters: [] };
  private selectedNode: GraphNodeDTO | null = null;
  private graphCtrl: FullGraphController | null = null;
  private onQueryChanged: (q: string) => void;
  private debounceTimer: number | null = null;

  constructor(host: HTMLElement, props: GraphViewProps) {
    this.host = host;
    this.query = props.initialQuery;
    this.onQueryChanged = props.onQueryChanged;
    if (!this.query.trim()) {
      this.mode = 'global';
    }
    this.mountLayout();
    void this.reloadGraphData();
  }

  public destroy(): void {
    this.graphCtrl?.destroy();
    this.graphCtrl = null;
  }

  private mountLayout(): void {
    this.host.innerHTML = `
      <div class="graph-view-container">
        <div class="graph-canvas-host" id="full-graph-canvas-host"></div>

        <!-- Barra Flutuante Superior Central -->
        <div class="floating-top-graph-bar">
          <div class="graph-mode-switch">
            <button type="button" class="gm-btn ${this.mode === 'query' ? 'active' : ''}" data-gmode="query">
              Grafo da Busca Atual
            </button>
            <button type="button" class="gm-btn ${this.mode === 'global' ? 'active' : ''}" data-gmode="global">
              Grafo Global (Biblioteca)
            </button>
          </div>
          <div style="width:1px;height:22px;background:var(--border-subtle);"></div>
          <div class="graph-live-input-wrap">
            <span style="color:var(--accent-primary);display:inline-flex;">${iconSvg('search', 14)}</span>
            <input
              type="text"
              class="graph-live-input"
              id="graph-query-input"
              placeholder="Recalcular grafo por consulta..."
              value="${escapeHtml(this.query)}"
            />
            <span class="kbd-badge" id="graph-counts-badge">0 nós · 0 arestas</span>
          </div>
        </div>

        <!-- Card Flutuante de Inspeção do Nó Selecionado -->
        <div id="graph-inspection-host"></div>

        <!-- Painel Flutuante de Controles (Canto Superior Direito, estilo Obsidian) -->
        <aside class="graph-controls-drawer" id="graph-drawer-host"></aside>

        <!-- Legenda Inferior Esquerda -->
        <div class="graph-legend-bar" id="graph-legend-host"></div>

        <!-- Controles de Zoom Inferiores Direitos -->
        <div class="graph-zoom-bar">
          <button type="button" class="icon-btn-sm" id="btn-zoom-out" title="Reduzir zoom" aria-label="Zoom out">${iconSvg('minimize', 13)}</button>
          <span class="kbd-badge" id="graph-zoom-pct" style="color:var(--text-primary);">100%</span>
          <button type="button" class="icon-btn-sm" id="btn-zoom-in" title="Aumentar zoom" aria-label="Zoom in">${iconSvg('plus', 13)}</button>
          <div style="width:1px;height:16px;background:var(--border-subtle);margin:0 2px;"></div>
          <button type="button" class="rc-action-btn" id="btn-zoom-center" style="border:none;background:transparent;">
            ${iconSvg('crosshair', 13)}
            <span>Centralizar</span>
          </button>
        </div>
      </div>
    `;

    this.renderControlsDrawer();
    this.renderLegend();
    this.renderInspectionCard();

    const canvasHost = this.host.querySelector<HTMLElement>('#full-graph-canvas-host')!;
    this.graphCtrl = mountFullSemanticGraph(canvasHost, this.data, {
      showLabels: this.showLabels,
      directNeighborsOnly: this.directNeighborsOnly,
      minSimilarity: this.minSimilarity,
      repulsionStrength: this.repulsionStrength,
      linkDistance: this.linkDistance,
      selectedNodeId: null,
      onSelectNode: (node) => {
        this.selectedNode = node;
        this.renderInspectionCard();
      },
      onZoomChange: (pct) => {
        const el = this.host.querySelector('#graph-zoom-pct');
        if (el) el.textContent = `${pct}%`;
      },
    });

    this.host.querySelectorAll<HTMLButtonElement>('[data-gmode]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.mode = btn.dataset.gmode as 'query' | 'global';
        this.host.querySelectorAll('[data-gmode]').forEach((b) =>
          b.classList.toggle('active', (b as HTMLElement).dataset.gmode === this.mode)
        );
        void this.reloadGraphData();
      });
    });

    const qInput = this.host.querySelector<HTMLInputElement>('#graph-query-input')!;
    qInput.addEventListener('input', () => {
      this.query = qInput.value;
      this.onQueryChanged(this.query);
      if (this.query.trim() && this.mode !== 'query') {
        this.mode = 'query';
        this.host.querySelectorAll('[data-gmode]').forEach((b) =>
          b.classList.toggle('active', (b as HTMLElement).dataset.gmode === this.mode)
        );
      }
      if (this.debounceTimer !== null) window.clearTimeout(this.debounceTimer);
      this.debounceTimer = window.setTimeout(() => void this.reloadGraphData(), 220);
    });

    this.host.querySelector('#btn-zoom-out')?.addEventListener('click', () => this.graphCtrl?.zoomBy(0.8));
    this.host.querySelector('#btn-zoom-in')?.addEventListener('click', () => this.graphCtrl?.zoomBy(1.25));
    this.host.querySelector('#btn-zoom-center')?.addEventListener('click', () => this.graphCtrl?.centerGraph());
  }

  private renderControlsDrawer(): void {
    const drawer = this.host.querySelector<HTMLElement>('#graph-drawer-host');
    if (!drawer) return;

    if (this.drawerCollapsed) {
      drawer.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span style="font-size:12px;font-weight:600;">Configurações do Grafo</span>
          <button type="button" class="icon-btn-sm" id="btn-toggle-drawer" aria-label="Expandir controles">${iconSvg('chevron-down', 14)}</button>
        </div>
      `;
      drawer.querySelector('#btn-toggle-drawer')?.addEventListener('click', () => {
        this.drawerCollapsed = false;
        this.renderControlsDrawer();
      });
      return;
    }

    drawer.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <span style="font-size:12px;font-weight:600;color:var(--text-primary);">Configurações do Grafo</span>
        <button type="button" class="icon-btn-sm" id="btn-toggle-drawer" aria-label="Recolher controles">${iconSvg('chevron-up', 14)}</button>
      </div>

      <div class="drawer-sim-highlight">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span style="font-size:12px;font-weight:600;">Similaridade Mínima</span>
          <span class="score-pill-sm" id="dr-sim-label">${this.minSimilarity.toFixed(2)}</span>
        </div>
        <input
          type="range"
          class="muon-range"
          id="dr-sim-range"
          min="0.60"
          max="0.95"
          step="0.01"
          value="${this.minSimilarity}"
          aria-label="Similaridade mínima do grafo"
        />
        <span class="caption-muted">Oculta arestas fracas (evita bola de pelos)</span>
      </div>

      <div class="divider-h"></div>

      <div style="display:flex;flex-direction:column;gap:10px;">
        <span class="section-overline muted">EXIBIÇÃO</span>
        <div class="toggle-row">
          <span>Mostrar rótulos</span>
          <button type="button" class="switch-btn ${this.showLabels ? 'on' : ''}" id="tg-labels" aria-label="Mostrar rótulos"><span class="switch-knob"></span></button>
        </div>
        <div class="toggle-row">
          <span>Agrupar por pasta</span>
          <button type="button" class="switch-btn ${this.groupByFolder ? 'on' : ''}" id="tg-folder-group" aria-label="Agrupar por pasta"><span class="switch-knob"></span></button>
        </div>
        <div class="toggle-row">
          <span>Apenas vizinhos diretos</span>
          <button type="button" class="switch-btn ${this.directNeighborsOnly ? 'on' : ''}" id="tg-direct-only" aria-label="Apenas vizinhos diretos"><span class="switch-knob"></span></button>
        </div>
      </div>

      <div class="divider-h"></div>

      <div style="display:flex;flex-direction:column;gap:10px;">
        <span class="section-overline muted">FÍSICA DE FORÇAS</span>
        <div style="display:flex;flex-direction:column;gap:5px;">
          <div style="display:flex;justify-content:space-between;font-size:12px;color:var(--text-secondary);">
            <span>Força de repulsão</span>
            <span class="mono" style="font-size:11px;color:var(--text-muted);" id="dr-rep-lbl">${this.repulsionStrength.toFixed(2)}</span>
          </div>
          <input type="range" class="muon-range" id="dr-rep-range" min="0.20" max="1.40" step="0.04" value="${this.repulsionStrength}" aria-label="Força de repulsão" />
        </div>
        <div style="display:flex;flex-direction:column;gap:5px;">
          <div style="display:flex;justify-content:space-between;font-size:12px;color:var(--text-secondary);">
            <span>Distância das ligações</span>
            <span class="mono" style="font-size:11px;color:var(--text-muted);" id="dr-dist-lbl">${this.linkDistance}px</span>
          </div>
          <input type="range" class="muon-range" id="dr-dist-range" min="70" max="240" step="5" value="${this.linkDistance}" aria-label="Distância das ligações" />
        </div>
      </div>
    `;

    drawer.querySelector('#btn-toggle-drawer')?.addEventListener('click', () => {
      this.drawerCollapsed = true;
      this.renderControlsDrawer();
    });

    const simRange = drawer.querySelector<HTMLInputElement>('#dr-sim-range')!;
    simRange.addEventListener('input', () => {
      this.minSimilarity = Number(simRange.value);
      const lbl = drawer.querySelector('#dr-sim-label');
      if (lbl) lbl.textContent = this.minSimilarity.toFixed(2);
      this.graphCtrl?.updateOptions({ minSimilarity: this.minSimilarity });
      if (this.debounceTimer !== null) window.clearTimeout(this.debounceTimer);
      this.debounceTimer = window.setTimeout(() => void this.reloadGraphData(), 160);
    });

    drawer.querySelector('#tg-labels')?.addEventListener('click', () => {
      this.showLabels = !this.showLabels;
      this.renderControlsDrawer();
      this.graphCtrl?.updateOptions({ showLabels: this.showLabels });
    });

    drawer.querySelector('#tg-folder-group')?.addEventListener('click', () => {
      this.groupByFolder = !this.groupByFolder;
      this.renderControlsDrawer();
      void this.reloadGraphData();
    });

    drawer.querySelector('#tg-direct-only')?.addEventListener('click', () => {
      this.directNeighborsOnly = !this.directNeighborsOnly;
      this.renderControlsDrawer();
      this.graphCtrl?.updateOptions({ directNeighborsOnly: this.directNeighborsOnly });
    });

    const repRange = drawer.querySelector<HTMLInputElement>('#dr-rep-range')!;
    repRange.addEventListener('input', () => {
      this.repulsionStrength = Number(repRange.value);
      const lbl = drawer.querySelector('#dr-rep-lbl');
      if (lbl) lbl.textContent = this.repulsionStrength.toFixed(2);
      this.graphCtrl?.updateOptions({ repulsionStrength: this.repulsionStrength });
    });

    const distRange = drawer.querySelector<HTMLInputElement>('#dr-dist-range')!;
    distRange.addEventListener('input', () => {
      this.linkDistance = Number(distRange.value);
      const lbl = drawer.querySelector('#dr-dist-lbl');
      if (lbl) lbl.textContent = `${this.linkDistance}px`;
      this.graphCtrl?.updateOptions({ linkDistance: this.linkDistance });
    });
  }

  private renderInspectionCard(): void {
    const host = this.host.querySelector<HTMLElement>('#graph-inspection-host');
    if (!host) return;
    if (!this.selectedNode) {
      host.innerHTML = '';
      return;
    }

    const n = this.selectedNode;
    const ext = (n.file_ext || 'txt').toLowerCase();
    const simPct = Math.round((n.similarity || 1) * 100);
    const openLabel = n.best_page ? `Abrir na Pág. ${n.best_page}` : 'Abrir Documento';
    const degree = this.data.edges.filter(
      (e) => e.source === n.id || e.target === n.id
    ).length;

    host.innerHTML = `
      <div class="floating-inspection-card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <div style="display:flex;align-items:center;gap:6px;min-width:0;">
            <span class="ext-badge ${escapeHtml(ext)}">.${escapeHtml(ext)}</span>
            <span style="font-size:12.5px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
              ${escapeHtml(n.label)}
            </span>
          </div>
          <span class="similarity-pill" style="border-color:var(--border-active);">${simPct}%</span>
        </div>

        <div class="mono" style="font-size:11px;color:var(--text-muted);">
          ${n.best_page ? `Pág. ${n.best_page} · ` : ''}${n.chunk_count} chunks · ${degree} vizinhos
        </div>

        ${
          n.best_snippet
            ? `<p style="font-size:11.5px;line-height:17px;color:var(--text-secondary);">"${escapeHtml(n.best_snippet.slice(0, 190))}${n.best_snippet.length > 190 ? '…' : ''}"</p>`
            : ''
        }

        <div style="display:flex;gap:8px;">
          <button type="button" class="btn-primary" id="btn-inspect-open" style="flex:1;">
            <span>${escapeHtml(openLabel)}</span>
          </button>
          <button type="button" class="btn-secondary" id="btn-inspect-neighbors">
            <span>${this.directNeighborsOnly ? 'Mostrar Todos' : 'Focar Vizinhos'}</span>
          </button>
        </div>
      </div>
    `;

    host.querySelector('#btn-inspect-open')?.addEventListener('click', () => {
      if (n.file_path) {
        void bridge.openDocument(n.file_path, n.best_page ?? null);
      }
    });

    host.querySelector('#btn-inspect-neighbors')?.addEventListener('click', () => {
      this.directNeighborsOnly = !this.directNeighborsOnly;
      this.renderControlsDrawer();
      this.renderInspectionCard();
      this.graphCtrl?.updateOptions({ directNeighborsOnly: this.directNeighborsOnly });
    });
  }

  private renderLegend(): void {
    const leg = this.host.querySelector<HTMLElement>('#graph-legend-host');
    if (!leg) return;
    const pdfCount = this.data.nodes.filter((n) => n.file_ext === 'pdf').length;
    const mdCount = this.data.nodes.filter((n) => n.file_ext === 'md').length;
    const txtCount = this.data.nodes.filter((n) => n.file_ext === 'txt').length;
    const belowCount = this.data.nodes.filter(
      (n) => n.file_ext !== 'query' && n.similarity < this.minSimilarity
    ).length;

    leg.innerHTML = `
      ${
        this.mode === 'query'
          ? `<span class="legend-item"><span class="legend-dot" style="background:var(--node-query);border:1.5px solid var(--accent-primary);"></span>Consulta ativa</span>`
          : ''
      }
      <span class="legend-item"><span class="legend-dot" style="background:var(--node-pdf);"></span>.pdf (${pdfCount})</span>
      <span class="legend-item"><span class="legend-dot" style="background:var(--node-md);"></span>.md (${mdCount})</span>
      <span class="legend-item"><span class="legend-dot" style="background:var(--node-txt);"></span>.txt (${txtCount})</span>
      <span class="legend-item"><span class="legend-dot" style="background:var(--text-muted);"></span>Abaixo do limiar (${belowCount})</span>
    `;
  }

  private async reloadGraphData(): Promise<void> {
    if (this.mode === 'query' && this.query.trim()) {
      this.data = await bridge.getQueryGraph(
        this.query.trim(),
        this.minSimilarity,
        25,
        this.groupByFolder
      );
    } else {
      this.data = await bridge.getGlobalGraph(
        this.minSimilarity,
        this.groupByFolder,
        false
      );
    }

    const badge = this.host.querySelector('#graph-counts-badge');
    if (badge) {
      badge.textContent = `${this.data.nodes.length} nós · ${this.data.edges.length} arestas`;
    }

    this.renderLegend();
    this.graphCtrl?.updateData(this.data, {
      minSimilarity: this.minSimilarity,
      showLabels: this.showLabels,
      directNeighborsOnly: this.directNeighborsOnly,
    });
  }
}
