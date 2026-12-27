"""Блок D: диагностика покрытия и обработка недостаточности ( kids-6-check-04 ).

Тесты по ТЗ §6.7. Локально, без network.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.semantic_verifier import (
    _coverage_diagnostics,
    _claim_exact_quote_verified,
    _content_fingerprint,
    _validate_quote,
    _verify_evidence_records,
)


def _bundle(claims, sources=None, evidence=None):
    return {"sources": sources or [], "claims": claims, "evidence": evidence or []}


def _claim(cid, cat, statement, urls, entailed=None, match_type="exact"):
    return {
        "id": cid, "category": cat, "statement": statement,
        "sourceUrls": urls, "evidenceIds": [f"ev-{cid}"],
        "evidence_spans": [{"quote": "some quote", "match_type": match_type}],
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


def _src_record(url, sid, full_text):
    """Реальная source record: полный текст + проверенный content_hash."""
    from research.research_engine import _content_sha256
    return {
        "id": sid, "url": url, "full_text": full_text,
        "content_hash": _content_sha256(full_text),
        "content_hash_status": "verified", "content_hash_version": "v1",
    }


def test_duplicate_pages_same_content_one_unique():
    # 10 разных URL с одинаковым полным содержимым → 1 уникальный хеш
    # содержимого (ТЗ §3: хеш источника, не объединённый excerpt).
    claims = [_claim("c1", "capability", "Some feature works", ["https://a.example/1"])]
    evidence = [
        {"id": "ev-1", "sourceId": "src-1", "excerpt": "Same page content about the product"},
    ]
    same_text = "Same page content about the product with full details."
    sources = [
        _src_record(f"https://a.example/{i}", f"src-{i}", same_text) for i in range(10)
    ]
    cov = _coverage_diagnostics(
        _bundle(claims, sources, evidence), {}, {}
    )
    # URL уникальны по адресу, но содержимое одинаковое
    assert cov["usable_unique_urls"] == 1
    assert cov["usable_unique_content_hashes"] == 1


def test_different_content_multiple_hashes():
    claims = [
        _claim("c1", "capability", "Feature A works", ["https://a.example/1"]),
        _claim("c2", "capability", "Feature B works", ["https://b.example/2"]),
    ]
    evidence = [
        {"id": "ev-1", "sourceId": "src-1", "excerpt": "Content about feature A"},
        {"id": "ev-2", "sourceId": "src-2", "excerpt": "Content about feature B"},
    ]
    sources = [
        _src_record("https://a.example/1", "src-1", "Content about feature A full page."),
        _src_record("https://b.example/2", "src-2", "Content about feature B full page."),
    ]
    cov = _coverage_diagnostics(_bundle(claims, sources, evidence), {}, {})
    assert cov["usable_unique_content_hashes"] == 2


def test_same_excerpt_different_full_text_different_hashes():
    # Одинаковые excerpt, но разные полные тексты → разные хеши
    # (excerpt не доказывает одинаковое содержимое, §3).
    claims = [
        _claim("c1", "pricing", "pricing", ["https://a.example/1"]),
        _claim("c2", "pricing", "pricing", ["https://b.example/2"]),
    ]
    evidence = [
        {"id": "ev-1", "sourceId": "src-1", "excerpt": "$7.99 per month"},
        {"id": "ev-2", "sourceId": "src-2", "excerpt": "$7.99 per month"},
    ]
    sources = [
        _src_record("https://a.example/1", "src-1",
                    "Official pricing: $7.99 per month for the full plan."),
        _src_record("https://b.example/2", "src-2",
                    "Review article: the product costs $7.99 per month with ads."),
    ]
    cov = _coverage_diagnostics(_bundle(claims, sources, evidence), {}, {})
    assert cov["usable_unique_content_hashes"] == 2, \
        "одинаковые excerpt на разном полном содержимом — разные хеши"


def test_different_excerpt_same_full_text_one_hash():
    # Разные excerpt, но одинаковые полные тексты → 1 хеш
    # (разные excerpt не доказывают разные страницы, §3).
    claims = [
        _claim("c1", "pricing", "pricing", ["https://a.example/1"]),
        _claim("c2", "pricing", "pricing", ["https://b.example/2"]),
    ]
    evidence = [
        {"id": "ev-1", "sourceId": "src-1", "excerpt": "pricing"},
        {"id": "ev-2", "sourceId": "src-2", "excerpt": "features"},
    ]
    same = "Official page about the product with pricing and features."
    sources = [
        _src_record("https://a.example/1", "src-1", same),
        _src_record("https://b.example/2", "src-2", same),
    ]
    cov = _coverage_diagnostics(_bundle(claims, sources, evidence), {}, {})
    assert cov["usable_unique_content_hashes"] == 1, \
        "разные excerpt на одинаковом полном содержимом — один хеш"


def test_unverified_source_not_counted_in_content_hashes():
    # Источник без проверенного full_text не учитывается в хешах (§3).
    claims = [_claim("c1", "capability", "x", ["https://a.example/1"])]
    evidence = [{"id": "ev-1", "sourceId": "src-1", "excerpt": "text"}]
    sources = [{"url": "https://a.example/1", "id": "src-1",
                "content_hash": None, "content_hash_status": "unknown"}]
    cov = _coverage_diagnostics(_bundle(claims, sources, evidence), {}, {})
    assert cov["usable_unique_content_hashes"] == 0


def test_exact_quote_requires_match_type():
    # Наличие evidence_spans без match_type НЕ доказывает exact quote
    c_no_match = {
        "id": "c1", "category": "capability", "statement": "x",
        "sourceUrls": ["https://a.example/1"], "evidenceIds": ["ev-1"],
        "evidence_spans": [{"quote": "q"}],
    }
    assert _claim_exact_quote_verified(c_no_match) is False
    # match_type exact/normalized_exact — проверка пройдена
    assert _claim_exact_quote_verified(
        {"evidence_spans": [{"quote": "q", "match_type": "exact"}]}
    ) is True
    assert _claim_exact_quote_verified(
        {"evidence_spans": [{"quote": "q", "match_type": "normalized_exact"}]}
    ) is True
    # fuzzy / not_found — не exact quote
    assert _claim_exact_quote_verified(
        {"evidence_spans": [{"quote": "q", "match_type": "fuzzy"}]}
    ) is False


def test_section_counts_strict_exact_quote():
    c1 = _claim("c1", "pricing", "Free plan", ["https://a.example/1"])  # exact
    c2 = _claim("c2", "pricing", "Free plan", ["https://b.example/2"], match_type="fuzzy")
    cov = _coverage_diagnostics(
        _bundle([c1, c2], [{"url": "https://a.example/1"}, {"url": "https://b.example/2"}]),
        {}, {}
    )
    sec = cov["sections"]["pricing"]
    assert sec["claims"] == 2
    assert sec["evidence_present"] == 2
    assert sec["exact_quote_passed"] == 1
    assert "exact_quote_not_verified" in sec["reasons"]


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


def test_content_fingerprint_normalization():
    assert _content_fingerprint("Same   Content") == _content_fingerprint("same content")
    assert _content_fingerprint("Different content") != _content_fingerprint("Same content")


def test_validate_quote_technical_normalization():
    assert _validate_quote("Hello   world", "Hello world") == "passed"
    assert _validate_quote("Hello world", "Hello world!") == "passed"
    assert _validate_quote("a&amp;b", "a & b") == "passed"
    assert _validate_quote("not present", "other text") == "failed"
    assert _validate_quote("", "text") == "not_checked"
    assert _validate_quote("quote", "") == "not_checked"


def test_evidence_verification_records():
    bundle = {
        # Реальная структура source record: полный текст + content_hash
        # на уровне источника (build_dossier, Блок C).
        "sources": [
            {"id": "src-1", "url": "https://a.example/1",
             "full_text": "The product supports captions export for videos",
             "content_hash": "hash-a", "content_hash_status": "verified"},
            {"id": "src-2", "url": "https://b.example/2",
             "full_text": "The product does not support captions export",
             "content_hash": "hash-b", "content_hash_status": "verified"},
        ],
        "evidence": [
            {"id": "ev-1", "sourceId": "src-1", "excerpt": "The product supports captions export"},
            {"id": "ev-2", "sourceId": "src-2", "excerpt": "The product does not support captions"},
        ],
        "claims": [
            {
                "id": "c1", "category": "capability",
                "statement": "Captions export supported",
                "evidenceIds": ["ev-1"],
                "evidence_spans": [{"quote": "supports captions export", "match_type": "exact",
                                    "source_url": "https://a.example/1"}],
            },
            {
                "id": "c2", "category": "capability",
                "statement": "Captions not supported",
                "evidenceIds": ["ev-2"],
                "evidence_spans": [{"quote": "does not support captions", "match_type": "exact",
                                    "source_url": "https://b.example/2"}],
            },
        ],
    }
    records = _verify_evidence_records(bundle, {})
    assert len(records) == 2
    r1 = records[0]
    assert r1["claim_id"] == "c1"
    assert r1["quote_validation"] == "passed"
    assert r1["semantic_verification"] == "not_checked"
    assert r1["source_independence"] in ("unique", "duplicate_content")
    assert r1["rejection_reason"] is None
    r2 = records[1]
    assert r2["quote_validation"] == "passed"
    # разное содержимое → уникальные хеши
    assert r1["content_hash"] != r2["content_hash"]


def test_same_excerpts_different_full_content_different_hash():
    # Одинаковые excerpt на разных страницах с разным полным содержимым —
    # разные content_hash (не dedup по цитатам, dedup по полному тексту
    # источника).
    bundle = {
        "sources": [
            {"id": "src-1", "url": "https://a.example/1",
             "full_text": "Official pricing page: $7.99 per month for the full plan.",
             "content_hash": "hash-full-a", "content_hash_status": "verified"},
            {"id": "src-2", "url": "https://b.example/2",
             "full_text": "Review article: the product costs $7.99 per month with ads.",
             "content_hash": "hash-full-b", "content_hash_status": "verified"},
        ],
        "evidence": [
            {"id": "ev-1", "sourceId": "src-1", "excerpt": "$7.99 per month"},
            {"id": "ev-2", "sourceId": "src-2", "excerpt": "$7.99 per month"},
        ],
        "claims": [
            {"id": "c1", "category": "pricing", "statement": "pricing",
             "evidenceIds": ["ev-1"], "evidence_spans": [
                 {"quote": "$7.99 per month", "source_url": "https://a.example/1"}]},
            {"id": "c2", "category": "pricing", "statement": "pricing",
             "evidenceIds": ["ev-2"], "evidence_spans": [
                 {"quote": "$7.99 per month", "source_url": "https://b.example/2"}]},
        ],
    }
    records = _verify_evidence_records(bundle, {})
    assert len(records) == 2
    assert records[0]["content_hash"] == "hash-full-a"
    assert records[1]["content_hash"] == "hash-full-b"
    assert records[0]["content_hash"] != records[1]["content_hash"],         "одинаковые excerpt на разном полном содержимом — разные хеши"
    assert records[0]["source_independence"] == "unique"
    assert records[1]["source_independence"] == "unique"


def test_same_page_different_quote_sets_same_hash():
    # Одна страница с разными наборами извлечённых цитат — один content_hash
    # (хеш несвязан с набором цитат).
    full_text = "Official page about the product with pricing and features."
    bundle1 = {
        "sources": [
            {"id": "src-1", "url": "https://a.example/1",
             "full_text": full_text, "content_hash": "hash-page",
             "content_hash_status": "verified"}],
        "evidence": [{"id": "ev-1", "sourceId": "src-1", "excerpt": "pricing"}],
        "claims": [{"id": "c1", "category": "pricing", "statement": "pricing",
                    "evidenceIds": ["ev-1"], "evidence_spans": [
                        {"quote": "pricing", "source_url": "https://a.example/1"}]}],
    }
    bundle2 = {
        "sources": [
            {"id": "src-1", "url": "https://a.example/1",
             "full_text": full_text, "content_hash": "hash-page",
             "content_hash_status": "verified"}],
        "evidence": [
            {"id": "ev-1", "sourceId": "src-1", "excerpt": "pricing"},
            {"id": "ev-2", "sourceId": "src-1", "excerpt": "features"},
        ],
        "claims": [{"id": "c1", "category": "pricing", "statement": "pricing",
                    "evidenceIds": ["ev-1"], "evidence_spans": [
                        {"quote": "pricing", "source_url": "https://a.example/1"}]}],
    }
    r1 = _verify_evidence_records(bundle1, {})
    r2 = _verify_evidence_records(bundle2, {})
    assert r1[0]["content_hash"] == r2[0]["content_hash"] == "hash-page",         "одна страница с разными наборами цитат — один хеш"


def test_no_full_text_is_unknown_status():
    # Полного текста нет — явный статус unknown (не хеш фрагментов
    # выдавать за хеш полного источника)
    bundle = {
        "sources": [
            {"id": "src-1", "url": "https://a.example/1",
             "content_hash": "", "content_hash_status": "unknown"}],
        "evidence": [{"id": "ev-1", "sourceId": "src-1", "excerpt": "pricing"}],
        "claims": [{"id": "c1", "category": "pricing", "statement": "pricing",
                    "evidenceIds": ["ev-1"], "evidence_spans": [
                        {"quote": "pricing", "source_url": "https://a.example/1"}]}],
    }
    records = _verify_evidence_records(bundle, {})
    assert records[0]["content_hash"] == "", "без полного текста хеш не выдаётся"
    assert records[0]["content_hash_status"] == "unknown"
    assert records[0]["source_independence"] == "unknown"


def test_evidence_verification_duplicate_content():
    bundle = {
        "sources": [
            {"id": "src-1", "url": "https://a.example/1",
             "full_text": "Same page content about the product",
             "content_hash": "hash-same", "content_hash_status": "verified"},
            {"id": "src-2", "url": "https://b.example/2",
             "full_text": "Same page content about the product",
             "content_hash": "hash-same", "content_hash_status": "verified"},
        ],
        "evidence": [
            {"id": "ev-1", "sourceId": "src-1", "excerpt": "Same page content"},
            {"id": "ev-2", "sourceId": "src-2", "excerpt": "Same page content"},
        ],
        "claims": [
            {"id": "c1", "category": "capability", "statement": "x",
             "evidenceIds": ["ev-1"],
             "evidence_spans": [{"quote": "Same page content", "match_type": "exact",
                                 "source_url": "https://a.example/1"}]},
            {"id": "c2", "category": "capability", "statement": "y",
             "evidenceIds": ["ev-2"],
             "evidence_spans": [{"quote": "Same page content", "match_type": "exact",
                                 "source_url": "https://b.example/2"}]},
        ],
    }
    records = _verify_evidence_records(bundle, {})
    assert all(r["source_independence"] == "duplicate_content" for r in records)


def test_section_diagnostics_structure():
    claims = [
        _claim("c1", "pricing", "$7.99 per month", ["https://a.example/1"]),
        _claim("c2", "capability", "Feature works", ["https://b.example/2"]),
    ]
    bundle = _bundle(claims, [{"url": "https://a.example/1", "id": "src-1"},
                              {"url": "https://b.example/2", "id": "src-2"}],
                     [{"id": "ev-1", "sourceId": "src-1", "excerpt": "text one"},
                      {"id": "ev-2", "sourceId": "src-2", "excerpt": "text two"}])
    bundle["fetchResults"] = [
        {"content_status": "valid_content"},
        {"content_status": "valid_content"},
        {"content_status": "http_error"},
    ]
    cov = _coverage_diagnostics(bundle, {}, {})
    sec = cov["section_diagnostics"]["pricing"]
    for field in ("section", "requested_pages", "successful_pages", "unique_usable_pages",
                  "rejected_pages", "extracted_claims", "quote_passed", "semantic_entailed",
                  "semantic_contradicted", "insufficient_claims", "insufficient_reasons", "status"):
        assert field in sec, f"missing field: {field}"
    assert sec["requested_pages"] == 3
    assert sec["rejected_pages"] == 1


def test_insufficient_reasons_categories():
    # все источники недоступны → source_unavailable
    claims = [_claim("c1", "capability", "x", [])]
    cov = _coverage_diagnostics(
        _bundle(claims, [{"url": "https://a.example/1"}]), {}, {}
    )
    assert "source_unavailable" in cov["insufficient_reasons"]
    # мало источников → sparse_sources
    claims = [_claim("c1", "capability", "x", ["https://a.example/1"])]
    cov = _coverage_diagnostics(
        _bundle(claims, [{"url": "https://a.example/1"}]), {}, {}
    )
    assert "sparse_sources" in cov["insufficient_reasons"]


if __name__ == "__main__":
    for fn in [
        test_no_sources_state,
        test_all_sources_unavailable,
        test_low_coverage_single_usable_source,
        test_duplicate_pages_same_content_one_unique,
        test_different_content_multiple_hashes,
        test_same_excerpt_different_full_text_different_hashes,
        test_different_excerpt_same_full_text_one_hash,
        test_unverified_source_not_counted_in_content_hashes,
        test_exact_quote_requires_match_type,
        test_section_counts_strict_exact_quote,
        test_section_insufficient_no_evidence,
        test_section_insufficient_with_assessment,
        test_conflicting_claims_state,
        test_partial_confirm_state,
        test_content_fingerprint_normalization,
        test_validate_quote_technical_normalization,
        test_evidence_verification_records,
        test_evidence_verification_duplicate_content,
        test_same_excerpts_different_full_content_different_hash,
        test_same_page_different_quote_sets_same_hash,
        test_no_full_text_is_unknown_status,
        test_section_diagnostics_structure,
        test_insufficient_reasons_categories,
    ]:
        fn()
        print("PASS", fn.__name__)
    print("ALL BLOCK D COVERAGE TESTS PASSED")
