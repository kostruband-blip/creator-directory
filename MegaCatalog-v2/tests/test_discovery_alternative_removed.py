"""Категория alternative удалена из активного discovery (research/sitemap_discovery.py).

Без сети: Discovery создаётся с фиктивным fetch, пути добавляются только через apply_profile_path_fallback.
"""
import json
import tempfile
import unittest
from pathlib import Path

from research.sitemap_discovery import CATEGORIES, TYPE_CATEGORIES, Discovery, settings

REPO = Path(__file__).resolve().parents[1]
KIDS_PROFILE = json.loads((REPO / "profiles" / "kids-products.json").read_text(encoding="utf-8-sig"))
INFO_CATEGORIES = {"capability", "pricing", "limit", "audience", "caveat"}


class AlternativeCategoryRemovedTests(unittest.TestCase):
    def test_categories_have_no_alternative(self):
        self.assertEqual(set(CATEGORIES), INFO_CATEGORIES)
        self.assertNotIn("alternative", CATEGORIES)

    def test_type_categories_only_map_to_active_categories(self):
        for kind, cats in TYPE_CATEGORIES.items():
            self.assertTrue(set(cats) <= INFO_CATEGORIES, (kind, cats))
        self.assertEqual(TYPE_CATEGORIES["alternatives"], [])
        self.assertEqual(TYPE_CATEGORIES["comparison"], [])

    def test_old_category_priority_key_is_ignored(self):
        cfg = settings({"discovery": {"category_priorities": {"alternative": 5, "capability": 3}}})
        self.assertEqual(set(cfg["category_priorities"]), INFO_CATEGORIES)
        self.assertEqual(cfg["category_priorities"]["capability"], 3)


class ProfilePathFallbackTests(unittest.TestCase):
    def _discovery(self, profile):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Discovery(Path(tmp.name), "run-alt", "https://example.org/", profile, fetch=lambda *a, **k: {})
        self.addCleanup(d.finish, "done")
        # pricing и limit уже покрыты через sitemap; остальные информационные категории не покрыты.
        d.add("https://example.org/pricing", "robots_sitemap",
              "https://example.org/robots.txt", "https://example.org/sitemap.xml")
        return d

    def test_legacy_profile_with_alternative_does_not_raise(self):
        legacy = {**KIDS_PROFILE,
                  "profile_paths_fallback": {"alternative": ["/alternatives"]},
                  "category_priorities": {"alternative": 5}}
        d = self._discovery(legacy)
        diag = d.apply_profile_path_fallback(["/alternatives", "/about"], "https://example.org/")
        self.assertNotIn("alternative", diag["uncovered_categories"])

    def test_collections_and_categories_are_not_restored(self):
        d = self._discovery(KIDS_PROFILE)
        diag = d.apply_profile_path_fallback(KIDS_PROFILE["url_suffixes"], "https://example.org/")
        added = [x["url"] for x in diag["added_urls"]]
        self.assertFalse(any(u.endswith("/collections") for u in added))
        self.assertFalse(any(u.endswith("/categories") for u in added))
        # Пути записаны в диагностику как есть (суффиксы профиля), а не добавлены в registry.
        self.assertIn("/collections", diag["skipped_unclassified_suffixes"])
        self.assertIn("/categories", diag["skipped_unclassified_suffixes"])

    def test_targets_of_other_categories_are_preserved(self):
        d = self._discovery(KIDS_PROFILE)
        diag = d.apply_profile_path_fallback(["/about", "/faq", "/collections", "/categories"],
                                             "https://example.org/")
        by_url = {x["url"]: x for x in diag["added_urls"]}
        about = by_url["https://example.org/about"]
        self.assertIn("capability", about["targets"])
        self.assertIn("audience", about["targets"])
        for entry in diag["added_urls"]:
            self.assertTrue(set(entry["targets"]) <= {"capability", "audience", "caveat"}, entry)
            self.assertNotIn("alternative", entry["targets"])
        self.assertNotIn("pricing", [c for e in diag["added_urls"] for c in e["targets"]])

    def test_alternatives_and_comparison_paths_get_no_category(self):
        d = self._discovery(KIDS_PROFILE)
        diag = d.apply_profile_path_fallback(["/alternatives", "/comparison"], "https://example.org/")
        self.assertEqual(diag["added_urls"], [])
        self.assertEqual(sorted(diag["skipped_unclassified_suffixes"]), ["/alternatives", "/comparison"])


if __name__ == "__main__":
    unittest.main()
