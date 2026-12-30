"""_fix_lead: исправление начала строки без порчи слов внутри текста."""
import ast
import re
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build-full-cards.py"


def _load_fix_lead():
    # build-full-cards.py выполняет сборку на уровне модуля, поэтому берём только функцию.
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_fix_lead"]
    assert len(nodes) == 1, "_fix_lead must be defined exactly once"
    module = ast.Module(body=nodes, type_ignores=[])
    namespace = {"re": re}
    exec(compile(module, str(SCRIPT), "exec"), namespace)
    return namespace["_fix_lead"]


class FixLeadTests(unittest.TestCase):
    def setUp(self):
        self.fix = _load_fix_lead()

    def test_inner_words_are_untouched(self):
        self.assertEqual(self.fix("Кому подойдёт набор"), "Кому подойдёт набор")
        self.assertEqual(self.fix("Нравятся такие штуки"), "Нравятся такие штуки")

    def test_broken_leading_word_is_fixed(self):
        self.assertEqual(self.fix("одойдёт семье"), "Подойдёт семье")
        self.assertEqual(self.fix("акие игры нравятся"), "Какие игры нравятся")

    def test_empty_and_none(self):
        self.assertEqual(self.fix(None), "")
        self.assertEqual(self.fix(""), "")


if __name__ == "__main__":
    unittest.main()
