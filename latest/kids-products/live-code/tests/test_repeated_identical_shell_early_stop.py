"""PR 6: раннее прекращение обхода одинаковой технической оболочки (SPA-shell) в рамках кандидата.

Сеть не используется: ответы подменяются на уровне _fetch_with_fallback. Классификация
(classify_page), архив с SHA-256 тела (write_raw_http) и цикл _collect_run_pages настоящие.
Порог — число подряд идущих одинаковых оболочек (SHELL_REPEAT_STOP); длина и похожесть не используются.
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from research import gemini_pipeline as gp
from research.content_validator import EMPTY_CONTENT, VALID_CONTENT, classify_page

SHELL_HTML = ('<html><head><title>Habitica</title></head><body><div id="root"></div>'
              '<script src="/app.js"></script><p>Loading...</p></body></html>')
SHELL_TEXT = "Habitica Loading..."


def _useful_text(tag):
    return " ".join(f"{tag} feature sentence {k} describes the product in detail." for k in range(40))


def _page(url, status, html, text):
    body = html.encode("utf-8")
    return {
        "url": url, "requested_url": url, "final_url": url,
        "http_status": status, "target_http_status": status, "proxy_http_status": None,
        "via": "direct", "content_type": "text/html", "charset": "utf-8",
        "raw_bytes": body, "html": html, "text": text,
        "response_headers": {"Content-Type": "text/html"}, "attempts": [],
        "elapsed_ms": 1, "outcome": "received",
    }


def _shell(url, status=200):
    return _page(url, status, SHELL_HTML, SHELL_TEXT)


def _useful(url, tag, header=""):
    html = f"<html><body>{header}<p>{_useful_text(tag)}</p></body></html>"
    return _page(url, 200, html, (header and "Home Pricing Docs Blog ") + _useful_text(tag))


class _Responses:
    """Подмена _fetch_with_fallback: отдаёт заранее заданные страницы и считает запросы."""

    def __init__(self, pages):
        self.pages = {p["url"]: p for p in pages}
        self.requested = []

    def __call__(self, url):
        self.requested.append(url)
        return dict(self.pages[url])


class RepeatedIdenticalShellTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = mock.patch.dict(os.environ, {"MC_SITEMAP_DISCOVERY": "0",
                                           "MC_DATA": str(Path(self._tmp.name) / "data")})
        env.start()
        self.addCleanup(env.stop)

    def _collect(self, pages):
        urls = [p["url"] for p in pages]
        responses = _Responses(pages)
        root = Path(tempfile.mkdtemp(dir=self._tmp.name))
        with mock.patch.object(gp, "_fetch_with_fallback", side_effect=responses), \
             mock.patch.object(gp, "_collect_candidate_urls", return_value=urls):
            kept, materials, results, rejected = gp._collect_run_pages(
                {"candidate_id": "habitica", "url": urls[0]}, {"id": "item"}, root, root.name)
        return kept, results, responses.requested

    def _urls(self, n, prefix="https://habitica.example/page"):
        return [f"{prefix}{i}" for i in range(n)]

    # --- раннее прекращение ---

    def test_repeated_identical_js_shell_stops_remaining_requests(self):
        urls = self._urls(8)
        pages = [_shell(u) for u in urls]
        kept, results, requested = self._collect(pages)
        self.assertEqual(kept, [])
        self.assertEqual(len(requested), gp.SHELL_REPEAT_STOP)  # остальные 5 URL не запрашивались
        self.assertEqual(requested, urls[:gp.SHELL_REPEAT_STOP])
        self.assertTrue(all(r["content_status"] == EMPTY_CONTENT for r in results))
        self.assertTrue(all(r["target_http_status"] == 200 for r in results))

    def test_shell_detection_uses_exact_body_sha_and_shell_classification(self):
        page = _shell("https://habitica.example/a")
        classified = classify_page(dict(page))
        self.assertEqual(classified["content_status"], EMPTY_CONTENT)
        self.assertTrue(classified["empty_content_signals"]["js_only_shell"])
        key_page = dict(page, body_sha256="a" * 64, content_status=EMPTY_CONTENT,
                        empty_content_signals=classified["empty_content_signals"])
        self.assertEqual(gp._shell_repeat_key(key_page), "a" * 64)
        self.assertIsNone(gp._shell_repeat_key(dict(key_page, target_http_status=404)))
        self.assertIsNone(gp._shell_repeat_key(dict(key_page, content_status=VALID_CONTENT)))
        self.assertIsNone(gp._shell_repeat_key(dict(key_page, body_sha256=None)))
        self.assertIsNone(gp._shell_repeat_key(dict(key_page, body_sha256="")))
        # Контракт расширен: любая причина empty_content (в т.ч. без js-признаков) даёт ключ.
        self.assertEqual(gp._shell_repeat_key(dict(key_page, empty_content_signals={})), "a" * 64)

    # --- ложных срабатываний быть не должно ---

    def test_same_header_with_different_main_content_keeps_collecting(self):
        header = "<nav>Home Pricing Docs Blog</nav>"
        urls = self._urls(5)
        pages = [_useful(u, f"topic{i}", header) for i, u in enumerate(urls)]
        kept, results, requested = self._collect(pages)
        self.assertEqual(requested, urls)  # все страницы запрошены
        self.assertEqual(len(kept), 5)
        self.assertTrue(all(r["content_status"] == VALID_CONTENT for r in results))

    def test_identical_useful_official_pages_are_not_spa_shell(self):
        urls = self._urls(4)
        pages = [_useful(u, "same") for u in urls]  # одинаковое тело у всех
        for p in pages:
            self.assertIsNone(gp._shell_repeat_key(dict(p, content_status=VALID_CONTENT,
                                                        body_sha256="f" * 64)))
        kept, results, requested = self._collect(pages)
        self.assertEqual(requested, urls)  # не оболочка: ранний выход не срабатывает
        self.assertEqual(results[0]["content_status"], VALID_CONTENT)
        # последующие копии отсекает существующий дедуп по тексту, а не детектор оболочек
        self.assertTrue(all(r["content_status"] == "duplicate_content" for r in results[1:]))
        self.assertTrue(all(r["content_status"] != EMPTY_CONTENT for r in results))

    def test_identical_bodies_with_different_http_statuses_are_not_stopped(self):
        urls = self._urls(6)
        pages = [_shell(u, status=200 if i % 2 == 0 else 404) for i, u in enumerate(urls)]
        kept, results, requested = self._collect(pages)
        self.assertEqual(requested, urls)  # ни одна серия не достигла порога: 200/404 чередуются
        self.assertEqual([r["target_http_status"] for r in results], [200, 404] * 3)
        # 404 с тем же телом: существующее правило soft_404, не оболочка и не empty_content
        self.assertTrue(all(results[i]["content_status"] == "soft_404" for i in range(1, 6, 2)))
        self.assertTrue(all(results[i]["content_status"] == EMPTY_CONTENT for i in range(0, 6, 2)))

    def test_single_shell_page_among_useful_pages_keeps_useful_sources(self):
        urls = self._urls(4)
        pages = [_useful(urls[0], "a"), _shell(urls[1]), _useful(urls[2], "b"), _useful(urls[3], "c")]
        kept, results, requested = self._collect(pages)
        self.assertEqual(requested, urls)
        self.assertEqual(len(kept), 3)
        self.assertEqual(sorted(p["url"] for p in kept), sorted([urls[0], urls[2], urls[3]]))

    def test_interleaved_shells_never_form_a_consecutive_run(self):
        urls = self._urls(5)
        pages = [_shell(urls[0]), _useful(urls[1], "x"), _shell(urls[2]),
                 _useful(urls[3], "y"), _shell(urls[4])]
        kept, results, requested = self._collect(pages)
        self.assertEqual(requested, urls)  # серия сбрасывается полезной страницей
        self.assertEqual(len(kept), 2)


def _short(url, tag="a", status=200):
    """Короткий текст без JS-маркеров (как у AutoDraw): text_too_short_*, empty_content."""
    html = f"<html><head><title>AutoDraw</title></head><body><p>AutoDraw</p><!-- {tag} --></body></html>"
    return _page(url, status, html, "AutoDraw")


class ShortTextRepeatTest(unittest.TestCase):
    """Серия empty_content с text_too_short_* останавливает обход кандидата (без сети)."""

    setUp = RepeatedIdenticalShellTest.setUp
    _collect = RepeatedIdenticalShellTest._collect

    def _urls(self, n):
        return [f"https://autodraw.example/page{i}" for i in range(n)]

    def test_text_too_short_is_empty_content_without_js_signals(self):
        classified = classify_page(dict(_short("https://autodraw.example/a")))
        self.assertEqual(classified["content_status"], EMPTY_CONTENT)
        self.assertTrue(classified["reason"].startswith("text_too_short_"))
        self.assertFalse(classified["empty_content_signals"]["js_only_shell"])  # не переклассифицирован

    def test_three_identical_short_pages_stop_remaining_requests(self):
        urls = self._urls(8)
        kept, results, requested = self._collect([_short(u) for u in urls])
        self.assertEqual(kept, [])
        self.assertEqual(requested, urls[:gp.SHELL_REPEAT_STOP])  # остальные 5 URL не запрошены
        self.assertTrue(all(r["content_status"] == EMPTY_CONTENT for r in results))
        self.assertTrue(all(r["reason"].startswith("text_too_short_") for r in results))

    def test_valid_content_resets_the_series(self):
        urls = self._urls(7)
        pages = [_short(urls[0]), _short(urls[1]), _useful(urls[2], "m"),
                 _short(urls[3]), _short(urls[4]), _short(urls[5]), _short(urls[6])]
        kept, results, requested = self._collect(pages)
        # Без сброса серия достигла бы 3 уже на втором URL; со сбросом стоп только после 6-го.
        self.assertEqual(requested, urls[:6])
        self.assertEqual(results[2]["content_status"], VALID_CONTENT)

    def test_http_error_resets_the_series(self):
        urls = self._urls(7)
        pages = [_short(urls[0]), _short(urls[1]), _short(urls[2], status=500),
                 _short(urls[3]), _short(urls[4]), _short(urls[5]), _short(urls[6])]
        kept, results, requested = self._collect(pages)
        self.assertEqual(requested, urls[:6])
        self.assertNotEqual(results[2]["target_http_status"], 200)

    def test_changed_body_sha_restarts_the_series(self):
        urls = self._urls(8)
        # Одинаковый видимый текст, разные байты тела -> разные SHA-256: серия не накапливается.
        pages = [_short(urls[0], "A"), _short(urls[1], "A"),
                 _short(urls[2], "B"), _short(urls[3], "B"),
                 _short(urls[4], "C"), _short(urls[5], "C"),
                 _short(urls[6], "D"), _short(urls[7], "D")]
        kept, results, requested = self._collect(pages)
        self.assertEqual(requested, urls)
        self.assertEqual(len({r["raw_http"]["sha256"] for r in results}), 4)

    def test_stop_is_per_candidate_and_does_not_carry_over(self):
        first = self._urls(5)
        _, _, requested_first = self._collect([_short(u) for u in first])
        self.assertEqual(requested_first, first[:gp.SHELL_REPEAT_STOP])
        second = [f"https://autodraw.example/other{i}" for i in range(2)]
        _, _, requested_second = self._collect([_short(u, "z") for u in second])
        self.assertEqual(requested_second, second)  # новый кандидат начинает серию с нуля


if __name__ == "__main__":
    unittest.main()
