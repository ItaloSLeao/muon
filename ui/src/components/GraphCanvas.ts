import ForceGraph, { type LinkObject, type NodeObject } from 'force-graph';
import type { GraphClusterDTO, GraphDataDTO, GraphNodeDTO } from '../lib/bridge';

export interface CanvasNode extends Omit<NodeObject, 'id'>, GraphNodeDTO {
  id: string;
  x?: number;
  y?: number;
}

export interface CanvasLink extends LinkObject<CanvasNode> {
  similarity: number;
  is_query_edge: boolean;
}

const NODE_COLORS: Record<string, { core: string; halo: string }> = {
  pdf: { core: '#38BDF8', halo: 'rgba(56, 189, 248, 0.18)' },
  md: { core: '#A78BFA', halo: 'rgba(167, 139, 250, 0.18)' },
  txt: { core: '#34D399', halo: 'rgba(52, 211, 153, 0.18)' },
  query: { core: '#F8FAFC', halo: 'rgba(139, 92, 246, 0.28)' },
};

function drawRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number
): void {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
  ctx.closePath();
}

export interface FullGraphOptions {
  showLabels: boolean;
  directNeighborsOnly: boolean;
  minSimilarity: number;
  repulsionStrength: number;
  linkDistance: number;
  selectedNodeId: string | null;
  onSelectNode: (node: GraphNodeDTO | null) => void;
  onZoomChange?: (zoomPct: number) => void;
}

export interface FullGraphController {
  updateData: (data: GraphDataDTO, opts: Partial<FullGraphOptions>) => void;
  updateOptions: (opts: Partial<FullGraphOptions>) => void;
  zoomBy: (factor: number) => void;
  centerGraph: () => void;
  destroy: () => void;
}

export function mountFullSemanticGraph(
  host: HTMLElement,
  initialData: GraphDataDTO,
  initialOptions: FullGraphOptions
): FullGraphController {
  let opts: FullGraphOptions = { ...initialOptions };
  let hoveredId: string | null = null;
  let clusters: GraphClusterDTO[] = initialData.clusters || [];
  let neighborSet = new Set<string>();

  const fg = new ForceGraph<CanvasNode, CanvasLink>(host);
  const width = host.clientWidth || 1200;
  const height = host.clientHeight || 800;

  function recomputeNeighborSet(links: CanvasLink[], focusId: string | null): void {
    neighborSet = new Set<string>();
    if (!focusId) return;
    neighborSet.add(focusId);
    for (const l of links) {
      const s = typeof l.source === 'object' ? String(l.source?.id) : String(l.source);
      const t = typeof l.target === 'object' ? String(l.target?.id) : String(l.target);
      if (s === focusId) neighborSet.add(t);
      if (t === focusId) neighborSet.add(s);
    }
  }

  function toForcePayload(dto: GraphDataDTO) {
    clusters = dto.clusters || [];
    const nodes: CanvasNode[] = dto.nodes.map((n) => ({ ...n }));
    const links: CanvasLink[] = dto.edges.map((e) => ({
      source: e.source,
      target: e.target,
      similarity: e.similarity,
      is_query_edge: e.is_query_edge,
    }));
    recomputeNeighborSet(links, opts.selectedNodeId);
    return { nodes, links };
  }

  fg.width(width)
    .height(height)
    .backgroundColor('rgba(0,0,0,0)')
    .d3AlphaDecay(0.038)
    .d3VelocityDecay(0.32)
    .cooldownTicks(150)
    .onRenderFramePre((ctx, globalScale) => {
      // Desenha halos sutis e rótulos em caixa alta dos clusters semânticos ao fundo
      const currentNodes = fg.graphData().nodes;
      if (!clusters.length || currentNodes.length < 2) return;
      const byId = new Map<string, CanvasNode>();
      for (const n of currentNodes) {
        if (n.id !== undefined) byId.set(String(n.id), n);
      }

      for (const cl of clusters) {
        const pts = cl.node_ids
          .map((id) => byId.get(id))
          .filter((n): n is CanvasNode => Boolean(n && typeof n.x === 'number' && typeof n.y === 'number'));
        if (pts.length < 2) continue;

        let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
        for (const p of pts) {
          minX = Math.min(minX, p.x!);
          maxX = Math.max(maxX, p.x!);
          minY = Math.min(minY, p.y!);
          maxY = Math.max(maxY, p.y!);
        }
        const cx = (minX + maxX) / 2;
        const cy = (minY + maxY) / 2;
        const rx = Math.max(65, (maxX - minX) / 2 + 42);
        const ry = Math.max(50, (maxY - minY) / 2 + 36);

        ctx.save();
        ctx.beginPath();
        ctx.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(139, 92, 246, 0.022)';
        ctx.fill();
        ctx.setLineDash([5 / globalScale, 5 / globalScale]);
        ctx.lineWidth = 1 / globalScale;
        ctx.strokeStyle = 'rgba(39, 44, 55, 0.85)';
        ctx.stroke();

        const fontSize = Math.max(9, 11 / Math.sqrt(globalScale));
        ctx.font = `600 ${fontSize}px "Helvetica Neue", Helvetica, sans-serif`;
        ctx.fillStyle = 'rgba(99, 109, 126, 0.55)';
        ctx.textAlign = 'center';
        ctx.fillText(cl.label.toUpperCase(), cx, minY - 20);
        ctx.restore();
      }
    })
    .linkWidth((link) => {
      const sim = link.similarity || 0.65;
      return link.is_query_edge ? 1.4 + (sim - 0.5) * 3.4 : 0.8 + (sim - 0.5) * 2.2;
    })
    .linkColor((link) => {
      const s = typeof link.source === 'object' ? String(link.source?.id) : String(link.source);
      const t = typeof link.target === 'object' ? String(link.target?.id) : String(link.target);
      if (opts.directNeighborsOnly && opts.selectedNodeId) {
        if (s !== opts.selectedNodeId && t !== opts.selectedNodeId) {
          return 'rgba(99, 109, 126, 0.06)';
        }
      }
      const alpha = Math.min(0.88, Math.max(0.18, (link.similarity - 0.45) * 1.45));
      if (link.is_query_edge) return `rgba(139, 92, 246, ${alpha.toFixed(2)})`;
      return `rgba(148, 158, 176, ${(alpha * 0.65).toFixed(2)})`;
    })
    .nodeCanvasObject((node, ctx, globalScale) => {
      const x = node.x ?? 0;
      const y = node.y ?? 0;
      const nid = String(node.id);
      const isQuery = node.file_ext === 'query';
      const isSelected = nid === opts.selectedNodeId;
      const isHovered = nid === hoveredId;
      const belowSim = !isQuery && node.similarity < opts.minSimilarity;
      const nonNeighborDim =
        opts.directNeighborsOnly && opts.selectedNodeId && !neighborSet.has(nid);
      const isDimmed = belowSim || Boolean(nonNeighborDim);

      const palette = NODE_COLORS[node.file_ext] || NODE_COLORS.txt;
      const radius = isQuery ? 9.5 : isSelected ? 7.5 : 5.8;

      ctx.save();
      if (isDimmed) ctx.globalAlpha = 0.32;

      // Outer halo / glow
      if (isQuery || isSelected || isHovered) {
        ctx.beginPath();
        ctx.arc(x, y, radius + 5, 0, 2 * Math.PI);
        ctx.fillStyle = isQuery ? 'rgba(139, 92, 246, 0.28)' : palette.halo;
        ctx.fill();
        ctx.lineWidth = 1.3 / globalScale;
        ctx.strokeStyle = '#7C5CFF';
        ctx.stroke();
      }

      // Core orb
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, 2 * Math.PI);
      ctx.fillStyle = palette.core;
      ctx.fill();

      if (isQuery) {
        ctx.lineWidth = 2.2 / globalScale;
        ctx.strokeStyle = '#8B5CF6';
        ctx.stroke();
      } else if (isSelected) {
        ctx.lineWidth = 1.8 / globalScale;
        ctx.strokeStyle = '#F8FAFC';
        ctx.stroke();
      }

      // Rótulo estilo Obsidian (exibido conforme zoom > 1.15, toggle ativo ou foco/hover)
      const shouldDrawLabel =
        isQuery || isSelected || isHovered || (opts.showLabels && globalScale >= 0.72) || globalScale > 1.2;

      if (shouldDrawLabel) {
        const label = node.label || '';
        const fontSize = Math.max(8.5, Math.min(12, 10.5 / Math.pow(globalScale, 0.45)));
        ctx.font = `${isQuery || isSelected ? '600' : '400'} ${fontSize}px "FiraCode", "Fira Code", monospace`;
        const textWidth = ctx.measureText(label).width;
        const padX = 5 / globalScale;
        const padY = 2.5 / globalScale;
        const boxW = textWidth + padX * 2;
        const boxH = fontSize + padY * 2;
        const boxX = x - boxW / 2;
        const boxY = y + radius + 5 / globalScale;

        drawRoundedRect(ctx, boxX, boxY, boxW, boxH, 3.5 / globalScale);
        ctx.fillStyle = isQuery || isSelected ? 'rgba(28, 32, 40, 0.94)' : 'rgba(21, 24, 30, 0.84)';
        ctx.fill();

        if (isQuery || isSelected) {
          ctx.lineWidth = 1 / globalScale;
          ctx.strokeStyle = '#7C5CFF';
          ctx.stroke();
        }

        ctx.fillStyle = isQuery || isSelected ? '#E6EAF2' : '#949EB0';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(label, x, boxY + boxH / 2);
      }
      ctx.restore();
    })
    .nodePointerAreaPaint((node, color, ctx) => {
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(node.x ?? 0, node.y ?? 0, 12, 0, 2 * Math.PI);
      ctx.fill();
    })
    .onNodeHover((node) => {
      hoveredId = node?.id !== undefined ? String(node.id) : null;
      host.style.cursor = node ? 'pointer' : 'grab';
    })
    .onNodeClick((node) => {
      if (node.file_ext === 'query') {
        opts.selectedNodeId = null;
        recomputeNeighborSet(fg.graphData().links, null);
        opts.onSelectNode(null);
        return;
      }
      opts.selectedNodeId = String(node.id);
      recomputeNeighborSet(fg.graphData().links, opts.selectedNodeId);
      opts.onSelectNode(node);
    })
    .onBackgroundClick(() => {
      opts.selectedNodeId = null;
      recomputeNeighborSet(fg.graphData().links, null);
      opts.onSelectNode(null);
    })
    .onZoom(({ k }) => {
      opts.onZoomChange?.(Math.round(k * 100));
    });

  function applyForces(): void {
    const charge = fg.d3Force('charge') as { strength?: (v: number) => void } | undefined;
    if (charge?.strength) {
      charge.strength(-Math.round(opts.repulsionStrength * 260));
    }
    const linkForce = fg.d3Force('link') as { distance?: (v: number) => void } | undefined;
    if (linkForce?.distance) {
      linkForce.distance(opts.linkDistance);
    }
  }

  fg.graphData(toForcePayload(initialData));
  applyForces();

  const ro = new ResizeObserver((entries) => {
    for (const entry of entries) {
      const { width: w, height: h } = entry.contentRect;
      if (w > 20 && h > 20) {
        fg.width(w).height(h);
      }
    }
  });
  ro.observe(host);

  window.setTimeout(() => {
    if (fg.graphData().nodes.length > 0) {
      fg.zoomToFit(320, 72);
    }
  }, 180);

  return {
    updateData(newData, nextOpts) {
      opts = { ...opts, ...nextOpts };
      fg.graphData(toForcePayload(newData));
      applyForces();
      fg.d3ReheatSimulation();
      window.setTimeout(() => {
        if (fg.graphData().nodes.length > 0) fg.zoomToFit(280, 72);
      }, 160);
    },
    updateOptions(nextOpts) {
      const physicsChanged =
        (nextOpts.repulsionStrength !== undefined &&
          nextOpts.repulsionStrength !== opts.repulsionStrength) ||
        (nextOpts.linkDistance !== undefined && nextOpts.linkDistance !== opts.linkDistance);
      opts = { ...opts, ...nextOpts };
      recomputeNeighborSet(fg.graphData().links, opts.selectedNodeId);
      if (physicsChanged) {
        applyForces();
        fg.d3ReheatSimulation();
      }
    },
    zoomBy(factor) {
      const cur = fg.zoom();
      const next = Math.min(4.0, Math.max(0.25, cur * factor));
      fg.zoom(next, 180);
    },
    centerGraph() {
      fg.zoomToFit(300, 72);
    },
    destroy() {
      ro.disconnect();
      fg._destructor();
    },
  };
}

export function mountMiniLocalGraph(
  host: HTMLElement,
  data: GraphDataDTO,
  centerDocId: number,
  onNodeClick: (node: GraphNodeDTO) => void
): void {
  host.innerHTML = '';
  if (!data.nodes.length) {
    host.innerHTML = `<div style="display:flex;height:100%;align-items:center;justify-content:center;color:var(--text-muted);font-size:11.5px;">Sem conexões acima do limiar</div>`;
    return;
  }

  const fg = new ForceGraph<CanvasNode, CanvasLink>(host);
  const w = host.clientWidth || 344;
  const h = host.clientHeight || 310;
  const centerId = `doc-${centerDocId}`;

  const nodes: CanvasNode[] = data.nodes.map((n, idx) => {
    if (n.id === centerId) {
      return { ...n, fx: 0, fy: 0 };
    }
    const angle = (2 * Math.PI * idx) / Math.max(1, data.nodes.length - 1);
    return { ...n, x: Math.cos(angle) * 85, y: Math.sin(angle) * 75 };
  });

  const links: CanvasLink[] = data.edges.map((e) => ({
    source: e.source,
    target: e.target,
    similarity: e.similarity,
    is_query_edge: true,
  }));

  fg.width(w)
    .height(h)
    .backgroundColor('rgba(0,0,0,0)')
    .d3AlphaDecay(0.06)
    .cooldownTicks(80)
    .enableNodeDrag(false)
    .linkWidth((l) => 1.1 + (l.similarity - 0.5) * 3.2)
    .linkColor((l) => `rgba(139, 92, 246, ${Math.min(0.85, Math.max(0.3, l.similarity)).toFixed(2)})`)
    .linkCanvasObjectMode(() => 'after')
    .linkCanvasObject((link, ctx, globalScale) => {
      const s = link.source as CanvasNode;
      const t = link.target as CanvasNode;
      if (typeof s.x !== 'number' || typeof t.x !== 'number') return;
      const mx = (s.x + t.x!) / 2;
      const my = (s.y! + t.y!) / 2;
      const txt = `${Math.round(link.similarity * 100)}%`;
      const fs = Math.max(8, 9 / Math.sqrt(globalScale));
      ctx.save();
      ctx.font = `600 ${fs}px "FiraCode", monospace`;
      const tw = ctx.measureText(txt).width + 6;
      drawRoundedRect(ctx, mx - tw / 2, my - fs / 2 - 2, tw, fs + 4, 3);
      ctx.fillStyle = '#1C2028';
      ctx.fill();
      ctx.fillStyle = '#949EB0';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(txt, mx, my);
      ctx.restore();
    })
    .nodeCanvasObject((node, ctx, globalScale) => {
      const x = node.x ?? 0;
      const y = node.y ?? 0;
      const isCenter = node.id === centerId;
      const pal = NODE_COLORS[node.file_ext] || NODE_COLORS.pdf;
      const r = isCenter ? 7.2 : 5.2;

      ctx.save();
      if (isCenter) {
        ctx.beginPath();
        ctx.arc(x, y, r + 4.5, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(139, 92, 246, 0.25)';
        ctx.fill();
        ctx.strokeStyle = '#7C5CFF';
        ctx.lineWidth = 1.2 / globalScale;
        ctx.stroke();
      }

      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle = pal.core;
      ctx.fill();
      if (isCenter) {
        ctx.strokeStyle = '#F8FAFC';
        ctx.lineWidth = 1.8 / globalScale;
        ctx.stroke();
      }

      const shortLbl = node.label.length > 22 ? node.label.slice(0, 19) + '…' : node.label;
      const fs = Math.max(8, 9.5 / Math.sqrt(globalScale));
      ctx.font = `${isCenter ? '600' : '400'} ${fs}px "FiraCode", monospace`;
      const tw = ctx.measureText(shortLbl).width + 8;
      const bh = fs + 5;
      drawRoundedRect(ctx, x - tw / 2, y + r + 4, tw, bh, 3);
      ctx.fillStyle = isCenter ? '#1C2028' : 'rgba(21, 24, 30, 0.88)';
      ctx.fill();
      if (isCenter) {
        ctx.strokeStyle = '#7C5CFF';
        ctx.lineWidth = 1 / globalScale;
        ctx.stroke();
      }
      ctx.fillStyle = isCenter ? '#E6EAF2' : '#949EB0';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(shortLbl, x, y + r + 4 + bh / 2);
      ctx.restore();
    })
    .onNodeClick((n) => onNodeClick(n))
    .graphData({ nodes, links });

  const lf = fg.d3Force('link') as { distance?: (v: number) => void } | undefined;
  lf?.distance?.(84);

  window.setTimeout(() => fg.zoomToFit(220, 26), 140);
}
