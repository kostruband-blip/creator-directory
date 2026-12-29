"""Нормализация корня-списка ответа секции (прогон check-14: pricing/limit/caveat).

Модель вернула JSON-список claims вместо объекта {"claims": [...]}. Теперь
список из объектов оборачивается в {"claims": [...]} до структурной проверки.
Элементы не меняются и проходят штатные проверки полей и exact-quote.
Всё остальное (скаляры, смешанные списки, списки не-объектов) — без изменений.

Тесты чисто парсерные: сеть и Gemini не используются.
"""

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import research.gemini_pipeline as gp  # noqa: E402
from scripts.pipeline_guards import parse_json_diagnosed_strict  # noqa: E402

CLAIM = {
    "category": "pricing",
    "statement": "Тариф стоит 29 долларов в месяц.",
    "source_url": "https://www.bark.us:443/",
    "quote": "The starter plan costs $29 per month.",
}
MARKER = "root_list_wrapped_as_claims"


class ListRootNormalizationTest(unittest.TestCase):

    def test_list_of_objects_is_wrapped_into_claims(self):
        import json
        diag = gp._parse_json_diagnosed_local(json.dumps([CLAIM]))
        self.assertIsNone(diag["error"])
        self.assertEqual(diag["data"], {"claims": [CLAIM]})
        self.assertEqual(diag["structure_errors"], [])
        self.assertIn(MARKER, diag["mutations"])
        # Штатный сбор claims видит тот же элемент без изменений.
        self.assertEqual(gp._mc_flatten_claims(diag["data"]), [CLAIM])

    def test_empty_list_becomes_empty_claims_without_structure_error(self):
        diag = gp._parse_json_diagnosed_local("[]")
        self.assertEqual(diag["data"], {"claims": []})
        self.assertEqual(diag["structure_errors"], [])
        self.assertEqual(gp._mc_flatten_claims(diag["data"]), [])

    def test_elements_are_not_modified(self):
        import json
        original = [copy.deepcopy(CLAIM), {"statement": "x", "extra": 1}]
        diag = gp._parse_json_diagnosed_local(json.dumps(original))
        self.assertEqual(diag["data"]["claims"], original)

    def test_wrapped_element_missing_quote_is_still_a_structure_error(self):
        import json
        bad = {k: v for k, v in CLAIM.items() if k != "quote"}
        diag = gp._parse_json_diagnosed_local(json.dumps([bad]))
        self.assertEqual(diag["data"], {"claims": [bad]})
        reasons = [e["reason"] for e in diag["structure_errors"]]
        self.assertIn("missing_required_field", reasons)

    def test_list_of_non_objects_keeps_root_not_object(self):
        import json
        diag = gp._parse_json_diagnosed_local(json.dumps([1, 2]))
        self.assertEqual(diag["data"], [1, 2])
        self.assertNotIn(MARKER, diag["mutations"])
        self.assertEqual([e["reason"] for e in diag["structure_errors"]], ["root_not_object"])

    def test_mixed_list_keeps_root_not_object_and_no_partial_extraction(self):
        import json
        diag = gp._parse_json_diagnosed_local(json.dumps([CLAIM, 1]))
        self.assertEqual(diag["data"], [CLAIM, 1])
        self.assertNotIn(MARKER, diag["mutations"])
        self.assertEqual([e["reason"] for e in diag["structure_errors"]], ["root_not_object"])

    def test_scalars_keep_previous_behaviour(self):
        # Скаляры раньше проходили структурную проверку без ошибки (data не list/dict).
        # Поведение сохраняется: не обёрнуты, структурных ошибок столько же, сколько раньше.
        import json
        for text in ['"text"', "123", "true", "null"]:
            with self.subTest(text=text):
                diag = gp._parse_json_diagnosed_local(text)
                legacy = parse_json_diagnosed_strict(text)
                self.assertEqual(diag["data"], json.loads(text))
                self.assertNotIn(MARKER, diag["mutations"])
                self.assertEqual(diag["structure_errors"], legacy["structure_errors"])

    def test_object_root_is_unchanged(self):
        import json
        text = json.dumps({"claims": [CLAIM]})
        diag = gp._parse_json_diagnosed_local(text)
        legacy = parse_json_diagnosed_strict(text)
        self.assertEqual(diag["data"], {"claims": [CLAIM]})
        self.assertNotIn(MARKER, diag["mutations"])
        self.assertEqual(diag["structure_errors"], legacy["structure_errors"])


if __name__ == "__main__":
    unittest.main()
