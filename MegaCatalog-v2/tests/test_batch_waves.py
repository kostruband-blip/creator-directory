"""Тесты волн партии (scripts/batch_waves.py) на реальных форматах очереди, отчётов и архива.

Внешние этапы (enqueue_batch, process-one, run-draft-pipeline, финальная выкладка) заменены
контролируемыми заглушками; сеть, Gemini, деплой не вызываются. Чтение draft-report.json,
очередь (queue.json), архив rejected-runs и решение decideApproval (node) — реальные.
"""
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from scripts import batch_waves as bw


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def approve_report(slug, run_id):
    return {
        "slug": slug, "runId": run_id, "evaluatedAt": _now(), "status": "AUTO_APPROVED",
        "seoDecision": "APPROVE", "qualityGateDecision": "APPROVE", "indexabilityPassed": True,
        "semanticVerifierFailed": False, "publishable": True, "editorial_status": "ok",
    }


def reject_report(slug, run_id):
    return {
        "slug": slug, "runId": run_id, "evaluatedAt": _now(), "status": "QUARANTINED",
        "seoDecision": "REJECT", "qualityGateDecision": "REJECT", "indexabilityPassed": False,
        "semanticVerifierFailed": False, "seoReasons": ["Synthetic item"],
        "qualityGateReasons": ["Synthetic item"],
    }


def revise_report(slug, run_id):
    r = approve_report(slug, run_id)
    r.update({"status": "QUARANTINED", "seoDecision": "REVISE", "qualityGateDecision": "REVISE",
              "seoReasons": ["Required sections lacking supported Claim coverage: pricing"]})
    return r


class FakeRunner(bw.SubprocessRunner):
    """Заглушки внешних этапов; очередь, отчёты, архив — реальные файлы."""

    def __init__(self, data, enqueue_batches, scenario, *, process_rc=None, finalize_fail=False):
        super().__init__(data, python="python3")
        self.enqueue_batches = [list(b) for b in enqueue_batches]
        self.scenario = scenario          # slug -> callable(run_id) -> report | "MISSING" | "INVALID" | dict
        self.process_rc = process_rc or {}
        self.finalize_fail = finalize_fail
        self.calls = []
        self.finalize_calls = 0

    def _write_queue_items(self, new_items):
        raw, items = self._queue_items()
        if raw is None:
            raw = {"schema": "candidate-queue-v1", "items": items}
        raw["items"] = items + new_items
        self.queue_path.parent.mkdir(parents=True, exist_ok=True)
        self.queue_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

    def enqueue(self, count):
        self.calls.append(("enqueue", count))
        batch = self.enqueue_batches.pop(0) if self.enqueue_batches else []
        _, items = self._queue_items()
        known = {str(x.get("slug")) for x in items}
        new = [{"candidate_id": f"cid-{s}", "slug": s, "name": s, "url": f"https://{s}.example/",
                "status": "queued"} for s in batch if s not in known]
        if new:
            self._write_queue_items(new)
        self.enqueue_stats = {"added": len(new)}
        return len(new)

    def process_one(self, candidate_id):
        slug = candidate_id[len("cid-"):]
        self.calls.append(("process_one", slug))
        _, items = self._queue_items()
        for x in items:
            if x.get("candidate_id") == candidate_id:
                x["status"] = "dossier_created"
        raw, _ = self._queue_items()
        self._write_queue(raw, items)
        rc = self.process_rc.get(slug, 0)
        if rc == 0:
            rid = "20261231-000000-" + slug
            run = self.research_dir / slug / "gemini-runs" / rid
            run.mkdir(parents=True, exist_ok=True)
            (run / "evidence-store-bundle.json").write_text("{}", encoding="utf-8")
        return rc

    def prepare(self, slugs):
        self.calls.append(("prepare", tuple(slugs)))

    def run_draft(self, slugs):
        self.calls.append(("run_draft", tuple(slugs)))
        for slug in slugs:
            runs = sorted((self.research_dir / slug / "gemini-runs").iterdir())
            rid = runs[-1].name
            outcome = self.scenario[slug](rid)
            path = runs[-1] / "draft-report.json"
            if outcome == "MISSING":
                continue
            if outcome == "INVALID":
                path.write_text("{not json", encoding="utf-8")
            else:
                path.write_text(json.dumps(outcome, ensure_ascii=False), encoding="utf-8")
        return 0

    def finalize(self):
        self.finalize_calls += 1
        self.calls.append(("finalize",))
        if self.finalize_fail:
            raise bw.CriticalStageError("final step failed: export")


def _cfg(target=2, waves=3, cands=None):
    return {"target": target, "max_waves": waves,
            "max_candidates": cands if cands is not None else target * 3}


class BatchWaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.registry_path = self.data / "runs" / "t" / "registry.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, runner, cfg, *, refill=True):
        registry = bw.RunRegistry(self.registry_path)
        logs = []
        summary = bw.run_batch(cfg, runner, registry, refill=refill, log=logs.append)
        return summary, registry, logs

    def _rejected_dirs(self):
        root = self.data / "rejected-runs"
        return sorted(p for p in root.glob("*/*") if p.is_dir()) if root.exists() else []

    # --- волны: отказ, архив, без повторной обработки, суммирование, один финал
    def test_two_waves_reject_is_archived_and_not_reprocessed(self):
        scenario = {"alpha": lambda rid: approve_report("alpha", rid),
                    "beta": lambda rid: reject_report("beta", rid),
                    "gamma": lambda rid: approve_report("gamma", rid)}
        runner = FakeRunner(self.data, [["alpha", "beta"], ["gamma"]], scenario)
        summary, registry, _ = self._run(runner, _cfg(target=2, waves=3, cands=10))

        self.assertEqual(summary["stop_reason"], "target_reached")
        self.assertEqual(summary["new_auto_approved"], 2)
        self.assertEqual(summary["new_auto_approved_slugs"], ["alpha", "gamma"])
        self.assertEqual(summary["waves"], 2)
        # beta: окончательный REJECT перенесён в rejected-runs до следующего добора
        self.assertFalse((self.data / "research" / "beta").exists())
        archived = self._rejected_dirs()
        self.assertEqual([p.name for p in archived], ["beta"])
        self.assertTrue(list((archived[0] / "gemini-runs").glob("*/draft-report.json")))
        self.assertTrue((archived[0] / "rejection-diagnostics.json").exists())
        # каждый slug процессирован ровно один раз; beta не возвращалась во вторую волну
        processed = [c[1] for c in runner.calls if c[0] == "process_one"]
        self.assertEqual(processed, ["alpha", "beta", "gamma"])
        # экспорт и сборка (финал) ровно один раз
        self.assertEqual(runner.finalize_calls, 1)
        # run-draft вызывался только для новых slug каждой волны
        drafts = [c[1] for c in runner.calls if c[0] == "run_draft"]
        self.assertEqual(drafts, [("alpha", "beta"), ("gamma",)])
        self.assertEqual(registry.state("alpha"), "auto_approved")
        self.assertEqual(registry.state("beta"), "rejected")

    def test_budget_exceeded_stops_and_finalizes_partial_once(self):
        scenario = {s: (lambda s: (lambda rid: revise_report(s, rid)))(s) for s in ("a1", "a2", "a3", "a4")}
        runner = FakeRunner(self.data, [["a1", "a2", "a3", "a4"]], scenario)
        summary, registry, _ = self._run(runner, _cfg(target=5, waves=5, cands=2))
        self.assertEqual(summary["stop_reason"], "max_candidates_reached")
        self.assertEqual(summary["attempts"], 2)
        self.assertEqual(summary["new_auto_approved"], 0)
        self.assertEqual([c[1] for c in runner.calls if c[0] == "process_one"], ["a1", "a2"])
        self.assertEqual(runner.finalize_calls, 1)
        self.assertEqual(registry.state("a3"), "queued")  # не списана попытка → не обработана
        self.assertEqual(self._rejected_dirs(), [])  # REVISE не архивируется

    def test_waves_exhausted_partial_result_is_finalized(self):
        scenario = {"b1": lambda rid: approve_report("b1", rid)}
        runner = FakeRunner(self.data, [["b1"], [], []], scenario)
        summary, _, _ = self._run(runner, _cfg(target=5, waves=1, cands=15))
        self.assertEqual(summary["stop_reason"], "max_waves_reached")
        self.assertEqual(summary["new_auto_approved"], 1)
        self.assertEqual(runner.finalize_calls, 1)

    # --- отчёты: отсутствующий, битый, верификатор, REVISE, устаревший
    def _single(self, outcome):
        runner = FakeRunner(self.data, [["x1"]], {"x1": outcome})
        summary, registry, _ = self._run(runner, _cfg(target=1, waves=1, cands=3))
        return summary, registry, runner

    def test_missing_report_is_failed_not_rejected(self):
        summary, registry, _ = self._single(lambda rid: "MISSING")
        self.assertEqual(registry.state("x1"), "failed")
        self.assertEqual(self._rejected_dirs(), [])
        self.assertEqual(summary["failed"], ["x1"])

    def test_broken_json_is_failed_not_rejected(self):
        summary, registry, _ = self._single(lambda rid: "INVALID")
        self.assertEqual(registry.state("x1"), "failed")
        self.assertEqual(self._rejected_dirs(), [])

    def test_semantic_verifier_failure_is_unresolved_not_rejected(self):
        def svf(rid):
            r = reject_report("x1", rid)
            r.update({"semanticVerifierFailed": True, "seoDecision": "APPROVE",
                      "qualityGateDecision": "APPROVE", "indexabilityPassed": True})
            return r
        summary, registry, _ = self._single(svf)
        self.assertEqual(registry.state("x1"), "unresolved")
        self.assertEqual(self._rejected_dirs(), [])

    def test_revise_is_unresolved_not_rejected(self):
        summary, registry, _ = self._single(lambda rid: revise_report("x1", rid))
        self.assertEqual(registry.state("x1"), "unresolved")
        self.assertEqual(self._rejected_dirs(), [])

    def test_stale_report_from_other_run_is_failed(self):
        summary, registry, _ = self._single(lambda rid: approve_report("x1", "old-run"))
        self.assertEqual(registry.state("x1"), "failed")

    def test_attempt_without_new_run_does_not_read_old_approved_report(self):
        # Регрессия: попытка не создала новый каталог запуска, а в каталоге прошлого
        # запуска лежит валидный AUTO_APPROVED-отчёт. Результат — failed (report_missing),
        # а не auto_approved по чужому запуску.
        old = self.data / "research" / "x1" / "gemini-runs" / "20261230-000000-x1"
        old.mkdir(parents=True)
        (old / "evidence-store-bundle.json").write_text("{}", encoding="utf-8")
        (old / "draft-report.json").write_text(json.dumps(approve_report("x1", old.name)), encoding="utf-8")

        class NoNewRunRunner(FakeRunner):
            def process_one(self, candidate_id):
                self.calls.append(("process_one", candidate_id[len("cid-"):]))
                return 0

        runner = NoNewRunRunner(self.data, [["x1"]], {"x1": lambda rid: "MISSING"})
        summary, registry, _ = self._run(runner, _cfg(target=1, waves=1, cands=3))
        self.assertEqual(registry.state("x1"), "failed")
        self.assertEqual(summary["failed"], ["x1"])
        self.assertEqual(summary["new_auto_approved"], 0)

    def test_auto_approved_requires_status_consistent_with_decision(self):
        def mismatch(rid):
            r = approve_report("x1", rid)
            r["status"] = "QUARANTINED"  # решение не совпадает с decideApproval
            return r
        summary, registry, _ = self._single(mismatch)
        self.assertEqual(registry.state("x1"), "unresolved")
        self.assertEqual(summary["new_auto_approved"], 0)

    # --- ошибки архивации и этапов: критическая остановка без финала
    def test_archive_error_is_critical_without_finalize(self):
        scenario = {"c1": lambda rid: reject_report("c1", rid)}
        runner = FakeRunner(self.data, [["c1"]], scenario)
        with mock.patch.object(bw.shutil, "move", side_effect=OSError("disk full")):
            with self.assertRaises(bw.CriticalStageError):
                self._run(runner, _cfg(target=1, waves=2, cands=3))
        self.assertEqual(runner.finalize_calls, 0)

    def test_run_draft_failure_is_critical_without_finalize(self):
        scenario = {"d1": lambda rid: approve_report("d1", rid)}
        runner = FakeRunner(self.data, [["d1"]], scenario)
        runner.run_draft = lambda slugs: 1
        with self.assertRaises(bw.CriticalStageError):
            self._run(runner, _cfg(target=1, waves=2, cands=3))
        self.assertEqual(runner.finalize_calls, 0)

    def test_process_one_failure_marks_failed_and_continues(self):
        scenario = {"e1": lambda rid: approve_report("e1", rid),
                    "e2": lambda rid: approve_report("e2", rid)}
        runner = FakeRunner(self.data, [["e1", "e2"]], scenario, process_rc={"e1": 1})
        summary, registry, _ = self._run(runner, _cfg(target=1, waves=2, cands=5))
        self.assertEqual(registry.state("e1"), "failed")
        self.assertEqual(registry.state("e2"), "auto_approved")
        self.assertEqual(summary["stop_reason"], "target_reached")

    # --- остановки по пустому добору и очереди
    def test_enqueue_no_new_candidates(self):
        runner = FakeRunner(self.data, [[]], {})
        summary, _, _ = self._run(runner, _cfg(target=2, waves=3, cands=6))
        self.assertEqual(summary["stop_reason"], "enqueue_no_new_candidates")
        self.assertEqual(runner.finalize_calls, 1)

    def test_queue_empty_when_refill_disabled(self):
        runner = FakeRunner(self.data, [], {})
        summary, _, _ = self._run(runner, _cfg(target=2, waves=3, cands=6), refill=False)
        self.assertEqual(summary["stop_reason"], "queue_empty")
        self.assertNotIn("enqueue", [c[0] for c in runner.calls])

    # --- реестр: явные переходы состояний
    def test_registry_rejects_repeat_process_and_illegal_transitions(self):
        reg = bw.RunRegistry(self.registry_path)
        reg.add_queued("z1", "cid-z1")
        reg.start("z1")
        reg.finish("z1", "auto_approved", "decideApproval")
        with self.assertRaises(bw.RegistryError):
            reg.start("z1")  # повторный process-one для завершённого slug
        with self.assertRaises(bw.RegistryError):
            reg.finish("z1", "rejected")  # нельзя переписать завершённый
        reg.add_queued("z2", "cid-z2")
        with self.assertRaises(bw.RegistryError):
            reg.finish("z2", "failed")  # finish без processing
        self.assertFalse(reg.add_queued("z1", "cid-z1"))  # уже известен — не меняется
        self.assertEqual(reg.state("z1"), "auto_approved")

    def test_attempts_persist_and_are_counted_before_process(self):
        reg = bw.RunRegistry(self.registry_path)
        reg.add_queued("p1", "cid-p1")
        reg.start("p1")
        self.assertEqual(bw.RunRegistry(self.registry_path).attempts, 1)
        self.assertEqual(bw.RunRegistry(self.registry_path).state("p1"), "processing")

    # --- архив: идемпотентность и источник отчёта
    def test_archive_is_idempotent(self):
        research = self.data / "research"
        rejected = self.data / "rejected-runs"
        run = research / "i1" / "gemini-runs" / "r1"
        run.mkdir(parents=True)
        report = reject_report("i1", "r1")
        (run / "draft-report.json").write_text(json.dumps(report), encoding="utf-8")
        first = bw.archive_rejected("i1", research_dir=research, rejected_root=rejected,
                                    report=report, reason="final_reject", ts="20261231-010101Z")
        second = bw.archive_rejected("i1", research_dir=research, rejected_root=rejected,
                                     report=report, reason="final_reject", ts="20261231-010101Z")
        self.assertEqual(first, second)
        self.assertTrue((rejected / "20261231-010101Z" / "i1" / "gemini-runs" / "r1" / "draft-report.json").exists())

    def test_archive_without_source_or_archive_fails(self):
        with self.assertRaises(bw.ArchiveError):
            bw.archive_rejected("nope", research_dir=self.data / "research",
                                rejected_root=self.data / "rejected-runs", report={},
                                reason="final_reject", ts="20261231-010101Z")

    # --- конфигурация и порядок остановки
    def test_config_must_be_positive_integers(self):
        for env in ({"MC_TARGET_APPROVED": "0"}, {"MC_TARGET_APPROVED": "abc"},
                    {"MC_MAX_WAVES": "-1"}, {"MC_MAX_CANDIDATES": "1.5"}):
            with self.subTest(env=env), self.assertRaises(bw.ConfigError):
                bw.load_config(env, 5)
        cfg = bw.load_config({}, 4)
        self.assertEqual(cfg, {"target": 4, "max_waves": 3, "max_candidates": 12})
        self.assertEqual(bw.load_config({"MC_MAX_CANDIDATES": "7"}, 4)["max_candidates"], 7)

    def test_stop_reason_priority(self):
        base = dict(auto=0, target=2, wave=0, max_waves=3, attempts=0, max_candidates=6)
        self.assertEqual(bw.decide_stop(**{**base, "auto": 2, "wave": 9, "attempts": 9,
                                           "critical": True}), "target_reached")
        self.assertEqual(bw.decide_stop(**{**base, "critical": True, "wave": 9}), "processing_error")
        self.assertEqual(bw.decide_stop(**{**base, "wave": 3, "attempts": 6, "enqueue_no_new": True}),
                         "max_waves_reached")
        self.assertEqual(bw.decide_stop(**{**base, "attempts": 6, "queue_empty": True}),
                         "max_candidates_reached")
        self.assertEqual(bw.decide_stop(**{**base, "enqueue_no_new": True, "queue_empty": True}),
                         "enqueue_no_new_candidates")
        self.assertEqual(bw.decide_stop(**{**base, "queue_empty": True}), "queue_empty")
        self.assertIsNone(bw.decide_stop(**base))

    def test_cli_validate_rejects_bad_config_with_code_2(self):
        self.assertEqual(bw._cli(["validate", "--target", "5"], env={"MC_TARGET_APPROVED": "0"}), 2)
        self.assertEqual(bw._cli(["validate", "--target", "5"], env={}), 0)


class EditorialGenerationAndSemanticStatusTests(unittest.TestCase):
    """Сбой генерации редактора (editorial_status) и состояния смысловой проверки
    различаются явно: ложного semanticVerifierFailed и auto_approved быть не должно."""

    RUN = "20261231-000000-000001"

    def _report(self, **extra):
        base = {"slug": "x1", "runId": self.RUN, "evaluatedAt": _now(), "status": "QUARANTINED",
                "seoDecision": None, "qualityGateDecision": None, "indexabilityPassed": False}
        base.update(extra)
        return base

    def _classify(self, report):
        return bw.classify_report(report, self.RUN, None, decide=lambda _x: {"autoApproved": False})

    def test_editorial_json_decode_error_is_unresolved_with_structured_reason(self):
        r = self._report(editorial_status="generation_failed", editorial_error_code="EDITORIAL_JSON_DECODE_ERROR",
                         semanticVerifierFailed=False)
        self.assertEqual(self._classify(r), ("unresolved", "editorial_generation_failed:EDITORIAL_JSON_DECODE_ERROR"))

    def test_editorial_failure_never_auto_approved_even_if_gates_pass(self):
        def approve(_x):
            return {"autoApproved": True}
        r = self._report(editorial_status="generation_failed", editorial_error_code="EDITORIAL_JSON_DECODE_ERROR",
                         seoDecision="APPROVE", qualityGateDecision="APPROVE", indexabilityPassed=True)
        state, _ = bw.classify_report(r, self.RUN, None, decide=approve)
        self.assertEqual(state, "unresolved")

    def test_editorial_failure_is_not_marked_as_semantic_failure(self):
        r = self._report(editorial_status="generation_failed", editorial_error_code="EDITORIAL_WRITER_FAILED",
                         semanticVerifierFailed=False)
        state, reason = self._classify(r)
        self.assertEqual(state, "unresolved")
        self.assertNotIn("semantic", reason)

    def test_editorial_failure_is_not_archived_as_reject(self):
        r = self._report(editorial_status="generation_failed", editorial_error_code="EDITORIAL_JSON_DECODE_ERROR",
                         seoDecision="REJECT", qualityGateDecision="REJECT")
        state, _ = self._classify(r)
        self.assertEqual(state, "unresolved")

    def test_not_required_semantic_status_is_not_a_semantic_failure(self):
        r = self._report(semantic_status="not_required", semanticVerifierFailed=False)
        state, reason = self._classify(r)
        self.assertNotEqual(reason, "semantic_verifier_failed")

    def test_real_verifier_technical_failure_still_unresolved_as_semantic(self):
        r = self._report(semantic_status="verifier_technical_failure", semanticVerifierFailed=True)
        self.assertEqual(self._classify(r), ("unresolved", "semantic_verifier_failed"))

    def test_legacy_report_without_new_fields_keeps_old_behaviour(self):
        self.assertEqual(self._classify(self._report(semanticVerifierFailed=True)),
                         ("unresolved", "semantic_verifier_failed"))
        self.assertEqual(self._classify(self._report()), ("unresolved", "revise_or_quarantined"))

    def test_ok_editorial_status_does_not_block_normal_classification(self):
        r = self._report(editorial_status="ok", editorial_error_code=None, semantic_status="verified")
        self.assertEqual(self._classify(r), ("unresolved", "revise_or_quarantined"))


class EditorialFieldRequiredForApprovalTests(unittest.TestCase):
    """Отсутствующее поле Editorial не считается успехом: одобрения без editorial_status == ok нет."""

    RUN = "20261231-000000-000001"

    def _classify(self, report):
        return bw.classify_report(report, self.RUN, None, decide=lambda _x: {"autoApproved": True})

    def _passing(self, **extra):
        r = {"slug": "x1", "runId": self.RUN, "evaluatedAt": _now(), "status": "AUTO_APPROVED",
             "seoDecision": "APPROVE", "qualityGateDecision": "APPROVE", "indexabilityPassed": True,
             "semanticVerifierFailed": False}
        r.update(extra)
        return r

    def test_missing_editorial_status_is_not_approved(self):
        self.assertEqual(self._classify(self._passing()), ("unresolved", "editorial_status_missing"))

    def test_editorial_status_not_ok_is_not_approved(self):
        state, reason = self._classify(self._passing(editorial_status="generation_failed"))
        self.assertEqual(state, "unresolved")
        self.assertTrue(reason.startswith("editorial_generation_failed") or reason.startswith("editorial_status_not_ok"))

    def test_editorial_status_ok_allows_approval(self):
        self.assertEqual(self._classify(self._passing(editorial_status="ok")), ("auto_approved", "decideApproval"))

    def test_generation_failed_report_shape_is_unresolved_not_semantic(self):
        r = self._passing(status="QUARANTINED", editorial_status="generation_failed",
                          editorial_error_code="EDITORIAL_JSON_DECODE_ERROR", semanticVerifierFailed=False,
                          semantic_status="verified", publishable=False)
        r.pop("seoDecision"); r.pop("qualityGateDecision")
        state, reason = self._classify(r)
        self.assertEqual(state, "unresolved")
        self.assertEqual(reason, "editorial_generation_failed:EDITORIAL_JSON_DECODE_ERROR")
        self.assertNotIn("semantic", reason)


class AutoApprovalTallyTests(unittest.TestCase):
    """Учёт реальных событий auto_approved текущего запуска относительно снимка датасета."""

    def test_three_wave_regression_starfall_yousician_gus(self):
        # Снимок датасета (до первой волны): starfall и gus-on-the-go уже были одобрены ранее.
        tally = bw.AutoApprovalTally({"starfall", "gus-on-the-go"})
        # wave 1: starfall (был в снимке -> updated), yousician (нет -> new)
        tally.record("starfall"); tally.record("yousician")
        # wave 2: повтор тех же событий не меняет счётчики
        tally.record("starfall"); tally.record("yousician")
        # wave 3: gus-on-the-go (был в снимке -> updated)
        tally.record("gus-on-the-go")
        self.assertEqual(tally.new_slugs(), ["yousician"])
        self.assertEqual(tally.updated_slugs(), ["starfall", "gus-on-the-go"])
        self.assertFalse(set(tally.new_slugs()) & set(tally.updated_slugs()))

    def test_unparticipating_old_cards_are_not_counted(self):
        tally = bw.AutoApprovalTally({"old-card", "starfall"})
        tally.record("starfall")
        self.assertEqual(tally.updated_slugs(), ["starfall"])
        self.assertEqual(tally.new_slugs(), [])
        self.assertNotIn("old-card", tally.updated_slugs())

    def test_duplicate_events_are_counted_once_in_first_appearance_order(self):
        tally = bw.AutoApprovalTally(set())
        for slug in ["zeta", "alpha", "zeta", "mid", "alpha"]:
            tally.record(slug)
        self.assertEqual(tally.new_slugs(), ["zeta", "alpha", "mid"])

    def test_canonical_comparison_against_snapshot(self):
        tally = bw.AutoApprovalTally({"  StarFall "})
        tally.record("STARFALL")
        tally.record("")
        tally.record(None)
        self.assertEqual(tally.updated_slugs(), ["starfall"])
        self.assertEqual(tally.new_slugs(), [])


class BatchSnapshotRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_run_batch_counts_new_and_updated_with_snapshot(self):
        scenario = {"starfall": lambda rid: approve_report("starfall", rid),
                    "yousician": lambda rid: approve_report("yousician", rid),
                    "gus-on-the-go": lambda rid: approve_report("gus-on-the-go", rid)}
        runner = FakeRunner(self.data, [["starfall", "yousician"], ["gus-on-the-go"]], scenario)
        registry = bw.RunRegistry(self.data / "runs" / "t" / "registry.json")
        summary = bw.run_batch({"target": 3, "max_waves": 3, "max_candidates": 10}, runner, registry,
                               log=lambda _m: None, baseline_slugs={"starfall", "gus-on-the-go", "old-card"})
        self.assertEqual(summary["new_auto_approved_slugs"], ["yousician"])
        self.assertEqual(summary["updated_auto_approved_slugs"], ["starfall", "gus-on-the-go"])
        self.assertEqual(summary["new_auto_approved"], 1)
        self.assertEqual(summary["updated_auto_approved"], 2)
        self.assertNotIn("old-card", summary["updated_auto_approved_slugs"])

    def test_cli_dataset_snapshot_failure_stops_before_first_wave(self):
        exports = self.data / "exports"
        exports.mkdir()
        (exports / "auto-approved-dataset.json").write_text("{broken", encoding="utf-8")
        env = {"MC_DATA": str(self.data), "MC_EXPORTS_DIR": str(exports), "MC_RUN_ID": "20261231-000000"}
        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch.object(bw, "run_batch") as run, \
             mock.patch("sys.stderr"):
            rc = bw._cli(["run", "--target", "1"], env=env)
        self.assertEqual(rc, 1)
        run.assert_not_called()

    def test_cli_passes_snapshot_to_run_batch(self):
        exports = self.data / "exports"
        exports.mkdir()
        (exports / "auto-approved-dataset.json").write_text(
            json.dumps({"items": [{"slug": " StarFall "}], "quarantined": []}), encoding="utf-8")
        env = {"MC_DATA": str(self.data), "MC_EXPORTS_DIR": str(exports), "MC_RUN_ID": "20261231-000000"}
        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch.object(bw, "run_batch", return_value={}) as run, \
             mock.patch.object(bw, "SubprocessRunner"):
            rc = bw._cli(["run", "--target", "1"], env=env)
        self.assertEqual(rc, 0)
        self.assertEqual(run.call_args.kwargs["baseline_slugs"], frozenset({"starfall"}))


if __name__ == "__main__":
    unittest.main()
