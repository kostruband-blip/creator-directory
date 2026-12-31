"""[0.1.20] Инструкция секции limit: возраст/устройство/ОС/недостающие части
засчитываются только при дословной цитате, связывающей их с возможностью пользоваться.

Проверяем и встроенные passes, и переопределения активных профилей (profiles/*.json),
которые заменяют pass_specs.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.gemini_pipeline import LIMIT_SCOPE_RULE, _ask_pass_prompt  # noqa: E402


class LimitScopeRuleTests(unittest.TestCase):
    def test_limit_prompt_contains_scope_rule(self):
        prompt = _ask_pass_prompt("limit", "any numeric limits", "Demo", [])
        self.assertIn(LIMIT_SCOPE_RULE, prompt)
        self.assertIn("ONLY when the verbatim quote directly links it", prompt)

    def test_other_categories_do_not_get_limit_rule(self):
        for cat in ("pricing", "capability", "caveat", "alternative"):
            with self.subTest(cat=cat):
                self.assertNotIn(LIMIT_SCOPE_RULE, _ask_pass_prompt(cat, "focus", "Demo", []))

    def test_active_profile_limit_passes_get_rule(self):
        # Профили переопределяют pass_specs: их limit-строки обязаны получить правило.
        found = 0
        for path in sorted((ROOT / "profiles").glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            for row in data.get("passes", []):
                if row[0] != "limit":
                    continue
                found += 1
                with self.subTest(profile=path.name):
                    self.assertIn(LIMIT_SCOPE_RULE, _ask_pass_prompt(row[0], row[2], "Demo", []))
        self.assertGreaterEqual(found, 3)

    def test_kids_products_inline_limit_pass_gets_rule(self):
        # saas/kids-products задают limit в многострочном формате; проверяем, что он
        # тоже есть в data и получает правило при вызове промпта.
        data = json.loads((ROOT / "profiles" / "kids-products.json").read_text(encoding="utf-8-sig"))
        limit_rows = [r for r in data["passes"] if r[0] == "limit"]
        self.assertEqual(len(limit_rows), 1)
        self.assertIn(LIMIT_SCOPE_RULE, _ask_pass_prompt("limit", limit_rows[0][2], "Demo", []))


if __name__ == "__main__":
    unittest.main()
