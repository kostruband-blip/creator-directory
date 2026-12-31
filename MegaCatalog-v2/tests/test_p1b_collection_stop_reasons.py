"""P1-B: структурированные причины остановки сбора вместо общего «No source pages could be collected».

(а) blocked_by_unknown_robots — robots.txt недоступен (сеть/таймаут); fail-closed сохраняется.
(б) host_not_allowed — исходный URL и санитизированная цепочка редиректа без userinfo,
    query/fragment и управляющих символов; политика allowlist не меняется.
Malformed/denied robots остаются robots_blocked_or_unknown. Без сети.
"""
import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from research import automatic_pipeline as ap
from research.discovery_safety import NetworkPolicy
from research.sitemap_discovery import Discovery

BASE = "https://product.example"
PUBLIC = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]
FEATURES = BASE + "/features"


class _RobotsFetch:
    """Подмена fetch только для robots.txt: статус, исключение или тело."""

    def __init__(self, robots=None, status=None, exc=None):
        self.robots, self.status, self.exc = robots, status, exc

    def __call__(self, url, **kwargs):
        if not url.endswith("/robots.txt"):
            raise AssertionError("unexpected fetch " + url)
        if self.exc is not None:
            raise self.exc
        if self.status is not None:
            err = RuntimeError("not exposed")
            err.page = {"target_http_status": self.status, "proxy_http_status": None,
                        "raw_bytes": b"", "final_url": url}
            raise err
        return {"target_http_status": 200, "http_status": 200, "proxy_http_status": None,
                "raw_bytes": self.robots, "final_url": url, "via": "direct"}


class RobotsBlockCodeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "run"
        self.root.mkdir()
        self.discovery = None

    def tearDown(self):
        if self.discovery is not None:
            self.discovery.registry.close()
        self._tmp.cleanup()

    def _discovery(self, fetch):
        sub = self.root / str(len(list(self.root.iterdir())))
        sub.mkdir()
        self.discovery = Discovery(sub, "robots-run", BASE, {"discovery": {}},
                                   fetch=fetch, resolver=lambda *a, **k: PUBLIC)
        return self.discovery

    def test_timeout_on_robots_is_blocked_by_unknown_robots_and_fail_closed(self):
        d = self._discovery(_RobotsFetch(exc=TimeoutError("timed out")))
        self.assertFalse(d.allowed(FEATURES))  # fail-closed не ослаблен
        self.assertEqual(d.robots_block_code(FEATURES), "blocked_by_unknown_robots")

    def test_server_error_on_robots_is_blocked_by_unknown_robots(self):
        d = self._discovery(_RobotsFetch(status=503))
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots_block_code(FEATURES), "blocked_by_unknown_robots")

    def test_malformed_robots_keeps_legacy_code_and_fail_closed(self):
        d = self._discovery(_RobotsFetch(robots=b"this line has no colon\n"))
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "malformed")
        self.assertEqual(d.robots_block_code(FEATURES), "robots_blocked_or_unknown")

    def test_nul_bytes_robots_is_malformed_not_unknown_network(self):
        d = self._discovery(_RobotsFetch(robots=b"User-agent: *\x00\nDisallow: /\n"))
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots_block_code(FEATURES), "robots_blocked_or_unknown")

    def test_denied_robots_keeps_legacy_code(self):
        d = self._discovery(_RobotsFetch(status=403))
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots_block_code(FEATURES), "robots_blocked_or_unknown")

    def test_disallow_rule_keeps_legacy_code(self):
        d = self._discovery(_RobotsFetch(robots=b"User-agent: *\nDisallow: /features\n"))
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots_block_code(FEATURES), "robots_blocked_or_unknown")


class HostNotAllowedReasonTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"MC_DATA": str(Path(self._tmp.name) / "data")}, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self._tmp.cleanup()

    def _fail(self, url):
        policy = NetworkPolicy(["www.roblox.com"])
        with self.assertRaises(RuntimeError) as ctx:
            ap.fetch_page(url, network_policy=policy, request_id="rid-p1b")
        return ctx.exception

    def test_host_not_allowed_carries_source_url_without_query(self):
        page = self._fail("https://evil.example/info/help?page=2").page
        reason = ap.structured_fetch_failure(page)
        self.assertEqual(reason["reason"], "host_not_allowed")
        self.assertEqual(reason["source_url"], "https://evil.example/info/help")
        self.assertIn("https://evil.example/info/help", reason["redirect_chain"])

    def test_credential_url_is_not_host_not_allowed(self):
        # userinfo отклоняется политикой раньше allowlist: это не host_not_allowed.
        page = self._fail("https://user:pw@evil.example/a?token=secret#frag").page
        self.assertIsNone(ap.structured_fetch_failure(page))

    def test_credential_redirect_target_never_leaks_into_reason(self):
        # Цель редиректа с учётными данными, query и fragment: в причине их быть не должно.
        page = {"requested_url": "https://www.roblox.com/start?x=1",
                "_attempt_pages": [
                    {"final_url": "https://www.roblox.com/start?x=1"},
                    {"error_detail": "host_not_allowed: https://user:pw@evil.example/a?token=secret#frag\x07"},
                ]}
        reason = ap.structured_fetch_failure(page)
        blob = json.dumps(reason)
        for leaked in ("user", "pw", "token", "secret", "frag", "?", "#", "@", "\x07"):
            self.assertNotIn(leaked, blob)
        self.assertEqual(reason["source_url"], "https://www.roblox.com/start")
        self.assertEqual(reason["redirect_chain"][-1], "https://evil.example/a")

    def test_non_host_failure_returns_none(self):
        self.assertIsNone(ap.structured_fetch_failure({"_attempt_pages": [{"error_detail": "connection"}]}))
        self.assertIsNone(ap.structured_fetch_failure({}))

    def test_redirect_chain_strips_userinfo_query_fragment_and_control_chars(self):
        page = {"_attempt_pages": [
            {"final_url": "https://a.example/one?x=1#f"},
            {"final_url": "https://a.example/one?x=2"},  # соседний дубликат схлопывается
            {"final_url": "https://u:p@b.example/two\r\n", "error_detail": "host_not_allowed: https://c.example/three?t=9"},
        ]}
        chain = ap.sanitized_redirect_chain(page)
        self.assertEqual(chain, ["https://a.example/one", "https://b.example/two", "https://c.example/three"])


class StructuredStopReasonTest(unittest.TestCase):
    def test_blocked_by_unknown_robots_row(self):
        rows = [{"url": "https://p.example/x", "reason": "blocked_by_unknown_robots"}]
        self.assertEqual(ap.structured_stop_reason(rows),
                         {"code": "blocked_by_unknown_robots", "source_url": "https://p.example/x", "redirect_chain": []})

    def test_host_not_allowed_row_keeps_source_and_chain(self):
        rows = [{"reason": "host_not_allowed", "source_url": "https://evil.example/a",
                 "redirect_chain": ["https://evil.example/a", "https://other.example/b"]}]
        stop = ap.structured_stop_reason(rows)
        self.assertEqual(stop["code"], "host_not_allowed")
        self.assertEqual(stop["source_url"], "https://evil.example/a")
        self.assertEqual(len(stop["redirect_chain"]), 2)

    def test_legacy_robots_only_has_no_structured_reason(self):
        rows = [{"url": "https://p.example/x", "reason": "robots_blocked_or_unknown"}]
        self.assertIsNone(ap.structured_stop_reason(rows))

    def test_empty_rows_have_no_reason(self):
        self.assertIsNone(ap.structured_stop_reason([]))


if __name__ == "__main__":
    unittest.main()
