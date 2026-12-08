"""Testes de robustez do sanitizador FTS5 contra sintaxes inválidas ou maliciosas."""

from __future__ import annotations

import sqlite3

import pytest

from muon.retrieval.fts_sanitizer import build_fts_query_pair, sanitize_fts_query

MALICIOUS_OR_BROKEN_QUERIES = [
    "C++",
    "foo:bar",
    '""unclosed quote',
    '"""',
    "NOT AND OR",
    "AND OR NEAR",
    "a-b/c",
    "(raft)* ^ ~ @ # $ %",
    "NEAR(consenso, 5)",
    "coluna_inexistente:valor",
    "SELECT * FROM documents; --",
    "--- *** /// \\\\\\",
    "   \n\t  ",
    "consistência-forte / quórum (⌊N/2⌋ + 1)?",
]


@pytest.mark.parametrize("raw_query", MALICIOUS_OR_BROKEN_QUERIES)
def test_fts_sanitizer_never_raises_operational_error(raw_query: str) -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE VIRTUAL TABLE t_fts USING fts5(content, tokenize='unicode61 remove_diacritics 2');"
    )
    conn.execute(
        "INSERT INTO t_fts(content) VALUES ('Consistência forte e quórum em sistemas C++ distribuídos');"
    )

    q_or = sanitize_fts_query(raw_query, operator="OR")
    q_and, q_fallback = build_fts_query_pair(raw_query)

    for expr in (q_or, q_and, q_fallback):
        if expr:
            # Nunca deve lançar sqlite3.OperationalError
            rows = conn.execute("SELECT rowid FROM t_fts WHERE t_fts MATCH ?", (expr,)).fetchall()
            assert isinstance(rows, list)
    conn.close()
