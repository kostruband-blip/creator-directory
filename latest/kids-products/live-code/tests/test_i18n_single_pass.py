"""PR: однопроходный перевод страниц в scripts/build-full-cards.py (_mc_build_i18n).

Реальный скрипт запускается подпроцессом на временных каталогах. Сеть не используется:
research.gemini_dispatcher.generate_content подменён заглушкой, которая
  * пишет каждый запрос (id -> текст) в журнал MC_TEST_CALLS;
  * возвращает тот же текст с префиксом [uk] или [en] (по языку в промпте).
По журналу проверяется, что каждый русский текст уходит на каждый язык ровно один раз,
что переведённый текст не отправляется повторно, и что /uk/ и /en/ содержат перевод,
а не русский оригинал. Также проверяются hreflang, mc-lang и sitemap.xml.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

MC_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = MC_ROOT / "scripts" / "build-full-cards.py"

RUNNER = textwrap.dedent('''\
    import hashlib, json, os, sys, types, runpy
    LOG = os.environ["MC_TEST_CALLS"]
    def _gen(prompt, **kw):
        lang = "uk" if "Ukrainian" in prompt else "en"
        payload = json.loads(prompt[prompt.index("\\n[") + 1:])
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"lang": lang, "texts": [p["text"] for p in payload]}, ensure_ascii=False) + "\\n")
        out = [{"id": p["id"], "text": "[" + lang + "] tr-" + hashlib.sha1(p["text"].encode("utf-8")).hexdigest()[:16]} for p in payload]
        return {"text": json.dumps(out, ensure_ascii=False)}
    stub = types.ModuleType("research.gemini_dispatcher")
    stub.generate_content = _gen
    sys.modules["research.gemini_dispatcher"] = stub
    sys.argv = [os.environ["MC_TEST_SCRIPT"]]
    runpy.run_path(os.environ["MC_TEST_SCRIPT"], run_name="__main__")
''')

LEADS = {
    "toy-one": "Развивающая игра для детей от трёх лет, работает офлайн.",
    "toy-two": "Конструктор для школьников с заданиями по математике.",
}


def _tr(lang, text):
    """Ожидаемый перевод, который возвращает заглушка (без кириллицы и без исходного текста)."""
    import hashlib
    return "[" + lang + "] tr-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _card(slug, lead):
    return {
        "slug": slug, "name": slug.title(), "category": "toys", "url": "https://example.com/",
        "editorial": {
            "lead": lead, "verdict": "Подойдёт семьям.", "pros": ["Офлайн-режим"],
            "tradeoffs": ["Нужен планшет"], "faq": [],
        },
        "facts": [{"id": "c1", "category": "capability", "statement": "Работает офлайн.", "sourceType": "official"}],
        "sources": [{"type": "official", "url": "https://example.com/"}],
        "runId": "r1",
    }


class I18nSinglePassTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="i18n1pass-"))
        cls.data = cls.tmp / "data"
        cls.exports = cls.tmp / "exports"
        cls.data.mkdir()
        (cls.exports / "site-live").mkdir(parents=True)
        (cls.data / "i18n-cache.json").write_text("{}", encoding="utf-8")
        cls.calls = cls.tmp / "calls.jsonl"
        runner = cls.tmp / "runner.py"
        runner.write_text(RUNNER, encoding="utf-8")
        (cls.exports / "auto-approved-dataset.json").write_text(
            json.dumps({"items": [_card(s, l) for s, l in LEADS.items()]}, ensure_ascii=False),
            encoding="utf-8")
        env = {
            **os.environ,
            "MC_ROOT": str(MC_ROOT), "MC_DATA": str(cls.data), "MC_EXPORTS_DIR": str(cls.exports),
            "MC_PROFILE": "kids-products", "PYTHONPATH": str(MC_ROOT), "PYTHONDONTWRITEBYTECODE": "1",
            "MC_TEST_SCRIPT": str(SCRIPT), "MC_TEST_CALLS": str(cls.calls),
            "SITE_ORIGIN": "https://site.example",
        }
        r = subprocess.run([sys.executable, "-u", str(runner)], env=env,
                           capture_output=True, text=True, timeout=300)
        cls.returncode = r.returncode
        cls.stdout = r.stdout
        cls.stderr = r.stderr
        cls.site = cls.exports / "site-live"
        cls.sent = [json.loads(line) for line in cls.calls.read_text(encoding="utf-8").splitlines()] \
            if cls.calls.exists() else []

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _page(self, lang, rel="index.html"):
        return (self.site / lang / rel).read_text(encoding="utf-8")

    def _texts(self, lang):
        out = []
        for c in self.sent:
            if c["lang"] == lang:
                out.extend(c["texts"])
        return out

    # 1. каждый блок переводится ровно один раз на целевой язык

    def test_run_succeeds_without_traceback(self):
        self.assertEqual(self.returncode, 0, self.stderr[-1200:])
        self.assertNotIn("Traceback", self.stderr)
        self.assertIn("I18N_OK: langs=ru,uk,en", self.stdout)

    def test_each_cd_text_is_sent_exactly_once_per_target_language(self):
        for lang in ("uk", "en"):
            texts = self._texts(lang)
            for lead in LEADS.values():
                self.assertEqual(texts.count(lead), 1, f"{lang}: {lead!r} sent {texts.count(lead)} times")

    def test_no_translated_text_is_sent_back_to_translator(self):
        for lang in ("uk", "en"):
            for t in self._texts(lang):
                self.assertNotIn("[uk]", t, f"{lang}: translated text re-sent: {t!r}")
                self.assertNotIn("[en]", t, f"{lang}: translated text re-sent: {t!r}")
            # каждый текст (включая тексты узлов страницы) отправлен не больше одного раза за язык
            texts = self._texts(lang)
            self.assertEqual(len(texts), len(set(texts)), f"{lang}: duplicate sends")

    def test_cd_text_is_translated_in_uk_and_en_pages(self):
        for lang in ("uk", "en"):
            page = self._page(lang)
            for lead in LEADS.values():
                self.assertIn(f'<div class="cd">{_tr(lang, lead)}</div>', page, f"{lang}: cd not translated")
                self.assertNotIn(lead, page, f"{lang}: Russian original leaked into the listing page")

    # 2. перевод сохраняется и не перезаписывается русским оригиналом

    def test_ru_pages_keep_russian_original(self):
        for lead in LEADS.values():
            self.assertIn(lead, self._page("ru"))
            self.assertNotIn("[uk] ", self._page("ru"))
            self.assertNotIn("[en] ", self._page("ru"))

    def test_translations_are_cached_per_language(self):
        cache = json.loads((self.data / "i18n-cache.json").read_text(encoding="utf-8"))
        for lang in ("uk", "en"):
            values = list(cache.get(lang, {}).values())
            for lead in LEADS.values():
                self.assertIn(_tr(lang, lead), values)

    # 3. hreflang, mc-lang и sitemap

    def test_hreflang_links_cover_all_three_locales(self):
        page = self._page("ru")
        for lang in ("ru", "uk", "en"):
            self.assertIn(f'hreflang="{lang}" href="https://site.example/{lang}/"', page)
        self.assertIn('hreflang="x-default" href="https://site.example/ru/"', page)
        for lang in ("uk", "en"):
            self.assertIn(f'hreflang="{lang}"', self._page(lang))
            self.assertEqual(len(re.findall(r'<link rel="alternate" hreflang="', self._page(lang))), 4)

    def test_mc_lang_switch_on_every_locale_page(self):
        for lang, on in (("ru", "RU"), ("uk", "UA"), ("en", "EN")):
            page = self._page(lang)
            nav = re.search(r'<nav class="mc-lang">(.*?)</nav>', page, flags=re.S)
            self.assertIsNotNone(nav, lang)
            nav = nav.group(1)
            for href in ("/ru/", "/uk/", "/en/"):
                self.assertIn(f'href="{href}"', nav)
            self.assertEqual(page.count('<nav class="mc-lang">'), 1, lang)
            self.assertRegex(nav, rf'class="mc-lang-on" href="/{lang}/"')
            self.assertIn(f">{on}<", nav)

    def test_sitemap_contains_all_three_locales(self):
        xml = (self.site / "sitemap.xml").read_text(encoding="utf-8")
        locs = re.findall(r"<loc>(.*?)</loc>", xml)
        for lang in ("ru", "uk", "en"):
            self.assertIn(f"https://site.example/{lang}/", locs)
            self.assertIn(f"https://site.example/{lang}/items/toy-one/", locs)
        self.assertEqual(len(locs), len(set(locs)))
        self.assertEqual(len(locs), 3 * (len(LEADS) + 1))


if __name__ == "__main__":
    unittest.main()
