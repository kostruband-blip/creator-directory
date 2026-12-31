"""P1-B: причины остановки сбора в полях существующего формата Discovery.

(а) blocked_by_unknown_robots — только таймаут или сетевая недоступность robots.txt;
    прочие исключения, бюджеты/лимиты и malformed robots остаются fail-closed с прежним кодом.
(б) host_not_allowed — отказ исходного URL и отказ URL редиректа в одном формате:
    redirect_chain содержит только фактически наблюдавшиеся переходы, санитизирован,
    URL для сети и allowlist не меняются. Сеть не используется: сетевой сбой имитируется
    подменой _fetch_page_direct, формат попыток (attempts, outcome, error) реальный.
"""
import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from research import automatic_pipeline as ap
from research.discovery_safety import NetworkPolicy, UnsafeURL
from research.sitemap_discovery import Discovery

BASE = "https://product.example"
PUBLIC = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]
FEATURES = BASE + "/features"
ROBOTS_OK = b"User-agent: *\nAllow: /\n"


def _page(body=ROBOTS_OK, url=BASE + "/robots.txt"):
    return {"target_http_status": 200, "http_status": 200, "proxy_http_status": None,
            "raw_bytes": body, "final_url": url, "via": "direct", "charset": "utf-8",
            "_redirect_pages": []}


class RobotsBlockCodeTest(unittest.TestCase):
    """Подмена только сетевого уровня: _fetch_page_direct. Остальной путь реальный."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "run"
        self.root.mkdir()
        self.discovery = None

    def tearDown(self):
        if self.discovery is not None:
            self.discovery.registry.close()
        self._tmp.cleanup()

    def _discovery(self, transport, profile=None):
        sub = self.root / str(len(list(self.root.iterdir())))
        sub.mkdir()
        self.discovery = Discovery(sub, "robots-run", BASE, {"discovery": profile or {}},
                                   resolver=lambda *a, **k: PUBLIC)
        with mock.patch.object(ap, "_fetch_page_direct", side_effect=transport):
            self.discovery.allowed(FEATURES)  # загрузка robots.txt через реальный fetch_page
        return self.discovery

    def _code(self, transport, profile=None):
        d = self._discovery(transport, profile)
        self.assertFalse(d.allowed(FEATURES))  # fail-closed сохраняется во всех случаях
        return d.robots_block_code(FEATURES)

    def test_timeout_is_blocked_by_unknown_robots(self):
        self.assertEqual(self._code(TimeoutError("timed out")), "blocked_by_unknown_robots")

    def test_connection_refused_is_blocked_by_unknown_robots(self):
        self.assertEqual(self._code(ConnectionRefusedError("refused")), "blocked_by_unknown_robots")

    def test_dns_failure_via_urllib_is_blocked_by_unknown_robots(self):
        import urllib.error
        self.assertEqual(self._code(urllib.error.URLError(OSError("name resolution"))),
                         "blocked_by_unknown_robots")

    def test_parse_or_config_or_programming_errors_are_not_reclassified(self):
        for exc in (ValueError("bad parse"), RuntimeError("config broken"), KeyError("x")):
            with self.subTest(exc=type(exc).__name__):
                self.assertEqual(self._code(exc), "robots_blocked_or_unknown")

    def test_policy_refusal_is_not_reclassified(self):
        self.assertEqual(self._code(UnsafeURL("dns_non_public_ip: https://x.example/robots.txt")),
                         "robots_blocked_or_unknown")

    def test_body_limit_budget_is_not_blocked_by_unknown_robots(self):
        big = b"User-agent: *\n" + b"# pad\n" * 200
        self.assertEqual(self._code(lambda url, **k: _page(big, url), {"max_file_bytes": 64}),
                         "robots_blocked_or_unknown")

    def test_malformed_robots_keeps_legacy_classification(self):
        d = self._discovery(lambda url, **k: _page(b"this line has no colon\n", url))
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "malformed")
        self.assertEqual(d.robots_block_code(FEATURES), "robots_blocked_or_unknown")

    def test_denied_and_disallow_keep_legacy_code(self):
        d = self._discovery(lambda url, **k: _page(b"User-agent: *\nDisallow: /features\n", url))
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots_block_code(FEATURES), "robots_blocked_or_unknown")


class HostNotAllowedDiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        import os
        self.env = mock.patch.dict(os.environ, {"MC_DATA": str(Path(self._tmp.name) / "data")}, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self._tmp.cleanup()

    def _real_refusal(self, url):
        """Отказ источника реальным fetch_page + NetworkPolicy (без сети: отказ до соединения)."""
        policy = NetworkPolicy(["www.roblox.com"])
        with self.assertRaises(RuntimeError) as ctx:
            ap.fetch_page(url, network_policy=policy, request_id="rid-p1b")
        return ctx.exception.page

    def _redirect_refusal(self, hops, refused_url):
        """Отказ редиректа: hops — фактически выполненные переходы (формат guarded_open)."""
        error = UnsafeURL(f"host_not_allowed: {refused_url}")
        error.redirect_attempts = [{"via": "direct", "http_status": 302, "final_url": h,
                                    "outcome": "redirect", "raw_bytes": b""} for h in hops]
        with mock.patch.object(ap, "_fetch_page_direct", side_effect=error):
            with self.assertRaises(RuntimeError) as ctx:
                ap.fetch_page(hops[0] if hops else refused_url,
                              network_policy=NetworkPolicy(["allowed.example"]),
                              request_id="rid-redirect")
        return ctx.exception.page

    def test_source_refusal_has_empty_chain_and_sanitized_fields(self):
        page = self._real_refusal("https://evil.example/info/help?page=2")
        diag = ap.host_not_allowed_diagnostics("https://evil.example/info/help?page=2", page)
        self.assertEqual(diag["reason"], "host_not_allowed")
        self.assertEqual(diag["redirect_chain"], [])
        self.assertEqual(diag["final_url"], "https://evil.example/info/help")  # нет переходов: исходный URL
        self.assertEqual(diag["requested_url"], "https://evil.example/info/help")
        self.assertNotIn("page=2", json.dumps(diag))

    def test_redirect_refusal_ends_at_forbidden_transition_in_original_order(self):
        page = self._redirect_refusal(
            ["https://allowed.example/a?x=1", "https://redirect.example/b#frag"],
            "https://forbidden.example/c?token=secret")
        diag = ap.host_not_allowed_diagnostics("https://allowed.example/a?x=1", page)
        self.assertEqual(diag["redirect_chain"], [
            "https://allowed.example/a", "https://redirect.example/b", "https://forbidden.example/c"])
        self.assertEqual(diag["final_url"], "https://forbidden.example/c")
        blob = json.dumps(diag)
        for leaked in ("x=1", "token", "secret", "frag"):
            self.assertNotIn(leaked, blob)

    def test_source_and_redirect_refusals_share_one_format(self):
        src = ap.host_not_allowed_diagnostics("https://evil.example/a", self._real_refusal("https://evil.example/a"))
        red = ap.host_not_allowed_diagnostics(
            "https://allowed.example/a",
            self._redirect_refusal(["https://allowed.example/a"], "https://forbidden.example/c"))
        self.assertEqual(set(src), set(red))
        self.assertEqual(src["reason"], red["reason"])

    def test_unsanitizable_hop_drops_chain_without_invented_address(self):
        page = self._redirect_refusal(["not a url at all"], "https://forbidden.example/c")
        diag = ap.host_not_allowed_diagnostics("https://allowed.example/a", page)
        self.assertNotIn("redirect_chain", diag)
        self.assertEqual(diag["reason"], "host_not_allowed")
        self.assertIn("forbidden.example", diag["error_detail"])  # отказ зафиксирован существующим error_detail
        self.assertNotIn("not a url", json.dumps(diag))

    def test_diagnostics_do_not_trigger_network_or_allowlist_checks(self):
        page = self._redirect_refusal(["https://allowed.example/a?x=1"], "https://forbidden.example/c?t=1")
        with mock.patch.object(NetworkPolicy, "resolve", side_effect=AssertionError("no resolve")):
            diag = ap.host_not_allowed_diagnostics("https://allowed.example/a?x=1", page)
        self.assertEqual(diag["redirect_chain"][-1], "https://forbidden.example/c")

    def test_network_check_still_uses_original_url_with_query(self):
        policy = NetworkPolicy(["www.roblox.com"])
        seen = []
        with mock.patch.object(policy, "resolve", side_effect=lambda url, **k: seen.append(url) or (_ for _ in ()).throw(UnsafeURL("host_not_allowed: x"))):
            with self.assertRaises(RuntimeError):
                ap.fetch_page("https://evil.example/info?token=abc", network_policy=policy, request_id="rid-q")
        self.assertEqual(seen, ["https://evil.example/info?token=abc"])  # allowlist видит исходный URL

    def test_non_host_failure_has_no_diagnostics(self):
        self.assertIsNone(ap.host_not_allowed_diagnostics("https://a.example/", {"attempts": [{"error_detail": "connection"}]}))
        self.assertIsNone(ap.host_not_allowed_diagnostics("https://a.example/", {}))


class StopReasonCodeTest(unittest.TestCase):
    def test_robots_row_gives_its_code(self):
        self.assertEqual(ap.stop_reason_code([{"reason": "blocked_by_unknown_robots"}]), "blocked_by_unknown_robots")

    def test_host_row_gives_host_not_allowed(self):
        self.assertEqual(ap.stop_reason_code([{"reason": "host_not_allowed"}]), "host_not_allowed")

    def test_legacy_or_empty_has_no_code(self):
        self.assertIsNone(ap.stop_reason_code([{"reason": "robots_blocked_or_unknown"}]))
        self.assertIsNone(ap.stop_reason_code([]))


if __name__ == "__main__":
    unittest.main()
