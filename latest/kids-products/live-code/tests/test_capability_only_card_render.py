"""Карточка с подтверждённым capability без pricing/limit: штатный рендер без CARD_SKIPPED.

Реальный scripts/build-full-cards.py запускается подпроцессом на временных каталогах.
Перевод и research-модель подменяются заглушками (сети нет).
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

MC_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = MC_ROOT / "scripts" / "build-full-cards.py"

RUNNER = textwrap.dedent('''\
    import os, sys, types, runpy
    stub = types.ModuleType("research.gemini_dispatcher")
    stub.generate_content = lambda prompt, **kw: {"text": "[]"}
    sys.modules["research.gemini_dispatcher"] = stub
    sys.argv = [os.environ["MC_TEST_SCRIPT"]]
    runpy.run_path(os.environ["MC_TEST_SCRIPT"], run_name="__main__")
''')

LEAD = "Развивающая игра для детей от трёх лет, работает офлайн."


def _card(slug, facts):
    return {
        "slug": slug, "name": slug.title(), "category": "toys", "url": "https://example.com/",
        "editorial": {"lead": LEAD, "verdict": "Подойдёт семьям.", "pros": [], "tradeoffs": [], "faq": []},
        "facts": facts,
        "sources": [{"type": "official", "url": "https://example.com/"}],
        "runId": "r1",
    }


CAP = {"id": "c1", "category": "capability", "statement": "Работает офлайн.", "sourceType": "official"}
PRICE = {"id": "p1", "category": "pricing", "statement": "Есть бесплатный старт.", "sourceType": "pricing"}


class CapabilityOnlyCardRenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="capcard-"))
        self.data = self.tmp / "data"
        self.exports = self.tmp / "exports"
        self.data.mkdir()
        (self.exports / "site-live").mkdir(parents=True)
        (self.data / "i18n-cache.json").write_text("{}", encoding="utf-8")
        self.runner = self.tmp / "runner.py"
        self.runner.write_text(RUNNER, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _build(self, items):
        (self.exports / "auto-approved-dataset.json").write_text(
            json.dumps({"items": items}, ensure_ascii=False), encoding="utf-8")
        env = {
            **os.environ,
            "MC_ROOT": str(MC_ROOT), "MC_DATA": str(self.data), "MC_EXPORTS_DIR": str(self.exports),
            "MC_PROFILE": "kids-products", "PYTHONPATH": str(MC_ROOT), "PYTHONDONTWRITEBYTECODE": "1",
            "MC_TEST_SCRIPT": str(SCRIPT),
        }
        r = subprocess.run([sys.executable, "-u", str(self.runner)], env=env,
                           capture_output=True, text=True, timeout=240)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        return r.stdout + r.stderr

    def _html(self, slug):
        page = self.exports / "site-live" / "ru" / "items" / slug / "index.html"
        self.assertTrue(page.exists(), "card page not rendered")
        return page.read_text(encoding="utf-8")

    def test_capability_only_card_renders_with_unknown_and_no_data_labels(self):
        log = self._build([_card("only-cap", [CAP])])
        self.assertNotIn("CARD_SKIPPED", log)
        self.assertNotIn("CARD_ERROR", log)
        html = self._html("only-cap")
        self.assertIn("Неизвестно", html)          # бейдж цены без подтверждённых тарифов
        self.assertIn("Нет данных", html)          # лимиты и пустые ограничения
        self.assertIn("Тарифы и лимиты", html)
        self.assertIn("Работает офлайн.", html)    # подтверждённое capability выведено
        self.assertNotIn('<ul class="clean"></ul>', html)  # без пустых списков

    def test_pricing_without_limit_shows_limit_no_data(self):
        log = self._build([_card("price-only", [CAP, PRICE])])
        self.assertNotIn("CARD_SKIPPED", log)
        html = self._html("price-only")
        self.assertIn("Есть бесплатный старт.", html)
        self.assertIn("<td>Лимит</td><td>Нет данных</td>", html)
        self.assertNotIn('<ul class="clean"></ul>', html)


class RequiredSectionsPythonTests(unittest.TestCase):
    def test_python_required_sections_is_capability_only(self):
        sys.path.insert(0, str(MC_ROOT))
        try:
            from research import research_engine as re_mod
        finally:
            sys.path.pop(0)
        self.assertEqual(tuple(re_mod.REQUIRED_SECTIONS), ("capability",))


if __name__ == "__main__":
    unittest.main()
