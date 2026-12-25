#!/usr/bin/env python3
"""Тесты для FIX-1 (восстановление SITE_ORIGIN) и FIX-2 (парсинг вывода vercel).

FIX-1: проверяются ровно те блоки, что идут в релизы — они извлекаются из
MegaCatalog-v2/scripts/run-batch.sh и redeploy-site.sh по маркерам
FIX-1-START/FIX-1-END и выполняются в подпроцессе bash с заданным окружением:
  * явно переданный SITE_ORIGIN восстанавливается (не перетирается env-файлом);
  * при MC_CATALOG=kids-products унаследованный домен основного каталога
    (https://megacatalog-ai.vercel.app) сбрасывается на домен текущего каталога;
  * для основного каталога остаётся megacatalog-ai.vercel.app.

FIX-2: проверяется парсинг строк Inspect/Production из вывода vercel --prod
с очисткой ANSI escape-последовательностей, включая отсутствие строк (null).

Запуск: из MegaCatalog-v2:  python3 -m unittest tests.test_fix_site_origin_deploy -v
"""
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

MC_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = MC_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
from parse_deploy_output import parse  # noqa: E402

FIX1_BLOCK_RE = re.compile(r"# === FIX-1-START:.*?# === FIX-1-END ===", re.S)


def _extract_fix1_blocks():
    blocks = {}
    for name in ("run-batch.sh", "redeploy-site.sh"):
        text = (SCRIPTS / name).read_text(encoding="utf-8")
        m = FIX1_BLOCK_RE.search(text)
        assert m, f"FIX-1 блок не найден в {name}"
        blocks[name] = m.group(0)
    return blocks


def _run_fix1_block(block, env):
    code = f'{block}\nprintf "%s" "$SITE_ORIGIN"\n'
    return subprocess.run(
        ["bash", "-c", code],
        env={**os.environ, **env},
        capture_output=True, text=True, check=True,
    ).stdout.strip()


class TestSiteOriginRestore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blocks = _extract_fix1_blocks()

    def test_caller_site_origin_wins(self):
        """Явно переданный SITE_ORIGIN не перетирается унаследованным доменом."""
        for name, block in self.blocks.items():
            out = _run_fix1_block(block, {
                "_CALLER_SITE_ORIGIN": "https://custom.example.com",
                "SITE_ORIGIN": "https://megacatalog-ai.vercel.app",
                "MC_CATALOG": "kids-products",
                "VERCEL_PROJECT": "megacatalog-kids-products",
            })
            self.assertEqual(out, "https://custom.example.com", name)

    def test_child_catalog_forces_own_domain(self):
        """Унаследованный домен основного каталога сбрасывается на домен дочернего."""
        for name, block in self.blocks.items():
            out = _run_fix1_block(block, {
                "_CALLER_SITE_ORIGIN": "",
                "SITE_ORIGIN": "https://megacatalog-ai.vercel.app",
                "MC_CATALOG": "kids-products",
                "VERCEL_PROJECT": "megacatalog-kids-products",
            })
            self.assertEqual(out, "https://megacatalog-kids-products.vercel.app", name)

    def test_main_catalog_keeps_default(self):
        """Для основного каталога сохраняется megacatalog-ai.vercel.app."""
        for name, block in self.blocks.items():
            out = _run_fix1_block(block, {
                "_CALLER_SITE_ORIGIN": "",
                "SITE_ORIGIN": "https://megacatalog-ai.vercel.app",
                "MC_CATALOG": "",
                "VERCEL_PROJECT": "megacatalog-ai",
            })
            self.assertEqual(out, "https://megacatalog-ai.vercel.app", name)


class TestDeployOutputParse(unittest.TestCase):
    SAMPLE = (
        "\x1b[1mInspect\x1b[0m         https://vercel.com/team/proj/dpl_abc123\n"
        "\x1b[1mProduction\x1b[0m https://proj-abc123-team.vercel.app\n"
    )

    def test_parse_ansi_sample(self):
        dep_id, dep_url = parse(self.SAMPLE)
        self.assertEqual(dep_id, "dpl_abc123")
        self.assertEqual(dep_url, "https://proj-abc123-team.vercel.app")

    def test_parse_missing_lines_gives_none(self):
        self.assertEqual(parse("no urls here\n"), (None, None))
        dep_id, dep_url = parse("\x1b[1mInspect\x1b[0m https://vercel.com/t/p/dpl_x\n")
        self.assertEqual(dep_id, "dpl_x")
        self.assertIsNone(dep_url)
        dep_id, dep_url = parse("\x1b[1mProduction\x1b[0m https://p-h-t.vercel.app\n")
        self.assertIsNone(dep_id)
        self.assertEqual(dep_url, "https://p-h-t.vercel.app")


if __name__ == "__main__":
    unittest.main()
