"""Разрешение source_url claim через принятую страницу и явный алиас дубликата.

Регресс прогона 2026-12-29-kids-2-check-13 (bark): принятая страница
https://www.bark.us:443/ и дубликат https://www.bark.us/ с тем же текстом.
Claim, привязанный к дубликату, раньше отбрасывался как url_not_fetched.

Тесты сквозные (process_one с подменёнными сетью и Gemini), без сетевых
вызовов: MC_SITEMAP_DISCOVERY=0, _fetch_with_fallback и generate_content
заменены.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import research.gemini_pipeline as gp  # noqa: E402
from research.research_engine import canonicalize_url  # noqa: E402
from research.source_materials import trusted_claim_ids  # noqa: E402

ACCEPTED = "https://www.bark.us:443/"
DUPLICATE = "https://www.bark.us/"
ALIAS_ONLY = "https://bark.us/"  # канонически отличается: проверяет шаг 3
UNKNOWN = "https://other.example/"

TEXT = (
    "Bark app subscription costs 14 dollars per month or 99 dollars per year "
    "for parents. Bark Sync device costs 6 dollars per month and requires the "
    "Bark app subscription. Parents can monitor texts, social media and web "
    "activity on supported phones."
)
PRICING_QUOTE = "Bark app subscription costs 14 dollars per month or 99 dollars per year"


def _page(url, text):
    return {
        "url": url, "final_url": url, "text": text, "text_length": len(text),
        "raw_bytes": text.encode("utf-8"), "via": "direct",
        "content_type": "text/plain; charset=utf-8", "charset": "utf-8",
        "target_http_status": 200, "proxy_http_status": None, "status": "received",
    }


class _Harness:
    """Запуск process_one() на фикстуре bark с заданными claim и дубликатами."""

    def run(self, claims, extra_urls, texts=None):
        texts = texts or {}
        responses = {"text": json.dumps({"claims": claims}), "model": "test-model"}
        pages = {ACCEPTED: TEXT}
        for url in extra_urls:
            pages[url] = texts.get(url, TEXT)

        class FakeQueue:
            def claim_next(self):
                return {
                    "candidate_id": "cand-bark", "name": "Bark", "url": ACCEPTED,
                    "discovered_data": {"source_record": {
                        "id": "bark", "item_kind": "ai_service", "extra_urls": list(extra_urls)}},
                }

            def set_status(self, cid, status, error=None):
                pass

        def fetch(url):
            if url not in pages:
                raise RuntimeError("unexpected fetch " + url)
            return _page(url, pages[url])

        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"MC_SITEMAP_DISCOVERY": "0"}), \
                patch.object(gp, "CandidateQueue", lambda: FakeQueue()), \
                patch.object(gp, "_active_profile", lambda: {
                    "profile_id": "test", "url_suffixes": [], "external_sources": [], "passes": []}), \
                patch.object(gp, "_fetch_with_fallback", fetch), \
                patch.object(gp, "generate_content", side_effect=lambda *a, **k: responses), \
                patch.object(gp, "app_data_root", lambda: Path(td)):
            gp._STAGE1_DROPPED.clear()
            rc = gp.process_one()
            if rc != 0:
                raise AssertionError(f"process_one rc={rc}")
            run = next((Path(td) / "bark" / "gemini-runs").iterdir())
            report = json.loads((run / "report.json").read_text(encoding="utf-8"))
            dropped_path = run / "dropped-claims.json"
            dropped = json.loads(dropped_path.read_text(encoding="utf-8")) if dropped_path.exists() else []
            rejected = json.loads((run / "rejected-source-materials.json").read_text(encoding="utf-8"))
            bundle = json.loads((run / "evidence-store-bundle.json").read_text(encoding="utf-8"))
            trusted, _diag = trusted_claim_ids(bundle, run)
            return {"report": report, "dropped": dropped, "rejected": rejected,
                    "bundle": bundle, "trusted": trusted}


def _url_not_fetched(dropped, url):
    return [d for d in dropped if d.get("reason") == "url_not_fetched" and d.get("url") == url]


class ResolveClaimPageKeyTests(unittest.TestCase):
    def test_direct_canonical_alias_and_unknown(self):
        pages = {ACCEPTED: {"text": TEXT, "url": ACCEPTED}}
        # 1) прямое совпадение
        self.assertEqual(gp._resolve_claim_page_key(ACCEPTED, pages, {}), ACCEPTED)
        # 2) каноническое разрешение через _resolve_page
        self.assertEqual(gp._resolve_claim_page_key(DUPLICATE, pages, {}), ACCEPTED)
        # 3) явный алиас (канонически не совпадает)
        self.assertIsNone(gp._resolve_claim_page_key(ALIAS_ONLY, pages, {}))
        self.assertEqual(
            gp._resolve_claim_page_key(ALIAS_ONLY, pages, {ALIAS_ONLY: ACCEPTED}), ACCEPTED)
        # без совпадения и без алиаса — None (станет url_not_fetched)
        self.assertIsNone(gp._resolve_claim_page_key(UNKNOWN, pages, {ALIAS_ONLY: ACCEPTED}))

    def test_alias_must_point_to_accepted_page(self):
        pages = {ACCEPTED: {"text": TEXT, "url": ACCEPTED}}
        # алиас на страницу, которой нет среди принятых, не разрешается
        self.assertIsNone(
            gp._resolve_claim_page_key(ALIAS_ONLY, pages, {ALIAS_ONLY: "https://missing.example/"}))


class DuplicateAliasPipelineTests(unittest.TestCase):
    def setUp(self):
        self.h = _Harness()

    def test_claim_on_duplicate_is_accepted_from_accepted_page(self):
        claims = [
            {"category": "pricing", "statement": "Подписка Bark стоит 14 долларов в месяц.",
             "source_url": DUPLICATE, "quote": PRICING_QUOTE},
        ]
        out = self.h.run(claims, extra_urls=[DUPLICATE])

        # claim не отброшен как url_not_fetched
        self.assertEqual(_url_not_fetched(out["dropped"], DUPLICATE), [])
        # дубликат отмечен, алиас записан (полный совпадающий текст)
        dup = [r for r in out["rejected"] if r.get("url") == DUPLICATE]
        self.assertEqual(len(dup), 1)
        self.assertEqual(dup[0]["content_status"], "duplicate_content")
        self.assertEqual(dup[0].get("duplicate_of"), ACCEPTED)
        self.assertEqual(out["report"]["claims_accepted_after_exact_quote_check"], 1)
        # доказательство привязано к принятой странице, а не к дубликату
        spans = [s for c in out["bundle"]["claims"] for s in c.get("evidence_spans", [])]
        self.assertTrue(spans)
        self.assertTrue(all(canonicalize_url(s["source_url"]) == canonicalize_url(ACCEPTED)
                            for s in spans))
        self.assertTrue(all(s["source_url"] == ACCEPTED for s in spans))
        # trusted_claim_ids сопоставляет claim с материалом текущего запуска
        self.assertEqual(out["trusted"], {c["id"] for c in out["bundle"]["claims"]})
        self.assertEqual(len(out["trusted"]), 1)

    def test_alias_step_resolves_non_canonical_duplicate(self):
        claims = [
            {"category": "pricing", "statement": "Подписка Bark стоит 14 долларов в месяц.",
             "source_url": ALIAS_ONLY, "quote": PRICING_QUOTE},
        ]
        out = self.h.run(claims, extra_urls=[ALIAS_ONLY])
        self.assertEqual(_url_not_fetched(out["dropped"], ALIAS_ONLY), [])
        dup = [r for r in out["rejected"] if r.get("url") == ALIAS_ONLY]
        self.assertEqual(dup[0].get("duplicate_of"), ACCEPTED)
        self.assertEqual(out["report"]["claims_accepted_after_exact_quote_check"], 1)
        # принятый через алиас claim проходит trusted_claim_ids
        claim_ids = {c["id"] for c in out["bundle"]["claims"]}
        self.assertEqual(len(claim_ids), 1)
        self.assertEqual(out["trusted"], claim_ids)
        # его источник в bundle — канонический источник принятой страницы
        source_by_id = {s["id"]: s for s in out["bundle"]["sources"]}
        self.assertEqual(
            {canonicalize_url(s["url"]) for s in out["bundle"]["sources"]},
            {canonicalize_url(ACCEPTED)})
        for claim in out["bundle"]["claims"]:
            for ev in out["bundle"]["evidence"]:
                if ev["id"] in claim.get("evidenceIds", []):
                    self.assertIn(ev["sourceId"], source_by_id)
                    self.assertEqual(canonicalize_url(source_by_id[ev["sourceId"]]["url"]),
                                     canonicalize_url(ACCEPTED))

    def test_unknown_url_without_alias_stays_url_not_fetched(self):
        claims = [
            {"category": "pricing", "statement": "Подписка Bark стоит 14 долларов в месяц.",
             "source_url": UNKNOWN, "quote": PRICING_QUOTE},
            {"category": "pricing", "statement": "Подписка Bark стоит 14 долларов в месяц.",
             "source_url": DUPLICATE, "quote": PRICING_QUOTE},
        ]
        out = self.h.run(claims, extra_urls=[DUPLICATE])
        self.assertTrue(_url_not_fetched(out["dropped"], UNKNOWN))
        self.assertEqual(_url_not_fetched(out["dropped"], DUPLICATE), [])

    def test_alias_not_recorded_when_text_differs_beyond_urls(self):
        # Хэш без URL-токенов совпадает, но нормализованный текст — нет:
        # дубликат остаётся duplicate_content, алиас НЕ записывается.
        # Берём ALIAS_ONLY: у него другой канонический адрес, поэтому текст
        # не попадает в conflicting_canonical_url_versions и доходит до дедупликации.
        # Различие только в URL-токене: хэш без URL совпадает, текст — нет.
        dup_text = TEXT + " https://tracker.example/p.gif"
        claims = [
            {"category": "pricing", "statement": "Подписка Bark стоит 14 долларов в месяц.",
             "source_url": ALIAS_ONLY, "quote": PRICING_QUOTE},
        ]
        out = self.h.run(claims, extra_urls=[ALIAS_ONLY], texts={ALIAS_ONLY: dup_text})
        dup = [r for r in out["rejected"] if r.get("url") == ALIAS_ONLY]
        self.assertEqual(dup[0]["content_status"], "duplicate_content")
        self.assertIsNone(dup[0].get("duplicate_of"))
        self.assertTrue(_url_not_fetched(out["dropped"], ALIAS_ONLY))
        self.assertEqual(out["report"]["claims_accepted_after_exact_quote_check"], 0)

if __name__ == "__main__":
    unittest.main()
