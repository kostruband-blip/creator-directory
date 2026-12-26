"""Блок D: диагностика покрытия и обработка недостаточности ( kids-6-check-04 ).

Тесты по ТЗ §6.7. Локально, без network.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.semantic_verifier import _coverage_diagnostics


def _bundle(claims, sources=None):
    return {"sources": sources or [], "claims": claims, "evidence": []}


def _claim(cid, cat, statement, urls, entailed=None):
    return {
        "id": cid, "category": cat, "statement": statement,
        "sourceUrls": urls, "evidenceIds": [f"ev-{cid}"],
        "evidence_spans": [{"quote": "some quote"}],
        "conflictingClaimIds": [],
    }


def test_no_sources_state():
    cov = _coverage_diagnostics(_bundle([], []), {}, {})
    assert cov["state"] == "sources_not_found"
    assert cov["requested_urls"] == 0


def test_all_sources_unavailable():
    # URL есть, но ни один claim не привязан к пригодному источнику
    claims = [_claim("c1", "capability", "some statement", [])]
    cov = _coverage_diagnostics(
        _bundle(claims, [{"url": "https://a.example/1"}, {"url": "https://b.example/2"}]),
        {}, {}
    )
    assert cov["state"] == "sources_unavailable"


def test_low_coverage_single_usable_source():
    claims = [_claim("c1", "capability", "Some feature works", ["https://a.example/1"])]
    cov = _coverage_diagnostics(
        _bundle(claims, [{"url": f"https://a.example/{i}"} for i in range(10)]),
        {}, {}
    )
    assert cov["requested_urls"] == 10
    assert cov["usable_unique_urls"] == 1
    assert cov["state"] == "sources_fetched_low_info"


def test_duplicate_pages_count_unique():
    # 10 одинаковых страниц → 1 уникальный источник
    claims = [_claim("c1", "capability", "Some feature works", ["https://a.example/1"])]
    cov = _coverage_diagnostics(
        _bundle(claims, [{"url": "https://a.example/1"} for _ in range(10)]),
        {}, {}
    )
    assert cov["usable_unique_urls"] == 1


def test_section_insufficient_no_evidence():
    claims = [_claim("c1", "pricing", "Free plan available", ["https://a.example/1"])]
    cov = _coverage_diagnostics(_bundle(claims, [{"url": "https://a.example/1"}]), {}, {})
    assert cov["sections"]["pricing"]["claims"] == 1
    assert cov["sections"]["pricing"]["semantic_verified"] == 0
    assert any(
        s["section"] == "pricing" and s["status"] == "insufficient_evidence"
        for s in cov["insufficient_sections"]
    )


def test_section_insufficient_with_assessment():
    claims = [_claim("c1", "pricing", "Free plan available", ["https://a.example/1"])]
    cov = _coverage_diagnostics(
        _bundle(claims, [{"url": "https://a.example/1"}]),
        {"c1": {"verdict": "inconclusive", "reason": "missing_numbers_in_excerpt:7.99"}}, {}
    )
    assert cov["sections"]["pricing"]["semantic_insufficient"] == 1
    assert cov["sections"]["pricing"]["semantic_verified"] == 0


def test_conflicting_claims_state():
    c1 = _claim("c1", "pricing", "$7.99 per month", ["https://a.example/1"])
    c2 = _claim("c2", "pricing", "$9.99 per month", ["https://b.example/2"])
    c1["conflictingClaimIds"] = ["c2"]
    c2["conflictingClaimIds"] = ["c1"]
    cov = _coverage_diagnostics(
        _bundle([c1, c2], [{"url": "https://a.example/1"}, {"url": "https://b.example/2"}]),
        {"c1": {"verdict": "entailed", "reason": "ok"},
         "c2": {"verdict": "entailed", "reason": "ok"}}, {}
    )
    assert cov["state"] == "sources_conflicting"
    assert cov["conflicting_claims"] == 2


def test_partial_confirm_state():
    claims = [
        _claim("c1", "capability", "Feature works", ["https://a.example/1"]),
        _claim("c2", "pricing", "Free plan", ["https://b.example/2"]),
    ]
    cov = _coverage_diagnostics(
        _bundle(claims, [{"url": "https://a.example/1"}, {"url": "https://b.example/2"}]),
        {"c1": {"verdict": "entailed", "reason": "ok"}, "c2": {"verdict": "inconclusive", "reason": "x"}}, {}
    )
    assert cov["state"] == "sources_partially_confirm"
    assert cov["sections"]["capability"]["semantic_verified"] == 1
    assert cov["sections"]["pricing"]["semantic_verified"] == 0


if __name__ == "__main__":
    for fn in [
        test_no_sources_state,
        test_all_sources_unavailable,
        test_low_coverage_single_usable_source,
        test_duplicate_pages_count_unique,
        test_section_insufficient_no_evidence,
        test_section_insufficient_with_assessment,
        test_conflicting_claims_state,
        test_partial_confirm_state,
    ]:
        fn()
        print("PASS", fn.__name__)
    print("ALL BLOCK D COVERAGE TESTS PASSED")
