"""Раздельные статусы Use Case Agent (schema_version 2).

execution — технический результат процесса (код выхода, причина сбоя).
research  — полнота исследования, вычисляется по фактическому содержимому
            use-cases.json текущего run_id, а не по коду выхода.

CLI:
  python3 -m research.use_case_status init   <status_file> <slug> [<slug> ...]
  python3 -m research.use_case_status record <status_file> <slug> <exit_code>

Запись статусного файла атомарная (tmp + os.replace) и выполняется под
блокировкой flock, чтобы параллельные batch не теряли записи друг друга.
"""
from __future__ import annotations

import datetime
import fcntl
import json
import os
import sys
from pathlib import Path

SCHEMA_VERSION = "2"
EXECUTION_STATUSES = {"succeeded", "failed", "not_started", "interrupted"}
RESEARCH_STATUSES = {"complete", "partial", "insufficient", "failed", "not_evaluated"}
_EMPTY = {"supported_workflow_count": 0, "partial_workflow_count": 0, "unsupported_workflow_count": 0,
          "confirmed_alternative_count": 0, "missing_evidence_count": 0}


def _has_gap_marker(uc: dict) -> bool:
    return any(("_of_" in str(m) or "step_not_supported" in str(m)) for m in (uc.get("missing_evidence") or []))


def summarize_research(payload, run_id: str) -> dict:
    """Счётчики и статус исследования по use-cases.json одного run_id.

    Некорректный или чужой payload даёт not_evaluated, а не условный успех.
    """
    if not isinstance(payload, dict):
        return {"status": "not_evaluated", "reason": "use_cases_missing_or_invalid", **_EMPTY}
    actual = payload.get("run_id")
    if not isinstance(actual, str) or actual != run_id:
        return {"status": "not_evaluated", "reason": "run_id_missing_or_mismatch", **_EMPTY}
    ucs = [u for u in (payload.get("use_cases") or []) if isinstance(u, dict)]
    supported = sum(1 for u in ucs if u.get("evidence_status") == "supported" and not _has_gap_marker(u))
    partial = sum(1 for u in ucs if u.get("evidence_status") == "partial" or
                  (u.get("evidence_status") == "supported" and _has_gap_marker(u)))
    unsupported = len(ucs) - supported - partial
    alts = [a for a in (payload.get("alternatives") or []) if isinstance(a, dict)]
    confirmed_alts = sum(1 for a in alts if a.get("evidence_status") == "supported")
    missing = sum(len(u.get("missing_evidence") or []) for u in ucs)
    missing += len(payload.get("missing_evidence") or [])
    counts = {"supported_workflow_count": supported, "partial_workflow_count": partial,
              "unsupported_workflow_count": unsupported, "confirmed_alternative_count": confirmed_alts,
              "missing_evidence_count": missing}
    if supported == 0:
        status, reason = "insufficient", "no_supported_workflow"
    elif partial == 0 and unsupported == 0:
        status, reason = "complete", None
    else:
        status, reason = "partial", "some_workflows_not_supported"
    return {"status": status, "reason": reason, **counts}


def _latest_run_id(slug: str, base: Path) -> str | None:
    """Тот же выбор запуска, что и research.use_case_agent.run_for_slug."""
    runs_dir = base / slug / "gemini-runs"
    if not runs_dir.is_dir():
        return None
    runs = sorted(p for p in runs_dir.iterdir() if (p / "evidence-store-bundle.json").exists())
    return runs[-1].name if runs else None


def research_for_slug(slug: str, data_root: Path) -> dict:
    base = data_root / "research"
    run_id = _latest_run_id(slug, base)
    if run_id is None:
        return {"run_id": None, "status": "not_evaluated", "reason": "no_run", **_EMPTY}
    fp = base / slug / "gemini-runs" / run_id / "use-cases.json"
    payload = None
    if fp.exists():
        try:
            payload = json.loads(fp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = None
    out = summarize_research(payload, run_id)
    out["run_id"] = run_id
    return out


def _locked_update(status_file: Path, slug: str, entry_fn) -> None:
    status_file.parent.mkdir(parents=True, exist_ok=True)
    lock_path = status_file.with_suffix(status_file.suffix + ".lock")
    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            data = json.loads(status_file.read_text(encoding="utf-8")) if status_file.exists() else {}
            if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
                data = {"schema_version": SCHEMA_VERSION, "cards": {}}
            data.setdefault("cards", {})
            data["cards"][slug] = entry_fn(data["cards"].get(slug))
            tmp = status_file.with_suffix(status_file.suffix + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, status_file)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def init_statuses(status_file: Path, slugs: list[str]) -> None:
    for slug in slugs:
        _locked_update(status_file, slug, lambda _old: {
            "execution": {"status": "not_started", "exit_code": None, "failure_reason": None},
            "research": None, "updated_at": _now()})


def record(status_file: Path, slug: str, exit_code: int, data_root: Path) -> None:
    execution = {"status": "succeeded" if exit_code == 0 else "failed",
                 "exit_code": int(exit_code),
                 "failure_reason": None if exit_code == 0 else f"use_case_agent exited with code {exit_code}"}
    research = research_for_slug(slug, data_root) if exit_code == 0 else {
        "run_id": None, "status": "failed", "reason": "execution_failed", **_EMPTY}
    _locked_update(status_file, slug, lambda _old: {"execution": execution, "research": research,
                                                    "updated_at": _now()})


def main(argv: list[str]) -> int:
    from scripts.paths_cfg import mc_data
    if len(argv) >= 3 and argv[0] == "init":
        init_statuses(Path(argv[1]), argv[2:])
        return 0
    if len(argv) == 4 and argv[0] == "record":
        record(Path(argv[1]), argv[2], int(argv[3]), mc_data())
        return 0
    if len(argv) == 3 and argv[0] == "research":
        # Явный run_id: только его use-cases.json, без выбора «последнего» запуска.
        base = mc_data() / "research" / argv[1] / "gemini-runs" / argv[2]
        fp = base / "use-cases.json"
        payload = None
        if fp.exists():
            try:
                payload = json.loads(fp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                payload = None
        out = summarize_research(payload, argv[2])
        out["run_id"] = argv[2]
        print(json.dumps(out, ensure_ascii=False))
        return 0
    print("usage: use_case_status init <file> <slug...> | record <file> <slug> <exit_code> | research <slug> <run_id>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
