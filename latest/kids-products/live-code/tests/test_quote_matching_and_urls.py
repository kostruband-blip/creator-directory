"""AUD-03/AUD-05: режимы сопоставления цитат, неоднозначность, offsets,
канонизация URL и коллизии."""
import unittest

from research.gemini_pipeline import (
    _build_canonical_page_index,
    _count_occurrences_for_mode,
    _match_claim_spans,
    _match_span,
    _resolve_source_text,
)


class MatchModeTests(unittest.TestCase):
    def test_exact_mode(self):
        m = _match_span("Hello world", "Hello world and more")
        self.assertEqual(m["mode"], "exact")
        self.assertEqual(m["start_offset"], 0)
        self.assertEqual(m["end_offset"], 11)

    def test_normalized_exact_whitespace(self):
        page = "Hello   world\nand more"
        m = _match_span("Hello world", page)
        self.assertEqual(m["mode"], "normalized_exact")
        # Offsets в координатах исходной страницы.
        self.assertEqual(page[m["start_offset"]:m["end_offset"]], "Hello   world")

    def test_exact_fold_smart_punctuation(self):
        # Пунктуальный дрейф — режим exact_fold, не exact.
        page = "It’s a ‘smart’ quote — test."
        m = _match_span("It's a 'smart' quote - test.", page)
        self.assertIsNotNone(m)
        self.assertEqual(m["mode"], "exact_fold")

    def test_fold_offsets_map_to_raw(self):
        page = "Добрый день, мир!"
        m = _match_span("Добрый день, мир", page)
        self.assertEqual(m["mode"], "exact")
        if m["mode"] == "exact":
            self.assertEqual(page[m["start_offset"]:m["end_offset"]],
                             "Добрый день, мир")

    def test_fuzzy_not_found_below_threshold(self):
        m = _match_span("totally different words", "something else entirely")
        self.assertIsNone(m)


class OccurrencesAndAmbiguityTests(unittest.TestCase):
    def test_occurrences_in_match_representation(self):
        page = "abc abc abc"
        # exact — raw представление.
        self.assertEqual(_count_occurrences_for_mode(page, "abc", "exact"), 3)
        # normalized_exact — ws-нормированное представление.
        self.assertEqual(
            _count_occurrences_for_mode("a  b  c", "a b c",
                                        "normalized_exact"), 1)
        # exact_fold — folded представление.
        self.assertEqual(
            _count_occurrences_for_mode("a—b a-b", "a-b", "exact_fold"), 2)

    def test_ambiguous_quote_flag(self):
        page = "the same quote" * 1
        text = "quote X" + " " * 5 + "quote X"
        claim = {"quote": "quote X", "source_url": "https://example.com"}
        res = _match_claim_spans(
            claim, {"https://example.com": {"url": "https://example.com",
                                            "text": text}},
            source_url=claim["source_url"])
        self.assertIsNotNone(res)
        _mtype, spans = res
        self.assertTrue(spans[0]["ambiguous_quote"])
        self.assertGreaterEqual(spans[0]["quote_occurrences"], 2)

    def test_offsets_verified_in_span_record(self):
        text = "alpha beta gamma"
        claim = {"quote": "beta", "source_url": "https://example.com"}
        _mtype, spans = _match_claim_spans(
            claim, {"https://example.com": {"url": "https://example.com",
                                            "text": text}},
            source_url=claim["source_url"])
        self.assertTrue(spans[0]["offsets_verified"])
        self.assertEqual(text[spans[0]["start_offset"]:spans[0]["end_offset"]],
                         "beta")


class CanonicalUrlTests(unittest.TestCase):
    def test_invalid_url_no_raw_fallback(self):
        idx = _build_canonical_page_index(
            {"https://example.com": "text"})
        text, status = _resolve_source_text(idx, "not a url")
        self.assertIsNone(text)
        self.assertEqual(status, "invalid_source_url")
        # Невалидный URL не получает fallback на raw-строку.
        text2, status2 = _resolve_source_text(idx, "")
        self.assertIsNone(text2)
        self.assertEqual(status2, "invalid_source_url")

    def test_missing_url(self):
        idx = _build_canonical_page_index(
            {"https://example.com": "text"})
        _, status = _resolve_source_text(idx, "https://other.example")
        self.assertEqual(status, "source_not_found")

    def test_trailing_slash_canonical_match(self):
        idx = _build_canonical_page_index(
            {"https://example.com": "text"})
        text, status = _resolve_source_text(idx, "https://example.com/")
        self.assertEqual(status, "ok")
        self.assertEqual(text, "text")

    def test_collision_registered_and_not_confirming(self):
        # Два исходных URL → один канонический ключ.
        idx = _build_canonical_page_index({
            "https://example.com": "first text",
            "https://example.com/": "second text",
        })
        keys = list(idx.keys())
        self.assertEqual(len(keys), 1)
        entry = idx[keys[0]]
        self.assertTrue(entry["conflict"])
        self.assertEqual(sorted(entry["conflicts"]),
                         ["https://example.com", "https://example.com/"])
        # Конфликт — не используется для подтверждения.
        text, status = _resolve_source_text(idx, "https://example.com")
        self.assertIsNone(text)
        self.assertEqual(status, "source_url_conflict")
        # Первый текст не перезаписан вторым.
        self.assertEqual(entry["text"], "first text")

    def test_no_collision_for_distinct_urls(self):
        idx = _build_canonical_page_index({
            "https://a.example": "ta",
            "https://b.example": "tb",
        })
        self.assertEqual(len(idx), 2)
        text, status = _resolve_source_text(idx, "https://b.example")
        self.assertEqual((text, status), ("tb", "ok"))


if __name__ == "__main__":
    unittest.main()
