"""FIX-EVIDENCE-01: безопасная обработка JSON, multi-span evidence,
диагностика семантического верификатора.

Тесты чистые (без сетевых вызовов): generate_content mocked для J06/S06.
Обязательные проверки:
- J01–J08 — raw-сохранение, строгий режим (mutations), retry ≤2,
  изоляция секций, attempt-номерация;
- E01–E15 — multi-span evidence_spans[], типы совпадений, без склеивания,
  heading, offsets→исходный текст, fuzzy-бан в evidence, multi-source;
- S01–S09 — все фрагменты на оценку, diagnostics отдельно, --reverify,
  provenance в bundle.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.pipeline_guards import (
    parse_json_diagnosed,
    parse_json_resilient,
)
from research.gemini_pipeline import (
    MAX_JSON_RETRIES,
    _ask_pass,
    _match_claim_spans,
    _match_span,
    _quote_match,
    _save_raw_response,
    _STAGE1_JSON_DIAG,
    _STAGE1_DROPPED,
    _STAGE1_SECTION_FAILURES,
)
from research.semantic_verifier import (
    _assess_one,
    _finalize_diagnostics,
    _row_for,
    _save,
    _read_existing,
    build_verify_prompt,
    verify_run_dir,
)


# ---------------------------------------------------------------------------
# J01–J06: JSON-обработка (Блок A)
# ---------------------------------------------------------------------------

class JTests(unittest.TestCase):

    def test_j01_diagnosed_invalid_json_preserves_raw(self):
        """J01: невалидный JSON — error сохраняется, raw_text без изменений."""
        raw = "{'claims': [{'statement': 'x'}]}"  # невалидный JSON
        diag = parse_json_diagnosed(raw)
        self.assertIsNotNone(diag["error"])
        self.assertIsNone(diag["data"])
        self.assertEqual(diag["raw_text"], raw)
        self.assertFalse(diag["recovered"])

    def test_j02_diagnosed_valid_json(self):
        """J02: валидный JSON разбирается без ошибки."""
        payload = {"claims": [{"statement": "ok"}]}
        diag = parse_json_diagnosed(json.dumps(payload))
        self.assertIsNone(diag["error"])
        self.assertEqual(diag["data"], payload)

    def test_j03_resilient_backward_compatible(self):
        """J03: parse_json_resilient — обратная совместимость (partial recovery)."""
        raw = '{"claims": [{"statement": "x"},]}'  # висячая запятая
        out = parse_json_resilient(raw)
        # обратная совместимость: очистка висячих запятых + парсинг
        self.assertIsInstance(out, dict)

    def test_j04_resilient_strict_mode_raises(self):
        """J04: строгий режим allow_partial_recovery=False пробрасывает ошибку."""
        raw = "{'claims': [{'statement': 'x'}]}"  # невалидный JSON
        with self.assertRaises(json.JSONDecodeError):
            parse_json_resilient(raw, allow_partial_recovery=False)

    def test_j05_save_raw_response_metadata(self):
        """J05: сырой ответ сохраняется без обрезки, с привязкой к карточке/
        секции/попытке и sha256."""
        with tempfile.TemporaryDirectory() as td:
            raw = "RAW TEXT with \n newlines and \"quotes\""
            meta = _save_raw_response(raw, "kiwico", "audience", 1, Path(td))
            self.assertEqual(meta["item_id"], "kiwico")
            self.assertEqual(meta["section"], "audience")
            self.assertEqual(meta["attempt"], 1)
            path = Path(meta["raw_response_file"])
            self.assertTrue(path.exists())
            self.assertEqual(path.read_text(encoding="utf-8"), raw)
            import hashlib
            expected = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            self.assertEqual(meta["response_hash"], expected)
            self.assertEqual(meta["bytes"], len(raw))

    def test_j06_ask_pass_retry_and_isolation(self):
        """J06: retry ≤2 через карусель; при неуспехе всех попыток —
        RuntimeError и изоляция секции (секции других прогонов не трогаются)."""
        _STAGE1_JSON_DIAG.clear()
        _STAGE1_SECTION_FAILURES.clear()
        mat = [{"url": "https://x.test", "text": "some page content"}]
        invalid = '{"claims": [broken'
        valid = json.dumps({"claims": [{
            "category": "pricing", "statement": "Цена есть",
            "source_url": "https://x.test", "quote": "some page content",
        }]})
        with tempfile.TemporaryDirectory() as td:
            with patch("research.gemini_pipeline.generate_content") as g:
                g.side_effect = [
                    {"text": invalid, "model": "m1"},
                    {"text": valid, "model": "m2"},
                ]
                out, _ = _ask_pass(mat, "audience", "focus", "KiwiCo",
                                  item_id="kiwico", raw_dir=Path(td))
            self.assertEqual(len(out["claims"]), 1)
            # raw-ответы сохранены для обеих попыток (даже невалидной)
            self.assertTrue((Path(td) / "audience.attempt-0.txt").exists())
            self.assertTrue((Path(td) / "audience.attempt-1.txt").exists())
            with self.assertRaises(RuntimeError):
                with patch("research.gemini_pipeline.generate_content") as g2:
                    g2.side_effect = [{"text": invalid, "model": "m"}] * (MAX_JSON_RETRIES + 1)
                    _ask_pass(mat, "audience", "focus", "KiwiCo",
                              item_id="kiwico", raw_dir=Path(td))
            self.assertIn("audience", _STAGE1_SECTION_FAILURES)
            self.assertTrue(any(d["parse_status"] == "failed" for d in _STAGE1_JSON_DIAG))

    def test_j07_empty_claims_retry_no_overwrite(self):
        """J07 (ISSUE-05): второй ответ при пустом claims сохраняется под
        СВОЁЙ номерацией attempt — не перезаписывает первый raw response."""
        _STAGE1_JSON_DIAG.clear()
        mat = [{"url": "https://x.test", "text": "some page content"}]
        empty = '{"claims": []}'
        valid = json.dumps({"claims": [{
            "category": "pricing", "statement": "Цена есть",
            "source_url": "https://x.test", "quote": "some page content",
        }]})
        with tempfile.TemporaryDirectory() as td:
            with patch("research.gemini_pipeline.generate_content") as g:
                g.side_effect = [
                    {"text": empty, "model": "m1"},
                    {"text": valid, "model": "m2"},
                ]
                out, _ = _ask_pass(mat, "audience", "focus", "KiwiCo",
                                  item_id="kiwico", raw_dir=Path(td))
            self.assertEqual(len(out["claims"]), 1)
            a0 = (Path(td) / "audience.attempt-0.txt").read_text(encoding="utf-8")
            a1 = (Path(td) / "audience.attempt-1.txt").read_text(encoding="utf-8")
            self.assertEqual(a0, empty)
            self.assertEqual(a1, valid)
            # оба ответа в диагностике по尝试ам
            self.assertEqual(
                len([d for d in _STAGE1_JSON_DIAG if d.get("attempt") == 0]), 1)
            self.assertEqual(
                len([d for d in _STAGE1_JSON_DIAG if d.get("attempt") == 1]), 1)

    def test_j07b_empty_claims_retry_invalid_logged(self):
        """J07b (ISSUE-05): если вторая попытка не разбирается — ошибка
        фиксируется в _STAGE1_JSON_DIAG."""
        _STAGE1_JSON_DIAG.clear()
        mat = [{"url": "https://x.test", "text": "some page content"}]
        empty = '{"claims": []}'
        invalid = '{"claims": [broken'
        with tempfile.TemporaryDirectory() as td:
            with patch("research.gemini_pipeline.generate_content") as g:
                g.side_effect = [
                    {"text": empty, "model": "m1"},
                    {"text": invalid, "model": "m2"},
                ]
                out, _ = _ask_pass(mat, "audience", "focus", "KiwiCo",
                                  item_id="kiwico", raw_dir=Path(td))
            self.assertEqual(out["claims"], [])
            failed = [d for d in _STAGE1_JSON_DIAG if d.get("parse_status") == "failed"]
            self.assertTrue(any(d.get("attempt") == 1 for d in failed))

    def test_j08_diagnosed_mutations_recorded(self):
        """J08 (ISSUE-06): внутренние преобразования содержимого
        фиксируются отдельно от удаления внешней Markdown-обёртки."""
        # управляющие символы внутри строки → мутация + recovered=True
        raw = '{"claims": [{"statement": "ab\x00cd"}]}'
        diag = parse_json_diagnosed(raw)
        self.assertIsNone(diag["error"])
        self.assertTrue(diag["recovered"])
        self.assertIn("control_chars_replaced", diag["mutations"])
        self.assertFalse(diag["fence_stripped"])
        # висячая запятая → мутация + recovered=True
        raw2 = '{"claims": [{"statement": "x"},]}'
        diag2 = parse_json_diagnosed(raw2)
        self.assertIsNone(diag2["error"])
        self.assertTrue(diag2["recovered"])
        self.assertIn("trailing_commas_removed", diag2["mutations"])
        # внешний fence — удаление без мутации содержимого
        raw3 = '```json\n{"claims": []}\n```'
        diag3 = parse_json_diagnosed(raw3)
        self.assertIsNone(diag3["error"])
        self.assertTrue(diag3["fence_stripped"])
        self.assertEqual(diag3["mutations"], [])
        self.assertFalse(diag3["recovered"])

    def test_j09_ask_pass_diag_records_fence_and_mutations(self):
        """J09 (ISSUE-06): _ask_pass передает raw_text в диагностический
        парсер — _STAGE1_JSON_DIAG фиксирует fence_stripped и mutations
        реально применённых преобразований."""
        _STAGE1_JSON_DIAG.clear()
        mat = [{"url": "https://x.test", "text": "some page content"}]
        resp = ('```json\n{"claims": [{"category": "pricing", '
                '"statement": "x\x00y", "source_url": "https://x.test", '
                '"quote": "some page content"}]}\n```')
        with patch("research.gemini_pipeline.generate_content") as g:
            g.return_value = {"text": resp, "model": "m"}
            out, _ = _ask_pass(mat, "audience", "focus", "KiwiCo",
                               item_id="kiwico", raw_dir=None)
        self.assertEqual(len(out["claims"]), 1)
        ok = [d for d in _STAGE1_JSON_DIAG if d.get("parse_status") == "ok"]
        self.assertEqual(len(ok), 1)
        self.assertTrue(ok[0]["fence_stripped"])
        self.assertIn("control_chars_replaced", ok[0]["mutations"])
        self.assertTrue(ok[0]["recovered"])

    def test_j10_two_empty_claims_attempts_logged(self):
        """J10 (финальная доработка): два подряд валидных ответа с пустым
        claims — обе попытки зафиксированы в _STAGE1_JSON_DIAG со статусом
        ok; ответ повторной попытки отмечен empty_claims."""
        _STAGE1_JSON_DIAG.clear()
        mat = [{"url": "https://x.test", "text": "some page content"}]
        empty = '{"claims": []}'
        with tempfile.TemporaryDirectory() as td:
            with patch("research.gemini_pipeline.generate_content") as g:
                g.side_effect = [
                    {"text": empty, "model": "m1"},
                    {"text": empty, "model": "m2"},
                ]
                out, _ = _ask_pass(mat, "audience", "focus", "KiwiCo",
                                  item_id="kiwico", raw_dir=Path(td))
            self.assertEqual(out["claims"], [])
            ok = [d for d in _STAGE1_JSON_DIAG if d.get("parse_status") == "ok"]
            # обе попытки зафиксированы: attempt 0 (первый ответ) и
            # attempt 1 (повторный ответ)
            self.assertEqual(len(ok), 2)
            self.assertEqual({d.get("attempt") for d in ok}, {0, 1})
            retry = next(d for d in ok if d.get("attempt") == 1)
            self.assertTrue(retry["empty_claims"])
            self.assertIn("fence_stripped", retry)
            self.assertIn("mutations", retry)


# ---------------------------------------------------------------------------
# E01–E10: multi-span evidence (Блок B)
# ---------------------------------------------------------------------------

PAGE = (
    "KiwiCo delivers monthly crates for children. Ages 3-6 Play & Learn "
    "Koala Crate includes hands-on activities. The price is $39.95 per "
    "month for the Koala Crate subscription."
)


class ETests(unittest.TestCase):

    def test_e01_match_span_exact(self):
        """E01: exact — цитата точно подстрока страницы."""
        res = _match_span("The price is $39.95 per month", PAGE)
        self.assertIsNotNone(res)
        self.assertEqual(res["mode"], "exact")
        self.assertIn("$39.95", res["matched"])

    def test_e02_match_span_normalized_exact(self):
        """E02: normalized_exact — нормализация только пробелов (NBSP,
        переносы, повторяющиеся пробелы); цифры, валюты, названия не
        меняются."""
        from research.gemini_pipeline import _normalize_ws
        # _normalize_ws: NBSP/переносы/повторяющиеся пробелы → один пробел
        self.assertEqual(_normalize_ws("A\u00a0B\nC  D"), "A B C D")
        # цифры и название не задеты
        self.assertEqual(_normalize_ws("Ages\u00a03–6"), "Ages 3–6")
        # normalized_exact-совпадение: NBSP, переносы, повторяющиеся пробелы
        quote = "Ages\u00a03-6   Play\n& Learn Koala Crate"
        res = _match_span(quote, PAGE)
        self.assertIsNotNone(res)
        self.assertEqual(res["mode"], "normalized_exact")
        # цифры и название в нормализованном представлении не изменены
        self.assertIn("3-6", res["matched"])
        self.assertIn("Koala Crate", res["matched"])

    def test_e03_match_span_fuzzy(self):
        """E03: fuzzy — порог 0.85, диагностический сигнал."""
        quote = "The price is $39.95 per month for the Koala Crate plan"
        res = _match_span(quote, PAGE)
        self.assertIsNotNone(res)
        self.assertEqual(res["mode"], "fuzzy")

    def test_e04_match_span_not_found(self):
        """E04: не присутствующая цитата → None (not_found)."""
        self.assertIsNone(_match_span("Absolutely no such sentence at all here", PAGE))

    def test_e05_quote_match_backward_compatible(self):
        """E05: _quote_match — стабильный контракт (mode, matched)."""
        mode, matched = _quote_match("The price is $39.95 per month", PAGE)
        self.assertEqual(mode, "exact")
        self.assertIn("$39.95", matched)
        mode2, matched2 = _quote_match("no such quote anywhere", PAGE)
        self.assertIsNone(mode2)
        self.assertIsNone(matched2)

    def test_e06_multi_span_two_fragments(self):
        """E06: два самостоятельных фрагмента → multi_span; original_quote
        без изменений; каждый фрагмент с привязкой к позициям."""
        claim = {
            "quote": "Ages 3-6 Play & Learn Koala Crate",
            "evidence_spans": [
                {"quote": "Ages 3-6 Play & Learn Koala Crate"},
                {"quote": "The price is $39.95 per month"},
            ],
        }
        result = _match_claim_spans(claim, PAGE)
        self.assertIsNotNone(result)
        match_type, spans = result
        self.assertEqual(match_type, "multi_span")
        self.assertEqual(len(spans), 2)
        self.assertEqual(spans[0]["original_quote"], "Ages 3-6 Play & Learn Koala Crate")
        self.assertEqual(spans[1]["original_quote"], "The price is $39.95 per month")
        for span in spans:
            self.assertIn("start_offset", span)
            self.assertIn("end_offset", span)
            self.assertIn(span["match_type"], ("exact", "normalized_exact"))
            # FIX-EVIDENCE-01 (Блок B): полная структура фрагмента
            self.assertIn("span_id", span)
            self.assertIn("source_url", span)
            self.assertIn("final_url", span)
            self.assertIn("raw_response_id", span)
            self.assertIn("heading", span)
            self.assertIn("section", span)

    def test_e07_multi_span_one_missing(self):
        """E07: один из фрагментов не найден → None (claim не принимается)."""
        claim = {
            "quote": "x",
            "evidence_spans": [
                {"quote": "The price is $39.95 per month"},
                {"quote": "This fragment does not exist on the page"},
            ],
        }
        self.assertIsNone(_match_claim_spans(claim, PAGE))

    def test_e08_no_artificial_gluing(self):
        """E08: разрозненные куски НЕ склеиваются в непрерывную цитату —
        склеенный текст не совпадает как одна подстрока."""
        part1 = "Ages 3-6 Play & Learn Koala Crate"
        part2 = "The price is $39.95 per month"
        glued = part1 + " ... " + part2
        # склеенная цитата не совпадает как непрерывная подстрока
        res = _match_span(glued, _fold(PAGE))
        self.assertIsNone(res)  # exact-совпадение невозможно
        # но два отдельных фрагмента сопоставляются независимо
        result = _match_claim_spans(
            {"quote": glued, "evidence_spans": [{"quote": part1}, {"quote": part2}]},
            PAGE,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "multi_span")
        self.assertEqual(result[1][0]["original_quote"], part1)
        self.assertEqual(result[1][1]["original_quote"], part2)

    def test_e09_fuzzy_is_diagnostic_only(self):
        """E09: fuzzy — тип совпадения (diagnostic), claim-match_type fuzzy."""
        claim = {"quote": "The price is $39.95 per month for the Koala Crate plan",
                 "evidence_spans": [{"quote": "The price is $39.95 per month for the Koala Crate plan"}]}
        result = _match_claim_spans(claim, PAGE)
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "fuzzy")

    def test_e10_original_and_normalized_separate(self):
        """E10: original_quote сохраняется без изменений отдельно от
        normalized_quote (нормализация — только для технического сравнения)."""
        original = "Ages\u00a03-6   Play\n& Learn Koala Crate"
        claim = {"quote": original,
                 "evidence_spans": [{"quote": original}]}
        result = _match_claim_spans(claim, PAGE)
        self.assertIsNotNone(result)
        match_type, spans = result
        self.assertEqual(match_type, "normalized_exact")
        self.assertEqual(spans[0]["original_quote"], original)
        # normalized_quote — подстрока страницы (без NBSP/переносов)
        self.assertNotIn("\u00a0", spans[0]["normalized_quote"])
        self.assertEqual(spans[0]["normalized_quote"],
                         "Ages 3-6 Play & Learn Koala Crate")


    def test_e11_span_heading_extracted(self):
        """E11: heading фрагмента извлекается из страницы (близest заголовок)."""
        page = (
            "# Pricing\n\n"
            "The price is $39.95 per month for the Koala Crate subscription."
        )
        claim = {
            "quote": "The price is $39.95 per month",
            "evidence_spans": [{"quote": "The price is $39.95 per month"}],
        }
        result = _match_claim_spans(claim, page, section="pricing")
        self.assertIsNotNone(result)
        match_type, spans = result
        self.assertEqual(match_type, "exact")
        self.assertEqual(spans[0]["heading"], "# Pricing")
        # заголовок не влияет на тип совпадения и доказательность
        self.assertEqual(spans[0]["match_type"], "exact")

    def test_e11b_heading_none_without_heading(self):
        """E11b: без заголовка на странице — heading None (не фабрикуется)."""
        page = "Just a plain paragraph with no heading structure at all."
        claim = {"quote": "plain paragraph with no heading",
                 "evidence_spans": [{"quote": "plain paragraph with no heading"}]}
        result = _match_claim_spans(claim, page)
        self.assertIsNotNone(result)
        self.assertIsNone(result[1][0]["heading"])


    def test_e12_fuzzy_not_evidence_ready(self):
        """E12 (BLOCKER-01): fuzzy/not_found не дают доказательности —
        только exact/normalized_exact/multi_span допускаются в evidence."""
        from research.gemini_pipeline import _is_evidence_match
        self.assertTrue(_is_evidence_match("exact"))
        self.assertTrue(_is_evidence_match("normalized_exact"))
        self.assertTrue(_is_evidence_match("multi_span"))
        self.assertFalse(_is_evidence_match("fuzzy"))
        self.assertFalse(_is_evidence_match("not_found"))

    def test_e13_offsets_map_to_original_page(self):
        """E13 (BLOCKER-03): offsets normalized_exact/fold указывают на
        исходный текст страницы, а не на преобразованное представление."""
        from research.gemini_pipeline import _normalize_ws
        page = (
            "KiwiCo crates:\n"
            "Age\u00a03-6   Play\u00a0&\u00a0Learn Koala Crate is fun. "
            "The price is $39.95 per month."
        )
        quote = "Age 3-6 Play & Learn Koala Crate"
        res = _match_span(quote, page)
        self.assertIsNotNone(res)
        self.assertEqual(res["mode"], "normalized_exact")
        s, e = res["start_offset"], res["end_offset"]
        self.assertLess(s, e)
        self.assertLessEqual(e, len(page))
        # отображенные координаты — на исходной странице: подстрока
        # соответствует цитате после ws-нормализации
        self.assertEqual(_normalize_ws(page[s:e]), _normalize_ws(quote))
        self.assertIn("Koala Crate", page[s:e])
        # fold-exact: умная пунктуация в странице, прямые — в цитате
        page2 = (
            'KiwiCo \u201cKoala Crate\u201d \u2014 monthly fun. '
            "The price is $39.95 per month."
        )
        quote2 = 'KiwiCo "Koala Crate" - monthly fun.'
        res2 = _match_span(quote2, page2)
        self.assertIsNotNone(res2)
        self.assertEqual(res2["mode"], "exact_fold")  # fold-exact (AUD-03)
        s2, e2 = res2["start_offset"], res2["end_offset"]
        self.assertLess(s2, e2)
        self.assertEqual(_fold(page2[s2:e2]), _fold(quote2))

    def test_e14_prompt_requires_evidence_spans(self):
        """E14 (BLOCKER-02): промпы запросов требуют evidence_spans[] —
        multi-span согласован с обработкой результата."""
        from research.gemini_pipeline import _ask_pass_prompt, _ask_gemini_prompt
        mat = [{"url": "https://x.test", "text": "some content"}]
        pr = _ask_pass_prompt("pricing", "focus", "KiwiCo", mat)
        self.assertIn("evidence_spans", pr)
        self.assertIn("source_url", pr)
        # ISSUE-07: промпт разрешает фрагменты из разных источников
        self.assertIn("DIFFERENT sources", pr)
        pr2 = _ask_gemini_prompt(mat)
        self.assertIn("evidence_spans", pr2)
        self.assertIn("разных источников", pr2)

    def test_e14b_model_response_with_spans_matches(self):
        """E14b (BLOCKER-02): ответ модели с evidence_spans разбирается,
        каждый фрагмент сопоставляется независимо (запрос → разбор →
        сопоставление → span_records)."""
        _STAGE1_JSON_DIAG.clear()
        mat = [{"url": "https://x.test", "text": PAGE}]
        resp = json.dumps({"claims": [{
            "category": "pricing", "statement": "Цена есть",
            "source_url": "https://x.test",
            "quote": "The price is $39.95 per month",
            "evidence_spans": [
                {"quote": "Ages 3-6 Play & Learn Koala Crate",
                 "source_url": "https://x.test"},
                {"quote": "The price is $39.95 per month",
                 "source_url": "https://x.test"},
            ],
        }]})
        with patch("research.gemini_pipeline.generate_content") as g:
            g.return_value = {"text": resp, "model": "m"}
            out, _ = _ask_pass(mat, "pricing", "focus", "KiwiCo",
                               item_id="kiwico", raw_dir=None)
        self.assertEqual(len(out["claims"]), 1)
        cl = out["claims"][0]
        self.assertEqual(len(cl["evidence_spans"]), 2)
        result = _match_claim_spans(
            cl, {"https://x.test": {"text": PAGE, "url": "https://x.test"}},
            source_url="https://x.test")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "multi_span")
        self.assertEqual(len(result[1]), 2)

    def test_e15_multi_source_provenance(self):
        """E15 (ISSUE-07): фрагменты с собственными source_url
        сопоставляются со своими страницами — multi-source, а не только
        multi-span одной страницы."""
        page_a = "Alpha source: The price is $39.95 per month for Koala."
        page_b = "Beta source: Koala Crate ships monthly to subscribers."
        pages = {
            "https://a.test": {"text": page_a, "url": "https://a.test"},
            "https://b.test": {"text": page_b, "url": "https://b.test"},
        }
        claim = {
            "quote": "The price is $39.95 per month",
            "evidence_spans": [
                {"quote": "The price is $39.95 per month", "source_url": "https://a.test"},
                {"quote": "Koala Crate ships monthly", "source_url": "https://b.test"},
            ],
        }
        result = _match_claim_spans(claim, pages, source_url="https://a.test")
        self.assertIsNotNone(result)
        mt, spans = result
        self.assertEqual(mt, "multi_span")
        self.assertEqual(spans[0]["source_url"], "https://a.test")
        self.assertEqual(spans[1]["source_url"], "https://b.test")
        # offsets — в пределах соответствующих страниц
        self.assertIn("$39.95",
                      page_a[spans[0]["start_offset"]:spans[0]["end_offset"]])
        self.assertIn("ships monthly",
                      page_b[spans[1]["start_offset"]:spans[1]["end_offset"]])

    def test_e15b_multi_source_unknown_url_drops(self):
        """E15b (ISSUE-07): фрагмент с незагруженной страницей — claim
        не принимается (None)."""
        pages = {"https://a.test": {"text": "Alpha text here for sure."}}
        claim = {
            "quote": "x",
            "evidence_spans": [
                {"quote": "Alpha text here for sure", "source_url": "https://a.test"},
                {"quote": "Beta text missing", "source_url": "https://b.test"},
            ],
        }
        self.assertIsNone(_match_claim_spans(claim, pages, source_url="https://a.test"))


    def test_e16_fuzzy_offsets_map_to_original_page(self):
        """E16 (BLOCKER-03): offsets fuzzy-совпадения отображаются на
        исходную страницу — указаны на реальный fuzzy-регион."""
        from difflib import SequenceMatcher
        quote = "The price is $39.95 per month for the Koala Crate plan"
        res = _match_span(quote, PAGE)
        self.assertIsNotNone(res)
        self.assertEqual(res["mode"], "fuzzy")
        s, e = res["start_offset"], res["end_offset"]
        self.assertLess(s, e)
        self.assertLessEqual(e, len(PAGE))
        # отображенный участок исходной страницы — именно fuzzy-регион:
        # его свёрнутое представление сохраняет ratio >= 0.85 с цитатой
        region = _fold(PAGE[s:e])
        ratio = SequenceMatcher(None, _fold(quote), region, autojunk=False).ratio()
        self.assertGreaterEqual(ratio, 0.85)
        self.assertIn("$39.95", PAGE[s:e])

    def test_e17_fuzzy_claim_not_in_dossier_integration(self):
        """E17 (BLOCKER-01): fuzzy-Claim проходит весь process_one() и
        НЕ попадает в итоговый dossier (полный интеграционный сценарий)."""
        import research.gemini_pipeline as gp
        _STAGE1_DROPPED.clear()
        _STAGE1_SECTION_FAILURES.clear()
        _STAGE1_JSON_DIAG.clear()
        exact_quotes = [
            "KiwiCo delivers monthly crates for children",
            "Ages 3-6 Play & Learn Koala Crate",
            "The price is $39.95 per month",
            "for the Koala Crate subscription",
        ]
        fuzzy_quote = "The price is $39.95 per month for the Koala Crate plan"
        cats = ["capability", "pricing", "limit", "caveat"]
        responses = []
        for i, cat in enumerate(cats):
            responses.append({
                "text": json.dumps({"claims": [
                    {"category": cat, "statement": f"Утверждение {i} верно",
                     "source_url": "https://kiwico.example/",
                     "quote": exact_quotes[i]},
                    {"category": cat, "statement": f"План {i} описан",
                     "source_url": "https://kiwico.example/",
                     "quote": fuzzy_quote},
                ]}),
                "model": "test-model",
            })
        queue_calls = []

        class FakeQueue:
            def claim_next(self):
                return {
                    "candidate_id": "cand-1", "name": "KiwiCo",
                    "url": "https://kiwico.example/",
                    "discovered_data": {"source_record": {
                        "id": "kiwico", "item_kind": "ai_service"}},
                }

            def set_status(self, cid, status, error=None):
                queue_calls.append((cid, status))

        with tempfile.TemporaryDirectory() as td:
            page = {"url": "https://kiwico.example/", "text": PAGE,
                    "text_length": len(PAGE)}
            with patch.object(gp, "CandidateQueue", lambda: FakeQueue()),                  patch.object(gp, "_active_profile", lambda: {
                     "profile_id": "test", "url_suffixes": [],
                     "external_sources": [], "passes": []}),                  patch.object(gp, "_fetch_with_fallback", lambda url: page),                  patch.object(gp, "generate_content", side_effect=responses),                  patch.object(gp, "app_data_root", lambda: Path(td)):
                rc = gp.process_one()
            self.assertEqual(rc, 0)
            self.assertEqual(queue_calls, [("cand-1", "needs_review")])
            runs = sorted((Path(td) / "kiwico" / "gemini-runs").iterdir())
            self.assertEqual(len(runs), 1)
            root = runs[0]
            # dossier: только exact-claim, fuzzy не попал
            dossier = json.loads(
                (root / "stage4-dossier.json").read_text(encoding="utf-8"))
            claims = dossier["candidateClaims"]
            self.assertEqual(len(claims), 4)
            self.assertTrue(all(not c["statement"].startswith("План")
                                for c in claims))
            # bundle тоже без fuzzy-claim, но с provenance
            bundle = json.loads(
                (root / "evidence-store-bundle.json").read_text(encoding="utf-8"))
            self.assertEqual(len(bundle["claims"]), 4)
            self.assertTrue(all("evidence_spans" in c for c in bundle["claims"]))
            # fuzzy-claim записан в диагностику отсея
            dropped = json.loads(
                (root / "dropped-claims.json").read_text(encoding="utf-8"))
            fuzzy_dropped = [d for d in dropped
                             if d.get("reason") == "quote_fuzzy_not_evidence"]
            self.assertEqual(len(fuzzy_dropped), 4)
            report = json.loads(
                (root / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["quote_match_types"]["fuzzy"], 4)
            self.assertEqual(report["quote_match_types"]["exact"], 4)
            self.assertEqual(report["claims_accepted_after_exact_quote_check"], 4)


def _fold(text: str) -> str:
    from research.gemini_pipeline import _fold_text
    return _fold_text(text)


# ---------------------------------------------------------------------------
# D01–D05: интеграционные тесты multi-span (Блок D)
# ---------------------------------------------------------------------------

class DTests(unittest.TestCase):
    """Интеграционные тесты FIX-EVIDENCE-01 архитектуры (Блок D).

    Прогоняют весь process_one() с multi-span claims и проверяют:
    2 spans на 1 URL, 2 URL, offsets, fuzzy≠evidence, provenance в
    bundle + verifier.
    """

    PAGE = (
        "KiwiCo delivers monthly crates for children. Ages 3-6 Play & Learn "
        "Koala Crate includes hands-on activities. The price is $39.95 per "
        "month for the Koala Crate subscription. Koala Crate ships monthly "
        "to subscribers across the region."
    )

    def _run_process(self, responses, pages, url_suffixes=None,
                     item_url="https://kiwico.example/", extra_urls=None):
        import research.gemini_pipeline as gp
        _STAGE1_DROPPED.clear()
        _STAGE1_SECTION_FAILURES.clear()
        _STAGE1_JSON_DIAG.clear()
        queue_calls = []

        class FakeQueue:
            def claim_next(self):
                rec = {
                    "id": "kiwico", "item_kind": "ai_service",
                }
                if extra_urls:
                    rec["extra_urls"] = list(extra_urls)
                return {
                    "candidate_id": "cand-1", "name": "KiwiCo",
                    "url": item_url,
                    "discovered_data": {"source_record": rec},
                }

            def set_status(self, cid, status, error=None):
                queue_calls.append((cid, status))

        with tempfile.TemporaryDirectory() as td:
            def _fetch(url):
                return pages.get(url, {"url": url, "text": self.PAGE,
                                       "text_length": len(self.PAGE)})
            # process_one вызывает generate_content по pass'ам (capability,
            # pricing, ...). Возвращаем один ответ на каждый вызов.
            def _gen(*args, **kwargs):
                return responses[0]
            with patch.object(gp, "CandidateQueue", lambda: FakeQueue()), \
                    patch.object(gp, "_active_profile", lambda: {
                        "profile_id": "test",
                        "url_suffixes": url_suffixes or [],
                        "external_sources": [], "passes": []}), \
                    patch.object(gp, "_fetch_with_fallback", _fetch), \
                    patch.object(gp, "generate_content", side_effect=_gen), \
                    patch.object(gp, "app_data_root", lambda: Path(td)):
                rc = gp.process_one()
                # Файлы читаем ВНУТРИ with-блока — TemporaryDirectory
                # удаляется по выходе.
                root = sorted((Path(td) / "kiwico" / "gemini-runs").iterdir())[0]
                out = {}
                for name in ("evidence-store-bundle.json", "stage4-dossier.json",
                             "report.json", "dropped-claims.json"):
                    p = root / name
                    if p.exists():
                        out[name] = json.loads(p.read_text(encoding="utf-8"))
                return rc, queue_calls, out, root

    def test_d01_two_spans_one_url(self):
        """D01: 2 spans на 1 URL — claim с 2 evidence_spans одной страницы
        принимается, provenance ведёт в bundle и verifier."""
        response = {
            "text": json.dumps({"claims": [{
                "category": "pricing", "statement": "Цена 39.95 в месяц",
                "source_url": "https://kiwico.example/",
                "quote": "The price is $39.95 per month",
                "evidence_spans": [
                    {"quote": "The price is $39.95 per month",
                     "source_url": "https://kiwico.example/"},
                    {"quote": "for the Koala Crate subscription",
                     "source_url": "https://kiwico.example/"},
                ],
            }]}),
            "model": "test-model",
        }
        pages = {"https://kiwico.example/": {
            "url": "https://kiwico.example/", "text": self.PAGE,
            "text_length": len(self.PAGE)}}
        rc, _, out, root = self._run_process([response], pages)
        self.assertEqual(rc, 0)
        bundle = out["evidence-store-bundle.json"]
        claim = bundle["claims"][0]
        self.assertEqual(len(claim["evidence_spans"]), 2)
        self.assertTrue(all(s["source_url"] == "https://kiwico.example/"
                            for s in claim["evidence_spans"]))
        # offsets — в пределах страницы
        for span in claim["evidence_spans"]:
            self.assertLessEqual(span["end_offset"], len(self.PAGE))
            self.assertIn(span["match_type"], ("exact", "fuzzy"))

    def test_d02_two_urls_multi_source(self):
        """D02: 2 URL — multi-source claim с фрагментами разных страниц."""
        response = {
            "text": json.dumps({"claims": [{
                "category": "capability", "statement": "Поставка ежемесячно",
                "source_url": "https://kiwico.example/",
                "quote": "KiwiCo delivers monthly crates for children",
                "evidence_spans": [
                    {"quote": "KiwiCo delivers monthly crates for children",
                     "source_url": "https://kiwico.example/"},
                    {"quote": "Koala Crate ships monthly to subscribers",
                     "source_url": "https://kiwico.example/pricing"},
                ],
            }]}),
            "model": "test-model",
        }
        pages = {
            "https://kiwico.example/": {
                "url": "https://kiwico.example/", "text": self.PAGE,
                "text_length": len(self.PAGE)},
            "https://kiwico.example/pricing": {
                "url": "https://kiwico.example/pricing",
                "text": "Koala Crate ships monthly to subscribers across the "
                        "region. Koala Crate ships monthly to subscribers "
                        "every month. Koala Crate ships monthly to subscribers "
                        "without interruption.",
                "text_length": 175},
        }
        rc, _, out, root = self._run_process(
            [response], pages, extra_urls=["https://kiwico.example/pricing"])
        self.assertEqual(rc, 0)
        bundle = out["evidence-store-bundle.json"]
        claim = bundle["claims"][0]
        self.assertEqual(len(claim["evidence_spans"]), 2)
        urls = {s["source_url"] for s in claim["evidence_spans"]}
        self.assertEqual(urls, {"https://kiwico.example/", "https://kiwico.example/pricing"})

    def test_d03_fuzzy_not_evidence(self):
        """D03: fuzzy — диагностика, не evidence. Fuzzy-claim не попадает
        в dossier как supported evidence."""
        fuzzy_quote = "The price is $39.95 per month for the Koala Crate plan"
        response = {
            "text": json.dumps({"claims": [
                {"category": "pricing", "statement": "Цена есть",
                 "source_url": "https://kiwico.example/",
                 "quote": "The price is $39.95 per month"},
                {"category": "capability", "statement": "План описан",
                 "source_url": "https://kiwico.example/",
                 "quote": fuzzy_quote},
            ]}),
            "model": "test-model",
        }
        pages = {"https://kiwico.example/": {
            "url": "https://kiwico.example/", "text": self.PAGE,
            "text_length": len(self.PAGE)}}
        rc, _, out, root = self._run_process([response], pages)
        self.assertEqual(rc, 0)
        dossier = out["stage4-dossier.json"]
        statements = [c["statement"] for c in dossier["candidateClaims"]]
        self.assertNotIn("План описан", statements)
        report = out["report.json"]
        self.assertGreaterEqual(report["quote_match_types"]["fuzzy"], 1)
        self.assertGreaterEqual(report["quote_match_types"]["exact"], 1)

    def test_d04_offsets_and_provenance_in_bundle(self):
        """D04: offsets и provenance сохраняются в bundle."""
        response = {
            "text": json.dumps({"claims": [{
                "category": "pricing", "statement": "Цена 39.95",
                "source_url": "https://kiwico.example/",
                "quote": "The price is $39.95 per month",
            }]}),
            "model": "test-model",
        }
        pages = {"https://kiwico.example/": {
            "url": "https://kiwico.example/", "text": self.PAGE,
            "text_length": len(self.PAGE)}}
        rc, _, out, root = self._run_process([response], pages)
        self.assertEqual(rc, 0)
        bundle = out["evidence-store-bundle.json"]
        claim = bundle["claims"][0]
        self.assertIn("evidence_spans", claim)
        span = claim["evidence_spans"][0]
        # offsets относятся к исходной странице
        s, e = span["start_offset"], span["end_offset"]
        self.assertLess(s, e)
        self.assertLessEqual(e, len(self.PAGE))
        self.assertIn("$39.95", self.PAGE[s:e])
        # provenance-ключ присутствует
        self.assertIn("source_url", span)
        self.assertEqual(span["source_url"], "https://kiwico.example/")

    def test_d05_provenance_reaches_verifier(self):
        """D05: provenance (evidence_spans) достигает semantic_verifier."""
        response = {
            "text": json.dumps({"claims": [{
                "category": "pricing", "statement": "Цена 39.95 в месяц",
                "source_url": "https://kiwico.example/",
                "quote": "The price is $39.95 per month",
                "evidence_spans": [
                    {"quote": "The price is $39.95 per month",
                     "source_url": "https://kiwico.example/"},
                ],
            }]}),
            "model": "test-model",
        }
        pages = {"https://kiwico.example/": {
            "url": "https://kiwico.example/", "text": self.PAGE,
            "text_length": len(self.PAGE)}}
        rc, _, out, root = self._run_process([response], pages)
        self.assertEqual(rc, 0)
        # verifier reads evidence_spans — проверяем через _row_for
        from research.semantic_verifier import _row_for
        bundle = out["evidence-store-bundle.json"]
        claim = bundle["claims"][0]
        # _row_for принимает evidence-map: id -> excerpt (str)
        evidence = {e["id"]: e.get("excerpt", "") for e in bundle.get("evidence", [])}
        row = _row_for(claim, evidence)
        self.assertIn("evidence_spans", row)
        self.assertTrue(row["evidence_spans"])


# ---------------------------------------------------------------------------
# S01–S07: semantic_verifier (Блок C)
# ---------------------------------------------------------------------------

class STests(unittest.TestCase):
    @staticmethod
    def _source_archive(run_dir, bundle):
        # CHECK-08: existing verifier tests need actual verified provenance,
        # not a mock that bypasses the new source-validation gate.
        from research.automatic_pipeline import write_raw_http
        url = bundle["sources"][0]["url"]
        text = " ".join(e["excerpt"] for e in bundle["evidence"]) + " Documented source content." * 12
        page = {"url":url,"requested_url":url,"final_url":url,"via":"direct",
                "raw_bytes":text.encode(),"text":text,"content_type":"text/plain",
                "http_status":200,"target_http_status":200,"proxy_http_status":None,
                "response_headers":{"Content-Type":"text/plain"}}
        raw = write_raw_http(run_dir,"verifier-fixture",page,"collected",run_dir.name)
        material = {"url":url,"requested_url":url,"final_url":url,"text":text,
                    "request_id":"verifier-fixture","run_id":run_dir.name,"usable":True,
                    "raw_http":{"attempt_id":raw["attempt_id"]}}
        (run_dir/"source-materials.json").write_text(json.dumps([material]))


    def test_s01_row_for_single_excerpt_backward_compatible(self):
        """S01: один excerpt — обратная совместимость."""
        c = {"id": "c1", "category": "pricing", "statement": "s",
             "evidenceIds": ["e1"]}
        row = _row_for(c, {"e1": "The price is $39.95 per month"})
        self.assertEqual(row["excerpt"], "The price is $39.95 per month")

    def test_s02_row_for_all_evidence_spans(self):
        """S02: все найденные фрагменты evidence_spans[] передаются."""
        c = {"id": "c1", "category": "pricing", "statement": "s",
             "evidenceIds": ["e1"],
             "evidence_spans": [{"normalized_quote": "fragment one"},
                                {"normalized_quote": "fragment two"}]}
        row = _row_for(c, {"e1": "The price is $39.95 per month"})
        self.assertIn("fragment one", row["excerpt"])
        self.assertIn("fragment two", row["excerpt"])
        self.assertIn("The price is $39.95 per month", row["excerpt"])
        self.assertEqual(len(row["evidence_spans"]), 3)

    def test_s03_row_for_merges_spans_and_ids(self):
        """S03: evidenceIds-excerpts и spans объединяются без дубликатов."""
        c = {"id": "c1", "category": "pricing", "statement": "s",
             "evidenceIds": ["e1"],
             "evidence_spans": [{"normalized_quote": "The price is $39.95 per month"}]}
        row = _row_for(c, {"e1": "The price is $39.95 per month"})
        # одинаковый фрагмент не дублируется
        self.assertEqual(row["excerpt"].count("The price is $39.95 per month"), 1)

    def test_s04_assess_one_numbers_downgrade(self):
        """S04: жёсткая проверка чисел — пропущенное число в excerpt
        спускает entailed → inconclusive."""
        c = {"id": "c1", "statement": "Стоимость 39.95 долларов", "evidenceIds": ["e1"]}
        rec = {"verdict": "entailed", "reason": "ok"}
        out = _assess_one(c, rec, {"e1": "Стоимость 39.95 долларов"})
        self.assertEqual(out["verdict"], "entailed")
        c2 = {"id": "c2", "statement": "Стоимость 50 долларов", "evidenceIds": ["e1"]}
        out2 = _assess_one(c2, rec, {"e1": "Стоимость 39.95 долларов"})
        self.assertEqual(out2["verdict"], "inconclusive")

    def test_s05_verify_prompt_includes_evidence_spans(self):
        """S05: промпт содержит все фрагменты evidence_spans."""
        rows = [{
            "id": "c1", "cat": "pricing", "statement": "s",
            "excerpt": "a | b",
            "evidence_spans": [{"quote": "a"}, {"quote": "b"}],
        }]
        prompt = build_verify_prompt(rows)
        payload = prompt.split("\n", 1)[1]
        self.assertIn('"evidence_spans"', payload)
        self.assertIn("a", payload)
        self.assertIn("b", payload)

    def test_s06_verify_run_dir_diagnostics(self):
        """S06: claim без вердикта в чанке → assessment_failed (диагностика),
        оцененные claim — в assessments."""
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td)
            bundle = {
                "sources": [{"id": "s1", "url": "https://example.com"}],
                "claims": [
                    {"id": "c1", "category": "pricing", "statement": "Цена есть",
                     "evidenceIds": ["e1"]},
                    {"id": "c2", "category": "capability", "statement": "Функция есть",
                     "evidenceIds": ["e1"]},
                ],
                "evidence": [{"id": "e1", "sourceId": "s1",
                              "excerpt": "The price is $39.95 per month"}],
            }
            self._source_archive(run_dir,bundle)
            (run_dir / "evidence-store-bundle.json").write_text(
                json.dumps(bundle, ensure_ascii=False), encoding="utf-8"
            )
            results = {"results": [{"id": "c1", "verdict": "entailed", "reason": "ok"}]}
            with patch("research.semantic_verifier.generate_content") as g:
                g.return_value = {"text": json.dumps(results), "model": "m"}
                out_path = verify_run_dir(run_dir)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertIn("c1", data["assessments"])
            self.assertIn("c2", data["diagnostics"])
            self.assertEqual(data["diagnostics"]["c2"]["status"], "assessment_failed")

    def test_s07_diagnostics_separate_from_verdicts(self):
        """S07: диагностические статусы не меняют контракт — в assessments
        только entailed/inconclusive/contradicted; roundtrip сохраняет
        diagnostics отдельно."""
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td)
            bundle = {
                "sources": [{"id": "s1", "url": "https://example.com"}],
                "claims": [
                    {"id": "c1", "category": "pricing", "statement": "Цена есть",
                     "evidenceIds": ["e1"]},
                ],
                "evidence": [{"id": "e1", "sourceId": "s1",
                              "excerpt": "The price is $39.95 per month"}],
            }
            self._source_archive(run_dir,bundle)
            (run_dir / "evidence-store-bundle.json").write_text(
                json.dumps(bundle, ensure_ascii=False), encoding="utf-8"
            )
            with patch("research.semantic_verifier.generate_content") as g:
                g.return_value = {"text": '{"results": []}', "model": "m"}
                out_path = verify_run_dir(run_dir)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            allowed = {"entailed", "inconclusive", "contradicted"}
            for verdict in data["assessments"].values():
                self.assertIn(verdict["verdict"], allowed)
            # c1 не оценен — диагностический статус отдельно
            self.assertEqual(data["diagnostics"]["c1"]["status"], "assessment_failed")
            # roundtrip
            state = _read_existing(run_dir)
            self.assertEqual(state["diagnostics"]["c1"]["status"], "assessment_failed")

    def test_s08_reverify_force_recomputes(self):
        """S08 (BLOCKER-04): force=True (--reverify) не падает по
        отсутствующему ключу и пересчитает вердикты."""
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td)
            bundle = {
                "sources": [{"id": "s1", "url": "https://example.com"}],
                "claims": [
                    {"id": "c1", "category": "pricing", "statement": "Цена есть",
                     "evidenceIds": ["e1"]},
                ],
                "evidence": [{"id": "e1", "sourceId": "s1",
                              "excerpt": "The price is $39.95 per month"}],
            }
            self._source_archive(run_dir,bundle)
            (run_dir / "evidence-store-bundle.json").write_text(
                json.dumps(bundle, ensure_ascii=False), encoding="utf-8"
            )
            results = {"results": [{"id": "c1", "verdict": "entailed", "reason": "ok"}]}
            with patch("research.semantic_verifier.generate_content") as g:
                g.return_value = {"text": json.dumps(results), "model": "m"}
                out1 = verify_run_dir(run_dir)
            data1 = json.loads(out1.read_text(encoding="utf-8"))
            self.assertIn("c1", data1["assessments"])
            # force-пересчёт: старые вердикты не читаются, заново оцениваются
            with patch("research.semantic_verifier.generate_content") as g2:
                g2.return_value = {"text": json.dumps(results), "model": "m"}
                out2 = verify_run_dir(run_dir, force=True)
            data2 = json.loads(out2.read_text(encoding="utf-8"))
            self.assertIn("c1", data2["assessments"])
            self.assertEqual(data2["assessments"]["c1"]["verdict"], "entailed")
            self.assertEqual(data2["counts"].get("entailed"), 1)

    def test_s09_bundle_provenance_reaches_verifier(self):
        """S09 (ISSUE-08): bundle-claim несёт структурированную provenance;
        _row_for передаёт её верификатору (не только тексты excerpt)."""
        from research.gemini_pipeline import _enrich_bundle_provenance
        accepted = [{
            "category": "pricing", "statement": "Цена есть",
            "source_url": "https://x.test",
            "matched_quote": "The price is $39.95 per month",
            "evidence_spans": [{
                "span_id": "span-0", "source_url": "https://x.test",
                "final_url": "https://x.test", "raw_response_id": "hash123",
                "original_quote": "The price is $39.95 per month",
                "normalized_quote": "The price is $39.95 per month",
                "start_offset": 0, "end_offset": 28, "match_type": "exact",
                "heading": "# Pricing", "section": "pricing",
            }],
        }]
        bundle = {
            "claims": [
                {"id": "c1", "category": "pricing", "statement": "Цена есть",
                 "evidenceIds": ["e1"]},
            ],
            "evidence": [{"id": "e1", "excerpt": "The price is $39.95 per month"}],
        }
        _enrich_bundle_provenance(bundle, accepted)
        cl = bundle["claims"][0]
        self.assertEqual(len(cl["evidence_spans"]), 1)
        self.assertEqual(cl["evidence_spans"][0]["heading"], "# Pricing")
        self.assertEqual(cl["evidence_spans"][0]["raw_response_id"], "hash123")
        row = _row_for(cl, {})
        self.assertIn("The price is $39.95 per month", row["excerpt"])
        self.assertEqual(len(row["evidence_spans"]), 1)
        # ISSUE-08: в row верификатора сохраняется ПОЛНАЯ provenance,
        # а не только текст фрагмента
        span = row["evidence_spans"][0]
        self.assertEqual(span["quote"], "The price is $39.95 per month")
        self.assertEqual(span["source_url"], "https://x.test")
        self.assertEqual(span["final_url"], "https://x.test")
        self.assertEqual(span["raw_response_id"], "hash123")
        self.assertEqual(span["start_offset"], 0)
        self.assertEqual(span["end_offset"], 28)
        self.assertEqual(span["heading"], "# Pricing")
        self.assertEqual(span["match_type"], "exact")

    def test_s07b_finalize_not_assessed(self):
        """S07b: claim, не дошедший до оценки, получает not_assessed."""
        pending = [{"id": "cX", "category": "pricing", "statement": "s",
                    "evidenceIds": ["e1"]}]
        diag, counts = _finalize_diagnostics([], {"cX": {"verdict": "entailed"}}, {})
        self.assertEqual(counts, {})
        diag2, counts2 = _finalize_diagnostics(pending, {}, {})
        self.assertEqual(diag2["cX"]["status"], "not_assessed")
        self.assertEqual(counts2, {"not_assessed": 1})


if __name__ == "__main__":
    unittest.main()
