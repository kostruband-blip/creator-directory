"""Единый контракт значений semantic verdict (Python-сторона).

Канонический набор: entailed | inconclusive | contradicted.
Устаревший алиас: insufficient -> inconclusive (только на чтении).
not_provided — признак отсутствия вердикта на входе, в semantic-assessments.json не пишется.
Парная реализация: scripts/semantic-verdict.mjs (normalizeSemanticVerdict). Общие фикстуры:
tests/fixtures/semantic-verdict-contract.json.
"""

from __future__ import annotations

CANONICAL_VERDICTS = frozenset({"entailed", "inconclusive", "contradicted"})
LEGACY_ALIASES = {"insufficient": "inconclusive"}


def normalize_verdict(value):
    """Каноническое значение или None, если значение недопустимо.

    Обрезает пробелы и приводит к нижнему регистру; алиасы заменяются каноническими.
    None/нестроки/пустая строка/неизвестное значение → None.
    """
    if not isinstance(value, str):
        return None
    v = value.strip().lower()
    v = LEGACY_ALIASES.get(v, v)
    return v if v in CANONICAL_VERDICTS else None
