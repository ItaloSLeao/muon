"""Sanitização segura de consultas do usuário para a gramática MATCH do SQLite FTS5."""

from __future__ import annotations

import re

_WORD_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_RESERVED_FTS_KEYWORDS = frozenset({"and", "or", "not", "near"})
_PT_STOPWORDS = frozenset(
    {
        "a",
        "o",
        "as",
        "os",
        "de",
        "da",
        "do",
        "das",
        "dos",
        "em",
        "na",
        "no",
        "nas",
        "nos",
        "um",
        "uma",
        "uns",
        "umas",
        "por",
        "para",
        "com",
        "sem",
        "sob",
        "que",
        "como",
        "qual",
        "quais",
        "isso",
        "este",
        "esta",
        "esse",
        "essa",
        "pelo",
        "pela",
        "aos",
        "ao",
        "se",
        "ou",
        "e",
        "é",
    }
)


def extract_safe_tokens(raw_query: str, max_tokens: int = 24) -> list[str]:
    """Extrai tokens alfanuméricos limpos, livres de operadores perigosos do FTS5."""
    if not raw_query or not raw_query.strip():
        return []

    raw_tokens = _WORD_TOKEN_RE.findall(raw_query)
    valid: list[str] = []
    seen: set[str] = set()
    for tok in raw_tokens:
        low = tok.lower()
        if low in _RESERVED_FTS_KEYWORDS:
            continue
        if len(low) < 2 and not low.isdigit():
            continue
        if low not in seen:
            seen.add(low)
            valid.append(low)

    if not valid:
        return []

    content_tokens = [t for t in valid if t not in _PT_STOPWORDS]
    chosen = content_tokens if content_tokens else valid
    return chosen[:max_tokens]


def sanitize_fts_query(raw_query: str, operator: str = "OR") -> str:
    """Monta expressão FTS5 100% segura usando literais entre aspas duplas."""
    op = "AND" if operator.upper() == "AND" else "OR"
    tokens = extract_safe_tokens(raw_query)
    if not tokens:
        return ""
    quoted = [f'"{tok}"' for tok in tokens]
    return f" {op} ".join(quoted)


def build_fts_query_pair(raw_query: str) -> tuple[str, str]:
    """Retorna (strict_and_query, fallback_or_query) para busca lexical em duas etapas."""
    tokens = extract_safe_tokens(raw_query)
    if not tokens:
        return ("", "")
    quoted = [f'"{tok}"' for tok in tokens]
    if len(quoted) == 1:
        return (quoted[0], quoted[0])
    return (" AND ".join(quoted), " OR ".join(quoted))
