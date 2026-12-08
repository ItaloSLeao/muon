"""Testes de exclusão .searchignore global, embutida e aninhada por diretório."""

from __future__ import annotations

from pathlib import Path

from muon.ingestion.ignore import SearchIgnoreMatcher


def test_searchignore_global_builtin_and_nested_rules(tmp_path: Path) -> None:
    root = tmp_path / "vault"
    root.mkdir()

    # Arquivos válidos
    (root / "notas_raft.md").write_text("# Raft", encoding="utf-8")
    sub_estudos = root / "Estudos"
    sub_estudos.mkdir()
    (sub_estudos / "resumo.txt").write_text("Conteúdo válido", encoding="utf-8")

    # Ignorados por regras internas / ocultos / extensões não suportadas
    git_dir = root / ".git"
    git_dir.mkdir()
    (git_dir / "config").write_text("secret", encoding="utf-8")
    (root / ".oculto.md").write_text("oculto", encoding="utf-8")
    (root / "~$temp_lock.pdf").write_bytes(b"%PDF-1.4")
    (root / "imagem.png").write_bytes(b"\x89PNG")

    # Ignorados pelo .searchignore global
    fin_dir = root / "Financeiro"
    fin_dir.mkdir()
    (fin_dir / "extrato.txt").write_text("dados bancários", encoding="utf-8")
    (root / "credenciais.env").write_text("TOKEN=123", encoding="utf-8")

    # Ignorados por .searchignore aninhado dentro de Estudos/
    (sub_estudos / ".searchignore").write_text("rascunho_*.md\nPrivado/\n", encoding="utf-8")
    (sub_estudos / "rascunho_antigo.md").write_text("ignorar", encoding="utf-8")
    priv = sub_estudos / "Privado"
    priv.mkdir()
    (priv / "segredo.txt").write_text("ignorar", encoding="utf-8")

    matcher = SearchIgnoreMatcher(
        global_ignore_text="*.env\nFinanceiro/\nSenhas/\n",
        supported_extensions=("pdf", "md", "txt"),
        max_file_size_mb=10,
    )

    valid_files = matcher.iter_valid_files(root)
    rel_names = sorted(p.relative_to(root).as_posix() for p in valid_files)
    assert rel_names == ["Estudos/resumo.txt", "notas_raft.md"]
