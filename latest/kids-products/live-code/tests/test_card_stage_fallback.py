"""Готовые поля approved-dataset в build-full-cards: прямой fallback по полям.

Скрипт выполняет сборку на уровне модуля, поэтому берём из него только нужные
функции через AST (как в test_fix_lead.py) и выполняем их с подменёнными
(spy) классификаторами. Проверяем:
- валидные готовые price/product_type/category используются без вызова
  detect_price / classify_product_type / detect_cat;
- невалидное поле вызывает только соответствующий прямой fallback;
- kind всегда вычисляется через resolve_item_kind от итогового product_type.
"""
import ast
import pathlib
import re
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "build-full-cards.py"
_HELPERS = {"_ready_price", "_ready_product_type", "_ready_category", "_resolve_card_stage_fields"}
TABS = [{"key": "toys", "label_ru": "Игрушки", "keywords": []},
        {"key": "family", "label_ru": "Семья", "keywords": []}]
PRICE_LABELS = {"free": "Бесплатно", "freemium": "Freemium", "paid": "Платный", "unknown": "Неизвестно"}


def _load(names):
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {n.name for n in nodes} == set(names), "helpers must be defined exactly once"
    ns = {"re": re}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SCRIPT), "exec"), ns)
    return ns


class _Spies:
    def __init__(self, ptype="physical_product", price="free", cat="toys"):
        self.calls = {"detect_price": 0, "classify_product_type": 0, "detect_cat": 0, "resolve_item_kind": []}
        self.ptype, self.price, self.cat = ptype, price, cat

    def detect_price(self, raw, facts):
        self.calls["detect_price"] += 1
        return self.price

    def classify_product_type(self, raw, facts):
        self.calls["classify_product_type"] += 1
        return {"product_type": self.ptype}

    def detect_cat(self, raw):
        self.calls["detect_cat"] += 1
        return self.cat

    def resolve_item_kind(self, ptype, raw=None):
        self.calls["resolve_item_kind"].append((ptype, raw))
        return "tool" if ptype == "unknown" else ptype


class CardStageFallbackTests(unittest.TestCase):
    def setUp(self):
        self.ns = _load(_HELPERS)
        self.spies = _Spies()
        self.ns.update({
            "STOREFRONT_TABS": TABS, "PRICE_LABELS": PRICE_LABELS,
            "detect_price": self.spies.detect_price,
            "classify_product_type": self.spies.classify_product_type,
            "detect_cat": self.spies.detect_cat,
            "resolve_item_kind": self.spies.resolve_item_kind,
        })
        self.resolve = self.ns["_resolve_card_stage_fields"]

    def _raw(self, **kw):
        raw = {"slug": "x", "price": "free", "product_type": "physical_product", "category": "toys"}
        raw.update(kw)
        return raw

    def test_valid_ready_fields_skip_all_classifiers(self):
        out = self.resolve(self._raw(), [])
        self.assertEqual(out, {"product_type": "physical_product", "kind": "physical_product",
                               "price": "free", "category": "toys"})
        self.assertEqual(self.spies.calls["detect_price"], 0)
        self.assertEqual(self.spies.calls["classify_product_type"], 0)
        self.assertEqual(self.spies.calls["detect_cat"], 0)
        self.assertEqual(len(self.spies.calls["resolve_item_kind"]), 1)

    def test_invalid_price_calls_only_detect_price(self):
        for bad in ("Free", "bogus", "", None, 3):
            with self.subTest(price=bad):
                self.spies = _Spies()
                self.ns.update({"detect_price": self.spies.detect_price,
                                "classify_product_type": self.spies.classify_product_type,
                                "detect_cat": self.spies.detect_cat,
                                "resolve_item_kind": self.spies.resolve_item_kind})
                self.resolve(self._raw(price=bad), [])
                self.assertEqual(self.spies.calls["detect_price"], 1)
                self.assertEqual(self.spies.calls["classify_product_type"], 0)
                self.assertEqual(self.spies.calls["detect_cat"], 0)

    def test_invalid_product_type_calls_only_classify_product_type(self):
        for bad in ("saas", "", None, ["physical_product"]):
            with self.subTest(product_type=bad):
                self.spies = _Spies(ptype="digital_app")
                self.ns.update({"detect_price": self.spies.detect_price,
                                "classify_product_type": self.spies.classify_product_type,
                                "detect_cat": self.spies.detect_cat,
                                "resolve_item_kind": self.spies.resolve_item_kind})
                out = self.resolve(self._raw(product_type=bad), [])
                self.assertEqual(self.spies.calls["classify_product_type"], 1)
                self.assertEqual(self.spies.calls["detect_price"], 0)
                self.assertEqual(self.spies.calls["detect_cat"], 0)
                self.assertEqual(out["product_type"], "digital_app")
                self.assertEqual(out["kind"], "digital_app")

    def test_invalid_category_calls_only_detect_cat(self):
        for bad in ("Toys", " toys", "toys ", "unknown-tab", "", None, 7):
            with self.subTest(category=bad):
                self.spies = _Spies(cat="family")
                self.ns.update({"detect_price": self.spies.detect_price,
                                "classify_product_type": self.spies.classify_product_type,
                                "detect_cat": self.spies.detect_cat,
                                "resolve_item_kind": self.spies.resolve_item_kind})
                out = self.resolve(self._raw(category=bad), [])
                self.assertEqual(self.spies.calls["detect_cat"], 1)
                self.assertEqual(self.spies.calls["detect_price"], 0)
                self.assertEqual(self.spies.calls["classify_product_type"], 0)
                self.assertEqual(out["category"], "family")

    def test_category_accepted_without_tabs_only_if_normalized(self):
        self.ns["STOREFRONT_TABS"] = []
        self.assertEqual(self.ns["_ready_category"](self._raw(category="anything")), "anything")
        self.assertIsNone(self.ns["_ready_category"](self._raw(category="Anything")))

    def test_kind_always_resolved_from_final_product_type(self):
        self.resolve(self._raw(), [])
        self.assertEqual(self.spies.calls["resolve_item_kind"][-1][0], "physical_product")
        self.spies = _Spies(ptype="ai_service")
        self.ns.update({"classify_product_type": self.spies.classify_product_type,
                        "resolve_item_kind": self.spies.resolve_item_kind})
        self.resolve(self._raw(product_type="nope"), [])
        self.assertEqual(self.spies.calls["resolve_item_kind"][-1][0], "ai_service")


class DetectCatExplicitTests(unittest.TestCase):
    """Внутреннее поведение detect_cat: явная валидная категория профиля."""

    def setUp(self):
        self.ns = _load({"detect_cat"})
        self.ns.update({"STOREFRONT_TABS": TABS, "CAT_LBL": {"toys": "Игрушки", "family": "Семья"},
                        "classify_product_type": lambda raw, facts: {"product_type": "physical_product"}})

    def test_explicit_profile_category_is_returned(self):
        self.assertEqual(self.ns["detect_cat"]({"category": "toys", "slug": "x"}), "toys")

    def test_explicit_category_outside_profile_is_not_returned(self):
        out = self.ns["detect_cat"]({"category": "shorts", "slug": "x", "name": "Plain"})
        self.assertNotEqual(out, "shorts")


if __name__ == "__main__":
    unittest.main()
