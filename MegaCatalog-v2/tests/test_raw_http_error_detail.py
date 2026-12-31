"""raw-http/index.jsonl: при error == "UnsafeURL" пишется санитизированный error_detail."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from research import automatic_pipeline as ap
from research.discovery_safety import NetworkPolicy, unsafe_error_detail, UnsafeURL


class UnsafeErrorDetailTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.env = mock.patch.dict(os.environ, {"MC_DATA": str(self.root / "data")}, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self._tmp.cleanup()

    def _index_rows(self):
        rows = []
        for path in (self.root / "data").glob("raw-http/*/index.jsonl"):
            rows += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return rows

    def _fail_fetch(self, url):
        policy = NetworkPolicy(["www.roblox.com"])
        with self.assertRaises(RuntimeError) as ctx:
            ap.fetch_page(url, network_policy=policy, request_id="rid-" + str(abs(hash(url)) % 10000))
        return ctx.exception

    def test_host_not_allowed_row_keeps_error_and_adds_sanitized_detail(self):
        exc = self._fail_fetch("https://evil.example/info/help?page=2")
        ap.write_raw_http(self.root / "run", "rid-host", exc.page, "failed")
        rows = [r for r in self._index_rows() if r.get("error") == "UnsafeURL"]
        self.assertTrue(rows, "строка с error == UnsafeURL должна быть записана")
        row = rows[0]
        self.assertEqual(row["error"], "UnsafeURL")
        self.assertEqual(row["error_detail"], "host_not_allowed: https://evil.example/info/help")

    def test_credential_query_row_has_no_secret_in_detail(self):
        exc = self._fail_fetch("https://evil.example/info/help?token=secret")
        ap.write_raw_http(self.root / "run", "rid-token", exc.page, "failed")
        row = [r for r in self._index_rows() if r.get("error") == "UnsafeURL"][0]
        self.assertEqual(row["error_detail"], "credential_query: https://evil.example/info/help")
        self.assertNotIn("secret", row["error_detail"])

    def test_userinfo_never_reaches_index(self):
        exc = self._fail_fetch("https://user:pw123@evil.example/x?access=1")
        ap.write_raw_http(self.root / "run", "rid-user", exc.page, "failed")
        row = [r for r in self._index_rows() if r.get("error") == "UnsafeURL"][0]
        self.assertEqual(row["error_detail"], "invalid_authority: https://evil.example/x")
        self.assertNotIn("pw123", row["error_detail"])
        self.assertNotIn("access=1", row["error_detail"])

    def test_control_characters_are_removed_from_detail(self):
        detail = unsafe_error_detail(UnsafeURL("host_not_allowed: https://evil.example/a\r\nb?token=s"))
        self.assertNotIn("\r", detail)
        self.assertNotIn("\n", detail)
        self.assertNotIn("token", detail)
        self.assertEqual(detail, "host_not_allowed: https://evil.example/ab")

    def test_non_unsafe_errors_have_no_detail(self):
        self.assertIsNone(unsafe_error_detail(RuntimeError("https://x.example/?token=1")))

    def test_other_rows_keep_contract_without_error_detail(self):
        ap.append_daily_http_index(self.root / "daily", {
            "sha256": "a" * 64, "request_id": "r", "run_id": "run", "requested_url": "https://ok.example/",
            "error": None,
        })
        row = json.loads((self.root / "daily" / "index.jsonl").read_text(encoding="utf-8").splitlines()[0])
        self.assertNotIn("error_detail", row)
        self.assertIn("error", row)


if __name__ == "__main__":
    unittest.main()
