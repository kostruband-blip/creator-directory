"""Тесты ТЗ: политика schema_version, структурный валидатор (Блок 2),
проверка offsets цитат (Блок 3), request_id сетевого слоя (Блок 1).
"""

import json
import unittest

from scripts.schema_version import (
    CURRENT_SCHEMA_VERSION, SCHEMA_STATUS_CURRENT, SCHEMA_STATUS_LEGACY,
    SCHEMA_STATUS_UNKNOWN_FUTURE, make_diagnostic, normalize_schema_version,
    read_schema_version,
)
from scripts.pipeline_guards import (
    validate_response_structure, validate_structure_result,
    parse_json_diagnosed_strict, require_dict, InputStructureError,
    ValidationResult,
)
from research.gemini_pipeline import _match_claim_spans, _match_span


class SchemaVersionPolicyTests(unittest.TestCase):
    """Пункт 1: политика schema_version."""

    def test_new_record_has_current_version(self):
        rec = make_diagnostic("test-kind", foo="bar")
        self.assertEqual(rec["schema_version"], CURRENT_SCHEMA_VERSION)
        self.assertEqual(rec["kind"], "test-kind")
        self.assertEqual(rec["foo"], "bar")

    def test_missing_version_is_legacy_not_error(self):
        self.assertIsNone(read_schema_version({"kind": "x"}))
        status = normalize_schema_version({"kind": "x"})[1]
        self.assertEqual(status, SCHEMA_STATUS_LEGACY)

    def test_current_version(self):
        status = normalize_schema_version(
            {"schema_version": CURRENT_SCHEMA_VERSION})[1]
        self.assertEqual(status, SCHEMA_STATUS_CURRENT)

    def test_unknown_future_version_is_explicit(self):
        status = normalize_schema_version(
            {"schema_version": CURRENT_SCHEMA_VERSION + 5})[1]
        self.assertEqual(status, SCHEMA_STATUS_UNKNOWN_FUTURE)
        self.assertTrue(
            normalize_schema_version(
                {"schema_version": CURRENT_SCHEMA_VERSION + 5})[1]
            == SCHEMA_STATUS_UNKNOWN_FUTURE
        )

    def test_non_dict_is_legacy(self):
        status = normalize_schema_version([1, 2, 3])[1]
        self.assertEqual(status, SCHEMA_STATUS_LEGACY)

    def test_normalization_does_not_mutate(self):
        src = {"schema_version": CURRENT_SCHEMA_VERSION + 1, "x": 1}
        snapshot = dict(src)
        normalize_schema_version(src)
        self.assertEqual(src, snapshot)


class StructureValidatorTests(unittest.TestCase):
    """Блок 2: явный структурный валидатор."""

    def test_valid_structure_no_errors(self):
        data = {"claims": [{
            "category": "pricing", "statement": "s",
            "source_url": "https://a", "quote": "q",
        }]}
        self.assertEqual(validate_response_structure(data), [])

    def test_root_not_object(self):
        errors = validate_response_structure([1, 2, 3])
        self.assertTrue(errors)
        self.assertEqual(errors[0]["reason"], "root_not_object")

    def test_missing_required_section(self):
        errors = validate_response_structure({"other": []})
        self.assertTrue(any(
            e["reason"] == "missing_required_section" for e in errors))

    def test_claims_not_list(self):
        errors = validate_response_structure({"claims": "nope"})
        self.assertTrue(any(
            e["reason"] == "claims_not_list" for e in errors))

    def test_claim_missing_required_field(self):
        errors = validate_response_structure({"claims": [
            {"category": "pricing", "statement": "s"}]})
        reasons = {e["reason"] for e in errors}
        self.assertIn("missing_required_field", reasons)

    def test_claim_not_object(self):
        errors = validate_response_structure({"claims": ["nope"]})
        self.assertTrue(any(e["reason"] == "claim_not_object" for e in errors))

    def test_invalid_category(self):
        errors = validate_response_structure({"claims": [
            {"category": "bogus", "statement": "s",
             "source_url": "u", "quote": "q"}]})
        self.assertTrue(any(
            e["reason"] == "invalid_category" and e.get("category") == "bogus"
            for e in errors))

    def test_invalid_status(self):
        errors = validate_response_structure({"claims": [
            {"category": "pricing", "statement": "s",
             "source_url": "u", "quote": "q", "status": "bogus"}]})
        self.assertTrue(any(
            e["reason"] == "invalid_status" for e in errors))

    def test_nested_metadata_source_evidence(self):
        errors = validate_response_structure({"claims": [{
            "category": "pricing", "statement": "s",
            "source_url": "u", "quote": "q",
            "metadata": "not-a-dict",
            "source": "not-a-dict",
            "evidence": "not-a-list",
        }]})
        reasons = {e["reason"] for e in errors}
        self.assertIn("metadata_not_object", reasons)
        self.assertIn("source_not_object", reasons)
        self.assertIn("evidence_not_list", reasons)

    def test_evidence_entry_not_object(self):
        errors = validate_response_structure({"claims": [{
            "category": "pricing", "statement": "s",
            "source_url": "u", "quote": "q",
            "evidence": ["not-a-dict"],
        }]})
        self.assertTrue(any(
            e["reason"] == "evidence_not_object" for e in errors))

    def test_parse_json_diagnosed_strict(self):
        good = '{"claims":[{"category":"pricing","statement":"s","source_url":"u","quote":"q"}]}'
        diag = parse_json_diagnosed_strict(good)
        self.assertEqual(diag["error"], None)
        self.assertEqual(diag["structure_errors"], [])
        bad = '{"claims":[{"category":"nope"}]}'
        diag2 = parse_json_diagnosed_strict(bad)
        self.assertTrue(diag2["structure_errors"])


class OffsetsVerificationTests(unittest.TestCase):
    """Блок 3: проверка original_quote == source_text[start:end]."""

    def test_exact_match_offsets_verify(self):
        text = "The product costs $10 per month. It supports 10 users."
        quote = "The product costs $10 per month."
        m = _match_span(quote, text)
        self.assertIsNotNone(m)
        self.assertEqual(m["mode"], "exact")
        self.assertEqual(text[m["start_offset"]:m["end_offset"]], quote)

    def test_multi_span_claim(self):
        page_text = "First sentence about features. Second sentence about pricing."
        claim = {
            "quote": "First sentence about features.",
            "evidence_spans": [
                {"quote": "First sentence about features.", "source_url": ""},
                {"quote": "Second sentence about pricing.", "source_url": ""},
            ],
        }
        mtype, records = _match_claim_spans(claim, page_text)
        self.assertEqual(mtype, "multi_span")
        self.assertEqual(len(records), 2)
        for rec in records:
            start, end = rec["start_offset"], rec["end_offset"]
            self.assertEqual(page_text[start:end], rec["original_quote"])
            self.assertTrue(rec["offsets_verified"])

    def test_ambiguous_quote_flagged(self):
        text = "Costs $10. Costs $10."
        quote = "Costs $10."
        claim = {"quote": quote, "evidence_spans": [
            {"quote": quote, "source_url": ""}]}
        mtype, records = _match_claim_spans(claim, text)
        self.assertIsNotNone(mtype)
        rec = records[0]
        self.assertTrue(rec["ambiguous_quote"])
        self.assertEqual(rec["quote_occurrences"], 2)

    def test_unmatched_claim_returns_none(self):
        claim = {"quote": "nonexistent", "evidence_spans": [
            {"quote": "nonexistent", "source_url": ""}]}
        self.assertIsNone(_match_claim_spans(claim, "some other text"))


class RequestIdTests(unittest.TestCase):
    """Блок 1: единый request_id."""

    def test_make_request_id(self):
        from research.automatic_pipeline import make_request_id
        rid = make_request_id("batch-1", "https://example.com",
                              "reading-eggs", 0)
        self.assertEqual(rid, "batch-1:https://example.com:reading-eggs:0")

    def test_request_id_unique_per_candidate(self):
        # AUD-06: candidate_key в области уникальности — другой кандидат
        # не получает тот же request_id.
        from research.automatic_pipeline import make_request_id
        r1 = make_request_id("b", "https://a.example", "slug", 0)
        r2 = make_request_id("b", "https://b.example", "slug", 0)
        self.assertNotEqual(r1, r2)

    def test_request_id_stable_on_retry(self):
        # Повторный логический запрос (тот же список URL) — тот же request_id.
        from research.automatic_pipeline import make_request_id
        key = "https://example.com"
        self.assertEqual(make_request_id("b", key, "slug", 0),
                         make_request_id("b", key, "slug", 0))
        # Перестановка URL → другой индекс → другой request_id.
        self.assertNotEqual(make_request_id("b", key, "slug", 0),
                            make_request_id("b", key, "slug", 1))

    def test_request_id_in_fetch_page_result(self):
        # fetch_page без сети: проверяем структуру результата.
        from research.automatic_pipeline import fetch_page
        # Не вызываем сеть — проверяем контракт через inject-able.
        # Заменяем _fetch_page_direct и _jina_fallback_raw.
        import research.automatic_pipeline as ap
        orig_direct, orig_fb = ap._fetch_page_direct, ap._jina_fallback_raw
        try:
            ap._fetch_page_direct = lambda url, request_id="": (
                {"text": "short", "url": url, "final_url": url,
                 "http_status": 200, "request_id": request_id})
            ap._jina_fallback_raw = lambda url, request_id="": (
                "URL Source: https://example.com\nFinal URL: https://example.com/x\nMarkdown Content:\n"
                + "x" * 2000)
            res = fetch_page("https://example.com", request_id="req-42")
            self.assertNotEqual(res["request_id"], "req-42")
            self.assertEqual(res["parent_request_id"], "req-42")
            self.assertEqual(res["root_request_id"], "req-42")
            self.assertEqual(res["requested_url"], "https://example.com")
            self.assertEqual(res["final_url"], "https://example.com/x")
            self.assertEqual(res["via"], "fallback")
            self.assertEqual(res["target_http_status"], 200)
            self.assertEqual(res["proxy_http_status"], 200)
        finally:
            ap._fetch_page_direct = orig_direct
            ap._jina_fallback_raw = orig_fb


class ValidationResultTests(unittest.TestCase):
    """AUD-02: ValidationResult, require_dict, сохранённая диагностика."""

    def test_validate_structure_result_valid(self):
        result = validate_structure_result(
            {"claims": [{"statement": "s", "category": "capability",
                         "source_url": "https://x", "quote": "q"}]})
        self.assertIsInstance(result, ValidationResult)
        self.assertTrue(result.ok)
        self.assertEqual(result.errors, [])

    def test_validate_structure_result_collects_all_errors(self):
        data = {"claims": [
            {"statement": "s1"},  # missing category/source_url/quote
            {"statement": "s2", "category": "bad", "source_url": "u",
             "quote": "q"},
        ]}
        result = validate_structure_result(data)
        self.assertFalse(result.ok)
        # Ошибки обеих claims сохранены, не только первая.
        paths = {e.get("path") for e in result.errors}
        self.assertTrue(any("claims[0]" in (p or "") for p in paths))
        self.assertTrue(any("claims[1]" in (p or "") for p in paths))

    def test_validate_response_structure_delegates(self):
        # Старый вход продолжает работать, ошибки не теряются.
        errs = validate_response_structure([1, 2, 3])
        self.assertEqual(errs, validate_structure_result([1, 2, 3]).errors)
        self.assertNotEqual(errs, [])

    def test_require_dict_rejects_non_dict(self):
        with self.assertRaises(InputStructureError):
            require_dict([1, 2], path="queue.item.discovered_data")
        with self.assertRaises(InputStructureError):
            require_dict(None)
        self.assertEqual(require_dict({"a": 1}), {"a": 1})

    def test_evidence_type_checks(self):
        data = {"claims": [{"statement": "s", "category": "capability",
                            "source_url": "https://x", "quote": "q",
                            "evidence": [{"source_url": 5, "quote": ""}]}]}
        errs = validate_structure_result(data).errors
        reasons = {e.get("reason") for e in errs}
        self.assertIn("invalid_field_type", reasons)

    def test_evidence_spans_required_fields(self):
        data = {"claims": [{"statement": "s", "category": "capability",
                            "source_url": "https://x", "quote": "q",
                            "evidence_spans": [{"source_url": "u"}]}]}
        errs = validate_structure_result(data).errors
        self.assertTrue(any(e.get("reason") == "missing_required_field"
                            and e.get("field") == "original_quote"
                            for e in errs))

    def test_parse_json_diagnosed_strict_preserves_errors(self):
        raw = json.dumps({"claims": [{"statement": "only-statement"}]})
        diag = parse_json_diagnosed_strict(raw)
        self.assertIn("structure_errors", diag)
        self.assertNotEqual(diag["structure_errors"], [])
        # Ошибки структуры дошли в диагностический объект.
        reasons = {e.get("reason") for e in diag["structure_errors"]}
        self.assertIn("missing_required_field", reasons)

    def test_unhashable_category_no_typeerror(self):
        # Неhashable значение в категории — диагностика, не TypeError.
        data = {"claims": [{"statement": "s", "category": ["pricing"],
                            "source_url": "u", "quote": "q"}]}
        errs = validate_structure_result(data).errors
        self.assertTrue(any(e.get("reason") == "invalid_category"
                            for e in errs))


class ArtifactVersionGateTests(unittest.TestCase):
    """AUD-09: строгий version gate + структурный контракт."""

    def test_dossier_current(self):
        from scripts.schema_version import (validate_artifact_version,
                                            SCHEMA_STATUS_CURRENT)
        obj = {"schemaVersion": "stage4-dossier-v1", "item": {"name": "x"}}
        self.assertEqual(validate_artifact_version(obj, "dossier"),
                         SCHEMA_STATUS_CURRENT)

    def test_dossier_unknown_future(self):
        from scripts.schema_version import (validate_artifact_version,
                                            ArtifactVersionError)
        with self.assertRaises(ArtifactVersionError):
            validate_artifact_version(
                {"schemaVersion": "stage4-dossier-v99", "item": {}},
                "dossier")

    def test_dossier_missing_version_legacy_requires_structure(self):
        from scripts.schema_version import (validate_artifact_version,
                                            SCHEMA_STATUS_LEGACY,
                                            ArtifactSchemaError)
        # Пустой dict без schemaVersion — НЕ автоматически legacy.
        with self.assertRaises(ArtifactSchemaError):
            validate_artifact_version({}, "dossier")
        # Valid dossier без version → legacy через адаптер.
        obj = {"item": {"name": "x"}, "candidateClaims": []}
        self.assertEqual(validate_artifact_version(obj, "dossier"),
                         SCHEMA_STATUS_LEGACY)

    def test_evidence_store_legacy(self):
        from scripts.schema_version import (validate_artifact_version,
                                            SCHEMA_STATUS_LEGACY)
        self.assertEqual(
            validate_artifact_version({"sources": [], "evidence": [],
                                       "claims": []}, "evidence-store"),
            SCHEMA_STATUS_LEGACY)

    def test_evidence_store_current(self):
        from scripts.schema_version import (validate_artifact_version,
                                            SCHEMA_STATUS_CURRENT,
                                            CURRENT_SCHEMA_VERSION)
        obj = {"schema_version": CURRENT_SCHEMA_VERSION,
               "sources": [], "evidence": [], "claims": []}
        self.assertEqual(
            validate_artifact_version(obj, "evidence-store"),
            SCHEMA_STATUS_CURRENT)

    def test_unknown_artifact_type(self):
        from scripts.schema_version import (validate_artifact_version,
                                            ArtifactVersionError,
                                            UNKNOWN_ARTIFACT_TYPE)
        self.assertEqual(UNKNOWN_ARTIFACT_TYPE, "unknown_artifact_type")
        with self.assertRaises(ArtifactVersionError):
            validate_artifact_version({}, "fetch-result")

    def test_unknown_future_version(self):
        from scripts.schema_version import (validate_artifact_version,
                                            ArtifactVersionError)
        with self.assertRaises(ArtifactVersionError):
            validate_artifact_version(
                {"schema_version": 999, "request_id": "r", "url": "u"},
                "raw-http-manifest")

    def test_raw_http_manifest_record(self):
        from scripts.schema_version import (validate_artifact_version,
                                            SCHEMA_STATUS_CURRENT,
                                            CURRENT_SCHEMA_VERSION)
        rec = {"schema_version": CURRENT_SCHEMA_VERSION, "request_id": "r",
               "url": "https://x"}
        self.assertEqual(
            validate_artifact_version(rec, "raw-http-manifest"),
            SCHEMA_STATUS_CURRENT)

    def test_bool_version_rejected(self):
        from scripts.schema_version import (validate_artifact_version,
                                            ArtifactSchemaError)
        # bool — подкласс int, но НЕ числовая версия.
        with self.assertRaises(ArtifactSchemaError):
            validate_artifact_version(
                {"schema_version": True, "sources": [], "evidence": [],
                 "claims": []}, "evidence-store")

    def test_arbitrary_json_without_version_rejected(self):
        from scripts.schema_version import (validate_artifact_version,
                                            ArtifactSchemaError)
        # Произвольный JSON без version не проходит gate.
        with self.assertRaises(ArtifactSchemaError):
            validate_artifact_version({"foo": "bar"}, "evidence-store")

    def test_evidence_store_ref_integrity(self):
        from scripts.schema_version import (validate_artifact_version,
                                            ArtifactSchemaError)
        # evidenceIds ссылается на несуществующий evidence — ошибка.
        bad = {"sources": [{"id": "s1", "url": "u"}],
               "evidence": [{"id": "e1", "sourceId": "s1"}],
               "claims": [{"id": "c1", "statement": "s",
                           "evidenceIds": ["missing"]}]}
        with self.assertRaises(ArtifactSchemaError):
            validate_artifact_version(bad, "evidence-store")

    def test_evidence_store_duplicate_ids(self):
        from scripts.schema_version import (validate_artifact_version,
                                            ArtifactSchemaError)
        bad = {"sources": [{"id": "s1", "url": "u"},
                           {"id": "s1", "url": "u2"}],
               "evidence": [], "claims": []}
        with self.assertRaises(ArtifactSchemaError):
            validate_artifact_version(bad, "evidence-store")

    def test_legacy_adapter_returns_normalized_copy(self):
        from scripts.schema_version import (validate_artifact,
                                            SCHEMA_STATUS_LEGACY)
        obj = {"sources": [], "evidence": [], "claims": []}
        res = validate_artifact(obj, "evidence-store")
        self.assertEqual(res.status, SCHEMA_STATUS_LEGACY)
        self.assertTrue(res.ok)
        # Исходный не мутируётся; normalized — копия.
        self.assertIsNotNone(res.normalized)
        self.assertEqual(res.normalized, obj)

    def test_supported_types_complete(self):
        from scripts.schema_version import SUPPORTED_ARTIFACT_TYPES
        self.assertEqual(
            set(SUPPORTED_ARTIFACT_TYPES),
            {"dossier", "evidence-store", "run-manifest",
             "raw-http-manifest", "approved-dataset"})


if __name__ == "__main__":
    unittest.main()
