import { bridge, type IndexStatsDTO } from '../lib/bridge';
import { escapeHtml, iconSvg, muonBrandSvg } from '../lib/icons';

export interface WorkspaceTab {
  id: string;
  view: 'search' | 'graph' | 'indexing';
  query: string;
  label: string;
}

export interface TitlebarProps {
  tabs: WorkspaceTab[];
  activeTabId: string;
  stats: IndexStatsDTO;
  liveProgressFile: string;
  onSelectTab: (tabId: string) => void;
  onCloseTab: (tabId: string) => void;
  onNewSearchTab: () => void;
}

export function renderTitlebar(host: HTMLElement, props: TitlebarProps): void {
  const numFmt = new Intl.NumberFormat('pt-BR');
  const isIndexing = Boolean(props.liveProgressFile) || props.stats.indexer_status === 'indexing';
  const statusText = isIndexing
    ? `Indexando · ${props.liveProgressFile || props.stats.current_file || 'lote local'}`
    : `Indexado · ${numFmt.format(props.stats.total_docs)} docs · SQLite ${numFmt.format(props.stats.total_chunks)} chunks · Offline`;

  host.innerHTML = `
    <header class="titlebar">
      <div class="titlebar-left">
        <div class="brand-cluster pywebview-drag-region">
          ${muonBrandSvg(18)}
          <span class="brand-name">Muòn</span>
          <span class="brand-ver">v0.4</span>
        </div>
        <nav class="tabs-bar" aria-label="Abas abertas">
          ${props.tabs
            .map((t) => {
              const isAct = t.id === props.activeTabId;
              return `
                <div class="tab-pill ${isAct ? 'active' : ''}" data-tab-id="${escapeHtml(t.id)}" role="tab" tabindex="0" aria-selected="${isAct}">
                  ${isAct ? '<span class="tab-dot"></span>' : ''}
                  <span class="tab-label">${escapeHtml(t.label)}</span>
                  ${
                    props.tabs.length > 1
                      ? `<button type="button" class="tab-close" data-close-tab="${escapeHtml(t.id)}" aria-label="Fechar aba">${iconSvg('close', 11)}</button>`
                      : ''
                  }
                </div>
              `;
            })
            .join('')}
          <button type="button" class="tab-new-btn" id="btn-new-tab" title="Nova aba de busca" aria-label="Nova busca">
            ${iconSvg('plus', 14)}
          </button>
        </nav>
      </div>

      <div class="titlebar-drag-spacer pywebview-drag-region"></div>

      <div class="titlebar-right">
        <div class="status-pill" title="Banco local: ${escapeHtml(props.stats.db_path)}">
          <span class="status-dot ${isIndexing ? 'indexing' : ''}"></span>
          <span>${escapeHtml(statusText)}</span>
        </div>
        <div class="win-controls">
          <button type="button" class="win-btn" data-win="minimize" aria-label="Minimizar">${iconSvg('minimize', 13)}</button>
          <button type="button" class="win-btn" data-win="toggle_maximize" aria-label="Maximizar">${iconSvg('maximize', 12)}</button>
          <button type="button" class="win-btn close" data-win="close" aria-label="Fechar">${iconSvg('close', 14)}</button>
        </div>
      </div>
    </header>
  `;

  host.querySelectorAll<HTMLElement>('[data-tab-id]').forEach((el) => {
    el.addEventListener('click', (e) => {
      if ((e.target as HTMLElement).closest('[data-close-tab]')) return;
      const id = el.dataset.tabId;
      if (id) props.onSelectTab(id);
    });
  });

  host.querySelectorAll<HTMLButtonElement>('[data-close-tab]').forEach((btn) => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const id = btn.dataset.closeTab;
      if (id) props.onCloseTab(id);
    });
  });

  host.querySelector('#btn-new-tab')?.addEventListener('click', () => props.onNewSearchTab());

  host.querySelectorAll<HTMLButtonElement>('[data-win]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const act = btn.dataset.win as 'minimize' | 'toggle_maximize' | 'close';
      void bridge.windowAction(act);
    });
  });
}
