"""Тесты research/semantic_attribute_classifier.py и подключения в classify_product_pipeline.

Без сети: urllib.request.urlopen запрещён, generate_content подменяется через
monkeypatch атрибута модуля research.gemini_dispatcher.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

MEGA = Path(__file__).resolve().parents[1]
if str(MEGA) not in sys.path:
    sys.path.insert(0, str(MEGA))

from research import gemini_dispatcher as dispatcher  # noqa: E402
from research import semantic_attribute_classifier as sac  # noqa: E402
from scripts.price_classifier import classify_product_pipeline, detect_price  # noqa: E402

TABS = [{"key": "family", "label": "Family"}, {"key": "toys", "label": "Toys"}]


def fact(fid, category, statement, excerpt=None, context=None):
    row = {
        "id": fid,
        "category": category,
        "statement": statement,
        "excerpt": excerpt if excerpt is not None else statement,
        "evidenceClass": "fact",
        "semanticAssessment": "entailed",
    }
    if context is not None:
        row["contextText"] = context
    return row


class FakeDispatch:
    """Подмена generate_content: считает вызовы и возвращает заданный ответ или исключение."""

    def __init__(self, answer=None, error=None, text=None, delay=0.0):
        self.answer = answer
        self.error = error
        self.text = text
        self.delay = delay
        self.calls = 0
        self.prompts = []
        self.temperatures = []

    def __call__(self, prompt, temperature=0.1, max_output_tokens=4096,
                 system_instruction=None, **kwargs):
        self.calls += 1
        self.prompts.append(prompt)
        self.temperatures.append(temperature)
        if self.delay:
            time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        if self.text is not None:
            return {"text": self.text, "model": "model-a", "response": {}}
        return {"text": json.dumps(self.answer, ensure_ascii=False),
                "model": "model-a", "response": {}}


class SemanticBase(unittest.TestCase):
    mode = "live"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.cache = self.tmp / "cache"
        env = {"MC_SEMANTIC_ATTRIBUTES": self.mode,
               "MC_SEMANTIC_ATTR_CACHE_DIR": str(self.cache)}
        patches = [
            mock.patch.dict(os.environ, env),
            mock.patch("urllib.request.urlopen",
                       side_effect=AssertionError("network access is forbidden in tests")),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def cleanup_tmp(self):
        self._tmp.cleanup()

    def install(self, fake):
        p = mock.patch.object(dispatcher, "generate_content", fake)
        p.start()
        self.addCleanup(p.stop)
        return fake

    def off_result(self, raw, facts, tabs, category=None):
        with mock.patch.dict(os.environ, {"MC_SEMANTIC_ATTRIBUTES": "off"}):
            return classify_product_pipeline(raw, facts, tabs, category)

    def cache_files(self):
        return list(self.cache.glob("*.json")) if self.cache.exists() else []


class OffModeTests(SemanticBase):
    mode = "off"

    def test_off_does_not_import_research_or_call_model(self):
        code = (
            "import sys\n"
            "from scripts.price_classifier import classify_product_pipeline\n"
            "classify_product_pipeline({'name': 'X'}, [], None, None)\n"
            "print('RESEARCH_LOADED=' + str(any(m.startswith('research') for m in sys.modules)))\n"
        )
        env = dict(os.environ, MC_SEMANTIC_ATTRIBUTES="off", PYTHONPATH=str(MEGA))
        out = subprocess.run([sys.executable, "-c", code], cwd=str(MEGA), env=env,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("RESEARCH_LOADED=False", out.stdout)

    def test_off_never_calls_generate_content(self):
        fake = self.install(FakeDispatch(answer={"price": "paid", "price_claim_id": "p1",
                                                 "product_type": "ai_service",
                                                 "product_type_claim_id": "p1", "category": "toys"}))
        facts = [fact("p1", "pricing", "Free to download")]
        self.off_result({"name": "Reader"}, facts, TABS, None)
        self.assertEqual(fake.calls, 0)


class ShadowTests(SemanticBase):
    mode = "shadow"

    def setUp(self):
        super().setUp()
        self.addCleanup(self.cleanup_tmp)

    def test_shadow_keeps_output_and_writes_sidecar(self):
        facts = [fact("p1", "pricing", "Helps children practise reading")]
        raw = {"name": "Reader"}
        expected = self.off_result(raw, facts, TABS, None)
        self.install(FakeDispatch(answer={"price": "paid", "price_claim_id": "p1",
                                          "product_type": "ai_service",
                                          "product_type_claim_id": "p1", "category": ""}))
        run_dir = self.tmp / "run"
        run_dir.mkdir()
        got = classify_product_pipeline(raw, facts, TABS, None, run_dir=str(run_dir))
        self.assertEqual(got, expected)
        sidecar = json.loads((run_dir / "semantic-attributes-shadow.json").read_text("utf-8"))
        self.assertEqual(sidecar["mode"], "shadow")
        self.assertEqual(sidecar["candidate"]["product_type"], "ai_service")
        self.assertEqual(sidecar["deterministic"]["product_type"], expected["product_type"])
        self.assertEqual(sidecar["counters"]["items"], 1)

    def test_shadow_counts_fallback_reason(self):
        facts = [fact("p1", "pricing", "Helps children practise reading")]
        raw = {"name": "Reader"}
        expected = self.off_result(raw, facts, TABS, None)
        self.install(FakeDispatch(error=RuntimeError("All carousel cells failed")))
        run_dir = self.tmp / "run"
        run_dir.mkdir()
        got = classify_product_pipeline(raw, facts, TABS, None, run_dir=str(run_dir))
        self.assertEqual(got, expected)
        sidecar = json.loads((run_dir / "semantic-attributes-shadow.json").read_text("utf-8"))
        self.assertEqual(sidecar["fallback_reason"], "RuntimeError")
        self.assertEqual(sidecar["counters"]["fallbacks"], 1)


class LivePriceTests(SemanticBase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.cleanup_tmp)

    def _answer(self, price, claim, ptype="unknown", ptype_claim=None, category=""):
        return {"price": price, "price_claim_id": claim, "product_type": ptype,
                "product_type_claim_id": ptype_claim, "category": category}

    def test_paid_accepted_when_detect_unknown(self):
        facts = [fact("p1", "pricing", "Helps children practise reading")]
        raw = {"name": "Reader"}
        self.assertEqual(detect_price(raw, facts), "unknown")
        self.install(FakeDispatch(answer=self._answer("paid", "p1")))
        got = classify_product_pipeline(raw, facts, TABS, None)
        self.assertEqual(got["price"], "paid")

    def test_freemium_accepted_when_detect_free(self):
        facts = [fact("p1", "pricing", "Free to download")]
        raw = {"name": "Reader"}
        self.assertEqual(detect_price(raw, facts), "free")
        self.install(FakeDispatch(answer=self._answer("freemium", "p1")))
        got = classify_product_pipeline(raw, facts, TABS, None)
        self.assertEqual(got["price"], "freemium")

    def test_claim_not_pricing_is_rejected(self):
        facts = [fact("c1", "capability", "Works offline")]
        raw = {"name": "Reader"}
        expected = self.off_result(raw, facts, TABS, None)
        self.install(FakeDispatch(answer=self._answer("paid", "c1")))
        got = classify_product_pipeline(raw, facts, TABS, None)
        self.assertEqual(got["price"], expected["price"])

    def test_invented_claim_id_is_rejected(self):
        facts = [fact("p1", "pricing", "Free to download")]
        raw = {"name": "Reader"}
        expected = self.off_result(raw, facts, TABS, None)
        self.install(FakeDispatch(answer=self._answer("paid", "invented-999")))
        got = classify_product_pipeline(raw, facts, TABS, None)
        self.assertEqual(got["price"], expected["price"])


class LiveProductTypeTests(SemanticBase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.cleanup_tmp)

    def test_hybrid_is_rejected(self):
        facts = [fact("p1", "capability", "Plays videos and teaches spelling")]
        raw = {"name": "Reader"}
        expected = self.off_result(raw, facts, TABS, None)
        self.install(FakeDispatch(answer={"price": "unknown", "price_claim_id": None,
                                          "product_type": "hybrid",
                                          "product_type_claim_id": "p1", "category": ""}))
        got = classify_product_pipeline(raw, facts, TABS, None)
        self.assertNotEqual(got["product_type"], "hybrid")
        self.assertEqual(got["product_type"], expected["product_type"])

    def test_ai_service_with_valid_claim_recomputes_kind_and_ok(self):
        facts = [fact("p1", "capability", "Generates lessons with AI")]
        raw = {"name": "Reader"}
        self.install(FakeDispatch(answer={"price": "unknown", "price_claim_id": None,
                                          "product_type": "ai_service",
                                          "product_type_claim_id": "p1", "category": "family"}))
        got = classify_product_pipeline(raw, facts, TABS, None)
        self.assertEqual(got["product_type"], "ai_service")
        self.assertEqual(got["kind"], "ai_service")
        self.assertTrue(got["ok"])

    def test_model_unknown_keeps_deterministic_product_type(self):
        facts = [fact("p1", "capability", "Teaches spelling")]
        raw = {"name": "Reader"}
        expected = self.off_result(raw, facts, TABS, None)
        self.install(FakeDispatch(answer={"price": "unknown", "price_claim_id": None,
                                          "product_type": "unknown",
                                          "product_type_claim_id": None, "category": ""}))
        got = classify_product_pipeline(raw, facts, TABS, None)
        self.assertEqual(got["product_type"], expected["product_type"])


class LiveCategoryTests(SemanticBase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.cleanup_tmp)

    def _answer(self, category):
        return {"price": "unknown", "price_claim_id": None, "product_type": "unknown",
                "product_type_claim_id": None, "category": category}

    def test_valid_explicit_category_is_not_overwritten(self):
        facts = [fact("p1", "capability", "Teaches spelling")]
        self.install(FakeDispatch(answer=self._answer("toys")))
        got = classify_product_pipeline({"name": "Reader", "category": "family"}, facts, TABS, None)
        self.assertEqual(got["category"], "family")

    def test_empty_profile_tabs_do_not_use_model_category(self):
        facts = [fact("p1", "capability", "Teaches spelling")]
        self.install(FakeDispatch(answer=self._answer("toys")))
        got = classify_product_pipeline({"name": "Reader"}, facts, None, None)
        self.assertNotEqual(got["category"], "toys")

    def test_invalid_explicit_category_is_cleared_before_fallback(self):
        facts = [fact("p1", "capability", "Teaches spelling")]
        self.install(FakeDispatch(answer=self._answer("")))
        off = self.off_result({"name": "Reader", "category": "shorts"}, facts, TABS, None)
        self.assertFalse(off["ok"])  # базовое поведение: quarantine
        got = classify_product_pipeline({"name": "Reader", "category": "shorts"}, facts, TABS, None)
        self.assertNotEqual(got["category"], "shorts")
        self.assertTrue(got["category_check"]["valid"])
        self.assertTrue(got["ok"])

    def test_invalid_model_category_falls_back_to_resolver(self):
        facts = [fact("p1", "capability", "Teaches spelling")]
        expected = self.off_result({"name": "Reader"}, facts, TABS, None)
        self.install(FakeDispatch(answer=self._answer("shorts")))
        got = classify_product_pipeline({"name": "Reader"}, facts, TABS, None)
        self.assertEqual(got["category"], expected["category"])
        self.assertIn(got["category"], {"family", "toys"})


class ContextAndCacheTests(SemanticBase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.cleanup_tmp)

    def _facts(self):
        return [fact("p1", "pricing", "Free to download", excerpt="Free to download",
                     context="Free to download | Premium from 5 USD per month")]

    def _answer(self):
        return {"price": "freemium", "price_claim_id": "p1", "product_type": "unknown",
                "product_type_claim_id": None, "category": ""}

    def test_context_text_reaches_model_and_excerpt_is_unchanged(self):
        facts = self._facts()
        fake = self.install(FakeDispatch(answer=self._answer()))
        classify_product_pipeline({"name": "Reader"}, facts, TABS, None)
        self.assertIn("Free to download | Premium from 5 USD per month", fake.prompts[0])
        self.assertEqual(facts[0]["excerpt"], "Free to download")

    def test_second_identical_call_hits_cache(self):
        fake = self.install(FakeDispatch(answer=self._answer()))
        first = classify_product_pipeline({"name": "Reader"}, self._facts(), TABS, None)
        second = classify_product_pipeline({"name": "Reader"}, self._facts(), TABS, None)
        self.assertEqual(fake.calls, 1)
        self.assertEqual(second["semantic"]["source"], "cache")
        first.pop("semantic")
        second.pop("semantic")
        self.assertEqual(first, second)

    def test_cache_invalidated_by_tabs_temperature_and_prompt_version(self):
        fake = self.install(FakeDispatch(answer=self._answer()))
        classify_product_pipeline({"name": "Reader"}, self._facts(), TABS, None)
        self.assertEqual(fake.calls, 1)
        other_tabs = TABS + [{"key": "games", "label": "Games"}]
        classify_product_pipeline({"name": "Reader"}, self._facts(), other_tabs, None)
        self.assertEqual(fake.calls, 2)
        with mock.patch.object(sac, "TEMPERATURE", 0.5):
            classify_product_pipeline({"name": "Reader"}, self._facts(), TABS, None)
        self.assertEqual(fake.calls, 3)
        with mock.patch.object(sac, "PROMPT_VERSION", "other-version"):
            classify_product_pipeline({"name": "Reader"}, self._facts(), TABS, None)
        self.assertEqual(fake.calls, 4)

    def test_runtime_error_is_not_cached(self):
        fake = self.install(FakeDispatch(error=RuntimeError("All carousel cells failed")))
        classify_product_pipeline({"name": "Reader"}, self._facts(), TABS, None)
        classify_product_pipeline({"name": "Reader"}, self._facts(), TABS, None)
        self.assertEqual(fake.calls, 2)
        self.assertEqual(self.cache_files(), [])

    def test_broken_json_retried_once_and_not_cached(self):
        fake = self.install(FakeDispatch(text="{not json"))
        expected = self.off_result({"name": "Reader"}, self._facts(), TABS, None)
        got = classify_product_pipeline({"name": "Reader"}, self._facts(), TABS, None)
        self.assertEqual(fake.calls, 2)
        self.assertEqual(got["price"], expected["price"])
        self.assertEqual(self.cache_files(), [])

    def test_no_admissible_facts_skips_model(self):
        fake = self.install(FakeDispatch(answer=self._answer()))
        res = sac.resolve_semantic_attributes("Reader", [], TABS)
        self.assertEqual(fake.calls, 0)
        self.assertEqual(res["reason"], "no_facts")
        self.assertEqual(self.cache_files(), [])

    def test_deadline_returns_fallback_and_is_not_cached(self):
        self.install(FakeDispatch(answer=self._answer(), delay=1.0))
        started = time.monotonic()
        with mock.patch.object(sac, "BUDGET_SECONDS", 0.2):
            res = sac.resolve_semantic_attributes("Reader", self._facts(), TABS)
        self.assertLess(time.monotonic() - started, 0.9)
        self.assertEqual(res["source"], "fallback")
        self.assertEqual(res["reason"], "deadline")
        self.assertEqual(self.cache_files(), [])


if __name__ == "__main__":
    unittest.main()
