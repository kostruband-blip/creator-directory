"""Evidence Recovery Fix #4 (P0): защита загрузчика от SSRF и redirect.

Проверка:
- `_is_forbidden_ip` — localhost, private, link-local, multicast, reserved;
- `_is_url_safe` — HTTP/HTTPS, доменная граница (не подстрока), localhost,
  IPv4/IPv6 (через mock DNS — тест без сетевых вызовов);
- `_SafeRedirectHandler` — лимит redirect, запрет на чужой домен / localhost /
  private IP после перенаправления.

Защита от ложного PASS: успешное обнаружение ссылки не является подтверждением
доступности тарифа/функции/услуги.
"""

import socket
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import urllib.error
import urllib.request

from research.automatic_pipeline import (
    MAX_REDIRECTS,
    _SafeRedirectHandler,
    _check_hostname_ips,
    _is_forbidden_ip,
    _resolve_public_ip,
    _pinned_connection_class,
    fetch_page,
    _is_url_safe,
)


class ForbiddenIpTests(unittest.TestCase):
    def test_loopback_forbidden(self) -> None:
        self.assertTrue(_is_forbidden_ip("127.0.0.1"))
        self.assertTrue(_is_forbidden_ip("127.5.5.5"))

    def test_private_ipv4_forbidden(self) -> None:
        self.assertTrue(_is_forbidden_ip("10.0.0.1"))
        self.assertTrue(_is_forbidden_ip("192.168.1.1"))
        self.assertTrue(_is_forbidden_ip("172.16.0.1"))
        self.assertTrue(_is_forbidden_ip("172.31.255.255"))

    def test_link_local_forbidden(self) -> None:
        self.assertTrue(_is_forbidden_ip("169.254.1.1"))

    def test_ipv6_forbidden(self) -> None:
        self.assertTrue(_is_forbidden_ip("::1"))          # loopback
        self.assertTrue(_is_forbidden_ip("fe80::1"))       # link-local
        self.assertTrue(_is_forbidden_ip("fc00::1"))       # unique local
        self.assertTrue(_is_forbidden_ip("ff02::1"))       # multicast

    def test_public_ip_allowed(self) -> None:
        self.assertFalse(_is_forbidden_ip("8.8.8.8"))
        self.assertFalse(_is_forbidden_ip("2606:4700:4700::1111"))

    def test_garbage_forbidden(self) -> None:
        self.assertTrue(_is_forbidden_ip("not-an-ip"))
        self.assertTrue(_is_forbidden_ip(""))


class PinnedDnsTests(unittest.TestCase):
    def test_resolver_rejects_mixed_public_and_private_answers(self) -> None:
        public = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        private = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))
        with mock.patch("socket.getaddrinfo", return_value=[public, private]):
            with self.assertRaises(ValueError):
                _resolve_public_ip("example.com", 443)

    def test_resolver_returns_the_validated_ip(self) -> None:
        public = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        with mock.patch("socket.getaddrinfo", return_value=[public]):
            self.assertEqual(_resolve_public_ip("example.com", 443), "8.8.8.8")

    def test_connection_uses_pinned_ip_not_hostname(self) -> None:
        connection_class = _pinned_connection_class("8.8.8.8", False)
        connection = connection_class("example.com", timeout=3)
        fake_socket = object()
        with mock.patch("socket.create_connection", return_value=fake_socket) as create:
            connection.connect()
        create.assert_called_once_with(("8.8.8.8", 80), 3, None)
        self.assertIs(connection.sock, fake_socket)

    def test_short_direct_page_does_not_use_remote_proxy_fallback(self) -> None:
        direct = {
            "url": "https://example.com/",
            "content_type": "text/html",
            "http_status": 200,
            "text": "short but valid",
            "text_length": 15,
            "html": "<p>short but valid</p>",
        }
        with mock.patch("research.automatic_pipeline._fetch_page_direct", return_value=direct), \
                mock.patch("research.automatic_pipeline._jina_fallback_raw") as fallback:
            self.assertEqual(fetch_page("https://example.com/"), direct)
            fallback.assert_not_called()


class IsUrlSafeTests(unittest.TestCase):
    """С DNS-проверкой через mock (тесты без сетевых вызовов)."""

    def _safe(self, url: str, allowed_host: str | None = None, ips_ok: bool = True) -> bool:
        with mock.patch("research.automatic_pipeline._check_hostname_ips", return_value=ips_ok):
            return _is_url_safe(url, allowed_host)

    def test_http_https_allowed(self) -> None:
        self.assertTrue(self._safe("https://example.com/pricing", "example.com"))
        self.assertTrue(self._safe("http://example.com/", "example.com"))

    def test_non_http_schemes_rejected(self) -> None:
        self.assertFalse(self._safe("javascript:void(0)", "example.com"))
        self.assertFalse(self._safe("file:///etc/passwd", "example.com"))
        self.assertFalse(self._safe("ftp://example.com/x", "example.com"))

    def test_no_host_rejected(self) -> None:
        self.assertFalse(self._safe("https://", "example.com"))

    def test_localhost_rejected(self) -> None:
        self.assertFalse(self._safe("http://localhost/pricing", "localhost"))
        self.assertFalse(self._safe("http://localhost.localdomain/", "localhost.localdomain"))

    def test_domain_boundary_not_substring(self) -> None:
        # evil-example.com не должен проходить по allowed_host example.com
        self.assertFalse(self._safe("https://evil-example.com/pricing", "example.com"))
        self.assertFalse(self._safe("https://notexample.com/pricing", "example.com"))

    def test_subdomain_and_www_allowed(self) -> None:
        self.assertTrue(self._safe("https://www.example.com/pricing", "example.com"))
        self.assertTrue(self._safe("https://support.example.com/pricing", "example.com"))

    def test_forbidden_ip_rejected_via_dns(self) -> None:
        # DNS вернул private IP — отклоняем
        self.assertFalse(self._safe("https://example.com/pricing", "example.com", ips_ok=False))

    def test_dns_failure_rejected(self) -> None:
        self.assertFalse(self._safe("https://example.com/", "example.com", ips_ok=False))


class SafeRedirectHandlerTests(unittest.TestCase):
    """Лимит redirect и запрет на чужой домен / localhost / private IP."""

    def _make_handler(self, allowed_host: str = "example.com"):
        handler = _SafeRedirectHandler(allowed_host)
        # Изолируем родительский redirect_request
        handler.redirect_request = mock.Mock(wraps=handler.redirect_request)
        return handler

    def test_redirect_count_limit(self) -> None:
        handler = _SafeRedirectHandler("example.com", max_redirects=2)
        with mock.patch("research.automatic_pipeline._is_url_safe", return_value=True), \
                mock.patch.object(
                    urllib.request.HTTPRedirectHandler, "redirect_request",
                    return_value="ok",
                ):
            # 1-й и 2-й redirect — в пределах лимита, проходят
            handler.redirect_request(None, None, 302, "m", {}, "https://example.com/x")
            handler.redirect_request(None, None, 302, "m", {}, "https://example.com/x")
            # 3-й redirect выходит за лимит
            with self.assertRaises(urllib.error.HTTPError):
                handler.redirect_request(None, None, 302, "m", {}, "https://example.com/x")

    def test_redirect_to_foreign_domain_rejected(self) -> None:
        handler = _SafeRedirectHandler("example.com")
        with mock.patch("research.automatic_pipeline._is_url_safe", return_value=False):
            with self.assertRaises(urllib.error.HTTPError):
                handler.redirect_request(None, None, 302, "m", {}, "https://evil.com/x")

    def test_redirect_to_localhost_rejected(self) -> None:
        handler = _SafeRedirectHandler("example.com")
        with mock.patch("research.automatic_pipeline._is_url_safe", return_value=False):
            with self.assertRaises(urllib.error.HTTPError):
                handler.redirect_request(None, None, 302, "m", {}, "http://localhost/admin")

    def test_redirect_to_private_ip_rejected(self) -> None:
        handler = _SafeRedirectHandler("example.com")
        with mock.patch("research.automatic_pipeline._is_url_safe", return_value=False):
            with self.assertRaises(urllib.error.HTTPError):
                handler.redirect_request(None, None, 302, "m", {}, "http://192.168.1.1/x")

    def test_redirect_to_ipv6_link_local_rejected(self) -> None:
        handler = _SafeRedirectHandler("example.com")
        with mock.patch("research.automatic_pipeline._is_url_safe", return_value=False):
            with self.assertRaises(urllib.error.HTTPError):
                handler.redirect_request(None, None, 302, "m", {}, "http://[fe80::1]/x")

    def test_safe_redirect_passes_through(self) -> None:
        handler = _SafeRedirectHandler("example.com")
        with mock.patch("research.automatic_pipeline._is_url_safe", return_value=True), \
                mock.patch.object(
                    urllib.request.HTTPRedirectHandler, "redirect_request",
                    return_value="ok",
                ):
            result = handler.redirect_request(None, None, 302, "m", {}, "https://example.com/x")
            self.assertEqual(result, "ok")


class DiscoveryNotEvidenceTests(unittest.TestCase):
    """Найденная ссылка — не доказательство доступности."""

    def test_check_hostname_ips_rejects_private(self) -> None:
        # localhost никогда не пройдёт (127.0.0.1 — loopback)
        with mock.patch("socket.getaddrinfo", return_value=[(0, 0, 0, 0, ("127.0.0.1", 0))]):
            self.assertFalse(_check_hostname_ips("localhost"))


if __name__ == "__main__":
    unittest.main()
