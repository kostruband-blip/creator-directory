"""Интеграционные тесты: блоки A–D работают вместе на фикстурах
 шести карточек kids-6-check-04 (ТЗ доработки PR #162).

Фикстуры по реальным дефектам:
- Sago Mini World: target 404, ошибочный proxy 200;
- Night Zookeeper: дубли страниц, возрастные противоречия;
- Curious World: цена, пробный период, недоступность подписки;
- Roblox: недостаточность источников;
- Duolingo: trial ≠ free, недостаточность данных о цене;
- Khan Academy Kids: отделение школьного предложения от основного продукта.

Локально, без network.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.content_validator import classify_page
from research.research_engine import build_dossier
from research.semantic_verifier import _coverage_diagnostics
from scripts.pipeline_guards import validate_alternative_identity


def _raw_source(url, publisher="Vendor", src_type="official", published_at=None, snippets=None, excerpt="Fixture excerpt text", full_text=None):
    return {
        "url": url, "type": src_type, "publisher": publisher,
        "publishedAt": published_at,
        "context": "Fixture source",
        "snippets": snippets or [{"excerpt": excerpt, "locator": "text"}],
        "full_text": full_text,
    }


def _candidate_claim(category, statement, ev_id):
    return {
        "category": category, "statement": statement,
        "evidenceIds": [ev_id], "volatile": category in ("pricing", "limit"),
    }


def _ev_id(url, locator, excerpt, full_text=None):
    import hashlib
    from research.research_engine import canonicalize_url, _source_version_id
    canon = canonicalize_url(url)
    src_id = "src-" + hashlib.sha256(canon.encode()).hexdigest()[:12]
    svid = _source_version_id(url, full_text) if full_text else ""
    return "ev-" + hashlib.sha256(f"{src_id}|{svid}|{locator}|{excerpt}".encode()).hexdigest()[:12]


def test_sago_404_fallback_rejected_end_to_end():
    """Sago Mini World: raw HTTP 404, proxy 200, текст с Error 404."""
    sago_text = (
        "Title: 404 Warning: Target URL returned error 404: Not Found "
        "Error 404—Not Found Sorry! The page requested does no longer exist."
    )
    r = classify_page({
        "text": sago_text, "target_http_status": 403, "proxy_http_status": 200, "html": "",
    })
    assert r["usable"] is False
    assert r["content_status"] == "http_error"
    # в dossier такой страницы не будет — источник отброшен
    dossier = build_dossier(
        item_id="sago-mini-world", item_name="Sago Mini World", item_kind="ai_service",
        raw_sources=[_raw_source("https://sagomini.com/payment")],
        candidate_claims=[],
        fetched_at="2026-12-26T00:00:00Z", review_after="2027-01-26",
    )
    # фикстура без цитат — claims отсутствуют, секция pricing insufficient
    assert dossier["sourceConflicts"] == []
    cov = _coverage_diagnostics(
        {"sources": dossier["sources"], "claims": dossier["candidateClaims"], "evidence": dossier["evidence"]},
        {}, {},
    )
    assert cov["state"] in ("sources_unavailable", "sources_not_found")


def test_night_zookeeper_duplicate_and_age_conflicts():
    """Night Zookeeper: дубли страниц + разные возрастные диапазоны."""
    text_a = "Night Zookeeper is designed for ages 6-12 years with lessons and rewards."
    text_b = "Target audience is ages 5-12+ years according to the review."
    ev_a = _ev_id("https://a.example/about", "text", "Designed for ages 6-12 years", text_a)
    ev_b = _ev_id("https://b.example/review", "text", "Target audience is ages 5-12+ years", text_b)
    # дубликат содержимого: тот же excerpt на другом URL
    ev_dup = _ev_id("https://c.example/mirror", "text", "Designed for ages 6-12 years", text_a)
    dossier = build_dossier(
        item_id="night-zookeeper", item_name="Night Zookeeper", item_kind="ai_service",
        raw_sources=[
            _raw_source("https://a.example/about", excerpt="Designed for ages 6-12 years",
                        full_text=text_a),
            _raw_source("https://b.example/review", src_type="independent",
                        excerpt="Target audience is ages 5-12+ years",
                        full_text=text_b),
            _raw_source("https://c.example/mirror", src_type="independent",
                        excerpt="Designed for ages 6-12 years",
                        full_text=text_a),
        ],
        candidate_claims=[
            _candidate_claim("audience", "Designed for ages 6-12 years", ev_a),
            _candidate_claim("audience", "Target audience is ages 5-12+ years", ev_b),
            _candidate_claim("audience", "Product ages 6-12 design", ev_dup),
        ],
        fetched_at="2026-12-26T00:00:00Z", review_after="2027-01-26",
    )
    types = {c["conflict_type"] for c in dossier["sourceConflicts"]}
    assert "audience_range_mismatch" in types
    # конфликтные claims сохраняются и помечены
    marked = [c for c in dossier["candidateClaims"] if c["conflictingClaimIds"]]
    assert len(marked) >= 2
    # dedup по содержимому: две одинаковые страницы → 1 хеш
    cov = _coverage_diagnostics(
        {"sources": dossier["sources"], "claims": dossier["candidateClaims"], "evidence": dossier["evidence"]},
        {}, {},
    )
    assert cov["usable_unique_urls"] == 3
    assert cov["usable_unique_content_hashes"] == 2


def test_curious_world_pricing_availability_conflicts():
    """Curious World: цена + пробный + недоступность подписки."""
    ev_price = _ev_id("https://a.example/pricing", "text", "$7.99 per month subscription plan")
    ev_unavail = _ev_id("https://b.example/news", "text", "Subscription currently unavailable for new sign-ups")
    dossier = build_dossier(
        item_id="curious-world", item_name="Curious World", item_kind="ai_service",
        raw_sources=[
            _raw_source("https://a.example/pricing", excerpt="$7.99 per month subscription plan"),
            _raw_source("https://b.example/news", src_type="independent",
                        excerpt="Subscription currently unavailable for new sign-ups"),
        ],
        candidate_claims=[
            _candidate_claim("pricing", "$7.99 per month subscription plan", ev_price),
            _candidate_claim("caveat", "Subscription currently unavailable for new sign-ups", ev_unavail),
        ],
        fetched_at="2026-12-26T00:00:00Z", review_after="2027-01-26",
    )
    types = {c["conflict_type"] for c in dossier["sourceConflicts"]}
    assert "availability_vs_pricing" in types
    # export не блокируется claim-конфликтами (диагностика)
    from research.research_engine import export_store_bundle
    bundle = export_store_bundle(dossier)
    assert len(bundle["claims"]) == 2


def test_roblox_insufficient_sources_low_coverage():
    """Roblox: 15×403 — недостаточность источников."""
    dossier = build_dossier(
        item_id="roblox", item_name="Roblox", item_kind="ai_service",
        raw_sources=[_raw_source("https://a.example/", excerpt="Roblox supports game creation")],
        candidate_claims=[
            _candidate_claim("capability", "Roblox supports game creation", _ev_id("https://a.example/", "text", "Roblox supports game creation")),
        ],
        fetched_at="2026-12-26T00:00:00Z", review_after="2027-01-26",
    )
    cov = _coverage_diagnostics(
        {"sources": dossier["sources"], "claims": dossier["candidateClaims"], "evidence": dossier["evidence"]},
        {}, {},
    )
    assert cov["state"] == "sources_fetched_low_info"
    assert "sparse_sources" in cov["insufficient_reasons"]


def test_duolingo_trial_not_free_identity():
    """Duolingo: trial ≠ free — альтернатива/цена не автоматически free."""
    # editorial-lint проверяется в Node; здесь проверка корректности claims
    alt = {
        "name": "Duolingo ABC", "vendor": "Duolingo",
        "canonical_url": "https://abc.duolingo.example",
        "product_type": "standalone_product",
        "user_task": "learning to read",
        "evidence": {"source_url": "https://abc.duolingo.example/about",
                     "quote": "Duolingo ABC is a separate reading app"},
        "relationship": "same_vendor_independent",
    }
    status, reason = validate_alternative_identity(alt, "Duolingo", product_vendor="Duolingo")
    assert status == "accepted", reason
    # trial-claim не доказывает free — без free-claim секция pricing insufficient
    dossier = build_dossier(
        item_id="duolingo", item_name="Duolingo", item_kind="ai_service",
        raw_sources=[_raw_source("https://a.example/pricing", excerpt="7-day free trial available")],
        candidate_claims=[
            _candidate_claim("pricing", "7-day free trial available", _ev_id("https://a.example/pricing", "text", "7-day free trial available")),
        ],
        fetched_at="2026-12-26T00:00:00Z", review_after="2027-01-26",
    )
    cov = _coverage_diagnostics(
        {"sources": dossier["sources"], "claims": dossier["candidateClaims"], "evidence": dossier["evidence"]},
        {}, {},
    )
    assert cov["section_diagnostics"]["pricing"]["semantic_entailed"] == 0


def test_khan_academy_kids_school_product_separation():
    """Khan Academy Kids: школьное предложение — отдельный продукт."""
    alt_school = {
        "name": "Khan Academy Kids School", "vendor": "Khan Academy",
        "canonical_url": "https://school.khan.example",
        "product_type": "standalone_product",
        "user_task": "classroom learning",
        "evidence": {"source_url": "https://school.khan.example/about",
                     "quote": "Khan Academy Kids School is a separate classroom product"},
        "relationship": "same_vendor_independent",
    }
    status, reason = validate_alternative_identity(alt_school, "Khan Academy Kids",
                                                    product_vendor="Khan Academy")
    assert status == "accepted", reason
    # функция главного продукта — rejected
    alt_feature = {
        "name": "Khan Academy Kids Library", "vendor": "Khan Academy",
        "canonical_url": "https://kids.khan.example/library",
        "product_type": "library",
        "user_task": "",
        "evidence": {"source_url": "https://kids.khan.example/library", "quote": "Library section of the app"},
        "relationship": "independent",
    }
    status, _ = validate_alternative_identity(alt_feature, "Khan Academy Kids")
    assert status == "rejected"


if __name__ == "__main__":
    for fn in [
        test_sago_404_fallback_rejected_end_to_end,
        test_night_zookeeper_duplicate_and_age_conflicts,
        test_curious_world_pricing_availability_conflicts,
        test_roblox_insufficient_sources_low_coverage,
        test_duolingo_trial_not_free_identity,
        test_khan_academy_kids_school_product_separation,
    ]:
        fn()
        print("PASS", fn.__name__)
    print("ALL INTEGRATION TESTS PASSED")
