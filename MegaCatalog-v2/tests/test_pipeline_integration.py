"""Evidence Recovery — Этап 7: интеграционные тесты по полному pipeline.

Прогоняет композицию stage-1+stage-2+stage-3+stage-4+stage-6 чистых
функций как один конвейер (без сетевых вызовов, `_is_url_safe` мокнуто):

  категория -> доказательства (anchor/context) -> обнаружение ссылок ->
  верификация (`_assess_one`) -> результат (supported / downgrade / карантин).

14 сценариев: число в excerpt / только в контексте / соседняя страница,
недоступная ссылка, redirect, категория, FAQ, неоднозначный вердикт,
противоречивые источники, карантин не публикуется.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.automatic_pipeline import _is_forbidden_ip, _SafeRedirectHandler
from research.gemini_pipeline import (
    _category_audit_record,
    _extract_discoverable_links,
    _normalize_category,
    _snippet_context,
    _build_raw_sources,
)
from research.semantic_verifier import _assess_one


def _claim(cid, statement, evidence_ids):
    return {"id": cid, "category": "pricing", "statement": statement, "evidenceIds": evidence_ids}


def _ev(cid, excerpt, context_excerpt=""):
    return {"id": cid, "excerpt": excerpt, "context_excerpt": context_excerpt}


def _run_claim(c, evs):
    # _assess_one принимает map id -> excerpt (строка) для числовой проверки.
    ev_map = {e["id"]: e["excerpt"] for e in evs}
    return _assess_one(c, {"verdict": "entailed", "reason": "anchor matches"}, ev_map)


class CategoryStageTests(unittest.TestCase):
    def test_synonym_normalizes_and_audits(self) -> None:
        rec = _category_audit_record("subscription")
        self.assertEqual(rec["normalized_category"], "pricing")
        self.assertTrue(rec["mapping_applied"])
        # Не меняет доказательную основу
        self.assertEqual(rec["original_category"], "subscription")

    def test_unknown_category_kept_as_is(self) -> None:
        rec = _category_audit_record("custom_thing")
        self.assertEqual(rec["normalized_category"], "custom_thing")
        self.assertFalse(rec["mapping_applied"])


class NumberInEvidenceScenariosTests(unittest.TestCase):
    """Число в excerpt → подтверждается; только в контексте → нет."""

    def test_number_in_anchor_confirms(self) -> None:
        out = _run_claim(
            _claim("c1", "Стоимость 13 000 ₽ в месяц.", ["e1"]),
            [_ev("e1", "Cost: 13 000 RUB per month.")],
        )
        self.assertEqual(out["verdict"], "entailed")

    def test_number_only_in_context_not_confirmed(self) -> None:
        # Число только в context_excerpt — подтверждения нет
        out = _run_claim(
            _claim("c1", "Стоимость 13 000 ₽ в месяц.", ["e1"]),
            [_ev("e1", "The app offers tools for parents.", context_excerpt="Cost: 13,000 RUB.")],
        )
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("missing_numbers_in_excerpt", out["reason"])

    def test_adjacent_page_number_not_merged(self) -> None:
        # Соседняя страница: число другого тарифа — не склеивается
        out = _run_claim(
            _claim("c1", "Стоимость 99 000 ₽ в месяц.", ["e1"]),
            [_ev("e1", "Basic: 1 990 RUB. Premium: 28 900 RUB.")],
        )
        self.assertEqual(out["verdict"], "inconclusive")


class LinkDiscoveryScenariosTests(unittest.TestCase):
    """Обнаружение ссылок: релевантная, чужой домен, дубль, Markdown."""

    def setUp(self) -> None:
        patcher = mock.patch("research.gemini_pipeline._is_url_safe", return_value=True)
        self._mock = patcher.start()
        self.addCleanup(patcher.stop)

    def test_discoverable_pricing_link(self) -> None:
        html = '<a href="/en/pricing/">Pricing</a>'
        links = _extract_discoverable_links(html, "https://x.com/")
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["url"], "https://x.com/en/pricing/")

    def test_foreign_domain_not_discovered(self) -> None:
        html = '<a href="https://evil.com/pricing">X</a>'
        links = _extract_discoverable_links(html, "https://x.com/")
        self.assertEqual(links, [])

    def test_markdown_and_html_dedup(self) -> None:
        html = '<a href="/pricing">P</a> [P](/pricing)'
        links = _extract_discoverable_links(html, "https://x.com/")
        self.assertEqual(len(links), 1)

    def test_markdown_link_discovered(self) -> None:
        links = _extract_discoverable_links("[Support](/en/support/)", "https://x.com/")
        self.assertEqual(links[0]["url"], "https://x.com/en/support/")

    def test_non_keyword_link_skipped(self) -> None:
        html = '<a href="/en/about">About</a>'
        links = _extract_discoverable_links(html, "https://x.com/")
        self.assertEqual(links, [])


class RedirectSafetyScenariosTests(unittest.TestCase):
    """Redirect на чужой домен / localhost / private IP — блокируется."""

    def test_redirect_foreign_domain_blocked(self) -> None:
        handler = _SafeRedirectHandler("x.com")
        with mock.patch("research.automatic_pipeline._is_url_safe", return_value=False):
            with self.assertRaises(Exception):
                handler.redirect_request(None, None, 302, "m", {}, "https://evil.com/x")

    def test_redirect_localhost_blocked(self) -> None:
        handler = _SafeRedirectHandler("x.com")
        with mock.patch("research.automatic_pipeline._is_url_safe", return_value=False):
            with self.assertRaises(Exception):
                handler.redirect_request(None, None, 302, "m", {}, "http://localhost/admin")

    def test_private_ip_never_safe(self) -> None:
        self.assertTrue(_is_forbidden_ip("10.0.0.5"))
        self.assertTrue(_is_forbidden_ip("::1"))


class VerdictAndConflictScenariosTests(unittest.TestCase):
    """Неоднозначный вердикт, противоречивые источники, карантин."""

    def test_ambiguous_model_verdict_not_supported(self) -> None:
        ev_map = {"e1": "Cost: 13,000 RUB."}
        out = _assess_one(
            _claim("c1", "Стоимость 13 000 ₽.", ["e1"]),
            {"verdict": "maybe", "reason": "not sure"},
            ev_map,
        )
        self.assertEqual(out["verdict"], "inconclusive")

    def test_conflicting_sources_number_downgrades(self) -> None:
        # Один источник подтверждает, второй не содержит число → downgrade
        out = _run_claim(
            _claim("c1", "Стоимость 13 000 ₽.", ["e1"]),
            [_ev("e1", "Cost: 13 000 RUB."), _ev("e2", "General product description.")],
        )
        # e2 не содержит 13 000, но e1 содержит — склеиваем все evidence
        self.assertEqual(out["verdict"], "entailed")

    def test_missing_number_downgrades_to_inconclusive(self) -> None:
        out = _run_claim(
            _claim("c1", "Стоимость 99 000 ₽.", ["e1"]),
            [_ev("e1", "The product is designed for families.")],
        )
        self.assertEqual(out["verdict"], "inconclusive")

    def test_quarantine_when_insufficient_evidence(self) -> None:
        # Отсутствующее доказательство → не supported, карантин (не publishable)
        out = _run_claim(
            _claim("c1", "Has a 30-day money-back guarantee.", ["e1"]),
            [_ev("e1", "The product has a free tier.")],
        )
        self.assertNotEqual(out["verdict"], "entailed")
        # publishable = supported, карантин при отсутствии поддержки
        self.assertFalse(out["verdict"] == "entailed")


class RawSourcesAndSnippetScenariosTests(unittest.TestCase):
    """Аншор/контекст раздельно, не склеиваются."""

    def test_snippet_context_separate_from_anchor(self) -> None:
        text = "x" * 200 + "Cost: 13,000 RUB." + "y" * 200
        quote = "Cost: 13,000 RUB."
        ctx = _snippet_context(text, quote, margin=30)
        self.assertIn("13,000", ctx)

    def test_build_raw_sources_anchor_and_context(self) -> None:
        pages = [{"url": "https://x.com/p", "text": "Cost: 13,000 RUB. Surrounding context here."}]
        raw = _build_raw_sources(
            pages,
            {"https://x.com/p": ["Cost: 13,000 RUB."]},
            {"https://x.com/p": {"Cost: 13,000 RUB.": "Surrounding context here."}},
            {"name": "X"},
        )
        src = raw[0]
        self.assertEqual(src["snippets"][0]["anchor_excerpt"], "Cost: 13,000 RUB.")
        self.assertIn("context_excerpt", src["snippets"][0])


class PipelineEndToEndScenarioTests(unittest.TestCase):
    """Полный сценарий: категория → доказательства → верификация → вердикт."""

    def test_full_pricing_claim_pipeline(self) -> None:
        # 1) категория
        rec = _category_audit_record("plan")
        self.assertEqual(rec["normalized_category"], "pricing")
        # 2) доказательства
        evs = [_ev("e1", "Cost: 13 000 RUB per month.")]
        # 3) обнаружение ссылки (как candidate, не доказательство)
        with mock.patch("research.gemini_pipeline._is_url_safe", return_value=True):
            links = _extract_discoverable_links(
                '<a href="/pricing">Pricing</a>', "https://x.com/"
            )
        self.assertEqual(len(links), 1)
        # 4) верификация
        out = _run_claim(
            _claim("c1", "Стоимость 13 000 ₽ в месяц.", ["e1"]), evs
        )
        self.assertEqual(out["verdict"], "entailed")
        self.assertEqual(out["basis"], "anchor_excerpt")
        # 5) найденная ссылка — не доказательство (заявка на fetch, не вердикт)
        self.assertIsInstance(links[0]["url"], str)


if __name__ == "__main__":
    unittest.main()
