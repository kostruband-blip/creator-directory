"""build-full-cards: сбой одной карточки не останавливает сборку витрины.

Запускаем реальный скрипт на фикстуре из двух карточек. Вторая карточка содержит
строку вместо объекта в sources и без url: основной цикл рендера падает на
s.get("url") (строка с off_url), а блок MC_SEO_POST_HOOK на этой записи не падает.
Ожидается: процесс завершается с кодом 0, хорошая карточка собрана, плохая
пропущена с причиной в stderr и страница не создаётся.

Sitemap строит блок MC_SEO_POST_HOOK (в этом PR не меняется), поэтому пропущенный
slug там может остаться до следующей успешной сборки; тест это не проверяет.
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

MC_ROOT = pathlib.Path(__file__).resolve().parents[1]

GOOD = {
    "slug": "good-toy", "name": "Good Toy", "category": "toys", "url": "https://example.com/",
    "editorial": {
        "lead": "Развивающая игра для детей от трёх лет, работает офлайн.",
        "verdict": "Подойдёт семьям.", "pros": ["Офлайн-режим"], "tradeoffs": ["Нужен планшет"],
        "faq": [{"q": "Сколько стоит?", "a": "Есть бесплатный старт."}, {"q": "Для кого?", "a": "Для детей."}],
    },
    "facts": [{"id": "c1", "category": "capability", "statement": "Работает офлайн.", "sourceType": "official"}],
    "sources": [{"type": "official", "url": "https://example.com/"}],
    "runId": "r1",
}
BAD = {"slug": "zzz-odd", "name": "Zzz", "facts": [], "sources": ["not-a-dict"], "editorial": {}, "runId": "r2"}


class CardIsolationTests(unittest.TestCase):
    def test_one_broken_card_does_not_stop_site_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            data = tmp / "data"
            exports = tmp / "exports"
            data.mkdir()
            exports.mkdir()
            (data / "i18n-cache.json").write_text("{}", encoding="utf-8")
            (exports / "site-live").mkdir()
            (exports / "auto-approved-dataset.json").write_text(
                json.dumps({"items": [GOOD, BAD]}, ensure_ascii=False), encoding="utf-8")
            env = {
                **os.environ,
                "MC_ROOT": str(MC_ROOT), "MC_DATA": str(data), "MC_EXPORTS_DIR": str(exports),
                "MC_PROFILE": "kids-products", "PYTHONPATH": str(MC_ROOT),
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            proc = subprocess.run([sys.executable, "-u", str(MC_ROOT / "scripts" / "build-full-cards.py")],
                                  env=env, capture_output=True, text=True, timeout=240)

            self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
            self.assertIn("CARD_SKIPPED zzz-odd", proc.stderr)
            site = exports / "site-live"
            self.assertTrue((site / "ru" / "items" / "good-toy" / "index.html").exists())
            self.assertFalse((site / "ru" / "items" / "zzz-odd" / "index.html").exists())


if __name__ == "__main__":
    unittest.main()
