"""Configuração XDG Base Directory e persistência de config.json / .searchignore."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

DEFAULT_SEARCHIGNORE = """# Credenciais, segredos e chaves locais
*.env
*.pem
*.key
.ssh/
Senhas/

# Documentos pessoais e fiscais privados
Financeiro/
Imposto_de_Renda/

# Dependências e diretórios de build
node_modules/
.git/
__pycache__/
.venv/
"""

MODEL_DIMENSIONS: dict[str, int] = {
    "intfloat/multilingual-e5-small": 384,
    "intfloat/multilingual-e5-base": 768,
    "BAAI/bge-m3": 1024,
    "intfloat/multilingual-e5-large": 1024,
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2": 384,
}


@dataclass(slots=True)
class XDGPaths:
    data_dir: Path
    config_dir: Path
    cache_dir: Path
    runtime_dir: Path

    @property
    def db_path(self) -> Path:
        return self.data_dir / "muon.db"

    @property
    def config_path(self) -> Path:
        return self.config_dir / "config.json"

    @property
    def searchignore_path(self) -> Path:
        return self.config_dir / ".searchignore"

    @property
    def models_cache_dir(self) -> Path:
        return self.cache_dir / "models"

    @property
    def socket_path(self) -> Path:
        return self.runtime_dir / "muon.sock"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.models_cache_dir.mkdir(parents=True, exist_ok=True)
        self.runtime_dir.mkdir(parents=True, exist_ok=True)


def resolve_xdg_paths(app_name: str = "muon", base_override: Optional[Path] = None) -> XDGPaths:
    """Resolve diretórios seguindo estritamente o padrão Linux XDG Base Directory."""
    if base_override is not None:
        paths = XDGPaths(
            data_dir=base_override / "data" / app_name,
            config_dir=base_override / "config" / app_name,
            cache_dir=base_override / "cache" / app_name,
            runtime_dir=base_override / "run",
        )
        paths.ensure_dirs()
        return paths

    home = Path.home()
    xdg_data = Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share"))
    xdg_config = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    xdg_cache = Path(os.environ.get("XDG_CACHE_HOME", home / ".cache"))

    runtime_env = os.environ.get("XDG_RUNTIME_DIR")
    if runtime_env and Path(runtime_env).exists():
        runtime_dir = Path(runtime_env)
    else:
        runtime_dir = Path(f"/tmp/{app_name}-{os.getuid()}")

    paths = XDGPaths(
        data_dir=xdg_data / app_name,
        config_dir=xdg_config / app_name,
        cache_dir=xdg_cache / app_name,
        runtime_dir=runtime_dir,
    )
    paths.ensure_dirs()
    return paths


@dataclass
class AppConfig:
    embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_dim: int = 384
    max_file_size_mb: int = 100
    idle_unload_seconds: int = 600
    preferred_pdf_viewer: str = "auto"  # 'auto' | 'okular' | 'evince' | 'zathura' | 'xdg-open'
    default_search_mode: str = "hybrid"  # 'hybrid' | 'semantic' | 'exact'
    default_min_similarity: float = 0.72
    graph_min_similarity: float = 0.74
    supported_extensions: list[str] = field(default_factory=lambda: ["pdf", "md", "txt"])

    def sync_dimension(self) -> None:
        if self.embedding_model in MODEL_DIMENSIONS:
            self.embedding_dim = MODEL_DIMENSIONS[self.embedding_model]


class ConfigManager:
    """Gerencia leitura e escrita atômica de config.json e .searchignore global."""

    def __init__(self, paths: Optional[XDGPaths] = None) -> None:
        self.paths = paths or resolve_xdg_paths()
        self.paths.ensure_dirs()
        if not self.paths.searchignore_path.exists():
            self.paths.searchignore_path.write_text(DEFAULT_SEARCHIGNORE, encoding="utf-8")

    def load(self) -> AppConfig:
        if not self.paths.config_path.exists():
            cfg = AppConfig()
            self.save(cfg)
            return cfg
        try:
            raw = json.loads(self.paths.config_path.read_text(encoding="utf-8"))
            allowed = {k: v for k, v in raw.items() if k in AppConfig.__dataclass_fields__}
            cfg = AppConfig(**allowed)
            cfg.sync_dimension()
            return cfg
        except (OSError, json.JSONDecodeError, TypeError):
            cfg = AppConfig()
            self.save(cfg)
            return cfg

    def save(self, config: AppConfig) -> None:
        config.sync_dimension()
        tmp = self.paths.config_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(config), indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.paths.config_path)

    def read_searchignore(self) -> str:
        if not self.paths.searchignore_path.exists():
            self.paths.searchignore_path.write_text(DEFAULT_SEARCHIGNORE, encoding="utf-8")
        return self.paths.searchignore_path.read_text(encoding="utf-8")

    def write_searchignore(self, content: str) -> None:
        self.paths.searchignore_path.write_text(content, encoding="utf-8")
