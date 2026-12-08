import {
  Search,
  GitFork,
  Folder,
  FolderPlus,
  Settings,
  Plus,
  X,
  Minus,
  Square,
  ExternalLink,
  Copy,
  Check,
  ChevronsLeft,
  ChevronsRight,
  ChevronUp,
  ChevronDown,
  Maximize2,
  Cpu,
  Shield,
  Pause,
  Play,
  RefreshCw,
  Trash2,
  SlidersHorizontal,
  Sparkles,
  Crosshair,
  CornerDownLeft,
  type IconNode,
} from 'lucide';

const ICON_MAP: Record<string, IconNode> = {
  search: Search,
  graph: GitFork,
  folder: Folder,
  'folder-plus': FolderPlus,
  settings: Settings,
  plus: Plus,
  close: X,
  minimize: Minus,
  maximize: Square,
  'external-link': ExternalLink,
  copy: Copy,
  check: Check,
  'chevrons-left': ChevronsLeft,
  'chevrons-right': ChevronsRight,
  'chevron-up': ChevronUp,
  'chevron-down': ChevronDown,
  expand: Maximize2,
  cpu: Cpu,
  shield: Shield,
  pause: Pause,
  play: Play,
  refresh: RefreshCw,
  trash: Trash2,
  sliders: SlidersHorizontal,
  sparkles: Sparkles,
  crosshair: Crosshair,
  enter: CornerDownLeft,
};

export function iconSvg(name: keyof typeof ICON_MAP | string, size = 16, strokeWidth = 1.65): string {
  const def = ICON_MAP[name];
  if (!def) return '';
  const children = def
    .map(([tag, attrs]) => {
      const attrStr = Object.entries(attrs)
        .map(([k, v]) => `${k}="${String(v).replace(/"/g, '&quot;')}"`)
        .join(' ');
      return `<${tag} ${attrStr}/>`;
    })
    .join('');
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${strokeWidth}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${children}</svg>`;
}

export function muonBrandSvg(size = 18): string {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <circle cx="12" cy="12" r="3.6" fill="#8B5CF6"/>
    <circle cx="12" cy="12" r="8.6" stroke="#8B5CF6" stroke-width="1.6" stroke-dasharray="3 2"/>
    <circle cx="18.5" cy="6.5" r="2" fill="#38BDF8"/>
  </svg>`;
}

export function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function truncateMiddlePath(filePath: string, maxLen = 44): string {
  const homeNormalized = filePath.replace(/^\/home\/[^/]+/, '~');
  if (homeNormalized.length <= maxLen) return homeNormalized;
  const parts = homeNormalized.split('/');
  if (parts.length <= 3) return homeNormalized.slice(0, maxLen - 1) + '…';
  return `${parts[0]}/${parts[1]}/…/${parts[parts.length - 1]}`;
}
