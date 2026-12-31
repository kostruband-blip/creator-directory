"""Волны партии для run-batch.sh: реестр запуска, классификация отчётов, архив отказов.

Один запуск = один реестр (MC_DATA/runs/<run_id>/registry.json). Каждый slug учитывается
ровно один раз и проходит явные состояния:

    queued -> processing -> auto_approved | rejected | unresolved | failed

- Попытка списывается непосредственно перед process-one, после перевода slug в processing.
- Повторный process-one для slug, уже завершённого в запуске, запрещён.
- failed и unresolved в rejected НЕ переводятся.
- auto_approved ставится только по свежему draft-report.json и реальной функции
  decideApproval (scripts/approval-decision.mjs).
- Архивируется в rejected-runs/ только окончательный REJECT (seoDecision или
  qualityGateDecision == "REJECT"). REVISE, ошибка Semantic Verifier, отсутствующий
  отчёт и битый JSON окончательным отказом не считаются.

Порядок волны: добор в пределах бюджета -> фиксация новых slug -> process-one только для них
-> run-draft-pipeline.mjs только для них -> чтение отчётов и учёт auto_approved ->
архивация окончательных отказов -> пересчёт остатка цели и бюджета.

Причина остановки определяется по фактическому состоянию в порядке приоритета:
target_reached, processing_error, max_waves_reached, max_candidates_reached,
enqueue_no_new_candidates, queue_empty. Финал (экспорт, сборка) выполняется один раз
только при штатной остановке. При критической ошибке — ненулевой код без финала.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from scripts.approved_dataset import ApprovedDatasetError, canon_slug, load_approved_slugs
from scripts.paths_cfg import mc_dataset

STATES = ("queued", "processing", "auto_approved", "rejected", "unresolved", "failed")
TERMINAL = frozenset({"auto_approved", "rejected", "unresolved", "failed"})
ATTEMPT_STATES = frozenset({"processing", "auto_approved", "rejected", "unresolved", "failed"})
ARCHIVE_DIR_RE = re.compile(r"^\d{8}-\d{6}Z$")
RUN_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
ROOT = Path(__file__).resolve().parents[1]


class ConfigError(ValueError):
    """Некорректная конфигурация запуска (до старта конвейера)."""


class CriticalStageError(RuntimeError):
    """Критическая ошибка этапа: запуск завершается ненулевым кодом без финальной выкладки."""


class RegistryError(RuntimeError):
    """Недопустимый переход состояния slug (например, повторный process-one)."""


# ---------------------------------------------------------------- конфигурация

def parse_positive_int(name, raw, default):
    if raw is None or str(raw).strip() == "":
        value = default
    else:
        text = str(raw).strip()
        if not re.fullmatch(r"[0-9]+", text):
            raise ConfigError(f"{name} must be a positive integer, got {raw!r}")
        value = int(text)
    if int(value) <= 0:
        raise ConfigError(f"{name} must be a positive integer, got {value}")
    return int(value)


def load_config(env, target_default):
    target = parse_positive_int("MC_TARGET_APPROVED", env.get("MC_TARGET_APPROVED"), target_default)
    max_waves = parse_positive_int("MC_MAX_WAVES", env.get("MC_MAX_WAVES"), 3)
    max_candidates = parse_positive_int("MC_MAX_CANDIDATES", env.get("MC_MAX_CANDIDATES"), target * 3)
    return {"target": target, "max_waves": max_waves, "max_candidates": max_candidates}


# ---------------------------------------------------------------- реестр

class RunRegistry:
    """Реестр одного запуска. Запись атомарна (временный файл + os.replace)."""

    def __init__(self, path):
        self.path = Path(path)
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.data = {"attempts": 0, "slugs": {}}

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def state(self, slug):
        rec = self.data["slugs"].get(slug)
        return rec["state"] if rec else None

    def known(self, slug):
        return slug in self.data["slugs"]

    def add_queued(self, slug, candidate_id):
        """Фиксирует slug волны в состоянии queued. Уже известный slug не меняется."""
        if self.known(slug):
            return False
        self.data["slugs"][slug] = {"state": "queued", "candidate_id": candidate_id, "reason": None}
        self._save()
        return True

    def start(self, slug):
        """queued -> processing; списывает попытку. Повтор для завершённого slug запрещён."""
        st = self.state(slug)
        if st != "queued":
            raise RegistryError(f"process-one not allowed for {slug}: state={st}")
        self.data["slugs"][slug]["state"] = "processing"
        self.data["attempts"] = int(self.data.get("attempts", 0)) + 1
        self._save()

    def finish(self, slug, state, reason=None):
        """processing -> terminal. Переход из других состояний запрещён."""
        if state not in TERMINAL:
            raise RegistryError(f"invalid terminal state {state}")
        st = self.state(slug)
        if st != "processing":
            raise RegistryError(f"finish requires processing for {slug}, state={st}")
        rec = self.data["slugs"][slug]
        rec["state"] = state
        rec["reason"] = reason
        self._save()

    def slugs_in(self, state):
        return sorted(s for s, r in self.data["slugs"].items() if r["state"] == state)

    @property
    def attempts(self):
        return int(self.data.get("attempts", 0))


# ---------------------------------------------------------------- решение и классификация

def decide_stop(*, auto, target, wave, max_waves, attempts, max_candidates,
                critical=False, enqueue_no_new=False, queue_empty=False):
    """Причина остановки по фактическому состоянию, строго в порядке приоритета."""
    if auto >= target:
        return "target_reached"
    if critical:
        return "processing_error"
    if wave >= max_waves:
        return "max_waves_reached"
    if attempts >= max_candidates:
        return "max_candidates_reached"
    if enqueue_no_new:
        return "enqueue_no_new_candidates"
    if queue_empty:
        return "queue_empty"
    return None


def node_decide(args):
    """Реальная decideApproval() из scripts/approval-decision.mjs."""
    module = (ROOT / "scripts" / "approval-decision.mjs").as_uri()
    code = ("import(process.argv[1]).then(m => process.stdout.write("
            "JSON.stringify(m.decideApproval(JSON.parse(process.argv[2])))))")
    proc = subprocess.run(["node", "--input-type=module", "-e", code, module, json.dumps(args)],
                          capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise CriticalStageError(f"decideApproval unavailable: rc={proc.returncode}")
    return json.loads(proc.stdout)


def classify_report(report, latest_run_id, run_started_at, decide=node_decide):
    """Возвращает (state, reason) для slug по его свежему draft-report.json.

    report: dict | None (нет файла) | "INVALID" (битый JSON).
    """
    if report is None:
        return "failed", "report_missing"
    if report == "INVALID" or not isinstance(report, dict):
        return "failed", "report_invalid_json"
    if not latest_run_id or report.get("runId") != latest_run_id:
        return "failed", "report_stale_run"
    if run_started_at and str(report.get("evaluatedAt") or "") < run_started_at:
        return "failed", "report_stale_time"
    # Сбой генерации редактора (неразобранный ответ и т.п.): структурированное поле
    # из draft-report.json, без разбора лога. Кандидат не одобряется и не архивируется
    # как REJECT; ложного semanticVerifierFailed здесь нет.
    if report.get("editorial_status") == "generation_failed":
        code = str(report.get("editorial_error_code") or "EDITORIAL_WRITER_FAILED")[:80]
        return "unresolved", "editorial_generation_failed:" + code
    svf = report.get("semanticVerifierFailed") is True
    if svf:
        return "unresolved", "semantic_verifier_failed"
    verdict = decide({
        "seoDecision": report.get("seoDecision"),
        "qgDecision": report.get("qualityGateDecision"),
        "indexabilityPassed": bool(report.get("indexabilityPassed")),
        "semanticVerifierFailed": False,
    })
    if verdict.get("autoApproved") is True:
        # Одобрение требует валидного Editorial: отсутствующее поле не считается успехом.
        ed_status = report.get("editorial_status")
        if ed_status != "ok":
            reason = "editorial_status_missing" if ed_status is None else "editorial_status_not_ok:" + str(ed_status)[:40]
            return "unresolved", reason
        if report.get("status") == "AUTO_APPROVED":
            return "auto_approved", "decideApproval"
        return "unresolved", "decision_mismatch"
    if report.get("seoDecision") == "REJECT" or report.get("qualityGateDecision") == "REJECT":
        reasons = list(report.get("seoReasons") or []) + list(report.get("qualityGateReasons") or [])
        return "rejected", "final_reject: " + "; ".join(str(r) for r in reasons)[:500]
    return "unresolved", "revise_or_quarantined"


# ---------------------------------------------------------------- архив окончательных отказов

def archive_rejected(slug, *, research_dir, rejected_root, report, reason, ts, on_archived=None):
    """Переносит research/<slug> в rejected-runs/<ts>/<slug>. Идемпотентно.

    Повторный вызов после успешной архивации ничего не меняет. Ошибка → ArchiveError.
    """
    src = Path(research_dir) / slug
    dest = Path(rejected_root) / ts / slug
    if not src.exists():
        if dest.exists():
            return str(dest)  # уже архивирован ранее
        raise ArchiveError(f"nothing to archive for {slug}: no source and no archive")
    if dest.exists():
        raise ArchiveError(f"archive destination already exists for {slug}: {dest}")
    try:
        diag = {
            "slug": slug,
            "reason": reason,
            "runId": report.get("runId") if isinstance(report, dict) else None,
            "status": report.get("status") if isinstance(report, dict) else None,
            "seoDecision": report.get("seoDecision") if isinstance(report, dict) else None,
            "qualityGateDecision": report.get("qualityGateDecision") if isinstance(report, dict) else None,
            "seoReasons": report.get("seoReasons") if isinstance(report, dict) else None,
            "qualityGateReasons": report.get("qualityGateReasons") if isinstance(report, dict) else None,
        }
        (src / "rejection-diagnostics.json").write_text(
            json.dumps(diag, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
    except OSError as exc:
        raise ArchiveError(f"archive failed for {slug}: {type(exc).__name__}") from exc
    if on_archived is not None:
        on_archived(slug)
    return str(dest)


class ArchiveError(CriticalStageError):
    """Ошибка архивации — критическая: запуск не продолжается."""


# ---------------------------------------------------------------- учёт одобрений

class AutoApprovalTally:
    """Учёт реальных событий auto_approved текущего запуска относительно снимка датасета.

    record(slug) вызывается только для кандидата, который в ЭТОМ запуске получил auto_approved
    (карточки, одобренные до запуска, и старые отчёты сюда не попадают). Дедупликация по
    каноническому slug. Порядок — первое появление события (не порядок обхода set).
    new: slug отсутствовал в снимке датасета; updated: slug был в снимке и повторно
    получил auto_approved в этом запуске (содержимое карточки этим не утверждается).
    """

    def __init__(self, baseline_slugs=frozenset()):
        self._baseline = frozenset(canon_slug(s) for s in baseline_slugs) - {""}
        self._new = {}
        self._updated = {}

    def record(self, slug):
        key = canon_slug(slug)
        if not key or key in self._new or key in self._updated:
            return False
        (self._updated if key in self._baseline else self._new)[key] = True
        return True

    def new_slugs(self):
        return list(self._new)

    def updated_slugs(self):
        return list(self._updated)


# ---------------------------------------------------------------- цикл волн

def run_batch(config, runner, registry, *, refill=True, decide=node_decide,
              now=None, log=print, baseline_slugs=frozenset()):
    """Выполняет волны; возвращает сводку. CriticalStageError пробрасывается наружу.

    baseline_slugs: снимок канонических slug датасета, сделанный ДО первой волны и не меняемый.
    """
    now = now or (lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    target, max_waves, max_candidates = config["target"], config["max_waves"], config["max_candidates"]
    wave = 0
    stop = None
    tally = AutoApprovalTally(baseline_slugs)
    try:
        while True:
            auto = len(registry.slugs_in("auto_approved"))
            attempts = registry.attempts
            reason = decide_stop(auto=auto, target=target, wave=wave, max_waves=max_waves,
                                 attempts=attempts, max_candidates=max_candidates)
            if reason:
                stop = reason
                break
            wave_started = now()
            budget_left = max_candidates - attempts
            want = min(target - auto, budget_left)
            added = runner.enqueue(want) if refill else 0
            pending = [(s, cid) for s, cid in runner.pending() if registry.state(s) in (None, "queued")]
            if not pending:
                stop = decide_stop(auto=auto, target=target, wave=wave, max_waves=max_waves,
                                   attempts=attempts, max_candidates=max_candidates,
                                   enqueue_no_new=refill and added == 0,
                                   queue_empty=not refill)
                if stop is None:
                    stop = "enqueue_no_new_candidates"
                break
            for slug, cid in pending:
                registry.add_queued(slug, cid)
            wave_slugs = []
            for slug, cid in pending:
                if registry.attempts >= max_candidates:
                    break
                registry.start(slug)
                rc = runner.process_one(cid)
                if rc != 0:
                    registry.finish(slug, "failed", f"process_one_rc={rc}")
                    continue
                wave_slugs.append(slug)
            if wave_slugs:
                runner.prepare(wave_slugs)
                if runner.run_draft(wave_slugs) != 0:
                    raise CriticalStageError("run-draft-pipeline failed")
                for slug in wave_slugs:
                    latest, report = runner.read_report(slug)
                    state, why = classify_report(report, latest, wave_started, decide)
                    if state == "rejected":
                        archive_rejected(slug, research_dir=runner.research_dir,
                                         rejected_root=runner.rejected_root, report=report,
                                         reason=why, ts=runner.archive_ts(),
                                         on_archived=runner.drop_from_queue)
                    registry.finish(slug, state, why)
                    if state == "auto_approved":
                        tally.record(slug)
                    log(f"WAVE_RESULT {wave + 1}: {slug} {state} ({why})")
            wave += 1
            log(f"WAVE_DONE {wave}: auto_approved_total={len(registry.slugs_in('auto_approved'))} "
                f"attempts={registry.attempts}/{max_candidates}")
    except CriticalStageError as exc:
        stop = "processing_error"
        log(f"PROCESSING_ERROR: {exc}")
        summary = _summary(config, registry, stop, wave, tally, critical=str(exc))
        log("BATCH_SUMMARY: " + json.dumps(summary, ensure_ascii=False))
        raise

    # Штатная остановка: финал выполняется ровно один раз.
    runner.finalize()
    summary = _summary(config, registry, stop, wave, tally, critical=None)
    summary["finalized"] = True
    log("BATCH_SUMMARY: " + json.dumps(summary, ensure_ascii=False))
    return summary


def _summary(config, registry, stop, wave, tally, critical):
    return {
        "stop_reason": stop,
        "waves": wave,
        "target_approved": config["target"],
        "max_waves": config["max_waves"],
        "max_candidates": config["max_candidates"],
        "attempts": registry.attempts,
        "new_auto_approved": len(tally.new_slugs()),
        "new_auto_approved_slugs": tally.new_slugs(),
        "updated_auto_approved": len(tally.updated_slugs()),
        "updated_auto_approved_slugs": tally.updated_slugs(),
        "rejected": registry.slugs_in("rejected"),
        "unresolved": registry.slugs_in("unresolved"),
        "failed": registry.slugs_in("failed"),
        "critical_error": critical,
    }


# ---------------------------------------------------------------- реальный runner (CLI)

class SubprocessRunner:
    """Боевой runner: внешние команды проекта. В тестах не используется."""

    def __init__(self, data_dir, *, python=None, draft_flags=()):
        self.data = Path(data_dir)
        self.python = python or os.environ.get("MC_PYTHON") or sys.executable
        self.draft_flags = list(draft_flags)
        self.research_dir = self.data / "research"
        self.rejected_root = self.data / "rejected-runs"
        self.queue_path = self.data / "discovery" / "queue.json"
        self.exports = Path(os.environ.get("MC_EXPORTS_DIR") or (self.data / "exports"))
        self._ts = None
        self.enqueue_stats = {}

    # --- очередь
    def _queue_items(self):
        if not self.queue_path.exists():
            return None, []
        raw = json.loads(self.queue_path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return None, raw
        for key in ("items", "queue", "candidates"):
            if isinstance(raw.get(key), list):
                return raw, raw[key]
        return raw, []

    def _write_queue(self, raw, items):
        if raw is None:
            out = items
        else:
            key = next(k for k in ("items", "queue", "candidates") if isinstance(raw.get(k), list))
            raw[key] = items
            out = raw
        tmp = self.queue_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.queue_path)

    def drop_from_queue(self, slug):
        raw, items = self._queue_items()
        kept = [x for x in items if str(x.get("slug") or "").lower() != slug.lower()]
        if len(kept) != len(items):
            self._write_queue(raw, kept)

    def pending(self):
        _, items = self._queue_items()
        return [(str(x["slug"]), str(x.get("candidate_id") or ""))
                for x in items if x.get("status") == "queued" and x.get("slug") and x.get("candidate_id")]

    # --- этапы
    def enqueue(self, count):
        env = {**os.environ, "MC_COUNT": str(count)}
        proc = subprocess.run([self.python, "-u", str(ROOT / "scripts" / "enqueue_batch.py")],
                              env=env, capture_output=True, text=True)
        sys.stdout.write(proc.stdout or "")
        sys.stderr.write(proc.stderr or "")
        if proc.returncode != 0:
            raise CriticalStageError(f"enqueue_batch failed rc={proc.returncode}")
        for line in (proc.stdout or "").splitlines():
            if line.startswith("ENQUEUE_STATS: "):
                self.enqueue_stats = json.loads(line[len("ENQUEUE_STATS: "):])
        return int(self.enqueue_stats.get("added", 0))

    def process_one(self, candidate_id):
        cmd = ["nice", "-n", "15", "ionice", "-c", "3", self.python, "-u", "-m",
               "research.gemini_pipeline", "process-one", "--candidate-id", candidate_id]
        return subprocess.run(cmd, cwd=str(ROOT)).returncode

    def prepare(self, slugs):
        """Этап use-case (как раньше): статус + агент; сбой не останавливает запуск."""
        status_file = self.data / "use-case-stage-status.json"
        subprocess.run([self.python, "-u", "-m", "research.use_case_status", "init",
                        str(status_file), *slugs], cwd=str(ROOT))
        for slug in slugs:
            proc = subprocess.run([self.python, "-u", "-m", "research.use_case_agent", slug],
                                  cwd=str(ROOT), capture_output=True, text=True)
            sys.stdout.write(proc.stdout or "")
            run_id = subprocess.run([self.python, "-u", "-m", "research.use_case_status", "extract-run-id"],
                                    input=proc.stdout or "", capture_output=True, text=True,
                                    cwd=str(ROOT)).stdout.strip()
            subprocess.run([self.python, "-u", "-m", "research.use_case_status", "record",
                            str(status_file), slug, str(proc.returncode), run_id], cwd=str(ROOT))

    def run_draft(self, slugs):
        return subprocess.run(["node", str(ROOT / "scripts" / "run-draft-pipeline.mjs"),
                               *slugs, *self.draft_flags], cwd=str(ROOT)).returncode

    def read_report(self, slug):
        runs_root = self.research_dir / slug / "gemini-runs"
        if not runs_root.exists():
            return None, None
        runs = sorted(r.name for r in runs_root.iterdir()
                      if (r / "evidence-store-bundle.json").exists())
        if not runs:
            return None, None
        latest = runs[-1]
        path = runs_root / latest / "draft-report.json"
        if not path.exists():
            return latest, None
        try:
            return latest, json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return latest, "INVALID"

    def archive_ts(self):
        if self._ts is None:
            self._ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
        return self._ts

    def finalize(self):
        """Один раз при штатной остановке: экспорт, вкладки, сборка."""
        steps = [
            ["node", str(ROOT / "scripts" / "export-approved-dataset.mjs")],
            [self.python, "-u", str(ROOT / "scripts" / "build-full-cards.py")],
        ]
        for cmd in steps:
            if subprocess.run(cmd, cwd=str(ROOT)).returncode != 0:
                raise CriticalStageError(f"final step failed: {cmd[-1]}")
        # suggest_tabs — необязательный шаг (как и раньше).
        subprocess.run([self.python, "-u", str(ROOT / "scripts" / "suggest_tabs.py")],
                       cwd=str(ROOT))


# ---------------------------------------------------------------- сводка этапов (ТЗ4, только чтение)

STAGE_ORDER = ("discovery", "collection", "research", "semantic_verification",
               "editorial", "seo_review", "quality_gate", "human_review")
# Статусы этапа: ok — есть подтверждённый артефакт текущего run_id; failed — этап завершился
# с ошибкой; not_run — артефакта текущего run_id нет (этап не запускался / не дошёл);
# unknown — артефакт есть, но не читается, чужой run_id или противоречит другим артефактам;
# pending — этап ждёт ручного решения.
STAGE_OK, STAGE_FAILED, STAGE_NOT_RUN, STAGE_UNKNOWN, STAGE_PENDING = (
    "ok", "failed", "not_run", "unknown", "pending")
EDITORIAL_RETRY_CODE = "EDITORIAL_JSON_DECODE_ERROR"


def _read_artifact(path):
    """(state, data): state = absent | invalid | ok. Чтение только на чтение."""
    if not path.exists():
        return "absent", None
    try:
        return "ok", json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "invalid", None


def _stage_from_plain(name, path):
    state, data = _read_artifact(path)
    if state == "absent":
        return {"status": STAGE_NOT_RUN}
    if state == "invalid" or not isinstance(data, dict):
        return {"status": STAGE_UNKNOWN, "reason": "artifact_unreadable"}
    return {"status": STAGE_OK}


def candidate_stage_summary(run_dir, slug, run_id):
    """Фактическое состояние восьми этапов одного кандидата в одном run_id.

    Читает только артефакты run_dir (research/<slug>/gemini-runs/<run_id>). Статус не выводится
    из общего статуса кандидата и не берёт старые запуски. Возвращает dict; ничего не пишет.
    """
    run_dir = Path(run_dir)
    stages = {}
    stages["discovery"] = _stage_from_plain("discovery", run_dir / "discovery-manifest.json")
    stages["collection"] = _stage_from_plain("collection", run_dir / "collection-report.json")

    bundle_state, bundle = _read_artifact(run_dir / "evidence-store-bundle.json")
    claims_ok = (bundle_state == "ok" and isinstance(bundle, dict)
                 and isinstance(bundle.get("claims"), list) and isinstance(bundle.get("sources"), list))
    if bundle_state == "absent":
        stages["research"] = {"status": STAGE_NOT_RUN}
    elif not claims_ok:
        stages["research"] = {"status": STAGE_UNKNOWN, "reason": "bundle_unreadable_or_corrupt"}
    else:
        stages["research"] = {"status": STAGE_OK}

    sem_state, sem = _read_artifact(run_dir / "semantic-assessments.json")
    if sem_state == "absent":
        stages["semantic_verification"] = {"status": STAGE_NOT_RUN}
    elif sem_state == "invalid" or not isinstance(sem, dict) or not isinstance(sem.get("assessments"), dict):
        stages["semantic_verification"] = {"status": STAGE_UNKNOWN, "reason": "assessments_unreadable"}
    elif not sem["assessments"]:
        stages["semantic_verification"] = {"status": STAGE_UNKNOWN, "reason": "assessments_empty"}
    else:
        stages["semantic_verification"] = {"status": STAGE_OK}

    rep_state, rep = _read_artifact(run_dir / "draft-report.json")
    foreign_report = rep_state == "ok" and isinstance(rep, dict) and rep.get("runId") != run_id
    if rep_state == "invalid" or (rep_state == "ok" and not isinstance(rep, dict)):
        rep_status = {"status": STAGE_UNKNOWN, "reason": "draft_report_unreadable"}
        rep = None
    elif foreign_report:
        rep_status = {"status": STAGE_UNKNOWN, "reason": "draft_report_foreign_run"}
        rep = None
    elif rep_state == "absent":
        rep_status = {"status": STAGE_NOT_RUN}
        rep = None
    else:
        rep_status = None

    ed_state, ed = _read_artifact(run_dir / "editorial.json")
    ed_ok = ed_state == "ok" and isinstance(ed, dict) and ed.get("run_id") == run_id
    if rep is not None and rep.get("editorial_status") == "generation_failed":
        code = str(rep.get("editorial_error_code") or "EDITORIAL_WRITER_FAILED")[:80]
        stages["editorial"] = {"status": STAGE_FAILED, "code": code}
    elif ed_state == "absent":
        stages["editorial"] = {"status": STAGE_NOT_RUN}
    elif ed_ok:
        stages["editorial"] = {"status": STAGE_OK}
    else:
        stages["editorial"] = {"status": STAGE_UNKNOWN, "reason": "editorial_run_or_format_mismatch"}

    if rep_status is not None:
        stages["seo_review"] = dict(rep_status)
        stages["quality_gate"] = dict(rep_status)
    else:
        seo = rep.get("seoDecision")
        qg = rep.get("qualityGateDecision")
        stages["seo_review"] = ({"status": STAGE_OK, "value": seo} if seo
                                else {"status": STAGE_NOT_RUN})
        stages["quality_gate"] = ({"status": STAGE_OK, "value": qg} if qg
                                  else {"status": STAGE_NOT_RUN})

    hr_state, hr = _read_artifact(run_dir / "human-reviews.json")
    if hr_state == "absent":
        qg_approved = stages["quality_gate"].get("value") == "APPROVE"
        stages["human_review"] = {"status": STAGE_PENDING if qg_approved else STAGE_NOT_RUN}
    elif hr_state == "invalid" or not isinstance(hr, list):
        stages["human_review"] = {"status": STAGE_UNKNOWN, "reason": "human_reviews_unreadable"}
    else:
        decisions = [r.get("decision") for r in hr if isinstance(r, dict) and r.get("stage") == "human_review"]
        if not decisions:
            stages["human_review"] = {"status": STAGE_PENDING}
        else:
            last = decisions[-1]
            status = STAGE_OK if last == "APPROVE" else STAGE_FAILED if last == "REJECT" else STAGE_PENDING
            stages["human_review"] = {"status": status, "value": last}

    retry_blockers = _editorial_retry_blockers(stages, rep, bundle if claims_ok else None, run_dir, sem)
    retryable = (stages["editorial"]["status"] == STAGE_FAILED
                 and stages["editorial"].get("code") == EDITORIAL_RETRY_CODE
                 and not retry_blockers)
    return {
        "slug": slug,
        "run_id": run_id,
        "stages": {name: stages[name] for name in STAGE_ORDER},
        "retryable": retryable,
        "retry_from_stage": "editorial" if retryable else None,
        "retry_blockers": retry_blockers,
    }


def _editorial_retry_blockers(stages, rep, bundle, run_dir, sem):
    """Причины, по которым Editorial Retry недопустим. Пустой список — повтор возможен."""
    blockers = []
    if bundle is None:
        blockers.append("claims_missing_or_corrupt")
    else:
        try:
            from research.source_materials import trusted_claim_ids
            trusted, _ = trusted_claim_ids(bundle, run_dir)
        except Exception:  # noqa: BLE001 — любая ошибка доверенного набора = нет данных для повтора
            trusted = set()
        assessments = sem.get("assessments") if isinstance(sem, dict) and isinstance(sem.get("assessments"), dict) else {}
        confirmed = [c for c in bundle["claims"]
                     if isinstance(c, dict) and c.get("id") in trusted
                     and isinstance(assessments.get(c.get("id")), dict)
                     and assessments[c["id"]].get("verdict") == "entailed"]
        if not confirmed:
            blockers.append("no_confirmed_claims")
    if rep is not None and (rep.get("seoDecision") == "REJECT" or rep.get("qualityGateDecision") == "REJECT"):
        blockers.append("final_rejection")
    for name in ("research", "semantic_verification", "editorial"):
        if stages[name]["status"] == STAGE_UNKNOWN:
            blockers.append(f"{name}_contradiction")
    return blockers


def candidate_stage_summaries(research_dir, slugs, run_id):
    """Сводка по списку кандидатов без дублей (порядок первого вхождения)."""
    out = []
    for slug in dict.fromkeys(str(s) for s in slugs):
        run_dir = Path(research_dir) / slug / "gemini-runs" / run_id
        out.append(candidate_stage_summary(run_dir, slug, run_id))
    return out


def _cli(argv, env=None):
    env = dict(os.environ if env is None else env)
    import argparse
    parser = argparse.ArgumentParser(description="Волны партии kids-products")
    sub = parser.add_subparsers(dest="cmd", required=True)
    pv = sub.add_parser("validate")
    pv.add_argument("--target", required=True)
    pr = sub.add_parser("run")
    pr.add_argument("--target", required=True)
    args = parser.parse_args(argv)
    try:
        config = load_config(env, parse_positive_int("target", args.target, 1))
    except ConfigError as exc:
        print(f"CONFIG_ERROR: {exc}", file=sys.stderr)
        return 2
    if args.cmd == "validate":
        print("CONFIG_OK: " + json.dumps(config))
        return 0
    data = Path(env.get("MC_DATA") or "/var/lib/megacatalog")
    run_id = env.get("MC_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    if not RUN_ID_RE.fullmatch(run_id):
        print(f"CONFIG_ERROR: invalid MC_RUN_ID {run_id!r}", file=sys.stderr)
        return 2
    registry = RunRegistry(data / "runs" / run_id / "registry.json")
    # Снимок датасета — один раз до первой волны; ошибка файла останавливает запуск до волн.
    try:
        baseline = load_approved_slugs(mc_dataset())
    except ApprovedDatasetError as exc:
        print(f"BATCH_FAILED: dataset snapshot: {exc}", file=sys.stderr)
        return 1
    draft_flags = (env.get("MC_DRAFT_FLAGS") or "").split()
    runner = SubprocessRunner(data, draft_flags=draft_flags)
    refill = (env.get("MC_REFILL") or "1") != "0"
    try:
        run_batch(config, runner, registry, refill=refill, baseline_slugs=baseline)
    except CriticalStageError as exc:
        print(f"BATCH_FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli(sys.argv[1:]))
