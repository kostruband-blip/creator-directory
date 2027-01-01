"""Код сбоя Semantic Verifier (semantic-verifier-error.json). Сеть не используется:
generate_content и trusted_claim_ids подменяются. Проверяются production-функции."""
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from research import semantic_verifier as sv

ERROR_FILE = "semantic-verifier-error.json"


def _bundle():
    return {
        "sources": [{"id": "s1", "url": "https://example.com"}],
        "claims": [
            {"id": "c1", "category": "pricing", "statement": "Цена есть", "evidenceIds": ["e1"]},
            {"id": "c2", "category": "capability", "statement": "Функция есть", "evidenceIds": ["e1"]},
        ],
        "evidence": [{"id": "e1", "sourceId": "s1", "excerpt": "The price is $39.95 per month"}],
    }


def _make_run(root: Path, name: str = "r1", with_bundle: bool = True) -> Path:
    run = root / name
    run.mkdir(parents=True)
    if with_bundle:
        (run / "evidence-store-bundle.json").write_text(json.dumps(_bundle(), ensure_ascii=False), encoding="utf-8")
    return run


class ErrorCodeForTests(unittest.TestCase):
    def test_exact_types_map_to_their_names(self):
        self.assertEqual(sv.error_code_for(TimeoutError("x")), "TimeoutError")
        self.assertEqual(sv.error_code_for(OSError("x")), "OSError")
        self.assertEqual(sv.error_code_for(ValueError("x")), "ValueError")
        self.assertEqual(sv.error_code_for(RuntimeError("x")), "RuntimeError")
        self.assertEqual(sv.error_code_for(KeyError("x")), "KeyError")
        self.assertEqual(sv.error_code_for(json.JSONDecodeError("m", "", 0)), "JSONDecodeError")

    def test_subclasses_are_not_collapsed_into_base_types(self):
        # TimeoutError — подкласс OSError; JSONDecodeError — подкласс ValueError.
        self.assertNotEqual(sv.error_code_for(TimeoutError("x")), "OSError")
        self.assertNotEqual(sv.error_code_for(json.JSONDecodeError("m", "", 0)), "ValueError")
        self.assertEqual(sv.error_code_for(ValueError("x")), "ValueError")

    def test_unknown_user_exception_gives_unknown_without_message(self):
        class SecretError(RuntimeError):
            pass

        self.assertEqual(sv.error_code_for(SecretError("sk-secret-123")), "unknown")
        self.assertEqual(sv.error_code_for(urllib.error.URLError("sk-secret-456")), "unknown")
        self.assertEqual(sv.error_code_for(ConnectionError("x")), "unknown")

    def test_safe_codes_closed_list(self):
        self.assertEqual(
            set(sv.SAFE_ERROR_CODES),
            {"TimeoutError", "OSError", "ValueError", "RuntimeError", "KeyError", "JSONDecodeError", "unknown"},
        )


class WriteCodeTests(unittest.TestCase):
    def test_write_is_atomic_and_contains_only_code(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            sv._write_error_code(run, "TimeoutError")
            self.assertEqual(json.loads((run / ERROR_FILE).read_text(encoding="utf-8")), {"code": "TimeoutError"})
            # Временных файлов mkstemp-префикса не остаётся.
            self.assertEqual(sorted(p.name for p in run.iterdir()), [ERROR_FILE])

    def test_unlisted_code_is_written_as_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            sv._write_error_code(run, "../etc/passwd")
            self.assertEqual(json.loads((run / ERROR_FILE).read_text(encoding="utf-8")), {"code": "unknown"})


class VerifyRunDirErrorTests(unittest.TestCase):
    def test_all_chunks_failing_writes_first_code_and_no_message(self):
        with tempfile.TemporaryDirectory() as td:
            run = _make_run(Path(td))
            with mock.patch("research.source_materials.trusted_claim_ids", return_value=({"c1", "c2"}, [])), \
                 mock.patch("research.semantic_verifier.generate_content",
                            side_effect=TimeoutError("sk-leak-detail-999")):
                sv.verify_run_dir(run)  # не падает: сбой чанка не роняет прогон
            raw = (run / ERROR_FILE).read_text(encoding="utf-8")
            self.assertEqual(json.loads(raw), {"code": "TimeoutError"})
            self.assertNotIn("sk-leak-detail-999", raw)
            self.assertNotIn("Traceback", raw)
            self.assertFalse(any(p.name.startswith(ERROR_FILE + ".") for p in run.iterdir()))

    def test_retry_exception_code_is_used_when_chunk_succeeds_without_verdicts(self):
        with tempfile.TemporaryDirectory() as td:
            run = _make_run(Path(td))
            # Чанк отвечает без вердиктов, дозапрос падает с OSError.
            responses = [{"text": '{"results": []}', "model": "m"}, OSError("sk-secret-retry")]

            def fake(*args, **kwargs):
                item = responses.pop(0)
                if isinstance(item, BaseException):
                    raise item
                return item

            with mock.patch("research.source_materials.trusted_claim_ids", return_value=({"c1", "c2"}, [])), \
                 mock.patch("research.semantic_verifier.generate_content", side_effect=fake):
                sv.verify_run_dir(run)
            self.assertEqual(json.loads((run / ERROR_FILE).read_text(encoding="utf-8")), {"code": "OSError"})

    def test_success_with_verdict_removes_stale_error_file(self):
        with tempfile.TemporaryDirectory() as td:
            run = _make_run(Path(td))
            (run / ERROR_FILE).write_text(json.dumps({"code": "OSError"}), encoding="utf-8")
            ok = {"results": [
                {"id": "c1", "verdict": "entailed", "reason": "ok"},
                {"id": "c2", "verdict": "entailed", "reason": "ok"},
            ]}
            with mock.patch("research.source_materials.trusted_claim_ids", return_value=({"c1", "c2"}, [])), \
                 mock.patch("research.semantic_verifier.generate_content",
                            return_value={"text": json.dumps(ok), "model": "m"}):
                sv.verify_run_dir(run)
            self.assertFalse((run / ERROR_FILE).exists())


class MainErrorTests(unittest.TestCase):
    def _run_main(self, root: Path, run_id: str, exc: BaseException):
        argv = ["semantic_verifier", "slug1", "--run", run_id]
        env = {"MC_DATA": str(root)}
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "argv", argv), \
             mock.patch("research.source_materials.trusted_claim_ids", side_effect=exc):
            with self.assertRaises(type(exc)):
                sv.main()

    def test_main_level_known_exception_writes_exact_code(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run = _make_run(root / "research" / "slug1" / "gemini-runs", "r1")
            self._run_main(root, "r1", TimeoutError("sk-main-secret"))
            raw = (run / ERROR_FILE).read_text(encoding="utf-8")
            self.assertEqual(json.loads(raw), {"code": "TimeoutError"})
            self.assertNotIn("sk-main-secret", raw)

    def test_main_level_custom_exception_writes_unknown(self):
        class Boom(RuntimeError):
            pass

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run = _make_run(root / "research" / "slug1" / "gemini-runs", "r1")
            self._run_main(root, "r1", Boom("sk-key-777"))
            raw = (run / ERROR_FILE).read_text(encoding="utf-8")
            self.assertEqual(json.loads(raw), {"code": "unknown"})
            self.assertNotIn("sk-key-777", raw)

    def test_stale_file_is_replaced_by_new_failure_code(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run = _make_run(root / "research" / "slug1" / "gemini-runs", "r1")
            (run / ERROR_FILE).write_text(json.dumps({"code": "OSError"}), encoding="utf-8")
            self._run_main(root, "r1", KeyError("k"))
            self.assertEqual(json.loads((run / ERROR_FILE).read_text(encoding="utf-8")), {"code": "KeyError"})


class RunSelectionTests(unittest.TestCase):
    def test_latest_skips_newer_dir_without_bundle(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _make_run(root, "r1")
            _make_run(root, "r3", with_bundle=False)
            self.assertEqual(sv.latest_run_dir(root).name, "r1")

    def test_latest_is_last_by_name_and_none_when_absent(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _make_run(root, "r1")
            _make_run(root, "r2")
            self.assertEqual(sv.latest_run_dir(root).name, "r2")
            self.assertIsNone(sv.latest_run_dir(root / "missing"))

    def test_cli_parsing_and_run_id_validation(self):
        self.assertEqual(sv._parse_cli(["--reverify", "a", "--run", "r1"]), (True, "r1", ["a"]))
        self.assertEqual(sv._parse_cli([])[2], ["rev", "shotcut", "veed-io"])
        for bad in (["a", "--run"], ["a", "--run", "../x"], ["a", "--run", ".."]):
            with self.assertRaises(SystemExit):
                sv._parse_cli(bad)


if __name__ == "__main__":
    unittest.main()
