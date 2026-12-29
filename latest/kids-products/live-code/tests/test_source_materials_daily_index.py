"""load_run_materials: поиск в двух штатных индексах raw-http с проверкой sha256 тела."""
import hashlib
import json
import os
import pathlib
import re
import tempfile
import unittest

from research.automatic_pipeline import TextExtractor

from research.source_materials import load_run_materials

RUN = "20261228-120000-000001"
URL = "https://example.test/page"
BODY = ("<html><body><p>" + " ".join(["Verified source text for the card describes the product features in detail."] * 12) + "</p></body></html>").encode("utf-8")


def _record(body_file, sha, request_id="req-1"):
    return {"run_id": RUN, "request_id": request_id, "attempt_id": "att-1", "requested_url": URL,
            "final_url": URL, "target_http_status": 200, "proxy_http_status": 200, "via": "direct",
            "headers": {}, "outcome": "valid_content", "body_representation": "response_bytes",
            "body_file": body_file, "sha256": sha, "bytes": len(BODY), "content_type": "text/html",
            "charset": "utf-8", "usable": True}


class DailyIndexTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self._tmp.name) / "data"
        self.run = self.data / "research" / "s1" / "gemini-runs" / RUN
        self.run.mkdir(parents=True)
        self._old = os.environ.get("MC_DATA")
        os.environ["MC_DATA"] = str(self.data)
        # Текст материала — тот же, что извлекает пайплайн из архивного тела (text/html).
        parser = TextExtractor()
        parser.feed(BODY.decode("utf-8"))
        expected_text = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()[:12000]
        (self.run / "source-materials.json").write_text(json.dumps([
            {"material_id": "m1", "request_id": "req-1", "requested_url": URL, "raw_http": {}, "text": expected_text}]), encoding="utf-8")
        (self.run / "rejected-source-materials.json").write_text("[]", encoding="utf-8")

    def tearDown(self):
        if self._old is None:
            os.environ.pop("MC_DATA", None)
        else:
            os.environ["MC_DATA"] = self._old
        self._tmp.cleanup()

    def _daily(self, sha):
        day = self.data / "raw-http" / "2026-12-28"
        (day / "bodies").mkdir(parents=True)
        (day / "bodies" / "b1.body").write_bytes(BODY)
        (day / "index.jsonl").write_text(json.dumps(_record("bodies/b1.body", sha)) + "\n", encoding="utf-8")

    def test_daily_index_with_matching_sha_accepted(self):
        self._daily(hashlib.sha256(BODY).hexdigest())
        valid, rejected = load_run_materials(self.run)
        self.assertEqual(len(valid), 1, rejected)

    def test_daily_index_with_wrong_sha_fails_closed(self):
        self._daily("0" * 64)
        valid, rejected = load_run_materials(self.run)
        self.assertEqual(valid, [])
        self.assertTrue(rejected)

    def test_body_outside_its_index_directory_rejected(self):
        day = self.data / "raw-http" / "2026-12-28"
        day.mkdir(parents=True)
        outside = self.data / "outside.body"
        outside.write_bytes(BODY)
        (day / "index.jsonl").write_text(json.dumps(_record(str(outside), hashlib.sha256(BODY).hexdigest())) + "\n", encoding="utf-8")
        valid, rejected = load_run_materials(self.run)
        self.assertEqual(valid, [])


if __name__ == "__main__":
    unittest.main()
