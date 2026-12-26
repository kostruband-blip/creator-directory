"""Блок C (ТЗ H): повторный URL с изменённым full_text.

Один URL + один hash → повторное содержимое (одна версия).
Один URL + другой hash → новая версия содержимого
(новый source_version_id, связь с URL).
Полного текста нет → unknown.
Старый source record не перезаписывается.
Цитаты привязаны к конкретной версии.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.research_engine import build_dossier, export_store_bundle


def _src(url, full_text, snippets=None):
    return {
        "url": url,
        "type": "official",
        "publisher": "a.example",
        "publishedAt": None,
        "context": "Public webpage collected by MegaCatalog.",
        "full_text": full_text,
        "snippets": snippets or [],
    }


def _build(raw_sources):
    return build_dossier(
        item_id="item-1", item_name="Test Product", item_kind="ai_service",
        raw_sources=raw_sources, candidate_claims=[],
        fetched_at="2026-12-26T00:00:00Z", review_after="2027-01-26",
    )


def test_same_url_same_hash_one_version():
    # Один URL + один hash → повторное содержимое, одна версия
    url = "https://a.example/pricing"
    full_text = "The Basic plan costs $7.99 per month."
    dossier = _build([_src(url, full_text), _src(url, full_text)])
    bundle = export_store_bundle(dossier)
    assert len(bundle["sources"]) == 1
    src = bundle["sources"][0]
    versions = src.get("versions", [])
    assert len(versions) == 1, "повторный URL с тем же hash — одна версия"
    assert versions[0]["content_hash"] == src["content_hash"]


def test_same_url_different_hash_new_version():
    # Один URL + другой hash → новая версия содержимого
    url = "https://a.example/pricing"
    full_text_a = "The Basic plan costs $7.99 per month."
    full_text_b = "The Basic plan costs $9.99 per month."
    dossier = _build([_src(url, full_text_a), _src(url, full_text_b)])
    bundle = export_store_bundle(dossier)
    assert len(bundle["sources"]) == 1, "один URL — одна source record"
    src = bundle["sources"][0]
    versions = src.get("versions", [])
    assert len(versions) == 2, "изменённый full_text → новая версия"
    assert versions[0]["content_hash"] == src["content_hash"], \
        "старый hash не перезаписывается"
    assert versions[0]["content_hash"] != versions[1]["content_hash"], \
        "новый hash отличается"
    assert versions[0]["source_version_id"] != versions[1]["source_version_id"], \
        "новая версия имеет новый source_version_id"
    assert all(v["url"] if "url" in v else True for v in versions)


def test_missing_full_text_unknown():
    # Полного текста нет → unknown, не supported
    url = "https://a.example/pricing"
    dossier = _build([_src(url, "")])
    bundle = export_store_bundle(dossier)
    src = bundle["sources"][0]
    assert src["content_hash_status"] == "unknown"
    assert src["content_hash"] is None


def test_quotes_bound_to_specific_version():
    # Цитаты привязаны к конкретной версии: цитата из версии A не
    # привязывается к версии B.
    url = "https://a.example/pricing"
    full_text_a = "The Basic plan costs $7.99 per month. Old wording here."
    full_text_b = "The Basic plan costs $9.99 per month. New wording here."
    snippet_a = {"excerpt": "Old wording here", "locator": "l1"}
    snippet_b = {"excerpt": "New wording here", "locator": "l1"}
    dossier = _build([
        _src(url, full_text_a, snippets=[snippet_a]),
        _src(url, full_text_b, snippets=[snippet_b]),
    ])
    bundle = export_store_bundle(dossier)
    src = bundle["sources"][0]
    versions = src.get("versions", [])
    version_ids = {v["source_version_id"] for v in versions}
    assert len(version_ids) == 2, "две версии с разным source_version_id"

    evidence = bundle["evidence"]
    assert len(evidence) == 2, "две цитаты — два evidence"
    for ev in evidence:
        svid = ev.get("sourceVersionId")
        assert svid in version_ids, f"цитата привязана к версии {svid}"
    # цитата из версии A не привязана к версии B
    ev_a = next(ev for ev in evidence if ev["excerpt"] == "Old wording here")
    ev_b = next(ev for ev in evidence if ev["excerpt"] == "New wording here")
    assert ev_a["sourceVersionId"] != ev_b["sourceVersionId"]
    assert ev_a["sourceVersionId"] == versions[0]["source_version_id"]
    assert ev_b["sourceVersionId"] == versions[1]["source_version_id"]


def test_old_record_not_overwritten():
    # Старый source record не перезаписывается: текущая запись хранит
    # старый hash, новая версия — в списке versions.
    url = "https://a.example/pricing"
    full_text_a = "Old content about pricing plans."
    full_text_b = "New content about pricing plans and discounts."
    dossier = _build([_src(url, full_text_a), _src(url, full_text_b)])
    bundle = export_store_bundle(dossier)
    src = bundle["sources"][0]
    # запись source record хранит первый hash (не перезаписывается)
    assert src["content_hash"] == src["versions"][0]["content_hash"]
    assert src["versions"][1]["content_hash"] != src["content_hash"]


def test_full_text_of_each_version_saved():
    # Полный текст каждой версии сохраняется (неизменяемое содержимое)
    url = "https://a.example/pricing"
    full_text_a = "The Basic plan costs $7.99 per month. Version one content."
    full_text_b = "The Basic plan costs $9.99 per month. Version two content."
    dossier = _build([_src(url, full_text_a), _src(url, full_text_b)])
    bundle = export_store_bundle(dossier)
    src = bundle["sources"][0]
    versions = src.get("versions", [])
    assert len(versions) == 2, "две версии"
    assert versions[0]["full_text"] == full_text_a, "полный текст версии A"
    assert versions[1]["full_text"] == full_text_b, "полный текст версии B"
    assert versions[0]["url"] == url, "версия связана с URL"
    assert versions[1]["url"] == url, "версия связана с URL"


def test_restore_evidence_by_source_version_id():
    # Возможность восстановить evidence по sourceVersionId: цитата
    # находится в полном тексте своей версии.
    url = "https://a.example/pricing"
    full_text_a = "The Basic plan costs $7.99 per month. Alpha text here."
    full_text_b = "The Basic plan costs $9.99 per month. Beta text here."
    snippet_a = {"excerpt": "Alpha text here", "locator": "l1"}
    snippet_b = {"excerpt": "Beta text here", "locator": "l1"}
    dossier = _build([
        _src(url, full_text_a, snippets=[snippet_a]),
        _src(url, full_text_b, snippets=[snippet_b]),
    ])
    bundle = export_store_bundle(dossier)
    src = bundle["sources"][0]
    versions = {v["source_version_id"]: v for v in src.get("versions", [])}
    evidence = bundle["evidence"]
    assert len(evidence) == 2
    for ev in evidence:
        svid = ev.get("sourceVersionId")
        version = versions[svid]
        # цитата принадлежит конкретной версии: восстанавливаем полный
        # текст версии и находим в нём цитату
        assert ev["excerpt"] in version["full_text"],             f"цитата {ev['excerpt']!r} найдена в версии {svid}"


def test_old_evidence_unchanged_after_new_version():
    # Не меняется старое evidence при поступлении новой версии URL
    url = "https://a.example/pricing"
    full_text_a = "The Basic plan costs $7.99 per month. Old wording here."
    full_text_b = "The Basic plan costs $9.99 per month. New wording here."
    snippet_a = {"excerpt": "Old wording here", "locator": "l1"}
    dossier = _build([_src(url, full_text_a, snippets=[snippet_a])])
    bundle_1 = export_store_bundle(dossier)
    old_ev = bundle_1["evidence"][0]
    old_version_id = old_ev["sourceVersionId"]

    # поступает новая версия
    dossier_2 = _build([
        _src(url, full_text_a, snippets=[snippet_a]),
        _src(url, full_text_b),
    ])
    bundle_2 = export_store_bundle(dossier_2)
    old_ev_2 = [ev for ev in bundle_2["evidence"] if ev["id"] == old_ev["id"]]
    assert old_ev_2, "старое evidence сохраняется при новой версии"
    assert old_ev_2[0]["sourceVersionId"] == old_version_id,         "старое evidence не привязалось к новой версии"
    assert old_ev_2[0]["excerpt"] == old_ev["excerpt"]


if __name__ == "__main__":
    failed = 0
    for fn in [
        test_same_url_same_hash_one_version,
        test_same_url_different_hash_new_version,
        test_missing_full_text_unknown,
        test_quotes_bound_to_specific_version,
        test_old_record_not_overwritten,
        test_full_text_of_each_version_saved,
        test_restore_evidence_by_source_version_id,
        test_old_evidence_unchanged_after_new_version,
    ]:
        try:
            fn()
            print("PASS", fn.__name__)
        except AssertionError as e:
            failed += 1
            print("FAIL", fn.__name__, "-", e)
    if failed:
        raise SystemExit(1)
    print("ALL BLOCK C VERSION TESTS PASSED")
