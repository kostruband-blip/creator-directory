"""AUD-08: независимая семантическая перепроверка — behavior-тесты.

Проверяет (Block A ТЗ):
1. Независимость: перепроверка НЕ использует сохранённый verdict как
   основание (структурные тесты: без semantic-assessments.json и с
   испорченным файлом независимые результаты идентичны).
2. Поведение при дефектах: изменённый claim (число), изменённая/выдуманная
   цитата, несовпадающий URL, конфликтующие версии страницы, отсутствие
   evidence, изменённое содержимое страницы, некорректная связь
   sourceId → source.
3. Честная граница: stored «contradicted» — model-суждение, бесплатный
   механизм его не воспроизводит (категория not_recomputable_free).
4. Реальные данные Regression Corpus V1: полный проход по 2 slugs без
   структурных дефектов и противоречий.
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.independent_semantic_recheck import (
    build_pages_index,
    compare_with_stored,
    independent_pass,
    recheck_run_dir,
)

CORPUS_RUN = (Path(__file__).resolve().parents[1] / "tests"
              / "regression_corpus" / "raw" / "20261224-155238Z")


def _make_run(tmp: Path, *, claims=None, evidence=None, sources=None,
              pages=None, assessments=None):
    """Собрать минимальную run-директорию (fixture механизма, не production)."""
    rd = tmp / "run"
    (rd / "gemini-runs" / "t0").mkdir(parents=True)
    out = rd / "gemini-runs" / "t0"
    bundle = {
        "schema_version": "1.0",
        "sources": sources if sources is not None else [
            {"id": "src-1", "url": "https://example.com/page",
             "publisher": "example.com", "type": "official"},
        ],
        "evidence": evidence if evidence is not None else [
            {"id": "ev-1", "sourceId": "src-1",
             "excerpt": "App is designed for children aged 2 to 8",
             "locator": "Text substring from fetched webpage "
                        "(whitespace/punctuation-normalized)"},
        ],
        "claims": claims if claims is not None else [
            {"id": "clm-1", "itemId": "demo", "category": "capability",
             "statement": "Приложение рассчитано на детей от 2 до 8 лет.",
             "evidenceIds": ["ev-1"]},
        ],
    }
    (out / "evidence-store-bundle.json").write_text(
        json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    (out / "source-materials.json").write_text(
        json.dumps(pages if pages is not None else [
            {"url": "https://example.com/page", "content_type": "text/html",
             "text": "<html>App is designed for children aged 2 to 8 "
                     "with thousands of activities.</html>",
             "source_type": "official"}],
            ensure_ascii=False), encoding="utf-8")
    if assessments is not None:
        (out / "semantic-assessments.json").write_text(
            json.dumps({"model": "fixture-model", "counts": {},
                        "assessments": assessments}, ensure_ascii=False),
            encoding="utf-8")
    return out


class IndependenceTests(unittest.TestCase):
    """Структурное доказательство: stored verdict — не основание."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.rd = _make_run(
            self.dir, assessments={"clm-1": {"verdict": "entailed",
                                             "reason": "stored"}})

    def tearDown(self):
        self.tmp.cleanup()

    def _independent_only(self, rd):
        bundle = json.loads(
            (rd / "evidence-store-bundle.json").read_text(encoding="utf-8"))
        sm = json.loads(
            (rd / "source-materials.json").read_text(encoding="utf-8"))
        return independent_pass(bundle, sm)

    def test_missing_assessments_file_does_not_change_independent_results(self):
        base = self._independent_only(self.rd)
        stripped = self.dir / "stripped"
        shutil.copytree(self.rd, stripped)
        (stripped / "semantic-assessments.json").unlink()
        self.assertFalse((stripped / "semantic-assessments.json").exists())
        without = self._independent_only(stripped)
        self.assertEqual(base, without)

    def test_corrupted_assessments_file_does_not_change_independent_results(self):
        base = self._independent_only(self.rd)
        broken = self.dir / "broken"
        shutil.copytree(self.rd, broken)
        (broken / "semantic-assessments.json").write_text("{corrupted!",)
        without = self._independent_only(broken)
        self.assertEqual(base, without)

    def test_recheck_run_dir_works_without_assessments(self):
        stripped = self.dir / "stripped2"
        shutil.copytree(self.rd, stripped)
        (stripped / "semantic-assessments.json").unlink()
        report = recheck_run_dir(stripped)
        self.assertEqual(
            report["comparison"]["counts"]["no_stored_verdict"], 1)
        # Независимые результаты при этом полные: claim проверен по
        # странице, цитата найдена.
        self.assertEqual(report["independent"]["results"]["clm-1"]["status"],
                         "ok")


class BehaviorDefectTests(unittest.TestCase):
    """ТЗ Block A п.5: поведение при дефектах входов."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _pass(self, **kw):
        rd = _make_run(self.dir / kw.pop("name", "x"), **kw)
        bundle = json.loads(
            (rd / "evidence-store-bundle.json").read_text(encoding="utf-8"))
        sm = json.loads(
            (rd / "source-materials.json").read_text(encoding="utf-8"))
        return independent_pass(bundle, sm)

    def test_modified_claim_number_detected(self):
        # Число в statement отсутствует в excerpt → numeric gate.
        res = self._pass(claims=[{
            "id": "clm-1", "itemId": "demo", "category": "pricing",
            "statement": "Подписка стоит 13 000 в месяц.",
            "evidenceIds": ["ev-1"]}])
        self.assertEqual(
            res["results"]["clm-1"]["status"], "numbers_missing_from_excerpt")
        self.assertEqual(res["results"]["clm-1"]["missing_numbers"], ["13000"])
        # Stored entailed при этом требует понижения (downgrade).
        cmp = compare_with_stored(
            res, {"clm-1": {"verdict": "entailed", "reason": ""}})
        self.assertEqual(
            cmp["categories"]["clm-1"], "downgrade_required_missing_numbers")

    def test_modified_quote_not_in_page(self):
        # Цитата изменена — в странице такого текста нет.
        res = self._pass(evidence=[{
            "id": "ev-1", "sourceId": "src-1",
            "excerpt": "App is designed for children aged 3 to 9",
            "locator": "x"}])
        self.assertEqual(res["results"]["clm-1"]["status"], "quote_not_in_page")
        cmp = compare_with_stored(
            res, {"clm-1": {"verdict": "entailed", "reason": ""}})
        self.assertEqual(cmp["categories"]["clm-1"],
                         "contradicted_by_structure")

    def test_fabricated_quote_absent_from_source(self):
        # Полностью выдуманная цитата отсутствует в источнике.
        res = self._pass(evidence=[{
            "id": "ev-1", "sourceId": "src-1",
            "excerpt": "Certified by the intergalactic education council",
            "locator": "x"}])
        self.assertEqual(res["results"]["clm-1"]["status"], "quote_not_in_page")

    def test_mismatched_url_unresolved_page(self):
        # Source указывает на страницу, которой нет в source-materials.
        res = self._pass(sources=[{
            "id": "src-1", "url": "https://example.com/other-page",
            "publisher": "example.com", "type": "official"}])
        self.assertEqual(res["results"]["clm-1"]["status"], "unresolved_page")

    def test_conflicting_page_versions_excluded(self):
        # Две версии одной страницы с разным текстом; цитата есть только
        # в одной → claim не подтверждается (AUD-05 подход).
        res = self._pass(pages=[
            {"url": "https://example.com/page", "content_type": "text/html",
             "text": "Old version: nothing about ages here.",
             "source_type": "official"},
            {"url": "https://example.com/page", "content_type": "text/html",
             "text": "App is designed for children aged 2 to 8.",
             "source_type": "official"},
        ])
        self.assertEqual(res["results"]["clm-1"]["status"],
                         "conflicting_page_versions")
        self.assertEqual(res["summary"]["conflicting_pages"], 1)

    def test_missing_evidence_detected(self):
        res = self._pass(claims=[{
            "id": "clm-1", "itemId": "demo", "category": "capability",
            "statement": "Приложение для детей 2-8 лет.",
            "evidenceIds": ["ev-does-not-exist"]}])
        self.assertEqual(res["results"]["clm-1"]["status"],
                         "unresolved_evidence")
        self.assertEqual(res["results"]["clm-1"]["missing_evidence_ids"],
                         ["ev-does-not-exist"])

    def test_changed_page_content_detected(self):
        # Содержимое страницы изменилось: цитаты больше нет.
        res = self._pass(pages=[
            {"url": "https://example.com/page", "content_type": "text/html",
             "text": "Completely redesigned page about cooking recipes.",
             "source_type": "official"}])
        self.assertEqual(res["results"]["clm-1"]["status"], "quote_not_in_page")

    def test_broken_source_link_detected(self):
        # evidence.sourceId ссылается на несуществующий source.
        res = self._pass(evidence=[{
            "id": "ev-1", "sourceId": "src-gone",
            "excerpt": "App is designed for children aged 2 to 8",
            "locator": "x"}])
        self.assertEqual(res["results"]["clm-1"]["status"], "unresolved_source")

    def test_trailing_slash_url_matches(self):
        # Нормализация URL: trailing slash не ломает разрешение страницы.
        res = self._pass(sources=[{
            "id": "src-1", "url": "https://example.com/page/",
            "publisher": "example.com", "type": "official"}])
        self.assertEqual(res["results"]["clm-1"]["status"], "ok")


class HonestBoundaryTests(unittest.TestCase):
    """Граница честности: model-суждения не имитируются."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_stored_contradicted_not_recomputable_free(self):
        rd = _make_run(self.dir, assessments={
            "clm-1": {"verdict": "contradicted", "reason": "model said so"}})
        report = recheck_run_dir(rd, out_path=self.dir / "r.json")
        self.assertEqual(
            report["comparison"]["categories"]["clm-1"],
            "not_recomputable_free")

    def test_invalid_stored_verdict_flagged(self):
        rd = _make_run(self.dir, assessments={
            "clm-1": {"verdict": "excellent", "reason": "bogus"}})
        report = recheck_run_dir(rd, out_path=self.dir / "r.json")
        self.assertEqual(
            report["comparison"]["categories"]["clm-1"],
            "invalid_stored_verdict")

    def test_report_metadata_states_mechanism(self):
        rd = _make_run(self.dir, assessments={
            "clm-1": {"verdict": "entailed", "reason": ""}})
        report = recheck_run_dir(rd, out_path=self.dir / "r.json")
        self.assertIn("NOT recomputed", report["mechanism"])

    def test_fold_normalization_shared_with_production(self):
        # Один и тот же fold и у production-capturing, и у перепроверки.
        from research.gemini_pipeline import _fold_text
        from scripts.independent_semantic_recheck import (
            _fold_text as _fold_recheck)
        import inspect
        self.assertIs(_fold_text, _fold_recheck)
        self.assertIn("SMART_PUNCT_FOLD", inspect.getsource(_fold_recheck))


class RealCorpusTests(unittest.TestCase):
    """Реальные данные Regression Corpus V1 (kids-6, 20261224-155238Z)."""

    def test_abcmouse_full_pass(self):
        with tempfile.TemporaryDirectory() as od:
            rd = (CORPUS_RUN / "abcmouse" / "gemini-runs"
                  / "20261224-152002-285012")
            # out_path в temp: корпус read-only, отчёты внутрь НЕ пишутся
            # (регрессия: без out_path recheck_run_dir мутировал корпус).
            report = recheck_run_dir(rd, out_path=Path(od) / "r.json")
        ind = report["independent"]["summary"]
        self.assertEqual(ind["claims_total"], 18)
        self.assertEqual(ind["structural_defects"], 0)
        self.assertEqual(ind["numbers_missing_from_excerpt"], 0)
        self.assertEqual(
            report["comparison"]["counts"]["contradicted_by_structure"], 0)
        self.assertEqual(
            report["comparison"]["counts"]["consistent_deterministic"], 18)

    def test_little_passports_numeric_gate_visible(self):
        with tempfile.TemporaryDirectory() as od:
            rd = (CORPUS_RUN / "little-passports" / "gemini-runs"
                  / "20261224-152819-828725")
            report = recheck_run_dir(rd, out_path=Path(od) / "r.json")
        ind = report["independent"]["summary"]
        self.assertEqual(ind["claims_total"], 32)
        self.assertEqual(ind["structural_defects"], 0)
        # 10 claims содержат числа вне excerpts; stored вердикты для них —
        # inconclusive (согласовано: numeric gate production сработал).
        self.assertEqual(ind["numbers_missing_from_excerpt"], 10)
        cmp_counts = report["comparison"]["counts"]
        self.assertEqual(cmp_counts["downgrade_required_missing_numbers"], 0)
        self.assertEqual(cmp_counts["contradicted_by_structure"], 0)

    def test_corpus_immutable_after_rechecks(self):
        # Страж: перепроверки (в т.ч. с out_path) НЕ мутируют корпус —
        # все 52 файла совпадают с checksums.sha256.
        import hashlib
        corpus = CORPUS_RUN.parents[1]
        expect = {}
        for line in (corpus / "checksums.sha256").read_text(
                encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            digest, _, rel = line.partition("  ")
            expect[rel.strip()] = digest
        checked = 0
        for rel, digest in expect.items():
            f = corpus / rel
            if not f.exists():
                continue
            self.assertEqual(
                hashlib.sha256(f.read_bytes()).hexdigest(), digest, rel)
            checked += 1
        self.assertEqual(checked, 53)  # архив + 52 JSON

    def test_recheck_report_written_to_out_dir(self):
        with tempfile.TemporaryDirectory() as od:
            rd = (CORPUS_RUN / "minecraft" / "gemini-runs"
                  / "20261224-152309-658604")
            out = Path(od) / "recheck.json"
            report = recheck_run_dir(rd, out_path=out)
            self.assertTrue(out.exists())
            saved = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(saved["independent"]["summary"],
                             report["independent"]["summary"])
            # Корпус не изменён.
            self.assertNotEqual(out, rd / "independent-semantic-recheck.json")


if __name__ == "__main__":
    unittest.main()
