"""Публичный лид карточки: служебная строка версии не попадает на витрину.

Реальный scripts/build-full-cards.py запускается подпроцессом на временных каталогах.
Перевод и research-модель подменяются заглушками (сети нет).

Порядок выбора лида (clean_lead):
  1) editorial.lead, если это не служебная строка версии;
  2) raw.summary, если это не служебная строка версии;
  3) первое capability с непустым statement и не явно неподтверждённым статусом;
  4) иначе CardDataError -> CARD_SKIPPED (соседние карточки собираются штатно).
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

CAP_STATEMENT = "Работает офлайн."
CAP = {"id": "c1", "category": "capability", "statement": CAP_STATEMENT, "sourceType": "official"}
CAP_UNVERIFIED = {"id": "c2", "category": "capability", "statement": "Синхронизируется с облаком.",
                  "sourceType": "official", "status": "unverified"}
SERVICE_SUMMARY = "Toy Alpha: draft v3 (2 supported, 1 unverified claims)."
ORDINARY_SUMMARY = "Обзор конструктора: draft-версия описания, supported-сценарии и unverified-отзывы в тексте."
ORDINARY_LEAD = "Развивающая игра для детей: draft-режим и supported-сценарии описаны на странице."


def _card(slug, lead=None, summary=None, facts=None):
    raw = {
        "slug": slug, "name": slug.title(), "category": "toys", "url": "https://example.com/",
        "editorial": {"verdict": "Подойдёт семьям.", "pros": [], "tradeoffs": [], "faq": []},
        "facts": [CAP] if facts is None else facts,
        "sources": [{"type": "official", "url": "https://example.com/"}],
        "runId": "r1",
    }
    if lead is not None:
        raw["editorial"]["lead"] = lead
    if summary is not None:
        raw["summary"] = summary
    return raw


class PublicLeadSelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="leadsel-"))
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
        self.assertTrue(page.exists(), f"card page not rendered: {slug}")
        return page.read_text(encoding="utf-8")

    def _lead_block(self, slug, statement):
        return f'<h1>{slug.title()}</h1><p class="lead">{statement}</p>'

    def test_empty_lead_and_service_summary_use_capability(self):
        log = self._build([_card("svc-empty", lead="", summary=SERVICE_SUMMARY)])
        self.assertNotIn("CARD_SKIPPED", log)
        html = self._html("svc-empty")
        self.assertIn(self._lead_block("svc-empty", CAP_STATEMENT), html)
        self.assertNotIn("draft v3", html)
        self.assertNotIn("unverified claims", html)

    def test_service_template_in_editorial_lead_is_replaced(self):
        log = self._build([_card("svc-lead", lead=SERVICE_SUMMARY, summary=SERVICE_SUMMARY)])
        self.assertNotIn("CARD_SKIPPED", log)
        html = self._html("svc-lead")
        self.assertIn(self._lead_block("svc-lead", CAP_STATEMENT), html)
        self.assertNotIn("draft v3", html)
        self.assertNotIn("unverified claims", html)

    def test_ordinary_lead_and_summary_are_kept(self):
        log = self._build([
            _card("ord-lead", lead=ORDINARY_LEAD, summary=ORDINARY_SUMMARY),
            _card("ord-summary", lead="", summary=ORDINARY_SUMMARY),
        ])
        self.assertNotIn("CARD_SKIPPED", log)
        self.assertIn(self._lead_block("ord-lead", ORDINARY_LEAD), self._html("ord-lead"))
        self.assertIn(self._lead_block("ord-summary", ORDINARY_SUMMARY), self._html("ord-summary"))

    def test_no_lead_no_summary_no_capability_skips_card_and_neighbours_build(self):
        items = [
            _card("no-lead", lead="", summary="", facts=[]),
            _card("good-neighbour", lead=ORDINARY_LEAD, summary=""),
        ]
        log = self._build(items)
        self.assertIn("CARD_SKIPPED no-lead", log)
        self.assertNotIn("CARD_ERROR", log)
        self.assertFalse(
            (self.exports / "site-live" / "ru" / "items" / "no-lead" / "index.html").exists())
        self.assertIn(self._lead_block("good-neighbour", ORDINARY_LEAD), self._html("good-neighbour"))

    def test_only_unverified_capability_skips_card(self):
        items = [_card("unverified-only", lead=SERVICE_SUMMARY, summary=SERVICE_SUMMARY, facts=[CAP_UNVERIFIED])]
        log = self._build(items)
        self.assertIn("CARD_SKIPPED unverified-only", log)
        self.assertNotIn("CARD_ERROR", log)
        self.assertFalse(
            (self.exports / "site-live" / "ru" / "items" / "unverified-only" / "index.html").exists())


if __name__ == "__main__":
    unittest.main()
