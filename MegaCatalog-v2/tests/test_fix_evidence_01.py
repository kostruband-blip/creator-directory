"""FIX-EVIDENCE-01: безопасная обработка JSON, multi-span evidence,
диагностика семантического верификатора.

Тесты чистые (без сетевых вызовов): generate_content mocked для J06/S06.
Обязательные проверки:
- J01–J06 — raw-сохранение, строгий режим, retry ≤2, изоляция секций;
- E01–E10 — multi-span evidence_spans[], типы совпадений, без склеивания;
- S01–S07 — все фрагменты на оценку, диагностические статусы отдельно.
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


def _fold(text: str) -> str:
    from research.gemini_pipeline import _fold_text
    return _fold_text(text)


# ---------------------------------------------------------------------------
# S01–S07: semantic_verifier (Блок C)
# ---------------------------------------------------------------------------

class STests(unittest.TestCase):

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
                "claims": [
                    {"id": "c1", "category": "pricing", "statement": "Цена есть",
                     "evidenceIds": ["e1"]},
                    {"id": "c2", "category": "capability", "statement": "Функция есть",
                     "evidenceIds": ["e1"]},
                ],
                "evidence": [{"id": "e1", "excerpt": "The price is $39.95 per month"}],
            }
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
                "claims": [
                    {"id": "c1", "category": "pricing", "statement": "Цена есть",
                     "evidenceIds": ["e1"]},
                ],
                "evidence": [{"id": "e1", "excerpt": "The price is $39.95 per month"}],
            }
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
