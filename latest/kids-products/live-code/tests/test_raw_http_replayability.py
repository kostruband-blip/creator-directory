"""Block B (приёмка PR #166): raw-http сохранение и воспроизводимость.

Проверяет контракт write_raw_http (полный body + sha256 + run_id +
response_headers + schema-валидность записи) и поведение при:
- пустом body;
- повторной записи с тем же request_id (идемпотентность / конфликт);
- повторном запросе с новым request_id (версии сохраняются);
- ошибке записи (частичная запись — без молчаливой потери body);
- ошибке fsync каталога (DurabilityError — не успешный статус);
- целостности manifest (append-only JSONL readback);
- schema-валидации production-записи (контракт producer↔validator).

Windows-контракт (M-2) покрыт в tests/test_atomic_io.py; здесь не
ослабляется.
"""
import json
import os
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import research.automatic_pipeline as ap
from scripts.atomic_io import (
    ArtifactConflictError,
    DurabilityError,
    read_jsonl_manifest,
)
from scripts.schema_version import validate_artifact_version


def _page(text="body text", **kw):
    page = {"raw_text": text, "url": "https://x/page",
            "requested_url": "https://x/page",
            "final_url": "https://x/page",
            "target_http_status": 200, "via": "direct",
            "response_headers": {"Content-Type": "text/html; charset=utf-8",
                                 "Content-Length": str(len(text.encode()))}}
    page.update(kw)
    return page


class WriteRawHttpContractTests(unittest.TestCase):
    """Контракт записи: schema-валидность, sha256, run_id, headers."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _manifest_records(self):
        m = self.root / "raw-http" / "raw-http-manifest.jsonl"
        records, status = read_jsonl_manifest(m)
        return records, status

    def test_record_passes_schema_validator(self):
        # Контракт producer↔validator: production-запись валидна
        # (регрессия: схема требует строковое `url`, запись его содержит).
        rec = ap.write_raw_http(self.root, "rid-schema", _page(),
                                outcome="collected", run_id="run-1")
        self.assertEqual(
            validate_artifact_version(rec, "raw-http-manifest"), "current")

    def test_error_record_passes_schema_validator(self):
        # Error-запись (filesystem_error) тоже валидна по схеме.
        with mock.patch("scripts.atomic_io.atomic_create",
                        side_effect=OSError("disk full")):
            rec = ap.write_raw_http(self.root, "rid-err", _page(),
                                    outcome="collected", run_id="run-1")
        self.assertEqual(rec.get("save_error"), "filesystem_error")
        self.assertEqual(
            validate_artifact_version(rec, "raw-http-manifest"), "current")

    def test_sha256_recorded_and_matches_body(self):
        rec = ap.write_raw_http(self.root, "rid-sha", _page("hello world"),
                                outcome="collected", run_id="run-1")
        import hashlib
        body = self.root / "raw-http" / "rid-sha.body"
        self.assertEqual(rec["sha256"],
                         hashlib.sha256(body.read_bytes()).hexdigest())
        self.assertEqual(rec["bytes"], 11)

    def test_run_id_recorded_param_and_env(self):
        rec = ap.write_raw_http(self.root, "rid-r1", _page(),
                                outcome="collected", run_id="run-param")
        self.assertEqual(rec["run_id"], "run-param")
        os.environ["MC_RUN_ID"] = "run-env"
        try:
            rec2 = ap.write_raw_http(self.root, "rid-r2", _page(),
                                     outcome="collected")
            self.assertEqual(rec2["run_id"], "run-env")
        finally:
            del os.environ["MC_RUN_ID"]

    def test_response_headers_recorded(self):
        rec = ap.write_raw_http(self.root, "rid-h", _page(),
                                outcome="collected", run_id="run-1")
        self.assertEqual(
            rec["response_headers"]["Content-Type"], "text/html; charset=utf-8")

    def test_headers_absent_recorded_as_none(self):
        # page без response_headers (legacy-вызов) — null без догадок.
        page = _page()
        page.pop("response_headers")
        rec = ap.write_raw_http(self.root, "rid-nh", page,
                                outcome="collected", run_id="run-1")
        self.assertIsNone(rec["response_headers"])


class WriteRawHttpBehaviorTests(unittest.TestCase):
    """ТЗ Block B п.6: поведение при краевых случаях."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_body_recorded_honestly(self):
        # Пустой body — не молчаливая потеря: 0-байтный body сохранён,
        # запись bytes=0, manifest-строка есть.
        rec = ap.write_raw_http(self.root, "rid-empty", _page(""),
                                outcome="collected", run_id="run-1")
        self.assertEqual(rec["bytes"], 0)
        body = self.root / "raw-http" / "rid-empty.body"
        self.assertTrue(body.exists())
        self.assertEqual(body.read_bytes(), b"")
        records, _ = read_jsonl_manifest(
            self.root / "raw-http" / "raw-http-manifest.jsonl")
        self.assertEqual(len(records), 1)

    def test_duplicate_request_id_identical_body_idempotent(self):
        # Тот же request_id + тот же body — идемпотентный успех.
        ap.write_raw_http(self.root, "rid-dup", _page("same"),
                          outcome="collected", run_id="run-1")
        rec2 = ap.write_raw_http(self.root, "rid-dup", _page("same"),
                                 outcome="collected", run_id="run-1")
        self.assertTrue((self.root / "raw-http" / "rid-dup.body").exists())
        records, _ = read_jsonl_manifest(
            self.root / "raw-http" / "raw-http-manifest.jsonl")
        self.assertEqual(len(records), 2)
        self.assertEqual(rec2["sha256"], records[0]["sha256"])

    def test_duplicate_request_id_different_body_raises_conflict(self):
        # Тот же request_id + ДРУГОЙ body — ArtifactConflictError, без
        # молчаливой перезаписи; исходный body не изменён.
        ap.write_raw_http(self.root, "rid-c", _page("original body"),
                          outcome="collected", run_id="run-1")
        with self.assertRaises(ArtifactConflictError):
            ap.write_raw_http(self.root, "rid-c", _page("rewritten body"),
                              outcome="collected", run_id="run-1")
        body = self.root / "raw-http" / "rid-c.body"
        self.assertEqual(body.read_bytes(), b"original body")

    def test_repeated_request_new_id_preserves_versions(self):
        # Повторный запрос того же URL с новым request_id: обе версии
        # сохранены как отдельные артефакты (конфликтующие версии URL
        # не затираются).
        ap.write_raw_http(self.root, "req-1", _page("version one"),
                          outcome="collected", run_id="run-1")
        ap.write_raw_http(self.root, "req-2", _page("version two"),
                          outcome="collected", run_id="run-1")
        raw = self.root / "raw-http"
        self.assertEqual((raw / "req-1.body").read_bytes(), b"version one")
        self.assertEqual((raw / "req-2.body").read_bytes(), b"version two")
        records, status = read_jsonl_manifest(raw / "raw-http-manifest.jsonl")
        self.assertEqual(status, "ok")
        self.assertEqual({r["request_id"] for r in records},
                         {"req-1", "req-2"})

    def test_write_error_no_silent_body_loss(self):
        # Ошибка записи (os.link): body-файл НЕ создаётся частично,
        # error-диагностика возвращается caller'у (production persistit
        # её в report["raw_http"] → collection-report.json) — потеря не
        # молчаливая. Manifest остаётся БЕЗ фейковых success-записей
        # (он содержит только реально сохранённые body).
        with mock.patch("os.link", side_effect=OSError("interrupted")):
            rec = ap.write_raw_http(self.root, "rid-partial", _page("x" * 100),
                                    outcome="collected", run_id="run-1")
        self.assertEqual(rec.get("save_error"), "filesystem_error")
        self.assertEqual(rec["request_id"], "rid-partial")
        self.assertEqual(rec["url"], "https://x/page")
        self.assertFalse((self.root / "raw-http" / "rid-partial.body").exists())
        records, status = read_jsonl_manifest(
            self.root / "raw-http" / "raw-http-manifest.jsonl")
        self.assertEqual(status, "empty")
        self.assertEqual(records, [])
        # В error-записи sha256 отсутствует — не выдумывается.
        self.assertNotIn("sha256", rec)

    def test_fsync_dir_failure_raises_durability_error(self):
        # M-2: fsync каталога не подтверждён → DurabilityError, а не
        # успешный статус с неподтверждённым артефактом.
        with mock.patch("scripts.atomic_io._fsync_dir", return_value=False):
            with self.assertRaises(DurabilityError):
                ap.write_raw_http(self.root, "rid-fsync", _page(),
                                  outcome="collected", run_id="run-1")

    def test_manifest_integrity_readback(self):
        for i in range(3):
            ap.write_raw_http(self.root, f"rid-{i}",
                              _page(f"body {i}"),
                              outcome="collected", run_id="run-1")
        records, status = read_jsonl_manifest(
            self.root / "raw-http" / "raw-http-manifest.jsonl")
        self.assertEqual(status, "ok")
        self.assertEqual(len(records), 3)
        for i, rec in enumerate(records):
            self.assertEqual(rec["request_id"], f"rid-{i}")
            self.assertEqual(rec["run_id"], "run-1")


if __name__ == "__main__":
    unittest.main()
