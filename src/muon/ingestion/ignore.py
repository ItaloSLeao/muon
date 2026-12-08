"""Filtro de exclusões estilo .gitignore (.searchignore global + por pasta)."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional, Sequence

import pathspec

BUILTIN_IGNORE_PATTERNS: tuple[str, ...] = (
    ".git/",
    "node_modules/",
    "__pycache__/",
    ".venv/",
    "venv/",
    "~$*",
    ".~*",
    "*.swp",
    "*.tmp",
    ".*",
    ".*/",
)


class SearchIgnoreMatcher:
    """Combina regras internas, .searchignore global e .searchignore locais da pasta."""

    def __init__(
        self,
        global_ignore_text: str = "",
        supported_extensions: Sequence[str] = ("pdf", "md", "txt"),
        max_file_size_mb: int = 100,
    ) -> None:
        self.global_lines = self._clean_lines(global_ignore_text.splitlines())
        self.supported_exts = {ext.lower().lstrip(".") for ext in supported_extensions}
        self.max_bytes = int(max_file_size_mb) * 1024 * 1024
        self._folder_specs: dict[Path, pathspec.PathSpec] = {}

    @staticmethod
    def _clean_lines(lines: Iterable[str]) -> list[str]:
        cleaned: list[str] = []
        for line in lines:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            cleaned.append(s)
        return cleaned

    def _build_spec_for_root(self, root_folder: Path) -> pathspec.PathSpec:
        root = root_folder.resolve()
        if root in self._folder_specs:
            return self._folder_specs[root]

        patterns: list[str] = list(BUILTIN_IGNORE_PATTERNS) + list(self.global_lines)

        # Carrega .searchignore na raiz e subpastas existentes
        root_ignore = root / ".searchignore"
        if root_ignore.is_file():
            try:
                patterns.extend(
                    self._clean_lines(root_ignore.read_text(encoding="utf-8").splitlines())
                )
            except OSError:
                pass

        for nested_ignore in root.rglob(".searchignore"):
            if nested_ignore == root_ignore:
                continue
            try:
                rel_dir = nested_ignore.parent.relative_to(root).as_posix()
                for rule in self._clean_lines(
                    nested_ignore.read_text(encoding="utf-8").splitlines()
                ):
                    if rule.startswith("/"):
                        patterns.append(f"{rel_dir}{rule}")
                    elif "/" in rule:
                        patterns.append(f"{rel_dir}/{rule}")
                    else:
                        patterns.append(f"{rel_dir}/**/{rule}")
                        patterns.append(f"{rel_dir}/{rule}")
            except OSError:
                continue

        spec = pathspec.PathSpec.from_lines("gitwildmatch", patterns)
        self._folder_specs[root] = spec
        return spec

    def invalidate_cache(self) -> None:
        self._folder_specs.clear()

    def is_ignored(self, file_path: Path, root_folder: Optional[Path] = None) -> bool:
        """Retorna True se o caminho deve ser ignorado pelas regras ou limites."""
        resolved = file_path.resolve()
        root = root_folder.resolve() if root_folder else resolved.parent

        try:
            rel = resolved.relative_to(root).as_posix()
        except ValueError:
            rel = resolved.name

        # Ignora qualquer componente oculto (exceto a própria raiz caso esteja dentro de um path oculto)
        parts = rel.split("/")
        if any(p.startswith(".") or p.startswith("~$") for p in parts if p and p != "."):
            return True

        spec = self._build_spec_for_root(root)
        check_target = f"{rel}/" if resolved.is_dir() else rel
        if spec.match_file(check_target):
            return True

        if resolved.is_file():
            ext = resolved.suffix.lower().lstrip(".")
            if ext not in self.supported_exts:
                return True
            try:
                if resolved.stat().st_size > self.max_bytes:
                    return True
            except OSError:
                return True

        return False

    def iter_valid_files(self, root_folder: Path) -> list[Path]:
        """Percorre diretório recursivamente retornando apenas arquivos elegíveis."""
        root = root_folder.resolve()
        if not root.is_dir():
            return []
        self.invalidate_cache()
        valid: list[Path] = []
        for candidate in sorted(root.rglob("*")):
            if not candidate.is_file():
                continue
            if not self.is_ignored(candidate, root):
                valid.append(candidate)
        return valid
