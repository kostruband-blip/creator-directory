"""Модуль scripts/approved_dataset.py: канонический slug и чтение auto-approved-dataset.json."""
import json
import tempfile
import unittest
from pathlib import Path

from scripts import approved_dataset as ad
from scripts.pipeline_guards import normalize_slug


class CanonSlugTests(unittest.TestCase):
    def test_whitespace_and_case_variants_collapse_to_one_key(self):
        for raw in (" StarFall ", "STARFALL", "starfall", "\tstarfall\n"):
            with self.subTest(raw=raw):
                self.assertEqual(ad.canon_slug(raw), "starfall")

    def test_uses_the_shared_normalize_slug(self):
        for raw in ("Gus On The Go", "yousician!", "  --khan__kids--  "):
            with self.subTest(raw=raw):
                self.assertEqual(ad.canon_slug(raw), normalize_slug(raw))

    def test_empty_and_non_string_values_are_dropped(self):
        for raw in (None, "", "   ", 0, 123, True, ["starfall"], {"slug": "x"}, b"starfall"):
            with self.subTest(raw=raw):
                self.assertEqual(ad.canon_slug(raw), "")


class LoadApprovedSlugsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "auto-approved-dataset.json"

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, payload):
        self.path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")

    def test_missing_file_keeps_previous_behaviour_empty_set(self):
        self.assertEqual(ad.load_approved_slugs(self.path), frozenset())

    def test_broken_json_is_an_explicit_error_not_empty_set(self):
        self._write("{not json")
        with self.assertRaises(ad.ApprovedDatasetError):
            ad.load_approved_slugs(self.path)

    def test_top_level_list_is_rejected(self):
        self._write([{"slug": "starfall"}])
        with self.assertRaises(ad.ApprovedDatasetError):
            ad.load_approved_slugs(self.path)

    def test_top_level_object_without_items_list_is_rejected(self):
        for payload in ({"approvedCount": 1}, {"items": {"slug": "starfall"}}, {"items": None}):
            with self.subTest(payload=payload):
                self._write(payload)
                with self.assertRaises(ad.ApprovedDatasetError):
                    ad.load_approved_slugs(self.path)

    def test_valid_items_are_canonicalised(self):
        self._write({"items": [{"slug": " StarFall "}, {"slug": "YOUSICIAN"}], "quarantined": []})
        self.assertEqual(ad.load_approved_slugs(self.path), frozenset({"starfall", "yousician"}))

    def test_records_without_valid_slug_are_skipped_without_fake_key(self):
        self._write({"items": [
            {"slug": None}, {"slug": ""}, {"slug": "   "}, {"slug": 42}, {"name": "No slug"},
            "starfall", None, ["x"],
            {"slug": "gus-on-the-go"},
        ]})
        self.assertEqual(ad.load_approved_slugs(self.path), frozenset({"gus-on-the-go"}))

    def test_source_records_are_not_rewritten(self):
        payload = {"items": [{"slug": " StarFall ", "name": "Star Fall"}]}
        self._write(payload)
        ad.load_approved_slugs(self.path)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), payload)


class StrictUpdateFlagTests(unittest.TestCase):
    def test_exact_update_is_accepted(self):
        self.assertTrue(ad.is_strict_update({"operation": "update"}))

    def test_any_other_value_is_rejected(self):
        for op in ("UPDATE", " update ", "Update", True, 1, ["update"], None, ""):
            with self.subTest(op=op):
                self.assertFalse(ad.is_strict_update({"operation": op}))

    def test_missing_operation_is_rejected(self):
        self.assertFalse(ad.is_strict_update({"slug": "starfall"}))
        self.assertFalse(ad.is_strict_update("update"))


if __name__ == "__main__":
    unittest.main()
