"""AUD-06: атомарное создание (bytes-сравнение) и JSONL-manifest."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from scripts.atomic_io import (
    ArtifactConflictError,
    atomic_create,
    append_jsonl_line,
    read_jsonl_manifest,
)


class AtomicCreateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_creates_new_file(self):
        p = self.dir / "a.json"
        self.assertTrue(atomic_create(p, b'{"x":1}'))
        self.assertEqual(p.read_bytes(), b'{"x":1}')

    def test_identical_bytes_idempotent(self):
        p = self.dir / "a.json"
        atomic_create(p, b'{"x":1}')
        # Идентичные байты — идемпотентный успех, не дубликат.
        self.assertTrue(atomic_create(p, b'{"x":1}'))
        self.assertEqual(p.read_bytes(), b'{"x":1}')

    def test_different_bytes_conflict(self):
        p = self.dir / "a.json"
        atomic_create(p, b'{"x":1}')
        with self.assertRaises(ArtifactConflictError):
            atomic_create(p, b'{"x":2}')
        # Не перезаписано.
        self.assertEqual(p.read_bytes(), b'{"x":1}')

    def test_bytes_compare_not_json(self):
        # Разные байты, одинаковый JSON-смысл (форматирование) — конфликт.
        p = self.dir / "a.json"
        atomic_create(p, b'{"x": 1}')
        with self.assertRaises(ArtifactConflictError):
            atomic_create(p, b'{"x":1}')


class JsonlManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, name, content):
        p = self.dir / name
        p.write_text(content, encoding="utf-8")
        return p

    def test_valid_jsonl(self):
        p = self.dir / "m.jsonl"
        append_jsonl_line(p, {"a": 1})
        append_jsonl_line(p, {"b": 2})
        recs, status = read_jsonl_manifest(p)
        self.assertEqual(status, "ok")
        self.assertEqual(recs, [{"a": 1}, {"b": 2}])

    def test_missing_file_empty(self):
        recs, status = read_jsonl_manifest(self.dir / "nope.jsonl")
        self.assertEqual((recs, status), ([], "empty"))

    def test_legacy_json_list(self):
        p = self._write("m.jsonl", json.dumps([{"a": 1}, {"b": 2}]))
        recs, status = read_jsonl_manifest(p)
        self.assertEqual(status, "legacy_json_list")
        self.assertEqual(recs, [{"a": 1}, {"b": 2}])

    def test_truncated_tail_only_unterminated_last(self):
        # Незавершённая последняя запись — restore.
        p = self._write("m.jsonl", '{"a": 1}\n{"b": 2')
        recs, status = read_jsonl_manifest(p)
        self.assertEqual(status, "truncated_tail")
        self.assertEqual(recs, [{"a": 1}])

    def test_fully_written_corrupted_last_line(self):
        # Полностью записанная, но невалидная последняя строка — коррупция.
        p = self._write("m.jsonl", '{"a": 1}\n{"b": 2}\n')
        p.write_text('{"a": 1}\nnot-json\n', encoding="utf-8")
        recs, status = read_jsonl_manifest(p)
        self.assertEqual(status, "manifest_corrupted")

    def test_corrupted_mid_line(self):
        p = self._write("m.jsonl", '{"a": 1}\nbroken\n{"c": 3}\n')
        recs, status = read_jsonl_manifest(p)
        self.assertEqual(status, "manifest_corrupted")

    def test_legacy_list_not_corrupted(self):
        # Старый JSON-массив не считается повреждённым.
        p = self._write("m.jsonl", json.dumps([{"a": 1}]))
        _, status = read_jsonl_manifest(p)
        self.assertNotEqual(status, "manifest_corrupted")


if __name__ == "__main__":
    unittest.main()
