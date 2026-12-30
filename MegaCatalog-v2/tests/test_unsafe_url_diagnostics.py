"""UnsafeURL: подкод отказа и санитизированная цель без userinfo, query и управляющих символов."""
import socket
import unittest

from research.discovery_safety import NetworkPolicy, UnsafeURL, normalize_url, safe_target

PUBLIC = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]


class UnsafeUrlDiagnosticsTest(unittest.TestCase):
    def _message(self, fn, *args, **kwargs):
        with self.assertRaises(UnsafeURL) as ctx:
            fn(*args, **kwargs)
        return str(ctx.exception)

    def test_host_not_allowed_names_subcode_host_and_path_without_query_token(self):
        policy = NetworkPolicy(["www.roblox.com"], resolver=lambda *a, **k: PUBLIC)
        msg = self._message(policy.resolve, "https://evil.example/info/help?page=2")
        self.assertIn("host_not_allowed", msg)
        self.assertIn("evil.example", msg)
        self.assertIn("/info/help", msg)
        self.assertNotIn("page=2", msg)

    def test_credential_query_message_never_contains_secret(self):
        policy = NetworkPolicy(["www.roblox.com"], resolver=lambda *a, **k: PUBLIC)
        msg = self._message(policy.resolve, "https://www.roblox.com/info/help?token=secret")
        self.assertIn("credential_query", msg)
        self.assertNotIn("token", msg)
        self.assertNotIn("secret", msg)

    def test_robots_not_authorized_subcode(self):
        policy = NetworkPolicy(["www.roblox.com"], authorize=lambda url: False, resolver=lambda *a, **k: PUBLIC)
        msg = self._message(policy.resolve, "https://www.roblox.com/info/parents")
        self.assertIn("robots_not_authorized", msg)
        self.assertIn("www.roblox.com", msg)
        self.assertIn("/info/parents", msg)

    def test_dns_non_public_subcode(self):
        policy = NetworkPolicy(["www.roblox.com"], resolver=lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))])
        msg = self._message(policy.resolve, "https://www.roblox.com/download")
        self.assertIn("dns_non_public_ip", msg)

    def test_userinfo_is_never_in_message(self):
        msg = self._message(normalize_url, "https://user:pw123@www.roblox.com/a/b?token=secret")
        self.assertIn("invalid_authority", msg)
        self.assertIn("www.roblox.com", msg)
        self.assertNotIn("pw123", msg)
        self.assertNotIn("user:", msg)
        self.assertNotIn("token=secret", msg)

    def test_control_characters_are_removed_from_message(self):
        msg = self._message(normalize_url, "https://www.roblox.com/a\r\nb?token=secret")
        self.assertIn("invalid_url", msg)
        self.assertNotIn("\r", msg)
        self.assertNotIn("\n", msg)
        self.assertNotIn("token", msg)

    def test_safe_target_strips_userinfo_query_fragment_and_controls(self):
        self.assertEqual(safe_target("https://u:p@Ex.com:443/p/a\r?token=s#frag"), "https://ex.com:443/p/a")
        self.assertEqual(safe_target("not a url"), "")


if __name__ == "__main__":
    unittest.main()
