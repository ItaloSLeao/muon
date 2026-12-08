import './styles/app.css';
import { bridge, type IndexStatsDTO } from './lib/bridge';
import { renderRibbon, type ActiveSection } from './components/Ribbon';
import { renderTitlebar, type WorkspaceTab } from './components/Titlebar';
import { QuickSearchController } from './components/QuickSearch';
import { SearchViewController, type SearchViewState } from './views/SearchView';
import { GraphViewController } from './views/GraphView';
import { renderIndexingView, type LiveProgressState } from './views/IndexingView';
import { renderOnboardingView } from './views/OnboardingView';

class MuonApp {
  private titlebarHost!: HTMLElement;
  private ribbonHost!: HTMLElement;
  private stageHost!: HTMLElement;

  private tabs: WorkspaceTab[] = [
    { id: 'tab-1', view: 'search', query: '', label: 'Nova Busca' },
  ];
  private activeTabId = 'tab-1';
  private activeSection: ActiveSection = 'search';

  private stats: IndexStatsDTO = {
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
  };

  private liveProgress: LiveProgressState | null = null;
  private searchStates = new Map<string, SearchViewState>();
  private searchCtrl: SearchViewController | null = null;
  private graphCtrl: GraphViewController | null = null;
  private quickSearch!: QuickSearchController;

  public async boot(): Promise<void> {
    const app = document.getElementById('app')!;
    app.innerHTML = `
      <div id="titlebar-root"></div>
      <div class="workspace-shell">
        <div id="ribbon-root"></div>
        <div class="view-stage" id="stage-root"></div>
      </div>
    `;

    this.titlebarHost = document.getElementById('titlebar-root')!;
    this.ribbonHost = document.getElementById('ribbon-root')!;
    this.stageHost = document.getElementById('stage-root')!;

    this.quickSearch = new QuickSearchController({
      onOpenInGraph: (q) => {
        this.setCurrentQuery(q);
        this.navigate('graph');
      },
      onJumpToMainSearch: (q, chunkId) => {
        this.setCurrentQuery(q);
        this.navigate('search');
        this.searchCtrl?.setQueryAndSearch(q, chunkId);
      },
    });

    this.bindGlobalShortcuts();
    this.bindBackendEvents();

    await this.refreshStats(false);
    this.renderChrome();
    await this.renderActiveStage();

    const params = new URLSearchParams(window.location.search);
    if (params.get('quick_search') === '1') {
      this.quickSearch.open();
    }
  }

  private getActiveTab(): WorkspaceTab {
    return this.tabs.find((t) => t.id === this.activeTabId) || this.tabs[0];
  }

  private getOrCreateSearchState(tab: WorkspaceTab): SearchViewState {
    let st = this.searchStates.get(tab.id);
    if (!st) {
      st = {
        query: tab.query,
        mode: 'hybrid',
        minSimilarity: 0.72,
        selectedExts: new Set(['pdf', 'md', 'txt']),
        selectedFolderIds: new Set(),
        sortBy: 'relevance',
        groupByFile: false,
        sidebarCollapsed: false,
      };
      this.searchStates.set(tab.id, st);
    }
    return st;
  }

  private formatTabLabel(view: ActiveSection, query: string): string {
    const q = query.trim();
    if (view === 'indexing') return 'Motor Local & Pastas (SQLite)';
    if (view === 'graph') {
      return q ? `Grafo: "${q.slice(0, 22)}${q.length > 22 ? '…' : ''}"` : 'Mapa de Grafos';
    }
    return q ? `Busca: "${q.slice(0, 22)}${q.length > 22 ? '…' : ''}"` : 'Nova Busca';
  }

  private setCurrentQuery(query: string): void {
    const tab = this.getActiveTab();
    tab.query = query;
    tab.label = this.formatTabLabel(tab.view, query);
    const st = this.getOrCreateSearchState(tab);
    st.query = query;
    this.renderChrome();
  }

  private navigate(section: ActiveSection): void {
    this.activeSection = section;
    const tab = this.getActiveTab();
    tab.view = section;
    tab.label = this.formatTabLabel(section, tab.query);
    this.renderChrome();
    void this.renderActiveStage();
  }

  private renderChrome(): void {
    renderTitlebar(this.titlebarHost, {
      tabs: this.tabs,
      activeTabId: this.activeTabId,
      stats: this.stats,
      liveProgressFile: this.liveProgress?.current_file || '',
      onSelectTab: (tabId) => {
        this.activeTabId = tabId;
        const tab = this.getActiveTab();
        this.activeSection = tab.view;
        this.renderChrome();
        void this.renderActiveStage();
      },
      onCloseTab: (tabId) => {
        if (this.tabs.length <= 1) return;
        this.tabs = this.tabs.filter((t) => t.id !== tabId);
        this.searchStates.delete(tabId);
        if (this.activeTabId === tabId) {
          this.activeTabId = this.tabs[this.tabs.length - 1].id;
          this.activeSection = this.getActiveTab().view;
        }
        this.renderChrome();
        void this.renderActiveStage();
      },
      onNewSearchTab: () => {
        const id = `tab-${Date.now()}`;
        this.tabs.push({ id, view: 'search', query: '', label: 'Nova Busca' });
        this.activeTabId = id;
        this.activeSection = 'search';
        this.renderChrome();
        void this.renderActiveStage();
        window.setTimeout(() => this.searchCtrl?.focusSearchInput(), 40);
      },
    });

    renderRibbon(this.ribbonHost, {
      active: this.activeSection,
      onNavigate: (sec) => this.navigate(sec),
      onOpenQuickSearch: () => this.quickSearch.open(this.getActiveTab().query),
    });
  }

  private async renderActiveStage(): Promise<void> {
    this.graphCtrl?.destroy();
    this.graphCtrl = null;
    this.searchCtrl = null;

    // Onboarding quando ainda não há nenhuma pasta monitorada (exceto na aba explícita de Indexação)
    if (this.stats.folders.length === 0 && this.activeSection === 'search') {
      renderOnboardingView(this.stageHost, {
        onPickFolder: () => void this.pickAndAddFolder(),
        onAddManualPath: (p) => void this.addFolderPath(p),
      });
      return;
    }

    const tab = this.getActiveTab();

    if (this.activeSection === 'search') {
      const st = this.getOrCreateSearchState(tab);
      this.searchCtrl = new SearchViewController(this.stageHost, st, this.stats, {
        onQueryChanged: (q) => {
          tab.query = q;
          tab.label = this.formatTabLabel('search', q);
          this.renderChrome();
        },
        onOpenGraphForQuery: (q) => {
          this.setCurrentQuery(q);
          this.navigate('graph');
        },
        onOpenGraphForDoc: (docName) => {
          const stem = docName.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ');
          this.setCurrentQuery(stem);
          this.searchCtrl?.setQueryAndSearch(stem);
        },
      });
      return;
    }

    if (this.activeSection === 'graph') {
      this.graphCtrl = new GraphViewController(this.stageHost, {
        initialQuery: tab.query,
        onQueryChanged: (q) => {
          tab.query = q;
          tab.label = this.formatTabLabel('graph', q);
          const st = this.getOrCreateSearchState(tab);
          st.query = q;
          this.renderChrome();
        },
      });
      return;
    }

    await renderIndexingView(this.stageHost, {
      stats: this.stats,
      liveProgress: this.liveProgress,
      onRefreshStats: () => this.refreshStats(true),
      onPickFolder: () => this.pickAndAddFolder(),
    });
  }

  private async pickAndAddFolder(): Promise<void> {
    const res = await bridge.pickFolderDialog();
    if (res.path) {
      await this.addFolderPath(res.path);
    }
  }

  private async addFolderPath(path: string): Promise<void> {
    await bridge.addWatchedFolder(path);
    await this.refreshStats(true);
    if (this.activeSection === 'search') {
      await this.renderActiveStage();
    }
  }

  private async refreshStats(rerenderView = false): Promise<void> {
    try {
      this.stats = await bridge.getIndexStats();
    } catch {
      // Mantém estado anterior
    }
    this.renderChrome();
    this.searchCtrl?.updateStats(this.stats);
    if (rerenderView && this.activeSection === 'indexing') {
      await renderIndexingView(this.stageHost, {
        stats: this.stats,
        liveProgress: this.liveProgress,
        onRefreshStats: () => this.refreshStats(true),
        onPickFolder: () => this.pickAndAddFolder(),
      });
    }
  }

  private bindBackendEvents(): void {
    const onProgress = (ev: Event) => {
      const detail = (ev as CustomEvent<LiveProgressState>).detail;
      this.liveProgress = detail;
      this.renderChrome();
      if (this.activeSection === 'indexing') {
        void renderIndexingView(this.stageHost, {
          stats: this.stats,
          liveProgress: this.liveProgress,
          onRefreshStats: () => this.refreshStats(true),
          onPickFolder: () => this.pickAndAddFolder(),
        });
      }
    };

    const onComplete = () => {
      this.liveProgress = null;
      void this.refreshStats(true);
    };

    const onOpenQuick = () => {
      this.quickSearch.open(this.getActiveTab().query);
    };

    for (const prefix of ['muon', 'nexo']) {
      window.addEventListener(`${prefix}:index-progress`, onProgress);
      window.addEventListener(`${prefix}:index-complete`, onComplete);
      window.addEventListener(`${prefix}:open-quick-search`, onOpenQuick);
    }
  }

  private bindGlobalShortcuts(): void {
    window.addEventListener('keydown', (e) => {
      const ctrl = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();

      if (ctrl && key === 'k') {
        e.preventDefault();
        if (this.quickSearch.isOpen) {
          this.quickSearch.close();
        } else {
          this.quickSearch.open(this.getActiveTab().query);
        }
        return;
      }

      if (this.quickSearch.isOpen) return;

      if (ctrl && key === 'g') {
        e.preventDefault();
        this.navigate('graph');
        return;
      }

      if (ctrl && key === 'o') {
        e.preventDefault();
        void this.pickAndAddFolder();
        return;
      }

      if (ctrl && e.key === '1') {
        e.preventDefault();
        this.navigate('search');
        return;
      }
      if (ctrl && e.key === '2') {
        e.preventDefault();
        this.navigate('graph');
        return;
      }
      if (ctrl && e.key === '3') {
        e.preventDefault();
        this.navigate('indexing');
        return;
      }

      const activeTag = (document.activeElement?.tagName || '').toUpperCase();
      const inEditable = activeTag === 'INPUT' || activeTag === 'TEXTAREA';

      if (this.activeSection === 'search' && !inEditable) {
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          this.searchCtrl?.handleArrowNavigation(1);
        } else if (e.key === 'ArrowUp') {
          e.preventDefault();
          this.searchCtrl?.handleArrowNavigation(-1);
        } else if (e.key === 'Enter') {
          e.preventDefault();
          this.searchCtrl?.openSelectedDocument();
        } else if (e.key === '/') {
          e.preventDefault();
          this.searchCtrl?.focusSearchInput();
        }
      }
    });
  }
}

void new MuonApp().boot();
