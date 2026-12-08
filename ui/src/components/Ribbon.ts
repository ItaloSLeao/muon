import { iconSvg } from '../lib/icons';

export type ActiveSection = 'search' | 'graph' | 'indexing';

export interface RibbonProps {
  active: ActiveSection;
  onNavigate: (section: ActiveSection) => void;
  onOpenQuickSearch: () => void;
}

export function renderRibbon(host: HTMLElement, props: RibbonProps): void {
  host.innerHTML = `
    <aside class="activity-ribbon" aria-label="Navegação principal">
      <div class="ribbon-group">
        <button type="button" class="ribbon-btn ${props.active === 'search' ? 'active' : ''}" data-nav="search" title="Busca Semântica (Ctrl+1)" aria-label="Busca Semântica">
          ${iconSvg('search', 18)}
        </button>
        <button type="button" class="ribbon-btn ${props.active === 'graph' ? 'active' : ''}" data-nav="graph" title="Mapa de Grafos Semântico (Ctrl+2 / Ctrl+G)" aria-label="Mapa de Grafos">
          ${iconSvg('graph', 18)}
        </button>
        <button type="button" class="ribbon-btn ${props.active === 'indexing' ? 'active' : ''}" data-nav="indexing" title="Pastas, Motor Offline & SQLite (Ctrl+3)" aria-label="Pastas e Indexador">
          ${iconSvg('folder', 18)}
        </button>
      </div>
      <div class="ribbon-group">
        <button type="button" class="ribbon-btn" id="ribbon-quick-btn" title="Quick Search Flutuante (Ctrl+K / Alt+Espaço)" aria-label="Busca Rápida">
          ${iconSvg('sparkles', 17)}
        </button>
        <button type="button" class="ribbon-btn" data-nav="indexing" title="Configurações do Motor Local" aria-label="Configurações">
          ${iconSvg('settings', 18)}
        </button>
      </div>
    </aside>
  `;

  host.querySelectorAll<HTMLButtonElement>('[data-nav]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.dataset.nav as ActiveSection;
      props.onNavigate(target);
    });
  });

  host.querySelector('#ribbon-quick-btn')?.addEventListener('click', () => {
    props.onOpenQuickSearch();
  });
}
