"""PR 5: точная диагностика robots.txt при редиректах, отказах политики хоста и сбоях.

Сеть не используется: robots.txt отдаёт локальный HTTP-сервер на 127.0.0.1 (эфемерный порт).
DNS подменяется через resolver (имя хоста -> 127.0.0.1:<порт сервера>). Проверка публичного
IP отключается только внутри теста, потому что адрес локальный. Allowlist хостов, проверка
каждого перехода редиректа, схема, лимит редиректов и классификация настоящие.

Инварианты: запрещённый хост остаётся заблокированным; цепочка и цикл редиректов не обходят
проверку хоста; malformed остаётся fail-closed; blocked_by_unknown_robots только при таймауте,
DNS-ошибке или сетевом сбое.
"""
import http.server
import shutil
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from research import discovery_safety
from research.discovery_safety import UnsafeURL
from research.sitemap_discovery import Discovery

BASE = "http://product.example"
HOSTS = ("product.example", "www.product.example")
FEATURES = BASE + "/features"
PRIVATE = BASE + "/private/page"
OK_ROBOTS = b"User-agent: *\nDisallow: /private\n"
CODE = "robots_blocked_or_unknown"


class _Site:
    """Локальный HTTP-сервер: routes[path] = (status, headers, body, delay_seconds)."""

    def __init__(self, routes):
        self.routes = routes
        site = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                status, headers, body, delay = site.routes.get(self.path, (404, {}, b"", 0))
                if delay:
                    time.sleep(delay)
                try:
                    self.send_response(status)
                    for name, value in headers.items():
                        self.send_header(name, value)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass  # клиент уже закрыл соединение (таймаут)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def _redirect(location):
    return (302, {"Location": location}, b"", 0)


class RobotsHostPolicyDiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="robots-pr5-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        patch = mock.patch.object(discovery_safety, "public_ip", return_value=True)
        patch.start()
        self.addCleanup(patch.stop)
        self._n = 0

    def _site(self, routes):
        site = _Site(routes)
        self.addCleanup(site.close)
        return site

    def _discovery(self, site, *, hosts=HOSTS, profile=None, dns_fail=False):
        self._n += 1
        root = Path(self._tmp) / f"run-{self._n}"
        root.mkdir()
        calls = []

        def resolver(host, port, **kwargs):
            calls.append(host)
            if dns_fail or host not in hosts:
                raise socket.gaierror("test DNS: no answer for " + host)
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", site.port))]

        d = Discovery(root, "robots-pr5", BASE, {"discovery": profile or {}}, resolver=resolver)
        self.addCleanup(d.registry.close)
        d.resolver_calls = calls
        return d

    def _robots_row(self, d):
        return [f for f in d.files if f.get("resource_kind") == "robots"][-1]

    # --- без редиректа и допустимые редиректы ---

    def test_robots_without_redirect_is_parsed(self):
        site = self._site({"/robots.txt": (200, {}, OK_ROBOTS, 0)})
        d = self._discovery(site)
        self.assertTrue(d.allowed(FEATURES))
        self.assertFalse(d.allowed(PRIVATE))
        self.assertEqual(d.robots[BASE][1], "parsed")
        self.assertEqual(self._robots_row(d)["robots_state"], "parsed")

    def test_allowed_redirect_within_policy_is_followed(self):
        site = self._site({
            "/robots.txt": _redirect("http://www.product.example/robots-final"),
            "/robots-final": (200, {}, OK_ROBOTS, 0),
        })
        d = self._discovery(site)
        self.assertTrue(d.allowed(FEATURES))
        self.assertFalse(d.allowed(PRIVATE))
        self.assertEqual(self._robots_row(d)["robots_state"], "parsed")

    def test_several_sequential_redirects_within_policy_are_followed(self):
        site = self._site({
            "/robots.txt": _redirect("/r1"),
            "/r1": _redirect("http://www.product.example/r2"),
            "/r2": _redirect("/robots-final"),
            "/robots-final": (200, {}, OK_ROBOTS, 0),
        })
        d = self._discovery(site)
        self.assertTrue(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "parsed")
        redirects = [a for a in self._robots_row(d)["attempts"] if a.get("outcome") == "redirect"]
        self.assertEqual(len(redirects), 3)

    # --- отказы политики хоста ---

    def test_redirect_to_forbidden_host_is_host_not_allowed_not_network(self):
        site = self._site({"/robots.txt": _redirect("http://corporate.example/robots.txt")})
        d = self._discovery(site)
        self.assertFalse(d.allowed(FEATURES))
        self.assertFalse(d.allowed(PRIVATE))
        self.assertEqual(d.robots[BASE][1], "host_not_allowed")
        row = self._robots_row(d)
        self.assertEqual(row["robots_state"], "host_not_allowed")
        self.assertEqual(row["status"], "robots_host_not_allowed")
        self.assertNotIn("corporate.example", d.resolver_calls)  # до DNS и соединения не дошло
        self.assertEqual(d.robots_block_code(FEATURES), CODE)  # fail-closed, без новой причины остановки
        detail = [a.get("error_detail") for a in row["attempts"] if a.get("error_detail")]
        self.assertEqual(detail, ["host_not_allowed: http://corporate.example/robots.txt"])

    def test_forbidden_host_on_second_hop_of_chain_is_still_refused(self):
        site = self._site({
            "/robots.txt": _redirect("/r1"),
            "/r1": _redirect("http://corporate.example/robots.txt"),
        })
        d = self._discovery(site)
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "host_not_allowed")
        self.assertNotIn("corporate.example", d.resolver_calls)

    def test_redirect_loop_does_not_bypass_and_is_not_network(self):
        site = self._site({"/robots.txt": (301, {"Location": "/robots.txt"}, b"", 0)})
        d = self._discovery(site)
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "unknown")
        row = self._robots_row(d)
        self.assertEqual(row["robots_state"], "http_error")
        self.assertNotEqual(d.robots[BASE][1], "blocked_by_unknown_robots")
        self.assertEqual(d.robots_block_code(FEATURES), CODE)

    def test_forbidden_scheme_is_refused_before_any_request(self):
        site = self._site({})
        root = Path(self._tmp) / "run-ftp"
        root.mkdir()
        with self.assertRaises(UnsafeURL):
            Discovery(root, "robots-pr5", "ftp://product.example/", {"discovery": {}},
                      resolver=lambda *a, **k: [])  # сам Discovery не принимает ftp://
        d = self._discovery(site)
        parser, state = d.load_robots("ftp://product.example")
        self.assertIsNone(parser)
        self.assertEqual(state, "unknown")
        self.assertEqual(self._robots_row(d)["robots_state"], "fetch_error")
        with self.assertRaises(UnsafeURL):  # allowed() не пропускает ftp:// даже при загрузке robots
            d.allowed("ftp://product.example/features")

    # --- сетевые сбои: blocked_by_unknown_robots ---

    def test_timeout_is_blocked_by_unknown_robots(self):
        site = self._site({"/robots.txt": (200, {}, OK_ROBOTS, 3)})
        d = self._discovery(site, profile={"request_timeout_seconds": 1})
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "blocked_by_unknown_robots")
        self.assertEqual(self._robots_row(d)["robots_state"], "network_error")
        self.assertEqual(d.robots_block_code(FEATURES), "blocked_by_unknown_robots")

    def test_dns_error_is_blocked_by_unknown_robots(self):
        site = self._site({"/robots.txt": (200, {}, OK_ROBOTS, 0)})
        d = self._discovery(site, dns_fail=True)
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "blocked_by_unknown_robots")
        self.assertEqual(self._robots_row(d)["robots_state"], "network_error")
        self.assertEqual(d.robots_block_code(FEATURES), "blocked_by_unknown_robots")

    # --- HTTP-статусы и содержимое ---

    def test_http_404_is_missing_and_allows(self):
        site = self._site({})
        d = self._discovery(site)
        self.assertTrue(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "missing_no_rules")
        self.assertEqual(self._robots_row(d)["robots_state"], "missing_no_rules")

    def test_http_500_is_fail_closed_http_error_not_network(self):
        site = self._site({"/robots.txt": (500, {}, b"boom", 0)})
        d = self._discovery(site)
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "unknown")
        self.assertEqual(self._robots_row(d)["robots_state"], "http_error")
        self.assertEqual(d.robots_block_code(FEATURES), CODE)

    def test_malformed_robots_stays_fail_closed(self):
        site = self._site({"/robots.txt": (200, {}, b"this line has no colon\n", 0)})
        d = self._discovery(site)
        self.assertFalse(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "malformed")
        self.assertEqual(d.robots_block_code(FEATURES), CODE)

    def test_empty_robots_keeps_current_parsed_behaviour(self):
        # Поведение не менялось: пустой файл не содержит правил и считается разобранным.
        site = self._site({"/robots.txt": (200, {}, b"", 0)})
        d = self._discovery(site)
        self.assertTrue(d.allowed(FEATURES))
        self.assertEqual(d.robots[BASE][1], "parsed")


if __name__ == "__main__":
    unittest.main()
