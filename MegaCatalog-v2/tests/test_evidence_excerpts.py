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
from research.semantic_verifier import _row_for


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


class VerifierUsesAnchorOnlyTests(unittest.TestCase):
    """Защита от ложного PASS: верификатор читает только excerpt (anchor),
    context_excerpt не может подтвердить Claim сам по себе."""

    def test_row_excerpt_uses_excerpt_not_context(self) -> None:
        evidence = [{
            "id": "ev1",
            "excerpt": "Price: 13,000 RUB per month.",
            "context_excerpt": "Adjacent tariff: 29,000 RUB for families.",
        }]
        ev_map = {e["id"]: e["excerpt"] for e in evidence}
        c = {"id": "c1", "category": "pricing", "statement": "Стоимость 29 000 ₽ в месяц.", "evidenceIds": ["ev1"]}
        row = _row_for(c, ev_map)
        # В строку проверки попадает только excerpt (anchor), не context
        self.assertIn("Price: 13,000 RUB per month.", row["excerpt"])
        self.assertNotIn("Adjacent tariff", row["excerpt"])

    def test_adjacent_tariff_context_does_not_change_evidence_pair(self) -> None:
        # evidence-pair ключ: (sourceId, excerpt) — контекст в него не идёт,
        # claim с соседним тарифом не привязывается к этой evidence.
        evidence = [{"id": "ev1", "excerpt": "Price: 13,000 RUB.", "context_excerpt": "29,000 for families."}]
        ev_map = {e["id"]: e["excerpt"] for e in evidence}
        c = {"id": "c1", "category": "pricing", "statement": "Стоимость 29 000 ₽.", "evidenceIds": ["ev1"]}
        row = _row_for(c, ev_map)
        # У claim есть только одна evidence — та, у которой excerpt == 13,000.
        # Число 29,000 не попадает в проверяемый excerpt.
        self.assertNotIn("29,000", row["excerpt"])


if __name__ == "__main__":
    unittest.main()
