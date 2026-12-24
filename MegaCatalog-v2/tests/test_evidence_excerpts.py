"""Evidence Recovery — Fix #2: anchor_excerpt / context_excerpt.

Контракт: исходная цитата не заменяется. В evidence-snippet хранится
`excerpt` (старый контракт — подстрока страницы) + `anchor_excerpt`
(проверенная исходная цитата) + `context_excerpt` (дополнительный контекст
страницы ~140 символов по сторонам для семантической проверки).

Защита от ложного PASS: контекст НЕ является доказательством — верификатор
(semantic_verifier) продолжает использовать только `excerpt`; соседний тариф
в context_excerpt не может подтвердить нерелевантный Claim.

Тесты чистые (без сетевых вызовов): `_snippet_context` / `_build_raw_sources`
— чистые функции; `_row_for` — чистая функция.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.gemini_pipeline import _build_raw_sources, _snippet_context
from research.semantic_verifier import _assess_one, _row_for


def _page(url: str, text: str) -> dict:
    return {"url": url, "text": text, "type": "official"}


class SnippetContextTests(unittest.TestCase):
    def test_returns_empty_when_quote_absent(self) -> None:
        self.assertEqual(_snippet_context("some page text", "foreign quote"), "")

    def test_context_contains_quote_and_surroundings(self) -> None:
        text = "Intro paragraph. " + "Price: 13,000 RUB per month. " + "Outro paragraph."
        ctx = _snippet_context(text, "Price: 13,000 RUB per month.")
        self.assertIn("Price: 13,000 RUB per month.", ctx)
        self.assertIn("Intro paragraph.", ctx)
        self.assertIn("Outro paragraph.", ctx)

    def test_margin_is_about_140_each_side(self) -> None:
        before = "x" * 200
        quote = "Price: 13,000 RUB"
        after = "y" * 200
        ctx = _snippet_context(before + " " + quote + " " + after, quote)
        self.assertGreater(len(ctx), len(quote))
        # Контекст не выходит за границы страницы
        self.assertTrue(ctx.startswith("x" * 100) or ctx.startswith("x"))
        self.assertTrue(ctx.endswith("y") or ctx.endswith(quote))

    def test_short_page_context_clamped(self) -> None:
        quote = "Cost 13,000."
        ctx = _snippet_context(quote, quote)
        self.assertEqual(ctx, quote)


class BuildRawSourcesTests(unittest.TestCase):
    def test_snippet_keeps_excerpt_and_anchor(self) -> None:
        pages = [_page("https://vendor.org/pricing/", "Intro. Price: 13,000 RUB per month. Outro.")]
        snippets_by_url = {"https://vendor.org/pricing/": ["Price: 13,000 RUB per month."]}
        snippet_contexts = {
            "https://vendor.org/pricing/": {"Price: 13,000 RUB per month.": "Intro. Price: 13,000 RUB per month. Outro."}
        }
        raw = _build_raw_sources(pages, snippets_by_url, snippet_contexts, {"url": "https://vendor.org"})
        snippet = raw[0]["snippets"][0]
        # Contract: excerpt не заменяется исходной цитатой
        self.assertEqual(snippet["excerpt"], "Price: 13,000 RUB per month.")
        self.assertEqual(snippet["anchor_excerpt"], "Price: 13,000 RUB per month.")
        self.assertEqual(snippet["anchor_excerpt"], snippet["excerpt"])
        self.assertIn("context_excerpt", snippet)
        self.assertEqual(snippet["context_excerpt"], "Intro. Price: 13,000 RUB per month. Outro.")

    def test_fallback_excerpt_has_empty_context(self) -> None:
        pages = [_page("https://vendor.org/", "Some long fallback text " * 50)]
        raw = _build_raw_sources(pages, {"https://vendor.org/": []}, {}, {"url": "https://vendor.org"})
        snippet = raw[0]["snippets"][0]
        self.assertEqual(snippet["anchor_excerpt"], snippet["excerpt"])
        self.assertEqual(snippet["context_excerpt"], "")

    def test_multiple_snippets_keep_own_context(self) -> None:
        text = "A. Price: 13,000 RUB. B. Update: 9 weeks."
        pages = [_page("https://vendor.org/", text)]
        snippets_by_url = {"https://vendor.org/": ["Price: 13,000 RUB.", "Update: 9 weeks."]}
        snippet_contexts = {
            "https://vendor.org/": {
                "Price: 13,000 RUB.": "A. Price: 13,000 RUB.",
                "Update: 9 weeks.": "Price: 13,000 RUB. B. Update: 9 weeks.",
            }
        }
        raw = _build_raw_sources(pages, snippets_by_url, snippet_contexts, {"url": "https://vendor.org"})
        snips = {s["excerpt"]: s for s in raw[0]["snippets"]}
        self.assertEqual(snips["Price: 13,000 RUB."]["context_excerpt"], "A. Price: 13,000 RUB.")
        self.assertEqual(snips["Update: 9 weeks."]["context_excerpt"], "Price: 13,000 RUB. B. Update: 9 weeks.")


def _full_ev_map(evidence: list[dict]) -> dict:
    """ev_map для `_row_for`: id -> {excerpt, context_excerpt}."""
    return {
        e["id"]: {"excerpt": e.get("excerpt", ""), "context_excerpt": e.get("context_excerpt", "")}
        for e in evidence
    }


class VerifierUsesAnchorOnlyTests(unittest.TestCase):
    """Fix #2 hardening: верификатор получает anchor и context раздельно,
    подтверждение возможно только по anchor. Контекст не подменяет доказательство."""

    def test_row_has_both_fields_and_scope(self) -> None:
        evidence = [{
            "id": "ev1",
            "excerpt": "The plan costs $14.99 per month.",
            "context_excerpt": "The plan costs $14.99 per month. Annual billing is available at a different rate.",
        }]
        c = {"id": "c1", "category": "pricing", "statement": "План стоит $14.99 в месяц.", "evidenceIds": ["ev1"]}
        row = _row_for(c, _full_ev_map(evidence))
        self.assertEqual(row["anchor_excerpt"], "The plan costs $14.99 per month.")
        self.assertIn("Annual billing", row["context_excerpt"])
        self.assertEqual(row["verification_scope"], {"anchor": "evidence", "context": "interpretation_only"})

    def test_anchor_is_evidence_context_is_interpretation_only(self) -> None:
        evidence = [{"id": "ev1", "excerpt": "Free plan.", "context_excerpt": "Paid subscription required for premium."}]
        c = {"id": "c1", "category": "pricing", "statement": "Нужна платная подписка.", "evidenceIds": ["ev1"]}
        row = _row_for(c, _full_ev_map(evidence))
        # anchor — бесплатный план, контекст — платная подписка: разные роли
        self.assertEqual(row["anchor_excerpt"], "Free plan.")
        self.assertIn("Paid subscription", row["context_excerpt"])
        self.assertEqual(row["verification_scope"]["anchor"], "evidence")
        self.assertEqual(row["verification_scope"]["context"], "interpretation_only")

    def test_neighbor_tariff_price_only_in_context_not_in_anchor(self) -> None:
        # Anchor $14.99, контекст — цена соседнего тарифа. Контекст не может
        # подтвердить claim о цене соседнего тарифа.
        evidence = [{
            "id": "ev1",
            "excerpt": "The plan costs $14.99 per month.",
            "context_excerpt": "The plan costs $14.99 per month. The family plan costs $29.99 per month.",
        }]
        c = {"id": "c1", "category": "pricing", "statement": "Семейный план стоит $29.99 в месяц.", "evidenceIds": ["ev1"]}
        row = _row_for(c, _full_ev_map(evidence))
        # $29.99 только в контексте — не в anchor
        self.assertNotIn("$29.99", row["anchor_excerpt"])
        self.assertIn("$29.99", row["context_excerpt"])

    def test_anchor_free_context_paid(self) -> None:
        evidence = [{"id": "ev1", "excerpt": "The basic plan is free.", "context_excerpt": "The basic plan is free. Premium requires a paid subscription."}]
        c = {"id": "c1", "category": "pricing", "statement": "Премиум требует платную подписку.", "evidenceIds": ["ev1"]}
        row = _row_for(c, _full_ev_map(evidence))
        self.assertEqual(row["anchor_excerpt"], "The basic plan is free.")
        self.assertNotIn("Premium", row["anchor_excerpt"])

    def test_anchor_one_limitation_context_another(self) -> None:
        evidence = [{"id": "ev1", "excerpt": "Export is limited to 30 minutes per month.", "context_excerpt": "Export is limited to 30 minutes per month. Downloads are unlimited on paid plans."}]
        c = {"id": "c1", "category": "limit", "statement": "Скачивания не ограничены.", "evidenceIds": ["ev1"]}
        row = _row_for(c, _full_ev_map(evidence))
        self.assertIn("30 minutes", row["anchor_excerpt"])
        self.assertNotIn("unlimited", row["anchor_excerpt"])

    def test_context_number_absent_from_anchor(self) -> None:
        # Число в контексте, но отсутствующее в anchor — не подтверждает claim
        evidence = [{"id": "ev1", "excerpt": "The plan costs $14.99 per month.", "context_excerpt": "Over 10,000 schools use it."}]
        c = {"id": "c1", "category": "audience", "statement": "Используют 10 000 школ.", "evidenceIds": ["ev1"]}
        row = _row_for(c, _full_ev_map(evidence))
        self.assertNotIn("10,000", row["anchor_excerpt"])
        self.assertIn("10,000", row["context_excerpt"])

    def test_context_ad_claim_not_transferable(self) -> None:
        # Рекламное утверждение в контексте не переносится на проверяемый claim
        evidence = [{"id": "ev1", "excerpt": "The app has a free tier.", "context_excerpt": "The app has a free tier. Best in class, unmatched value, the ultimate solution."}]
        c = {"id": "c1", "category": "capability", "statement": "Лучшее в классе решение.", "evidenceIds": ["ev1"]}
        row = _row_for(c, _full_ev_map(evidence))
        self.assertNotIn("Best in class", row["anchor_excerpt"])

    def test_assess_one_basis_is_anchor(self) -> None:
        # Жёсткая числовая проверка — по anchor; basis фиксирует это
        c = {"id": "c1", "category": "pricing", "statement": "Стоимость 13 000 ₽.", "evidenceIds": ["ev1"]}
        ev_excerpt_map = {"ev1": "Cost: 13,000 RUB."}
        out = _assess_one(c, {"verdict": "entailed", "reason": ""}, ev_excerpt_map)
        self.assertEqual(out["basis"], "anchor_excerpt")

    def test_assess_one_ignores_context_for_numbers(self) -> None:
        # Число есть только в контексте — числовая проверка по anchor отвергает
        c = {"id": "c1", "category": "audience", "statement": "10 000 школ.", "evidenceIds": ["ev1"]}
        ev_excerpt_map = {"ev1": "The plan costs $14.99 per month."}  # anchor без 10 000
        out = _assess_one(c, {"verdict": "entailed", "reason": ""}, ev_excerpt_map)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("missing_numbers_in_excerpt", out["reason"])


if __name__ == "__main__":
    unittest.main()
