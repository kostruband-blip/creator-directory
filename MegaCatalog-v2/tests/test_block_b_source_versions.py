"""Блок B (ТЗ): проверка Evidence по конкретной версии источника.

Для каждого Evidence используется Evidence.sourceVersionId →
Source.versions[].source_version_id → versions[].full_text →
_validate_quote(). Актуальный full_text источника НЕ подменяет текст
версии. Неподтверждённые результаты — безопасный отказ (not_checked).

B1–B12: сценарии проверки версии. B13 (главный): интеграционный тест
_verify_evidence_records() с одним URL, двумя версиями, двумя Evidence
с разными sourceVersionId — цитаты проверяются независимо.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research.research_engine import _content_sha256
from research.semantic_verifier import (
    _resolve_source_version_text,
    _verify_evidence_records,
)


def _version(svid, text, hash_text=None):
    return {
        "source_version_id": svid,
        "url": "https://a.example/pricing",
        "content_hash": _content_sha256(hash_text if hash_text is not None else text),
        "content_hash_status": "verified",
        "content_hash_version": "v1",
        "full_text": text,
    }


def _bundle(source, evidence=None, claims=None):
    return {
        "sources": [source],
        "evidence": evidence or [],
        "claims": claims or [],
    }


def _source(versions, full_text=""):
    return {
        "id": "src-1", "url": "https://a.example/pricing",
        "full_text": full_text,
        "versions": versions,
        "content_hash": versions[0]["content_hash"] if versions else "",
        "content_hash_status": "verified" if versions else "unknown",
        "content_hash_version": "v1",
    }


def _claim(cid, spans, ev_ids=None):
    return {
        "id": cid, "category": "capability", "statement": "statement",
        "evidenceIds": ev_ids or [], "evidence_spans": spans,
    }


def test_b1_quote_in_version_1():
    # B1: Evidence версии 1, цитата есть в версии 1 → passed.
    v1 = _version("v1", "The Basic plan costs $7.99 per month. Alpha text here.")
    v2 = _version("v2", "The Basic plan costs $9.99 per month. Beta text here.")
    src = _source([v1, v2])
    bundle = _bundle(
        src,
        evidence=[{"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v1",
                   "excerpt": "Alpha text here."}],
        claims=[_claim("c1", [{"quote": "Alpha text here.",
                               "source_url": "https://a.example/pricing"}],
                      ["ev-1"])],
    )
    records = _verify_evidence_records(bundle, {})
    assert records[0]["quote_validation"] == "passed"
    assert records[0]["source_version_id"] == "v1"


def test_b2_quote_only_in_version_2():
    # B2: Evidence версии 2, цитата есть только в версии 2 → passed.
    v1 = _version("v1", "The Basic plan costs $7.99 per month. Alpha text here.")
    v2 = _version("v2", "The Basic plan costs $9.99 per month. Beta text here.")
    src = _source([v1, v2])
    bundle = _bundle(
        src,
        evidence=[{"id": "ev-2", "sourceId": "src-1", "sourceVersionId": "v2",
                   "excerpt": "Beta text here."}],
        claims=[_claim("c2", [{"quote": "Beta text here.",
                               "source_url": "https://a.example/pricing"}],
                      ["ev-2"])],
    )
    records = _verify_evidence_records(bundle, {})
    assert records[0]["quote_validation"] == "passed"
    assert records[0]["source_version_id"] == "v2"


def test_b3_quote_version_1_not_in_version_1():
    # B3: Evidence версии 1, цитата есть только в версии 2 → failed.
    v1 = _version("v1", "The Basic plan costs $7.99 per month. Alpha text here.")
    v2 = _version("v2", "The Basic plan costs $9.99 per month. Beta text here.")
    src = _source([v1, v2])
    bundle = _bundle(
        src,
        evidence=[{"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v1",
                   "excerpt": "Beta text here."}],
        claims=[_claim("c3", [{"quote": "Beta text here.",
                               "source_url": "https://a.example/pricing"}],
                      ["ev-1"])],
    )
    records = _verify_evidence_records(bundle, {})
    assert records[0]["quote_validation"] == "failed"
    assert records[0]["rejection_reason"] == "quote_not_found_in_source"


def test_b4_version_not_found():
    # B4: версия не найдена → not_checked (не подменяется актуальным текстом).
    v1 = _version("v1", "Alpha text here.")
    src = _source([v1], full_text="The Basic plan costs $7.99 per month. Beta text here.")
    bundle = _bundle(
        src,
        evidence=[{"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "vX",
                   "excerpt": "Beta text here."}],
        claims=[_claim("c4", [{"quote": "Beta text here.",
                               "source_url": "https://a.example/pricing"}],
                      ["ev-1"])],
    )
    records = _verify_evidence_records(bundle, {})
    assert records[0]["quote_validation"] == "not_checked"
    assert records[0]["rejection_reason"] == "source_version_not_found"


def test_b5_source_version_id_missing():
    # B5: sourceVersionId отсутствует → not_checked.
    v1 = _version("v1", "Alpha text here.")
    src = _source([v1])
    bundle = _bundle(
        src,
        evidence=[{"id": "ev-1", "sourceId": "src-1",
                   "excerpt": "Alpha text here."}],
        claims=[_claim("c5", [{"quote": "Alpha text here.",
                               "source_url": "https://a.example/pricing"}],
                      ["ev-1"])],
    )
    records = _verify_evidence_records(bundle, {})
    assert records[0]["quote_validation"] == "not_checked"
    assert records[0]["rejection_reason"] == "source_version_id_missing"


def test_b6_version_full_text_missing():
    # B6: у версии отсутствует full_text → not_checked.
    v1 = _version("v1", "Alpha text here.")
    v2 = {"source_version_id": "v2", "url": "https://a.example/pricing",
          "content_hash": "", "content_hash_status": "unknown",
          "content_hash_version": "v1", "full_text": ""}
    src = _source([v1, v2])
    bundle = _bundle(
        src,
        evidence=[{"id": "ev-2", "sourceId": "src-1", "sourceVersionId": "v2",
                   "excerpt": "Alpha text here."}],
        claims=[_claim("c6", [{"quote": "Alpha text here.",
                               "source_url": "https://a.example/pricing"}],
                      ["ev-2"])],
    )
    records = _verify_evidence_records(bundle, {})
    assert records[0]["quote_validation"] == "not_checked"
    assert records[0]["rejection_reason"] == "source_version_full_text_missing"


def test_b7_two_texts_one_url_independent():
    # B7: два разных текста одного URL — проверяются независимо.
    v1 = _version("v1", "Alpha text here. Version one.")
    v2 = _version("v2", "Beta text here. Version two.")
    src = _source([v1, v2])
    bundle = _bundle(
        src,
        evidence=[
            {"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v1",
             "excerpt": "Alpha text here."},
            {"id": "ev-2", "sourceId": "src-1", "sourceVersionId": "v2",
             "excerpt": "Beta text here."},
        ],
        claims=[
            _claim("c7a", [{"quote": "Alpha text here.",
                            "source_url": "https://a.example/pricing"}], ["ev-1"]),
            _claim("c7b", [{"quote": "Beta text here.",
                            "source_url": "https://a.example/pricing"}], ["ev-2"]),
        ],
    )
    records = _verify_evidence_records(bundle, {})
    assert records[0]["quote_validation"] == "passed"
    assert records[1]["quote_validation"] == "passed"
    assert records[0]["source_version_id"] == "v1"
    assert records[1]["source_version_id"] == "v2"


def test_b8_old_evidence_keeps_old_version():
    # B8: повторная загрузка URL — старое Evidence сохраняет прежнюю версию.
    v1 = _version("v1", "Old content. Alpha text here.")
    src = _source([v1])
    bundle_1 = _bundle(
        src,
        evidence=[{"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v1",
                   "excerpt": "Alpha text here."}],
        claims=[_claim("c8", [{"quote": "Alpha text here.",
                               "source_url": "https://a.example/pricing"}],
                      ["ev-1"])],
    )
    r1 = _verify_evidence_records(bundle_1, {})
    assert r1[0]["quote_validation"] == "passed"

    # Поступает новая версия; старое Evidence всё ещё указывает v1.
    v2 = _version("v2", "New content. Beta text here.")
    src2 = _source([v1, v2], full_text="New content. Beta text here.")
    bundle_2 = _bundle(
        src2,
        evidence=[{"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v1",
                   "excerpt": "Alpha text here."}],
        claims=[_claim("c8", [{"quote": "Alpha text here.",
                               "source_url": "https://a.example/pricing"}],
                      ["ev-1"])],
    )
    r2 = _verify_evidence_records(bundle_2, {})
    # Старая цитата всё ещё проверяется по старой версии → passed.
    assert r2[0]["quote_validation"] == "passed"
    assert r2[0]["source_version_id"] == "v1"


def test_b9_duplicate_version_id_integrity_error():
    # B9: дублирующийся ID версии — ошибка целостности (не выбирается
    # произвольно).
    v1 = _version("v1", "Alpha text here.")
    v1_dup = _version("v1", "Different text.")
    src = _source([v1, v1_dup])
    bundle = _bundle(
        src,
        evidence=[{"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v1",
                   "excerpt": "Alpha text here."}],
        claims=[_claim("c9", [{"quote": "Alpha text here.",
                               "source_url": "https://a.example/pricing"}],
                      ["ev-1"])],
    )
    records = _verify_evidence_records(bundle, {})
    assert records[0]["quote_validation"] == "not_checked"
    assert records[0]["rejection_reason"] == \
        "source_version_integrity_error:duplicate_version_id"


def test_b10_version_hash_mismatch():
    # B10: хеш версии не совпадает с текстом — ошибка целостности /
    # not_checked (безопасный отказ).
    v1 = _version("v1", "Alpha text here.", hash_text="other text")
    src = _source([v1])
    bundle = _bundle(
        src,
        evidence=[{"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v1",
                   "excerpt": "Alpha text here."}],
        claims=[_claim("c10", [{"quote": "Alpha text here.",
                               "source_url": "https://a.example/pricing"}],
                      ["ev-1"])],
    )
    records = _verify_evidence_records(bundle, {})
    assert records[0]["quote_validation"] == "not_checked"
    assert records[0]["rejection_reason"] == "source_version_hash_mismatch"


def test_b11_quote_in_current_full_text_not_in_version():
    # B11: цитата в Source.full_text, но в указанной версии её нет →
    # failed (не подменяется текущим текстом).
    v1 = _version("v1", "Version one text only.")
    src = _source([v1], full_text="Version one text only. Beta text here.")
    bundle = _bundle(
        src,
        evidence=[{"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v1",
                   "excerpt": "Beta text here."}],
        claims=[_claim("c11", [{"quote": "Beta text here.",
                               "source_url": "https://a.example/pricing"}],
                      ["ev-1"])],
    )
    records = _verify_evidence_records(bundle, {})
    assert records[0]["quote_validation"] == "failed", (
        "цитата из актуального текста не проверяется по версии")
    assert records[0]["rejection_reason"] == "quote_not_found_in_source"


def test_b12_same_text_different_urls_independent():
    # B12: две версии с одинаковым текстом и разными URL — независимые
    # связи сохраняются.
    v1 = _version("v1", "Same content.")
    v2 = _version("v2", "Same content.")
    src1 = dict(_source([v1]), url="https://a.example/1", id="src-1")
    src2 = dict(_source([v2]), url="https://b.example/2", id="src-2")
    bundle = {
        "sources": [src1, src2],
        "evidence": [
            {"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v1",
             "excerpt": "Same content."},
            {"id": "ev-2", "sourceId": "src-2", "sourceVersionId": "v2",
             "excerpt": "Same content."},
        ],
        "claims": [
            _claim("c12a", [{"quote": "Same content.",
                             "source_url": "https://a.example/1"}], ["ev-1"]),
            _claim("c12b", [{"quote": "Same content.",
                             "source_url": "https://b.example/2"}], ["ev-2"]),
        ],
    }
    records = _verify_evidence_records(bundle, {})
    assert records[0]["quote_validation"] == "passed"
    assert records[1]["quote_validation"] == "passed"
    assert records[0]["source_id"] == "src-1"
    assert records[1]["source_id"] == "src-2"


def test_b13_main_integration_two_versions_two_evidence():
    # B13 (главный): интеграционный тест реального _verify_evidence_records:
    # один URL, две разные версии текста, два Evidence с разными
    # sourceVersionId, разные цитаты — каждая цитата существует только
    # в своей версии. Обе проверки независимы → passed. Затем версии
    # меняются местами в Evidence → обе проверки становятся failed.
    v1 = _version("v1", "The Basic plan costs $7.99 per month. Alpha quote here.")
    v2 = _version("v2", "The Basic plan costs $9.99 per month. Beta quote here.")
    src = _source([v1, v2])
    evidence = [
        {"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v1",
         "excerpt": "Alpha quote here."},
        {"id": "ev-2", "sourceId": "src-1", "sourceVersionId": "v2",
         "excerpt": "Beta quote here."},
    ]
    claims = [
        _claim("c-alpha", [{"quote": "Alpha quote here.",
                            "source_url": "https://a.example/pricing"}], ["ev-1"]),
        _claim("c-beta", [{"quote": "Beta quote here.",
                           "source_url": "https://a.example/pricing"}], ["ev-2"]),
    ]
    records = _verify_evidence_records(_bundle(src, evidence, claims), {})
    assert records[0]["quote_validation"] == "passed"
    assert records[1]["quote_validation"] == "passed"
    assert records[0]["source_version_id"] == "v1"
    assert records[1]["source_version_id"] == "v2"

    # Перестановка версий в Evidence: цитата из версии 1 проверяется
    # по версии 2 и наоборот → обе failed.
    evidence_swapped = [
        {"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v2",
         "excerpt": "Alpha quote here."},
        {"id": "ev-2", "sourceId": "src-1", "sourceVersionId": "v1",
         "excerpt": "Beta quote here."},
    ]
    records2 = _verify_evidence_records(
        _bundle(src, evidence_swapped, claims), {})
    assert records2[0]["quote_validation"] == "failed"
    assert records2[1]["quote_validation"] == "failed"
    assert records2[0]["rejection_reason"] == "quote_not_found_in_source"
    assert records2[1]["rejection_reason"] == "quote_not_found_in_source"


if __name__ == "__main__":
    failed = 0
    for fn in [
        test_b1_quote_in_version_1,
        test_b2_quote_only_in_version_2,
        test_b3_quote_version_1_not_in_version_1,
        test_b4_version_not_found,
        test_b5_source_version_id_missing,
        test_b6_version_full_text_missing,
        test_b7_two_texts_one_url_independent,
        test_b8_old_evidence_keeps_old_version,
        test_b9_duplicate_version_id_integrity_error,
        test_b10_version_hash_mismatch,
        test_b11_quote_in_current_full_text_not_in_version,
        test_b12_same_text_different_urls_independent,
        test_b13_main_integration_two_versions_two_evidence,
    ]:
        try:
            fn()
            print("PASS", fn.__name__)
        except AssertionError as e:
            failed += 1
            print("FAIL", fn.__name__, "-", e)
    if failed:
        raise SystemExit(1)
    print("ALL BLOCK B SOURCE VERSION TESTS PASSED")
