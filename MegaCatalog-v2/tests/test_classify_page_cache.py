"""Межпроцессный кэш classify_page() в каталоге запуска (run_dir)."""
import hashlib
import json
import os
import pathlib
import re
import tempfile
import unittest
from unittest import mock

from research import content_validator as cv
from research.automatic_pipeline import TextExtractor
from research.source_materials import load_run_materials

RUN = "20261228-120000-000001"
URL = "https://example.test/page"
BODY = (
    "<html><body><p>"
    + " ".join(["Verified source text for the card describes the product features in detail."] * 12)
    + "</p></body></html>"
).encode("utf-8")


def _page(text="Some usable text for the classifier to check " * 10, extra=None):
    page = {"url": URL, "requested_url": URL, "final_url": URL, "text": text,
            "html": "<html></html>", "raw_text": text, "target_http_status": 200,
            "proxy_http_status": None, "via": "direct"}
    page.update(extra or {})
    return page


def _stub(result=None):
    calls = []

    def classify(page):
        calls.append(page)
        return dict(result or {"content_status": "valid_content", "target_http_status": 200,
                               "proxy_http_status": None, "usable": True, "reason": "ok"})
    return classify, calls


class ClassifyCacheUnitTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.run = pathlib.Path(self._tmp.name) / "run"
        self.run.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def test_same_argument_reuses_result_with_reordered_keys(self):
        classify, calls = _stub()
        first = cv.classify_page_cached(_page(), self.run, params={"a": 1, "b": 2}, classify=classify)
        reordered = dict(reversed(list(_page().items())))
        second = cv.classify_page_cached(reordered, self.run, params={"b": 2, "a": 1}, classify=classify)
        self.assertEqual(len(calls), 1)
        self.assertEqual(first, second)

    def test_one_byte_change_reclassifies(self):
        classify, calls = _stub()
        cv.classify_page_cached(_page(), self.run, classify=classify)
        cv.classify_page_cached(_page(text="Some usable text for the classifier to check " * 10 + "x"),
                                self.run, classify=classify)
        self.assertEqual(len(calls), 2)

    def test_changed_parameter_reclassifies(self):
        classify, calls = _stub()
        cv.classify_page_cached(_page(), self.run, params={"limit": 1}, classify=classify)
        cv.classify_page_cached(_page(), self.run, params={"limit": 2}, classify=classify)
        self.assertEqual(len(calls), 2)

    def test_classifier_version_change_reclassifies(self):
        classify, calls = _stub()
        cv.classify_page_cached(_page(), self.run, classify=classify)
        with mock.patch.object(cv, "CLASSIFIER_VERSION", "classify_page-v999"):
            cv.classify_page_cached(_page(), self.run, classify=classify)
        self.assertEqual(len(calls), 2)

    def test_corrupted_cache_file_reclassifies(self):
        classify, calls = _stub()
        cv.classify_page_cached(_page(), self.run, classify=classify)
        for path in (self.run / cv.CACHE_DIR_NAME).glob("*.json"):
            path.write_text("{ truncated", encoding="utf-8")
        result = cv.classify_page_cached(_page(), self.run, classify=classify)
        self.assertEqual(len(calls), 2)
        self.assertTrue(result["usable"])

    def test_incomplete_structure_is_a_miss(self):
        classify, calls = _stub()
        cv.classify_page_cached(_page(), self.run, classify=classify)
        for path in (self.run / cv.CACHE_DIR_NAME).glob("*.json"):
            entry = json.loads(path.read_text(encoding="utf-8"))
            del entry["result"]["usable"]
            path.write_text(json.dumps(entry), encoding="utf-8")
        cv.classify_page_cached(_page(), self.run, classify=classify)
        self.assertEqual(len(calls), 2)

    def test_incompatible_format_version_is_a_miss(self):
        classify, calls = _stub()
        cv.classify_page_cached(_page(), self.run, classify=classify)
        for path in (self.run / cv.CACHE_DIR_NAME).glob("*.json"):
            entry = json.loads(path.read_text(encoding="utf-8"))
            entry["format"] = 999
            path.write_text(json.dumps(entry), encoding="utf-8")
        cv.classify_page_cached(_page(), self.run, classify=classify)
        self.assertEqual(len(calls), 2)

    def test_write_error_does_not_break_result(self):
        classify, calls = _stub()
        with mock.patch.object(cv.os, "replace", side_effect=OSError("disk full")):
            result = cv.classify_page_cached(_page(), self.run, classify=classify)
        self.assertEqual(result["content_status"], "valid_content")
        self.assertEqual(len(calls), 1)

    def test_unreadable_cache_path_does_not_break_result(self):
        classify, calls = _stub()
        key = cv._classify_cache_key(_page(), None)
        # Путь кэша занят каталогом: чтение даёт OSError, это промах, а не сбой.
        (self.run / cv.CACHE_DIR_NAME / f"{key}.json").mkdir(parents=True)
        result = cv.classify_page_cached(_page(), self.run, classify=classify)
        self.assertEqual(len(calls), 1)
        self.assertTrue(result["usable"])

    def test_classifier_exception_is_not_swallowed(self):
        def boom(page):
            raise RuntimeError("classifier bug")
        with self.assertRaisesRegex(RuntimeError, "classifier bug"):
            cv.classify_page_cached(_page(), self.run, classify=boom)


class LoadRunMaterialsCacheTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self._tmp.name) / "data"
        self.run = self.data / "research" / "s1" / "gemini-runs" / RUN
        self.run.mkdir(parents=True)
        self._old = os.environ.get("MC_DATA")
        os.environ["MC_DATA"] = str(self.data)
        parser = TextExtractor()
        parser.feed(BODY.decode("utf-8"))
        expected = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()[:12000]
        (self.run / "source-materials.json").write_text(json.dumps([
            {"material_id": "m1", "request_id": "req-1", "requested_url": URL, "raw_http": {}, "text": expected}]),
            encoding="utf-8")
        (self.run / "rejected-source-materials.json").write_text("[]", encoding="utf-8")
        day = self.data / "raw-http" / "2026-12-28"
        (day / "bodies").mkdir(parents=True)
        (day / "bodies" / "b1.body").write_bytes(BODY)
        record = {"run_id": RUN, "request_id": "req-1", "attempt_id": "att-1", "requested_url": URL,
                  "final_url": URL, "target_http_status": 200, "proxy_http_status": 200, "via": "direct",
                  "headers": {}, "outcome": "valid_content", "body_representation": "response_bytes",
                  "body_file": "bodies/b1.body", "sha256": hashlib.sha256(BODY).hexdigest(),
                  "bytes": len(BODY), "content_type": "text/html", "charset": "utf-8", "usable": True}
        (day / "index.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")

    def tearDown(self):
        if self._old is None:
            os.environ.pop("MC_DATA", None)
        else:
            os.environ["MC_DATA"] = self._old
        self._tmp.cleanup()

    def test_two_independent_loads_in_same_run_dir_reuse_classification(self):
        real = cv.classify_page
        with mock.patch.object(cv, "classify_page", side_effect=real) as spy:
            valid1, rejected1 = load_run_materials(self.run)
            count_after_first = spy.call_count
            valid2, rejected2 = load_run_materials(self.run)
        self.assertEqual(len(valid1), 1, rejected1)
        self.assertEqual(len(valid2), 1, rejected2)
        self.assertGreaterEqual(count_after_first, 1)
        self.assertEqual(spy.call_count, count_after_first)
        self.assertEqual(valid1[0]["content_status"], valid2[0]["content_status"])
        self.assertEqual(valid1[0]["usable"], valid2[0]["usable"])


if __name__ == "__main__":
    unittest.main()
