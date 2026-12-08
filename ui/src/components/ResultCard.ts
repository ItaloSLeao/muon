import type { SearchResultItem } from '../lib/bridge';
import { escapeHtml, iconSvg } from '../lib/icons';

function highlightQueryTerms(text: string, query: string): string {
  const safe = escapeHtml(text);
  const terms = query
    .toLowerCase()
    .split(/[^\p{L}\p{N}]+/u)
    .filter((w) => w.length >= 4)
    .slice(0, 8);
  if (!terms.length) return safe;

  const escapedTerms = terms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const regex = new RegExp(`(${escapedTerms.join('|')})`, 'giu');
  return safe.replace(regex, '<mark>$1</mark>');
}

export function formatBreadcrumb(item: SearchResultItem): string {
  if (item.page_number && item.section_heading && !item.section_heading.startsWith('Pág.')) {
    return `Pág. ${item.page_number} · ${item.section_heading}`;
  }
  if (item.page_number) {
    return `Pág. ${item.page_number}`;
  }
  if (item.section_heading) {
    return `# ${item.section_heading}`;
  }
  return `Trecho #${item.chunk_index + 1}`;
}

export function renderResultCardHtml(
  item: SearchResultItem,
  isSelected: boolean,
  query: string
): string {
  const ext = (item.file_ext || 'txt').toLowerCase();
  const simPct = Math.round(item.similarity * 100);
  const bread = formatBreadcrumb(item);
  const openLabel = item.page_number
    ? `Abrir na pág. ${item.page_number}`
    : ext === 'md'
      ? 'Abrir seção no Markdown'
      : 'Abrir arquivo';

  const extraTag =
    item.extra_matches_count > 0
      ? `<span class="mode-badge">+ ${item.extra_matches_count} trechos neste arquivo</span>`
      : '';

  return `
    <article
      class="result-card ${isSelected ? 'selected' : ''}"
      data-chunk-id="${item.chunk_id}"
      data-doc-id="${item.document_id}"
      tabindex="0"
    >
      <div class="rc-header">
        <div class="rc-title-group">
          <span class="ext-badge ${escapeHtml(ext)}">.${escapeHtml(ext)}</span>
          <span class="rc-filename" title="${escapeHtml(item.file_name)}">${escapeHtml(item.file_name)}</span>
          <span class="rc-breadcrumb" title="${escapeHtml(bread)}">${escapeHtml(bread)}</span>
        </div>
        <span class="similarity-pill">${simPct}%</span>
      </div>

      <div class="rc-snippet">${highlightQueryTerms(item.content, query)}</div>

      <div class="rc-footer">
        <div class="rc-actions">
          <button type="button" class="rc-action-btn primary-act" data-act="open" data-chunk-id="${item.chunk_id}">
            ${iconSvg('external-link', 12)}
            <span>${escapeHtml(openLabel)}</span>
          </button>
          <button type="button" class="rc-action-btn" data-act="graph" data-doc-id="${item.document_id}">
            ${iconSvg('graph', 12)}
            <span>Ver no Grafo</span>
          </button>
          <button type="button" class="rc-action-btn" data-act="copy" data-chunk-id="${item.chunk_id}">
            ${iconSvg('copy', 12)}
            <span>Copiar</span>
          </button>
          ${extraTag}
        </div>
        <span class="rc-meta">chunk #${String(item.chunk_id).padStart(4, '0')} · cos ${item.similarity.toFixed(3)}</span>
      </div>
    </article>
  `;
}
