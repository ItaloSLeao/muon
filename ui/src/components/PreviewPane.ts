import {
  bridge,
  type ChunkContextData,
  type GraphDataDTO,
  type SearchResultItem,
} from '../lib/bridge';
import { escapeHtml, iconSvg, truncateMiddlePath } from '../lib/icons';
import { mountMiniLocalGraph } from './GraphCanvas';

export interface PreviewPaneProps {
  selectedItem: SearchResultItem | null;
  context: ChunkContextData | null;
  localGraph: GraphDataDTO;
  pdfViewerName: string;
  onExpandGraph: (docId: number | null) => void;
  onSelectNeighborDoc: (fileName: string) => void;
}

export function renderPreviewPane(host: HTMLElement, props: PreviewPaneProps): void {
  if (!props.selectedItem) {
    host.innerHTML = `
      <aside class="context-panel">
        <div class="preview-half" style="justify-content:center;align-items:center;text-align:center;color:var(--text-muted);">
          <p style="font-size:12.5px;">Selecione um resultado (↑ / ↓) para inspecionar o trecho completo e suas conexões semânticas locais.</p>
        </div>
        <div class="local-graph-half">
          <div class="local-graph-header">
            <span class="section-overline">GRAFO LOCAL · CONEXÕES</span>
          </div>
          <div class="local-graph-box" style="display:flex;align-items:center;justify-content:center;color:var(--text-muted);font-size:11.5px;">
            Nenhum documento em foco
          </div>
        </div>
      </aside>
    `;
    return;
  }

  const item = props.selectedItem;
  const ctx = props.context;
  const ext = (item.file_ext || 'txt').toLowerCase();
  const pageSuffix = item.page_number
    ? ` · Pág. ${item.page_number}${ctx?.page_count ? `/${ctx.page_count}` : ''}`
    : '';
  const openBtnLabel = item.page_number
    ? `Abrir PDF (Pág. ${item.page_number})`
    : `Abrir ${item.file_name}`;

  const prevHtml = ctx?.prev_chunk
    ? `<p class="adj-chunk">${escapeHtml(ctx.prev_chunk.content)}</p>`
    : '';
  const nextHtml = ctx?.next_chunk
    ? `<p class="adj-chunk">${escapeHtml(ctx.next_chunk.content)}</p>`
    : '';
  const mainContent = ctx?.current_chunk?.content ?? item.content;
  const simPct = Math.round(item.similarity * 100);
  const chunkHeader = `CHUNK #${String(item.chunk_id).padStart(4, '0')}${item.page_number ? ` · PÁG. ${item.page_number}` : ''} · ${simPct}% SIMILAR`;

  host.innerHTML = `
    <aside class="context-panel">
      <section class="preview-half" aria-label="Preview contextual do trecho">
        <div class="preview-file-row">
          <span class="ext-badge ${escapeHtml(ext)}">.${escapeHtml(ext)}</span>
          <span class="preview-filename" title="${escapeHtml(item.file_name)}">${escapeHtml(item.file_name)}</span>
        </div>
        <div class="preview-path" title="${escapeHtml(item.file_path)}">
          ${escapeHtml(truncateMiddlePath(item.file_path, 40) + pageSuffix)}
        </div>
        <div class="preview-cta-row">
          <button type="button" class="btn-primary" id="btn-preview-open" style="flex:1;">
            ${iconSvg('external-link', 13)}
            <span>${escapeHtml(openBtnLabel)}</span>
          </button>
          <button type="button" class="btn-secondary" id="btn-preview-reveal" title="Mostrar pasta no gerenciador de arquivos">
            <span class="mono" style="font-size:11px;">${escapeHtml(ext === 'pdf' ? props.pdfViewerName : 'Pasta')}</span>
          </button>
        </div>

        <div class="doc-context-reader">
          ${prevHtml}
          <div class="focused-chunk">
            <span class="focused-chunk-meta">${escapeHtml(chunkHeader)}</span>
            <p class="focused-chunk-text">${escapeHtml(mainContent)}</p>
          </div>
          ${nextHtml}
        </div>
      </section>

      <section class="local-graph-half" aria-label="Grafo local de conexões semânticas">
        <div class="local-graph-header">
          <span class="section-overline">GRAFO LOCAL · CONEXÕES</span>
          <button type="button" class="rc-action-btn" id="btn-expand-local-graph" style="color:var(--accent-primary);">
            <span>Expandir Grafo ↗</span>
          </button>
        </div>
        <div class="local-graph-box" id="mini-local-graph-host"></div>
      </section>
    </aside>
  `;

  host.querySelector('#btn-preview-open')?.addEventListener('click', () => {
    void bridge.openDocument(item.file_path, item.page_number);
  });

  host.querySelector('#btn-preview-reveal')?.addEventListener('click', () => {
    void bridge.revealInFileManager(item.file_path);
  });

  host.querySelector('#btn-expand-local-graph')?.addEventListener('click', () => {
    props.onExpandGraph(item.document_id);
  });

  const miniHost = host.querySelector<HTMLElement>('#mini-local-graph-host');
  if (miniHost) {
    mountMiniLocalGraph(miniHost, props.localGraph, item.document_id, (node) => {
      if (node.document_id && node.document_id !== item.document_id) {
        props.onSelectNeighborDoc(node.label);
      }
    });
  }
}
