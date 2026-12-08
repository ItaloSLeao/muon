import { bridge, type IndexStatsDTO } from '../lib/bridge';
import { escapeHtml, iconSvg } from '../lib/icons';

export interface LiveProgressState {
  current_file: string;
  current_page: number;
  total_pages: number;
  queue_remaining: number;
  status: string;
}

export interface IndexingViewProps {
  stats: IndexStatsDTO;
  liveProgress: LiveProgressState | null;
  onRefreshStats: () => Promise<void>;
  onPickFolder: () => Promise<void>;
}

export async function renderIndexingView(
  host: HTMLElement,
  props: IndexingViewProps
): Promise<void> {
  const numFmt = new Intl.NumberFormat('pt-BR');
  const s = props.stats;
  const mbSize = (s.db_size_bytes / (1024 * 1024)).toFixed(s.db_size_bytes > 10 * 1024 * 1024 ? 0 : 1);
  const shortModel = s.model_name.split('/').pop() || s.model_name;
  const ignoreRes = await bridge.getSearchIgnore();

  const prog = props.liveProgress;
  const isBusy = Boolean(prog && prog.status === 'indexing' && prog.current_file);
  let pct = 100;
  let jobTitle = 'Índice SQLite sincronizado e pronto para buscas offline';
  if (isBusy && prog) {
    if (prog.total_pages > 0) {
      pct = Math.max(8, Math.round((prog.current_page / prog.total_pages) * 100));
      jobTitle = `Processando: ${prog.current_file} — ${prog.current_page}/${prog.total_pages} páginas`;
    } else {
      pct = 62;
      jobTitle = `Processando: ${prog.current_file}`;
    }
  } else if (s.indexer_paused) {
    pct = 0;
    jobTitle = 'Indexador em segundo plano pausado pelo usuário';
  }

  host.innerHTML = `
    <main class="indexing-dashboard">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;">
        <div>
          <h1 class="page-title">Motor Offline, Pastas Monitoradas &amp; Base SQLite</h1>
          <p class="mono" style="font-size:11px;color:var(--text-muted);margin-top:3px;">
            DB: ${escapeHtml(s.db_path)} · Execução 100% local sem telemetria ou chamadas externas
          </p>
        </div>
        <div class="status-pill" style="color:var(--status-online);padding:6px 12px;">
          ${iconSvg('cpu', 14)}
          <span>ONNX Runtime · CPU (${s.model_loaded ? 'Sessão Ativa em RAM' : 'Lazy-Load Standby'}) · 0 bytes de rede</span>
        </div>
      </div>

      ${
        s.model_mismatch
          ? `
          <div class="realtime-indexer-card" style="border-color:var(--status-warning);flex-direction:row;justify-content:space-between;align-items:center;">
            <div>
              <strong style="color:var(--status-warning);font-size:13px;">Troca de modelo de embedding detectada</strong>
              <p style="font-size:12px;color:var(--text-secondary);">O modelo configurado (${escapeHtml(s.model_name)}) difere dos vetores gravados no banco. Reindexe para restaurar as buscas.</p>
            </div>
            <button type="button" class="btn-primary" id="btn-reindex-mismatch">Reindexar Base com Novo Modelo</button>
          </div>
          `
          : ''
      }

      ${
        s.needs_ocr_docs > 0
          ? `
          <div style="padding:8px 14px;background:var(--status-warning-soft);border:1px solid rgba(251,191,36,0.35);border-radius:var(--radius-sm);font-size:12px;color:var(--status-warning);">
            Aviso: ${s.needs_ocr_docs} arquivo(s) PDF aparentam ser digitalizações sem camada de texto (&lt; 30 caracteres/página) e foram marcados como <span class="mono">needs_ocr</span>.
          </div>
          `
          : ''
      }

      <!-- 4 KPI Cards -->
      <section class="kpi-grid" aria-label="Métricas da base local">
        <div class="kpi-card">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="section-overline muted">ARQUIVOS INDEXADOS</span>
            <span class="kbd-badge">Local</span>
          </div>
          <span class="kpi-value">${numFmt.format(s.total_docs)}</span>
          <span class="mono" style="font-size:11px;color:var(--text-secondary);">
            ${s.ext_counts.pdf ?? 0} PDF · ${s.ext_counts.md ?? 0} MD · ${s.ext_counts.txt ?? 0} TXT
          </span>
        </div>

        <div class="kpi-card">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="section-overline muted">CHUNKS VETORIZADOS</span>
            <span class="kbd-badge">float32</span>
          </div>
          <span class="kpi-value">${numFmt.format(s.total_chunks)}</span>
          <span class="mono" style="font-size:11px;color:var(--text-secondary);">
            Fatiamento estrutural · overlap ~15%
          </span>
        </div>

        <div class="kpi-card">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="section-overline muted">TAMANHO DO SQLITE</span>
            <span class="kbd-badge">WAL</span>
          </div>
          <span class="kpi-value">${mbSize} MB</span>
          <span class="mono" style="font-size:11px;color:var(--text-secondary);">
            sqlite-vec KNN + FTS5 BM25
          </span>
        </div>

        <div class="kpi-card">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="section-overline muted">MODELO LOCAL ATIVO</span>
            <span class="score-pill-sm">${s.model_dim}d</span>
          </div>
          <span class="kpi-value accent" style="font-size:19px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${escapeHtml(s.model_name)}">
            ${escapeHtml(shortModel)}
          </span>
          <span class="mono" style="font-size:11px;color:var(--text-secondary);">
            ONNX · ${s.model_dim}d · Norma L2
          </span>
        </div>
      </section>

      <!-- Card de Status do Indexador em Tempo Real -->
      <section class="realtime-indexer-card ${isBusy ? 'active' : ''}">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:10px;">
            <span class="status-dot ${isBusy ? 'indexing' : ''}"></span>
            <strong style="font-size:14px;color:var(--text-primary);">${escapeHtml(jobTitle)}</strong>
            ${isBusy ? `<span class="score-pill-sm">${pct}%</span>` : ''}
          </div>

          <div style="display:flex;align-items:center;gap:10px;">
            <span style="display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:var(--radius-xs);background:var(--status-online-soft);color:var(--status-online);font-size:11px;">
              <span class="status-dot"></span>
              ${s.watcher_active ? 'Monitoramento ativo em segundo plano (inotify)' : 'File Watcher em espera'}
            </span>

            <button type="button" class="btn-secondary" id="btn-pause-resume">
              ${iconSvg(s.indexer_paused ? 'play' : 'pause', 13)}
              <span>${s.indexer_paused ? 'Retomar' : 'Pausar'}</span>
            </button>

            <button type="button" class="btn-secondary" id="btn-reindex-all">
              ${iconSvg('refresh', 13)}
              <span>Reindexar Tudo</span>
            </button>
          </div>
        </div>

        <div class="progress-track">
          <div class="progress-fill" style="width:${pct}%;"></div>
        </div>

        <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--text-muted);" class="mono">
          <span>Pipeline incremental: SHA-256 2 níveis → PyMuPDF / MD → ONNX CPU → sqlite-vec upsert</span>
          <span>Fila pendente: ${prog?.queue_remaining ?? s.queue_remaining} tarefa(s)</span>
        </div>
      </section>

      <!-- Lista de Pastas Monitoradas + .searchignore -->
      <div class="indexing-bottom-grid">
        <section class="panel-card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
            <div>
              <h2 class="section-header">PASTAS MONITORADAS</h2>
              <p class="caption-muted">Diretórios locais indexados recursivamente (.pdf, .md, .txt)</p>
            </div>
            <button type="button" class="btn-primary" id="btn-add-folder">
              <span>+ Adicionar Pasta</span>
            </button>
          </div>

          <form id="manual-add-folder-form" style="display:flex;gap:8px;">
            <input
              type="text"
              id="manual-folder-input"
              class="mono"
              placeholder="Adicionar caminho Linux ex: /home/italo/Documentos"
              style="flex:1;padding:7px 10px;background:var(--bg-base);border:1px solid var(--border-subtle);border-radius:var(--radius-sm);font-size:12px;"
            />
            <button type="submit" class="btn-secondary">Indexar</button>
          </form>

          <div style="display:flex;flex-direction:column;gap:8px;overflow-y:auto;">
            ${
              s.folders.length === 0
                ? `<div style="padding:28px;text-align:center;color:var(--text-muted);font-size:12.5px;">Nenhuma pasta monitorada. Adicione um diretório acima.</div>`
                : s.folders
                    .map((f) => {
                      const isOn = f.enabled === 1;
                      return `
                        <div class="folder-row-card">
                          <div style="display:flex;align-items:center;gap:10px;min-width:0;">
                            <span style="color:${isOn ? 'var(--node-md)' : 'var(--text-muted)'};display:inline-flex;">
                              ${iconSvg('folder', 16)}
                            </span>
                            <span class="mono" style="font-size:12px;font-weight:500;color:${isOn ? 'var(--text-primary)' : 'var(--text-muted)'};overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${escapeHtml(f.path)}">
                              ${escapeHtml(f.path)}
                            </span>
                          </div>

                          <div style="display:flex;align-items:center;gap:14px;flex-shrink:0;">
                            <span class="kbd-badge" style="color:var(--text-secondary);">
                              ${f.doc_count} arqs · ${numFmt.format(f.chunk_count)} chunks
                            </span>
                            <span class="caption-muted">
                              ${f.last_scan_at ? `Sync: ${escapeHtml(f.last_scan_at.slice(11, 16))} UTC` : 'Sincronizando...'}
                            </span>
                            <button type="button" class="switch-btn ${isOn ? 'on' : ''}" data-toggle-folder="${f.id}" data-cur-enabled="${isOn ? '1' : '0'}" aria-label="Alternar monitoramento da pasta">
                              <span class="switch-knob"></span>
                            </button>
                            <button type="button" class="icon-btn-sm" data-remove-folder="${f.id}" title="Remover pasta do índice" aria-label="Remover pasta">
                              ${iconSvg('trash', 14)}
                            </button>
                          </div>
                        </div>
                      `;
                    })
                    .join('')
            }
          </div>
        </section>

        <section class="panel-card">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <div style="display:flex;align-items:center;gap:8px;">
              <span style="color:var(--status-online);display:inline-flex;">${iconSvg('shield', 16)}</span>
              <h2 class="section-header">.SEARCHIGNORE (PRIVACIDADE)</h2>
            </div>
            <span class="kbd-badge">sintaxe gitignore</span>
          </div>

          <p class="caption-muted">
            Padrões excluídos antes da leitura em disco — documentos sensíveis nunca entram no índice vetorial.
          </p>

          <textarea id="searchignore-textarea" class="ignore-editor" spellcheck="false">${escapeHtml(ignoreRes.text)}</textarea>

          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="mono" style="font-size:11px;color:var(--text-muted);" id="ignore-save-status">
              ${escapeHtml(ignoreRes.path)}
            </span>
            <button type="button" class="btn-secondary" id="btn-save-ignore">Aplicar Regras</button>
          </div>
        </section>
      </div>
    </main>
  `;

  host.querySelector('#btn-add-folder')?.addEventListener('click', () => {
    void props.onPickFolder();
  });

  host.querySelector('#manual-add-folder-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const inp = host.querySelector<HTMLInputElement>('#manual-folder-input');
    const val = inp?.value.trim();
    if (!val) return;
    await bridge.addWatchedFolder(val);
    await props.onRefreshStats();
  });

  host.querySelector('#btn-pause-resume')?.addEventListener('click', async () => {
    await bridge.controlIndexer(s.indexer_paused ? 'resume' : 'pause');
    await props.onRefreshStats();
  });

  host.querySelector('#btn-reindex-all')?.addEventListener('click', async () => {
    await bridge.controlIndexer('reindex_all');
    await props.onRefreshStats();
  });

  host.querySelector('#btn-reindex-mismatch')?.addEventListener('click', async () => {
    await bridge.controlIndexer('reindex_all');
    await props.onRefreshStats();
  });

  host.querySelectorAll<HTMLButtonElement>('[data-toggle-folder]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const fid = Number(btn.dataset.toggleFolder);
      const cur = btn.dataset.curEnabled === '1';
      await bridge.toggleWatchedFolder(fid, !cur);
      await props.onRefreshStats();
    });
  });

  host.querySelectorAll<HTMLButtonElement>('[data-remove-folder]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const fid = Number(btn.dataset.removeFolder);
      await bridge.removeWatchedFolder(fid);
      await props.onRefreshStats();
    });
  });

  host.querySelector('#btn-save-ignore')?.addEventListener('click', async () => {
    const ta = host.querySelector<HTMLTextAreaElement>('#searchignore-textarea');
    const st = host.querySelector<HTMLElement>('#ignore-save-status');
    if (!ta) return;
    const res = await bridge.saveSearchIgnore(ta.value);
    if (st) {
      st.textContent = `Regras salvas (${res.purged_docs} arquivos removidos do índice)`;
      st.style.color = 'var(--status-online)';
    }
    await props.onRefreshStats();
  });
}
