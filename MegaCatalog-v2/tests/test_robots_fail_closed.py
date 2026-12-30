"""Discovery.allowed(): malformed robots.txt fail-closed; прежнее поведение для остальных состояний."""
import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from research.sitemap_discovery import Discovery, Robots

BASE = "https://product.example"
PUBLIC = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]
FEATURES = BASE + "/features"
PRIVATE = BASE + "/private/page"


class _Fetch:
    """Подмена fetch: возвращает robots.txt с заданным телом или статусом."""

    def __init__(self, robots):
        self.robots = robots  # bytes | int (HTTP-статус без тела)

    def __call__(self, url, **kwargs):
        if url.endswith("/robots.txt"):
            if isinstance(self.robots, int):
                err = RuntimeError("not exposed")
                err.page = {"target_http_status": self.robots, "proxy_http_status": None,
                            "raw_bytes": b"", "final_url": url}
                raise err
            return {"target_http_status": 200, "http_status": 200, "proxy_http_status": None,
                    "raw_bytes": self.robots, "final_url": url, "via": "direct"}
        raise AssertionError("unexpected fetch " + url)


class RobotsFailClosedTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "run"
        self.root.mkdir()
        self.discovery = None

    def tearDown(self):
        if self.discovery is not None:
            self.discovery.registry.close()
        self._tmp.cleanup()

    def _discovery(self, robots):
        sub = self.root / str(len(list(self.root.iterdir())))
        sub.mkdir()
        self.discovery = Discovery(sub, "robots-run", BASE, {"discovery": {}},
                                   fetch=_Fetch(robots), resolver=lambda *a, **k: PUBLIC)
        return self.discovery

    def test_empty_malformed_robots_denies_everything_without_parser(self):
        d = self._discovery(b"this line has no colon\n")
        with mock.patch.object(Robots, "allowed", autospec=True) as parser_allowed:
            self.assertFalse(d.allowed(FEATURES))
            self.assertFalse(d.allowed(PRIVATE))
        parser_allowed.assert_not_called()
        self.assertEqual(d.robots[BASE][1], "malformed")

    def test_damaged_robots_with_partially_recognized_rules_denies_everything(self):
        body = b"User-agent: *\nDisallow: /private\nthis line is broken\n"
        d = self._discovery(body)
        with mock.patch.object(Robots, "allowed", autospec=True) as parser_allowed:
            self.assertFalse(d.allowed(FEATURES))  # не разрешено, хотя правило не покрывает путь
            self.assertFalse(d.allowed(PRIVATE))
        parser_allowed.assert_not_called()
        self.assertEqual(d.robots[BASE][1], "malformed")

    def test_valid_robots_still_applies_rules(self):
        d = self._discovery(b"User-agent: *\nDisallow: /private\nSitemap: https://product.example/sitemap.xml\n")
        self.assertTrue(d.allowed(FEATURES))
        self.assertFalse(d.allowed(PRIVATE))
        self.assertEqual(d.robots[BASE][1], "parsed")

    def test_denied_status_stays_denied(self):
        d = self._discovery(403)
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "denied")

    def test_unknown_network_state_stays_denied(self):
        d = self._discovery(503)
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "unknown")

    def test_missing_robots_keeps_allowing(self):
        d = self._discovery(404)
        self.assertTrue(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "missing_no_rules")


if __name__ == "__main__":
    unittest.main()
