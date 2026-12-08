import { escapeHtml, iconSvg } from '../lib/icons';

export interface OnboardingViewProps {
  onPickFolder: () => void;
  onAddManualPath: (path: string) => void;
}

export function renderOnboardingView(host: HTMLElement, props: OnboardingViewProps): void {
  host.innerHTML = `
    <main class="onboarding-stage">
      <div style="display:flex;flex-direction:column;align-items:center;gap:14px;">
        <svg width="88" height="88" viewBox="0 0 88 88" fill="none" aria-hidden="true">
          <rect x="4" y="4" width="80" height="80" rx="20" fill="#15181E" stroke="#272C37"/>
          <circle cx="44" cy="44" r="24" stroke="#272C37" stroke-width="1.2" stroke-dasharray="4 4"/>
          <line x1="44" y1="44" x2="25" y2="27" stroke="#8B5CF6" stroke-width="1.8" stroke-opacity="0.7"/>
          <line x1="44" y1="44" x2="64" y2="28" stroke="#38BDF8" stroke-width="1.8" stroke-opacity="0.7"/>
          <line x1="44" y1="44" x2="61" y2="62" stroke="#34D399" stroke-width="1.8" stroke-opacity="0.7"/>
          <circle cx="25" cy="27" r="4.5" fill="#A78BFA"/>
          <circle cx="64" cy="28" r="4.5" fill="#38BDF8"/>
          <circle cx="61" cy="62" r="4" fill="#34D399"/>
          <circle cx="44" cy="44" r="8" fill="#F8FAFC" stroke="#8B5CF6" stroke-width="3"/>
        </svg>

        <span class="similarity-pill" style="border-color:var(--border-active);">
          100% LOCAL &amp; OFFLINE · SQLITE-VEC + ONNX CPU
        </span>

        <h1 style="font-size:22px;font-weight:600;line-height:30px;color:var(--text-primary);">
          Bem-vindo ao Muòn — busca pelo sentido nos seus arquivos
        </h1>

        <p style="max-width:620px;color:var(--text-secondary);font-size:14px;line-height:22px;">
          Nenhuma pasta foi indexada ainda. Conecte seus diretórios locais para encontrar parágrafos exatos em PDFs, notas Markdown e textos sem depender de nuvem ou chat de IA.
        </p>
      </div>

      <section class="onboarding-steps-grid" aria-label="Como funciona em 3 passos">
        <div class="step-card">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="mono" style="font-size:11px;font-weight:700;color:var(--text-muted);">PASSO 01</span>
            <span style="color:var(--node-pdf);">${iconSvg('folder-plus', 18)}</span>
          </div>
          <h2 style="font-size:14px;font-weight:600;color:var(--text-primary);">Escolher pastas locais</h2>
          <p style="font-size:12px;line-height:17px;color:var(--text-secondary);">
            Aponte diretórios como <span class="mono">~/Livros</span>, <span class="mono">~/Vault</span> ou <span class="mono">~/Documentos</span>. Pastas sensíveis ficam protegidas pelo <span class="mono">.searchignore</span>.
          </p>
        </div>

        <div class="step-card">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="mono" style="font-size:11px;font-weight:700;color:var(--text-muted);">PASSO 02</span>
            <span style="color:var(--node-md);">${iconSvg('cpu', 18)}</span>
          </div>
          <h2 style="font-size:14px;font-weight:600;color:var(--text-primary);">Gerar embeddings locais</h2>
          <p style="font-size:12px;line-height:17px;color:var(--text-secondary);">
            O motor extrai páginas e seções, calcula vetores normalizados em CPU via ONNX e grava tudo em um único banco SQLite WAL.
          </p>
        </div>

        <div class="step-card">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="mono" style="font-size:11px;font-weight:700;color:var(--text-muted);">PASSO 03</span>
            <span style="color:var(--node-txt);">${iconSvg('sparkles', 18)}</span>
          </div>
          <h2 style="font-size:14px;font-weight:600;color:var(--text-primary);">Buscar pelo significado</h2>
          <p style="font-size:12px;line-height:17px;color:var(--text-secondary);">
            Pesquise conceitos ou cole parágrafos inteiros, abra PDFs direto na página exata e navegue pelo Mapa de Grafos Semântico.
          </p>
        </div>
      </section>

      <div style="display:flex;flex-direction:column;align-items:center;gap:12px;">
        <button type="button" class="btn-primary" id="btn-onboarding-pick" style="padding:12px 22px;font-size:14px;">
          ${iconSvg('folder-plus', 18)}
          <span>Selecionar Pastas para Indexar</span>
        </button>

        <form id="onboarding-manual-form" style="display:flex;gap:8px;align-items:center;">
          <input
            type="text"
            id="onboarding-path-input"
            class="mono"
            placeholder="/home/usuario/Documentos"
            style="width:280px;padding:6px 10px;background:var(--bg-elevated);border:1px solid var(--border-subtle);border-radius:var(--radius-sm);font-size:12px;"
          />
          <button type="submit" class="btn-secondary">Adicionar Caminho</button>
        </form>

        <span class="mono" style="font-size:11px;color:var(--text-muted);">
          Atalho rápido: ${escapeHtml('Ctrl + O')} · Tudo permanece em ~/.local/share/muon/muon.db
        </span>
      </div>
    </main>
  `;

  host.querySelector('#btn-onboarding-pick')?.addEventListener('click', () => props.onPickFolder());
  host.querySelector('#onboarding-manual-form')?.addEventListener('submit', (e) => {
    e.preventDefault();
    const inp = host.querySelector<HTMLInputElement>('#onboarding-path-input');
    const val = inp?.value.trim();
    if (val) props.onAddManualPath(val);
  });
}
