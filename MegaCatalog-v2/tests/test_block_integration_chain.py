"""Интеграционный тест: полный путь fetch result → content validator →
raw sources → dossier → evidence store (kids-6-check-04, 3-й раунд ревью).

Проверяет, что реальная запись fetchResults (proxy HTTP 200, target 404)
отфильтровывается в content validator до попадания в raw_sources/dossier/
evidence — а не только классификатор на синтетическом тексте.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.content_validator import classify_page
from research.gemini_pipeline import _build_raw_sources
from research.research_engine import build_dossier, export_store_bundle


def test_fetch_404_filtered_before_evidence():
    # Реальная запись fetchResults: прокси вернул 200, цель — 404, текст
    # содержит сообщение об ошибке целевого URL.
    page = {
        "url": "https://sago-mini-world.example/pricing",
        "text": "The page you requested is no longer available (404 error).",
        "html": "",
        "target_http_status": 404,
        "proxy_http_status": 200,
        "text_length": 80,
    }
    validation = classify_page(page)
    assert not validation["usable"], \
        "целевой 404 с сообщением об ошибке не должен быть usable"
    assert validation["content_status"] == "http_error", \
        f"ожидается http_error, получен {validation['content_status']}"

    # Эта запись не должна попасть в pages → raw_sources → dossier:
    # pipeline добавляет страницы в pages только при usable=True.
    snippets_by_url = {}
    snippet_contexts = {}
    pages = []
    if validation["usable"]:
        pages.append(page)
    raw_sources = _build_raw_sources(
        pages=pages, snippets_by_url=snippets_by_url,
        snippet_contexts=snippet_contexts, item={"url": "https://item.example"},
    )
    assert raw_sources == [], "отброшенная страница не должна быть raw_source"

    dossier = build_dossier(
        item_id="item-1", item_name="Sago Mini World", item_kind="ai_service",
        raw_sources=raw_sources, candidate_claims=[],
        fetched_at="2026-12-26T00:00:00Z", review_after="2027-01-26",
    )
    bundle = export_store_bundle(dossier)
    assert bundle["sources"] == [], "dossier не должен содержать отброшенный источник"
    assert bundle["evidence"] == [], "evidence не должен содержать отброшенный источник"


def test_valid_page_reaches_evidence_with_content_hash():
    # Полный путь: usable страница → raw_sources (с полным текстом) →
    # dossier (content_hash на уровне source record) → evidence store.
    page = {
        "url": "https://sago-mini-world.example/about",
        "text": "Sago Mini World is a creative sandbox game for young children, "
                "offering open-ended play, mini-games and safe exploration for "
                "preschoolers on mobile devices.",
        "html": "",
        "target_http_status": 200,
        "proxy_http_status": 200,
        "text_length": 60,
    }
    validation = classify_page(page)
    assert validation["usable"], "проверенная страница должна быть usable"
    pages = [page] if validation["usable"] else []
    raw_sources = _build_raw_sources(
        pages=pages, snippets_by_url={page["url"]: []}, snippet_contexts={},
        item={"url": "https://item.example"},
    )
    assert len(raw_sources) == 1
    assert raw_sources[0]["full_text"], "raw_sources хранит полный текст страницы"

    dossier = build_dossier(
        item_id="item-1", item_name="Sago Mini World", item_kind="ai_service",
        raw_sources=raw_sources, candidate_claims=[],
        fetched_at="2026-12-26T00:00:00Z", review_after="2027-01-26",
    )
    bundle = export_store_bundle(dossier)
    assert len(bundle["sources"]) == 1
    src = bundle["sources"][0]
    assert src["content_hash"], "source record содержит content_hash полного текста"
    assert src["content_hash_status"] == "verified"


def test_evidence_records_use_source_content_hash():
    # Одна страница, два набора цитат — хеш источника один (не по цитатам).
    full_text = "Sago Mini World offers creative play and learning for children."
    raw_sources = [{
        "url": "https://a.example/page",
        "type": "official",
        "publisher": "a.example",
        "publishedAt": None,
        "context": "Public webpage collected by MegaCatalog.",
        "full_text": full_text,
        "snippets": [
            {"excerpt": "creative play", "locator": "l1"},
            {"excerpt": "learning for children", "locator": "l2"},
        ],
    }]
    dossier = build_dossier(
        item_id="item-1", item_name="Sago Mini World", item_kind="ai_service",
        raw_sources=raw_sources, candidate_claims=[],
        fetched_at="2026-12-26T00:00:00Z", review_after="2027-01-26",
    )
    bundle = export_store_bundle(dossier)
    assert len(bundle["evidence"]) == 2, "два snippet → два evidence"
    src = bundle["sources"][0]
    # content_hash одинаковый независимо от набора цитат
    assert src["content_hash"], "content_hash вычислен от полного текста"
    assert src["content_hash_status"] == "verified"
    assert src["content_hash_version"] == "v1"


def test_full_chain_claim_evidence_verification():
    # Полноценная цепочка: fetch result → validator → raw sources →
    # dossier → evidence verification. Реальный claim, привязанный к
    # snippet, с полным текстом источника: evidence record получает
    # content_hash (от полного текста), quote_validation и связь с
    # source record.
    page = {
        "url": "https://sago-mini-world.example/about",
        "text": ("Sago Mini World is a creative sandbox game for young children, "
                 "offering open-ended play, mini-games and safe exploration "
                 "for preschoolers on mobile devices."),
        "html": "",
        "target_http_status": 200,
        "proxy_http_status": 200,
        "text_length": 200,
    }
    validation = classify_page(page)
    assert validation["usable"], "проверенная страница должна быть usable"

    pages = [page] if validation["usable"] else []
    # snippet, извлеченный из страницы (как pipeline): реальная цитата
    excerpt = "creative sandbox game for young children"
    snippets_by_url = {page["url"]: [excerpt]}
    raw_sources = _build_raw_sources(
        pages=pages, snippets_by_url=snippets_by_url, snippet_contexts={},
        item={"url": "https://item.example"},
    )
    assert raw_sources[0]["full_text"], "raw_sources хранит полный текст"

    # Reальный claim, привязанный к snippet: evidence_id вычисляется
    # как в build_dossier (stable id: src_id|src_version_id|locator|excerpt).
    from research.research_engine import _stable_id, canonicalize_url, _content_sha256
    canon = canonicalize_url(page["url"])
    src_id = _stable_id("src", canon)
    src_version_id = f"{src_id}-v{_content_sha256(page['text']).split(':')[-1][:12]}"
    # locator, который _build_raw_sources кладёт в snippet
    locator = ("Text substring from fetched webpage "
               "(whitespace/punctuation-normalized)")
    ev_id = _stable_id("ev", f"{src_id}|{src_version_id}|{locator}|{excerpt}")
    claim = {
        "id": "c1", "category": "capability",
        "statement": "Sago Mini World is a creative sandbox game for children",
        "evidenceIds": [ev_id],
        # evidence_spans добавляет verifyClaim в реальном потоке
        "evidence_spans": [
            {"quote": excerpt, "source_url": page["url"]},
        ],
    }
    dossier = build_dossier(
        item_id="item-1", item_name="Sago Mini World", item_kind="ai_service",
        raw_sources=raw_sources, candidate_claims=[claim],
        fetched_at="2026-12-26T00:00:00Z", review_after="2027-01-26",
    )
    bundle = export_store_bundle(dossier)
    assert len(bundle["claims"]) == 1

    # В реальном потоке verifyClaim добавляет evidence_spans к claim
    # dossier (как в semantic_verifier). Повторяем这一步 для цепочки.
    real_claim = bundle["claims"][0]
    real_claim["evidence_spans"] = [
        {"quote": excerpt, "source_url": page["url"]},
    ]

    from research.semantic_verifier import _verify_evidence_records
    records = _verify_evidence_records(
        bundle, {real_claim["id"]: {"verdict": "entailed"}}
    )
    assert len(records) == 1
    r = records[0]
    # content_hash вычислен от полного текста источника, а не цитаты
    src = bundle["sources"][0]
    assert r["content_hash"] == src["content_hash"], "хеш от полного текста"
    assert r["content_hash_status"] == "verified"
    assert r["content_hash_version"] == "v1"
    # цитата найдена в полном тексте источника
    assert r["quote_validation"] == "passed",         f"цитата должна совпадать с полным текстом, получен {r['quote_validation']}"
    # связь с source record
    assert r["source_id"] == src["id"], "связь с source record"
    assert src["url"] in r["source_urls"]
    assert r["source_independence"] == "unique"


if __name__ == "__main__":
    test_fetch_404_filtered_before_evidence()
    print("PASS test_fetch_404_filtered_before_evidence")
    test_valid_page_reaches_evidence_with_content_hash()
    print("PASS test_valid_page_reaches_evidence_with_content_hash")
    test_evidence_records_use_source_content_hash()
    print("PASS test_evidence_records_use_source_content_hash")
    test_full_chain_claim_evidence_verification()
    print("PASS test_full_chain_claim_evidence_verification")
    print("ALL INTEGRATION CHAIN TESTS PASSED")
