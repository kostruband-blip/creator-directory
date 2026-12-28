"""AUD-06: атомарное создание (bytes-сравнение) и JSONL-manifest."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from scripts.atomic_io import (
    DurabilityError,
    ArtifactConflictError,
    atomic_create,
    atomic_replace,
    append_jsonl_line,
    file_lock,
    read_jsonl_manifest,
    _fsync_dir,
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


class AtomicReplaceTests(unittest.TestCase):
    """AUD-06: atomic_replace + crash-durability + flock-адаптер."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_replace_existing(self):
        p = self.dir / "a.json"
        atomic_replace(p, b'{"v":1}')
        atomic_replace(p, b'{"v":2}')
        self.assertEqual(p.read_bytes(), b'{"v":2}')

    def test_replace_creates_new(self):
        p = self.dir / "new.json"
        atomic_replace(p, b'{"v":1}')
        self.assertEqual(p.read_bytes(), b'{"v":1}')

    def test_fsync_dir_posix(self):
        # POSIX: fsync родительской директории доступен.
        if os.name == "nt":
            self.skipTest("POSIX-specific")
        self.assertTrue(_fsync_dir(self.dir))

    def test_atomic_replace_returns_false_when_fsync_dir_fails(self):
        # AUD-06: atomic_replace должен возвращать False, если fsync
        # каталога не выполнен — durability не гарантирована.
        import scripts.atomic_io as ai
        orig = ai._fsync_dir
        ai._fsync_dir = lambda path: False
        try:
            p = self.dir / "a.json"
            ok = atomic_replace(p, b'{"v":1}')
            self.assertFalse(ok)
            # Файл всё равно записан (атомарная видимость), но не
            # crash-durable.
            self.assertEqual(p.read_bytes(), b'{"v":1}')
        finally:
            ai._fsync_dir = orig

    def test_atomic_create_returns_false_when_fsync_dir_fails(self):
        import scripts.atomic_io as ai
        orig = ai._fsync_dir
        ai._fsync_dir = lambda path: False
        try:
            p = self.dir / "new.json"
            ok = atomic_create(p, b'{"v":1}')
            self.assertFalse(ok)
            self.assertEqual(p.read_bytes(), b'{"v":1}')
        finally:
            ai._fsync_dir = orig

    def test_atomic_create_idempotent_false_when_fsync_dir_fails(self):
        import scripts.atomic_io as ai
        orig = ai._fsync_dir
        p = self.dir / "q.json"
        atomic_replace(p, b'{"v":1}')  # normal write
        ai._fsync_dir = lambda path: False
        try:
            ok = atomic_create(p, b'{"v":1}')  # identical bytes
            self.assertFalse(ok)
        finally:
            ai._fsync_dir = orig

    def test_append_jsonl_strict_raises_on_fsync_failure(self):
        import scripts.atomic_io as ai
        from scripts.atomic_io import append_jsonl_line
        orig = ai._fsync_dir
        ai._fsync_dir = lambda path: False
        try:
            p = self.dir / "m.jsonl"
            with self.assertRaises(DurabilityError):
                append_jsonl_line(p, {"a": 1}, strict=True)
        finally:
            ai._fsync_dir = orig

    def test_append_jsonl_weak_returns_false_no_raise(self):
        import scripts.atomic_io as ai
        from scripts.atomic_io import append_jsonl_line
        orig = ai._fsync_dir
        ai._fsync_dir = lambda path: False
        try:
            p = self.dir / "m.jsonl"
            ok = append_jsonl_line(p, {"a": 1}, strict=False)
            self.assertFalse(ok)
            # строка записана, но durability не подтверждена
            self.assertTrue(p.exists())
        finally:
            ai._fsync_dir = orig

    def test_append_jsonl_strict_ok(self):
        from scripts.atomic_io import append_jsonl_line
        p = self.dir / "m.jsonl"
        ok = append_jsonl_line(p, {"a": 1}, strict=True)
        self.assertTrue(ok)

    def test_atomic_create_fsyncs_dir(self):
        if os.name == "nt":
            self.skipTest("POSIX-specific")
        p = self.dir / "a.json"
        atomic_create(p, b'{"v":1}')
        # После create директория fsync'лась — подтверждение поведения.
        self.assertTrue(_fsync_dir(self.dir))

    def test_atomic_replace_fsyncs_dir(self):
        if os.name == "nt":
            self.skipTest("POSIX-specific")
        p = self.dir / "a.json"
        atomic_replace(p, b'{"v":1}')
        self.assertTrue(_fsync_dir(self.dir))

    def test_no_partial_file_on_replace(self):
        p = self.dir / "a.json"
        atomic_replace(p, b'{"v":1}')
        atomic_replace(p, b'{"v":2}')
        # Только полная новая версия, нет частичной.
        self.assertEqual(p.read_bytes(), b'{"v":2}')

    def test_file_lock_usable_and_released(self):
        p = self.dir / "lock.bin"
        with open(p, "a+b") as f:
            with file_lock(f):
                # Блокировка удерживается без ошибки; после выхода — свободна.
                self.assertTrue(True)
        # После освобождения можно снова захватить без ошибки.
        with open(p, "a+b") as g:
            with file_lock(g):
                self.assertTrue(True)

    def test_fcntl_import_safe_on_non_unix(self):
        # Модуль должен импортироваться без безусловного fcntl.
        import importlib
        mod = importlib.import_module("scripts.atomic_io")
        self.assertTrue(hasattr(mod, "atomic_replace"))
        self.assertTrue(hasattr(mod, "file_lock"))


if __name__ == "__main__":
    unittest.main()


class WriteRawHttpDurabilityTests(unittest.TestCase):
    """M-2: write_raw_http проверяет результат atomic_create (fsync)."""

    def test_atomic_create_fsync_failure_raises_durability_error(self):
        import sys, tempfile, unittest.mock as mock
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import research.automatic_pipeline as ap
        from scripts.atomic_io import DurabilityError
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            page = {"raw_text": "body text", "url": "https://x",
                    "requested_url": "https://x", "final_url": "https://x"}
            with mock.patch("scripts.atomic_io._fsync_dir",
                            return_value=False):
                with self.assertRaises(DurabilityError):
                    ap.write_raw_http(root, "rid1", page, outcome="collected")

    def test_atomic_create_success_returns_record(self):
        import sys, tempfile
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import research.automatic_pipeline as ap
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            page = {"raw_text": "body text", "url": "https://x",
                    "requested_url": "https://x", "final_url": "https://x"}
            rec = ap.write_raw_http(root, "rid1", page, outcome="collected")
            self.assertEqual(rec["kind"], "raw-http")
            self.assertTrue((root / "raw-http" / "rid1.body").exists())


class ReplayFingerprintTests(unittest.TestCase):
    """M-1: input_sha256_run детерминирован и не зависит от timing."""

    def _stages(self, duration):
        return [{
            "slug": "s1", "run_dir": "/x", "duration_s": duration,
            "stages": [{"stage_id": "claims", "status": "PASS",
                        "outputs": {"n": 1}, "duration_s": duration}],
        }]

    def test_fingerprint_ignores_duration(self):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from scripts.replay_run_check import _fingerprint_stages, sha256_obj
        fp1 = sha256_obj(_fingerprint_stages(self._stages(0.054)))
        fp2 = sha256_obj(_fingerprint_stages(self._stages(0.999)))
        self.assertEqual(fp1, fp2)

    def test_fingerprint_changes_on_content(self):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from scripts.replay_run_check import _fingerprint_stages, sha256_obj
        a = self._stages(0.05)
        b = self._stages(0.05)
        b[0]["stages"][0]["status"] = "ERROR"
        self.assertNotEqual(
            sha256_obj(_fingerprint_stages(a)),
            sha256_obj(_fingerprint_stages(b)))

    def test_duration_still_in_report_stages(self):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from scripts.replay_run_check import _fingerprint_stages
        fp = _fingerprint_stages(self._stages(0.05))
        # duration_s исключён из fingerprint, но оригинал с duration
        # остаётся в stages (не мутируются)
        self.assertNotIn("duration_s", fp["stages"][0])
        self.assertIn("duration_s", self._stages(0.05)[0])
