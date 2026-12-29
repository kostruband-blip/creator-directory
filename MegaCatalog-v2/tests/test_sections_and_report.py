"""Блоки C, D, F, G: секции, multi-span, отчётность.

Интеграционные и unit-тесты: пустые ответы секций (insufficient_evidence),
section_diagnostics в report, multi-span provenance, fuzzy≠evidence,
duplicate_content, soft-404/shell.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import research.gemini_pipeline as gp
from research.content_validator import classify_page
from research.gemini_pipeline import _build_section_diagnostics


PAGE = (
    "KiwiCo delivers monthly crates for children. Ages 3-6 Play & Learn "
    "Koala Crate includes hands-on activities. The price is $39.95 per "
    "month for the Koala Crate subscription. Koala Crate ships monthly "
    "to subscribers across the region."
)


def _run(response, pages, extra_urls=None):
    """Прогон process_one с замоканными генерациями и fetch."""
    gp._STAGE1_DROPPED.clear()
    gp._STAGE1_SECTION_FAILURES.clear()
    gp._STAGE1_JSON_DIAG.clear()

    class FakeQueue:
        def claim_next(self):
            rec = {"id": "kiwico", "item_kind": "ai_service"}
            if extra_urls:
                rec["extra_urls"] = list(extra_urls)
            return {
                "candidate_id": "cand-1", "name": "KiwiCo",
                "url": "https://kiwico.example/",
                "discovered_data": {"source_record": rec},
            }

        def set_status(self, cid, status, error=None):
            pass

    with tempfile.TemporaryDirectory() as td:
        def _fetch(url):
            return pages.get(url, {"url": url, "text": PAGE,
                                   "text_length": len(PAGE)} | {
                "target_http_status": 200, "proxy_http_status": None})
        def _gen(*a, **k):
            return response
        with patch.object(gp, "CandidateQueue", lambda: FakeQueue()), \
                patch.object(gp, "_active_profile", lambda: {
                    "profile_id": "test", "url_suffixes": [],
                    "external_sources": [], "passes": []}), \
                patch.object(gp, "_fetch_with_fallback", _fetch), \
                patch.object(gp, "generate_content", side_effect=_gen), \
                patch.object(gp, "app_data_root", lambda: Path(td)):
            gp.process_one()
            root = sorted((Path(td) / "kiwico" / "gemini-runs").iterdir())[0]
            out = {}
            for name in ("report.json", "evidence-store-bundle.json",
                         "stage4-dossier.json"):
                p = root / name
                if p.exists():
                    out[name] = json.loads(p.read_text(encoding="utf-8"))
            return out


class SectionDiagnosticsTests(unittest.TestCase):
    """Блок C: пустые ответы секций → insufficient_evidence."""

    def test_empty_section_reports_insufficient_evidence(self):
        # Только pricing-claim. capability/limit/alternative — пустые.
        response = {"text": json.dumps({"claims": [{
            "category": "pricing", "statement": "Цена 39.95",
            "source_url": "https://kiwico.example/",
            "quote": "The price is $39.95 per month"}]}),
            "model": "test-model"}
        out = _run(response, {
            "https://kiwico.example/": {
                "url": "https://kiwico.example/", "text": PAGE,
                "text_length": len(PAGE)}})
        rep = out["report.json"]
        sd = {s["section"]: s for s in rep["section_diagnostics"]}
        self.assertIn("capability", sd)
        self.assertEqual(sd["capability"]["claims_accepted"], 0)
        self.assertIn("insufficient_evidence", sd["capability"]["reasons"])
        self.assertIn("alternative", sd)
        self.assertIn("insufficient_evidence", sd["alternative"]["reasons"])
        # pricing — есть claim, exact
        self.assertEqual(sd["pricing"]["claims_accepted"], 1)
        self.assertEqual(sd["pricing"]["exact_accepted"], 1)

    def test_empty_claims_flag(self):
        # Пустой claims-ответ (valid JSON, пустой список).
        response = {"text": json.dumps({"claims": []}),
                    "model": "test-model"}
        out = _run(response, {
            "https://kiwico.example/": {
                "url": "https://kiwico.example/", "text": PAGE,
                "text_length": len(PAGE)}})
        rep = out["report.json"]
        # Каждая секция — empty/insufficient
        for s in rep["section_diagnostics"]:
            self.assertIn("insufficient_evidence", s["reasons"])

    def test_build_section_diagnostics_direct(self):
        pass_specs = [("pricing", {"pricing"}, "f"), ("limit", {"docs"}, "f")]
        raw_log = []
        json_diag = [
            {"section": "pricing", "attempt": 0, "parse_status": "ok",
             "parsed_claims": []},
        ]
        failures = {}
        accepted = [{"category": "pricing", "match_type": "exact",
                      "source_url": "https://x/"}]
        sd = _build_section_diagnostics(
            pass_specs, raw_log, json_diag, failures, accepted)
        by_cat = {s["section"]: s for s in sd}
        self.assertEqual(by_cat["pricing"]["claims_accepted"], 1)
        self.assertEqual(by_cat["pricing"]["exact_accepted"], 1)
        self.assertEqual(by_cat["limit"]["claims_accepted"], 0)
        self.assertIn("insufficient_evidence", by_cat["limit"]["reasons"])


class MultiSpanReportTests(unittest.TestCase):
    """Блок D/F: multi-span + provenance в report/bundle."""

    def test_multi_span_claim_in_report(self):
        response = {"text": json.dumps({"claims": [{
            "category": "pricing", "statement": "Цена 39.95",
            "source_url": "https://kiwico.example/",
            "quote": "The price is $39.95 per month",
            "evidence_spans": [
                {"quote": "The price is $39.95 per month",
                 "source_url": "https://kiwico.example/"},
                {"quote": "for the Koala Crate subscription",
                 "source_url": "https://kiwico.example/"}]}]}),
            "model": "test-model"}
        out = _run(response, {
            "https://kiwico.example/": {
                "url": "https://kiwico.example/", "text": PAGE,
                "text_length": len(PAGE)}})
        rep = out["report.json"]
        self.assertGreaterEqual(rep["quote_match_types"]["multi_span"], 1)
        bundle = out["evidence-store-bundle.json"]
        claim = bundle["claims"][0]
        self.assertEqual(len(claim["evidence_spans"]), 2)
        self.assertTrue(all("source_url" in s for s in claim["evidence_spans"]))

    def test_fetch_summary_in_report(self):
        """Блок B/F: fetch_summary с разграниченными статусами."""
        response = {"text": json.dumps({"claims": []}),
                    "model": "test-model"}
        out = _run(response, {
            "https://kiwico.example/": {
                "url": "https://kiwico.example/", "text": PAGE,
                "text_length": len(PAGE)}})
        rep = out["report.json"]
        fs = rep["fetch_summary"]
        self.assertEqual(fs["total_requests"], 1)
        self.assertEqual(fs["fetched"], 1)
        self.assertEqual(fs["failed"], 0)
        self.assertIn("soft_404", fs)
        self.assertIn("generic_shell", fs)
        # fetch_results — разграниченные статусы
        r = rep["fetch_results"][0]
        self.assertEqual(r["content_status"], "valid_content")


class Soft404ShellTests(unittest.TestCase):
    """Блок B: soft-404/shell не evidence, proxy 200 не скрывает ошибку."""

    def test_soft_404_not_usable(self):
        res = classify_page({"text": "Page not found — 404 error",
                             "target_http_status": 200,
                             "proxy_http_status": None})
        self.assertEqual(res["content_status"], "soft_404")
        self.assertFalse(res["usable"])

    def test_shell_not_usable(self):
        text = ("Home About Contact Menu Sign in Sign up Login Register "
                "Subscribe Newsletter Cookie Privacy Terms Help Support "
                "FAQ Shop Store Search") * 3
        res = classify_page({"text": text, "target_http_status": 200})
        self.assertEqual(res["content_status"], "generic_shell")
        self.assertFalse(res["usable"])

    def test_proxy_200_does_not_hide_target_error(self):
        res = classify_page({"text": "Page not found",
                             "target_http_status": 404,
                             "proxy_http_status": 200})
        self.assertEqual(res["content_status"], "soft_404")
        self.assertFalse(res["usable"])
        self.assertEqual(res["target_http_status"], 404)
        self.assertEqual(res["proxy_http_status"], 200)

    def test_duplicate_not_independent_source(self):
        """Блок B: дубль по тексту — не независимый источник.

        Два разных URL с одинаковым (нормализованным) содержимым: второй
        страница отсеивается как duplicate_content, не строит claim и
        учитывается в fetch_summary.duplicate_text.
        """
        response = {"text": json.dumps({"claims": [{
            "category": "pricing", "statement": "Цена 39.95",
            "source_url": "https://kiwico.example/",
            "quote": "The price is $39.95 per month"}]}),
            "model": "test-model"}
        out = _run(response, {
            "https://kiwico.example/": {
                "url": "https://kiwico.example/", "text": PAGE,
                "text_length": len(PAGE), "target_http_status": 200,
                "proxy_http_status": None},
            "https://kiwico.example/copy": {
                "url": "https://kiwico.example/copy", "text": PAGE,
                "text_length": len(PAGE), "target_http_status": 200,
                "proxy_http_status": None},
        }, extra_urls=["https://kiwico.example/copy"])
        rep = out["report.json"]
        fs = rep["fetch_summary"]
        # Вторая страница — дубль по тексту.
        self.assertEqual(fs["duplicate_text"], 1)
        dup = [r for r in rep["fetch_results"]
               if r["content_status"] == "duplicate_content"]
        self.assertEqual(len(dup), 1)
        self.assertEqual(dup[0]["status"], "duplicate_text")
        self.assertEqual(dup[0]["url"], "https://kiwico.example/copy")
        # fetched — только первая страница.
        self.assertEqual(fs["fetched"], 1)

    def test_duplicate_url_not_independent_source(self):
        """Блок B: дубль URL (одна каноническая URL) — не независимый источник.

        Два URL с одинаковой канонической URL (разный case host), но
        разным содержимым — dedup по URL (не по тексту). Вторая страница
        отсеивается как duplicate_url, не создаёт независимое evidence.
        """
        response = {"text": json.dumps({"claims": []}),
                    "model": "test-model"}
        other_text = PAGE + " Дополнительный контекст для второй страницы."
        out = _run(response, {
            "https://kiwico.example/": {
                "url": "https://kiwico.example/", "text": PAGE,
                "text_length": len(PAGE), "target_http_status": 200,
                "proxy_http_status": None},
            "https://KIWICO.example/": {
                "url": "https://KIWICO.example/", "text": other_text,
                "text_length": len(other_text), "target_http_status": 200,
                "proxy_http_status": None},
        }, extra_urls=["https://KIWICO.example/"])
        rep = out["report.json"]
        fs = rep["fetch_summary"]
        # CHECK-08: neither conflicting version may become evidence.
        dup = [r for r in rep["fetch_results"]
               if r["content_status"] == "source_conflict"]
        self.assertEqual(len(dup), 2)
        self.assertTrue(all(not r["usable"] for r in dup))
        self.assertEqual(fs["fetched"], 0)
        # No conflicting version is silently selected as independent evidence.
        self.assertNotIn("evidence-store-bundle.json",out)

    def test_duplicate_does_not_produce_claim(self):
        """Дубль по тексту не даёт independent evidence в bundle."""
        response = {"text": json.dumps({"claims": [{
            "category": "pricing", "statement": "Цена 39.95",
            "source_url": "https://kiwico.example/",
            "quote": "The price is $39.95 per month"}]}),
            "model": "test-model"}
        out = _run(response, {
            "https://kiwico.example/": {
                "url": "https://kiwico.example/", "text": PAGE,
                "text_length": len(PAGE), "target_http_status": 200,
                "proxy_http_status": None},
            "https://kiwico.example/copy": {
                "url": "https://kiwico.example/copy", "text": PAGE,
                "text_length": len(PAGE), "target_http_status": 200,
                "proxy_http_status": None},
        }, extra_urls=["https://kiwico.example/copy"])
        bundle = out["evidence-store-bundle.json"]
        # Все claim привязаны к первой (не дублю) странице.
        for claim in bundle.get("claims", []):
            for span in claim.get("evidence_spans", []):
                self.assertEqual(span["source_url"], "https://kiwico.example/")


if __name__ == "__main__":
    unittest.main()
