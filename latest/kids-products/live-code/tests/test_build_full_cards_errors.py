"""PR-8: безопасная обработка ошибок в scripts/build-full-cards.py.

Реальный скрипт запускается подпроцессом на временных каталогах данных и экспорта.
Перевод без сети: runner подменяет research.gemini_dispatcher заглушкой (возвращает пустой список).
Для проверки неожиданного исключения runner оборачивает scripts.price_classifier.classify_product_type
и бросает RuntimeError только для заданного slug (программная ошибка в обработчике карточки).
"""
import json
import os
import pathlib
import re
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
    boom_slug = os.environ.get("MC_TEST_BOOM_SLUG", "")
    if boom_slug:
        import scripts.price_classifier as pc
        _orig = pc.classify_product_type
        def _boom(raw, facts):
            if isinstance(raw, dict) and raw.get("slug") == boom_slug:
                raise RuntimeError("injected programming error in card handler")
            return _orig(raw, facts)
        pc.classify_product_type = _boom
    sys.argv = [os.environ["MC_TEST_SCRIPT"]]
    runpy.run_path(os.environ["MC_TEST_SCRIPT"], run_name="__main__")
''')


def _card(slug, **over):
    base = {
        "slug": slug, "name": slug.title(), "category": "toys", "url": "https://example.com/",
        "editorial": {
            "lead": "Развивающая игра для детей от трёх лет, работает офлайн.",
            "verdict": "Подойдёт семьям.", "pros": ["Офлайн-режим"], "tradeoffs": ["Нужен планшет"],
            "faq": [{"q": "Сколько стоит?", "a": "Есть бесплатный старт."}],
        },
        "facts": [{"id": "c1", "category": "capability", "statement": "Работает офлайн.", "sourceType": "official"}],
        "sources": [{"type": "official", "url": "https://example.com/"}],
        "runId": "r1",
    }
    base.update(over)
    return base


class BuildFullCardsErrorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="pr8cards-"))
        self.data = self.tmp / "data"
        self.exports = self.tmp / "exports"
        self.data.mkdir()
        (self.exports / "site-live").mkdir(parents=True)
        (self.data / "i18n-cache.json").write_text("{}", encoding="utf-8")
        self.runner = self.tmp / "runner.py"
        self.runner.write_text(RUNNER, encoding="utf-8")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_dataset(self, items):
        (self.exports / "auto-approved-dataset.json").write_text(
            json.dumps({"items": items}, ensure_ascii=False), encoding="utf-8")

    def _run(self, boom_slug=""):
        env = {
            **os.environ,
            "MC_ROOT": str(MC_ROOT), "MC_DATA": str(self.data), "MC_EXPORTS_DIR": str(self.exports),
            "MC_PROFILE": "kids-products", "PYTHONPATH": str(MC_ROOT), "PYTHONDONTWRITEBYTECODE": "1",
            "MC_TEST_SCRIPT": str(SCRIPT), "MC_TEST_BOOM_SLUG": boom_slug,
        }
        return subprocess.run([sys.executable, "-u", str(self.runner)], env=env,
                              capture_output=True, text=True, timeout=240)

    def _page(self, slug):
        return self.exports / "site-live" / "ru" / "items" / slug / "index.html"

    def _stats(self, out):
        m = re.search(r"CARD_STATS built=(\d+) skipped=(\d+) errors=(\d+) optional_missing=(\d+)", out)
        self.assertIsNotNone(m, out[-800:])
        return tuple(int(x) for x in m.groups())

    # --- 1. необязательный раздел повреждён или отсутствует ---

    def test_corrupt_optional_sections_keep_card_and_count_them(self):
        # faq — не список; use-cases.json — битый JSON (раздел use_cases отклоняется).
        self._write_dataset([_card("good-toy", editorial={
            "lead": "Развивающая игра для детей от трёх лет, работает офлайн.",
            "verdict": "Подойдёт семьям.", "pros": ["Офлайн-режим"], "tradeoffs": ["Нужен планшет"],
            "faq": "oops-not-a-list"})])
        run_dir = self.data / "research" / "good-toy" / "gemini-runs" / "r1"
        run_dir.mkdir(parents=True)
        (run_dir / "use-cases.json").write_text("{not json", encoding="utf-8")
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stderr[-1200:])
        self.assertTrue(self._page("good-toy").exists(), r.stdout)
        self.assertIn("OPTIONAL_MISSING good-toy: section=faq reason=invalid_type:str", r.stderr)
        self.assertIn("OPTIONAL_MISSING good-toy: section=use_cases", r.stderr)
        built, skipped, errors, optional = self._stats(r.stdout)
        self.assertEqual((built, skipped, errors), (1, 0, 0))
        self.assertGreaterEqual(optional, 2)
        self.assertNotIn("Частые вопросы", self._page("good-toy").read_text(encoding="utf-8"))
        self.assertNotIn("Traceback", r.stderr)

    # --- 2. ожидаемые ошибки данных (CardDataError) ---

    def test_card_data_error_skips_only_the_bad_card(self):
        self._write_dataset([
            _card("good-toy"),
            _card("", name="Пустой slug"),                                              # missing_slug (схема пропускает пустую строку)
            _card("bad-sources", sources="oops-not-a-list"),                            # invalid_sources
            _card("good-toy-2"),
        ])
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stderr[-1200:])
        self.assertIn("CARD_SKIPPED ?: CardDataError: missing_slug", r.stderr)
        self.assertIn("CARD_SKIPPED bad-sources: CardDataError: invalid_sources", r.stderr)
        self.assertTrue(self._page("good-toy").exists())
        self.assertTrue(self._page("good-toy-2").exists())
        self.assertFalse(self._page("bad-sources").exists())
        built, skipped, errors, _ = self._stats(r.stdout)
        self.assertEqual((built, skipped, errors), (2, 2, 0))
        self.assertNotIn("Traceback", r.stderr)

    # --- 3. неожиданное исключение в обработчике карточки ---

    def test_unexpected_exception_is_traced_counted_and_fails_the_run(self):
        self._write_dataset([_card("good-toy"), _card("boom-card"), _card("good-toy-2")])
        r = self._run(boom_slug="boom-card")
        self.assertNotEqual(r.returncode, 0, r.stdout[-800:])
        self.assertIn("CARD_ERROR boom-card: RuntimeError", r.stderr)
        self.assertIn("Traceback (most recent call last)", r.stderr)
        self.assertIn("injected programming error in card handler", r.stderr)
        self.assertIn("CARD_BUILD_FAILED", r.stderr)
        self.assertTrue(self._page("good-toy").exists())
        self.assertTrue(self._page("good-toy-2").exists())
        self.assertFalse(self._page("boom-card").exists())
        built, skipped, errors, _ = self._stats(r.stdout)
        self.assertEqual((built, skipped, errors), (2, 0, 1))
        # Частичная сборка не публикуется: sitemap (SEO-блок) не создаётся.
        self.assertFalse((self.exports / "site-live" / "sitemap.xml").exists())


if __name__ == "__main__":
    unittest.main()
