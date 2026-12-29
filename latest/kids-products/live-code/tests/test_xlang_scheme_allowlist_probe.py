"""Исправления пайплайна: кросс-языковой допуск цены, Tax-Free Childcare,
allowlist supported_claim_ids для editorial_writer и проверка HTTP-кандидатов.
"""
import io
import unittest
import urllib.error
from unittest import mock

from scripts import price_classifier as pc
from scripts import pipeline_guards as pg
from research import editorial_writer as ew


def _fact(statement, quote):
    return {"category": "pricing", "statement": statement, "excerpt": quote, "evidenceClass": "fact"}


class CrossLanguagePricingTest(unittest.TestCase):
    def test_ru_statement_of_en_one_time_quote_is_entailed(self):
        # Реальная пара bark (clm-238294d2): русский перевод цитаты с разовой ценой.
        st = ("Устройство Bark Home для управления домашней сетью доступно за 6 долларов "
              "в месяц или за 79 долларов при единовременной покупке.")
        q = "$6/mo or $79 one-time purchase"
        self.assertEqual(pc.semantic_verifier(st, q), pc.SEMANTIC_ENTAILED)
        self.assertEqual(pc.classify_price([_fact(st, q)]), "paid")

    def test_ru_weak_price_without_role_stays_insufficient(self):
        # Тот же паритет, что у EN-пары: роль цены в утверждении и цитате не совпадает.
        st = "Стоимость детского смартфона Bark Phone составляет 360 долларов США."
        q = "Bark Phone: $360 Bark Phone Pro: $600"
        self.assertEqual(pc.semantic_verifier(st, q), pc.SEMANTIC_INSUFFICIENT)

    def test_en_en_pair_is_unchanged(self):
        st = "Bark Home is a one-time purchase of $79"
        q = "Bark Home one-time purchase $79"
        self.assertEqual(pc.semantic_verifier(st, q), pc.SEMANTIC_ENTAILED)
        self.assertEqual(pc._cross_language_signal_text(st, q), st)

    def test_ru_ru_pair_is_unchanged(self):
        st = "Подписка стоит 14 долларов"
        self.assertEqual(pc._cross_language_signal_text(st, "Подписка стоит 14 долларов в месяц"), st)

    def test_ru_statement_vs_en_negated_free_is_contradicted(self):
        self.assertEqual(
            pc.semantic_verifier("Продукт бесплатный", "This product is not free"),
            pc.SEMANTIC_CONTRADICTED,
        )


class TaxFreeChildcareTest(unittest.TestCase):
    TF = "Busy Bees accepts Tax-Free Childcare payments for eligible parents."

    def test_tax_free_childcare_is_free_scoped_not_free(self):
        s = pc._classify_claim({"statement": self.TF})
        self.assertTrue(s["free_scoped"])
        self.assertFalse(s["free"])

    def test_tax_free_childcare_alone_does_not_make_product_free(self):
        self.assertEqual(
            pc.classify_price([_fact(self.TF, self.TF)]),
            "unknown",
        )

    def test_real_free_plan_next_to_tax_free_still_free(self):
        st = "Tax-Free Childcare is accepted and a free plan exists for the product."
        self.assertTrue(pc._classify_claim({"statement": st})["free"])


class EditorialAllowlistTest(unittest.TestCase):
    def test_empty_stdin_means_no_allowlist(self):
        self.assertIsNone(ew.read_supported_claim_allowlist(io.StringIO("")))
        self.assertIsNone(ew.read_supported_claim_allowlist(io.StringIO("   \n")))

    def test_valid_payload_returns_ids(self):
        got = ew.read_supported_claim_allowlist(io.StringIO('{"supported_claim_ids": ["clm-1", "clm-2"]}'))
        self.assertEqual(got, {"clm-1", "clm-2"})

    def test_empty_list_is_a_real_empty_allowlist(self):
        self.assertEqual(ew.read_supported_claim_allowlist(io.StringIO('{"supported_claim_ids": []}')), set())

    def test_invalid_json_fails_closed(self):
        with self.assertRaises(SystemExit):
            ew.read_supported_claim_allowlist(io.StringIO("{not json"))

    def test_wrong_shape_fails_closed(self):
        for raw in ('["clm-1"]', '{"supported_claim_ids": "clm-1"}', '{"supported_claim_ids": [1]}'):
            with self.subTest(raw=raw), self.assertRaises(SystemExit):
                ew.read_supported_claim_allowlist(io.StringIO(raw))


class CandidateUrlProbeTest(unittest.TestCase):
    def test_scheme_and_host_checked_with_urlsplit(self):
        self.assertEqual(pg.probe_candidate_url("ftp://example.com/x"), (False, "invalid_scheme"))
        self.assertEqual(pg.probe_candidate_url("javascript:alert(1)"), (False, "invalid_scheme"))
        self.assertEqual(pg.probe_candidate_url("http:///path"), (False, "invalid_host"))

    def _probe_with_http_error(self, code):
        err = urllib.error.HTTPError("https://e.example/", code, "msg", {}, None)
        with mock.patch("scripts.pipeline_guards.urllib.request.urlopen", side_effect=err):
            return pg.probe_candidate_url("https://e.example/")

    def test_http_status_comes_from_http_error_code(self):
        for code in (403, 429, 503):
            with self.subTest(code=code):
                self.assertEqual(self._probe_with_http_error(code), (False, f"http_{code}"))

    def test_network_error_is_fetch_err(self):
        with mock.patch("scripts.pipeline_guards.urllib.request.urlopen",
                        side_effect=urllib.error.URLError("down")):
            ok, reason = pg.probe_candidate_url("https://e.example/")
        self.assertFalse(ok)
        self.assertTrue(reason.startswith("fetch_err_"))

    def test_thin_page_reason(self):
        class _Resp:
            status = 200
            headers = mock.Mock(get_content_charset=lambda: "utf-8")

            def read(self, n):
                return b"<html>short</html>"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with mock.patch("scripts.pipeline_guards.urllib.request.urlopen", return_value=_Resp()):
            ok, reason = pg.probe_candidate_url("https://e.example/")
        self.assertFalse(ok)
        self.assertTrue(reason.startswith("thin_page_"))

    def test_http_candidate_kept_policy(self):
        kept = [(True, "ok_2000"), (False, "thin_page_40"), (False, "http_403"),
                (False, "http_429"), (False, "http_500"), (False, "http_503")]
        dropped = [(False, "invalid_scheme"), (False, "invalid_host"),
                   (False, "fetch_err_URLError"), (False, "http_404")]
        for ok, reason in kept:
            with self.subTest(keep=reason):
                self.assertTrue(pg.http_candidate_kept(ok, reason))
        for ok, reason in dropped:
            with self.subTest(drop=reason):
                self.assertFalse(pg.http_candidate_kept(ok, reason))


if __name__ == "__main__":
    unittest.main()
