# Muòn

Motor de **busca semântica 100% local e offline** e **Mapa de Grafos Semântico** para documentos pessoais (`.pdf`, `.md`, `.txt`) no Linux, construído com Python, `pywebview` (WebKitGTK), `sqlite-vec`, `FTS5` e `ONNX Runtime` (`fastembed`).

## Características

- **100% Local & Offline:** Sem nuvem, sem telemetria e sem chat de IA. Seus documentos nunca saem da máquina.
- **Busca Híbrida (RRF):** Combina similaridade vetorial (`sqlite-vec` cosseno) + busca lexical (`SQLite FTS5` BM25 insensível a acentos) via *Reciprocal Rank Fusion*.
- **Preview Contextual Instantâneo:** Exibe o parágrafo anterior, o trecho selecionado e o parágrafo seguinte direto do SQLite, com abertura na página exata do PDF (`okular`, `evince`, `zathura`).
- **Mapa de Grafos Semântico:** Grafo Local, Grafo da Busca Atual e Grafo Global renderizados em Canvas 2D (`force-graph`) com centróides L2-normalizados.
- **Quick Search Global (`Alt + Espaço`):** Modal flutuante estilo Spotlight acionável via Unix Domain Socket (`muon --quick-search`) compatível com Wayland e X11.

## Comandos Rápidos

```bash
make build-ui   # Compila o frontend estático em ui/dist
make run        # Inicia o aplicativo desktop nativo
make test       # Executa testes unitários e de integração (pytest)
make eval       # Executa avaliação semântica (Recall@5, MRR e latência p95)
```
