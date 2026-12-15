#!/usr/bin/env python3
"""Quality pipeline (stage 10 of docs/human-enrichment, spec section 11): the stages as one reproducible chain.

The daily catalog update (core/daily_update.py, GitHub Actions) stays the engine: it discovers the new cards and
publishes them exactly as before; the quality stages run inside it, each in its own module (spec 11.2):

  DISCOVER       core/daily_update.py + the catalog factories (unchanged)
  RESEARCH       core/quality/research.py   official pages -> sources, claims, conflicts
  EVIDENCE       core/quality/evidence.py   the store and its validator (every stage writes through it)
  ENRICHMENT     core/quality/enrich.py     texts only from the supported facts
  FACT_CHECK     core/quality/factcheck.py  independent check of every statement
  SEO_REVIEW     core/quality/seo.py        editorial / SEO rules, the built page
  QUALITY_GATE   core/quality/controller.py one decision per card
  HUMAN_REVIEW   core/quality/review.py     the queue pull request, decisions by comments
  PUBLISH_READY  this module                which new cards may go out (both results, the user's rules)
  MONITORING     core/quality/monitor.py    published cards checked again

Run modes (spec 11.6), core/quality.json -> pipeline.mode:
  AUDIT_ONLY          reports from what is stored: SEO review, quality decision, review queue (no Gemini, no web)
  DRY_RUN             every stage, results only in quality/ - the published data are not changed (DEFAULT)
  ENRICHMENT_ONLY     research + text drafts
  QUALITY_CHECK_ONLY  fact check, SEO review, decision, queue for what is stored (no new texts)
  MONITORING_ONLY     the re-checks of published cards
  PRODUCTION_APPROVED every stage AND the decision is enforced: a new card that is not publish-ready is not
                      published. Only with the owner's written permission: pipeline.production_approval {by, at},
                      quality_controller.enforce = true and top-level mode != "observe" - all four; anything less
                      falls back to DRY_RUN with a warning (spec 15: production only with permission).

Safe re-runs (spec 11.3): every stage keys its work by card id, text version and fact checksum and skips what has
not changed; nothing is deleted (old versions / claims are kept as previous / outdated); human decisions live in
their own append-only files; the revision loop is limited. Errors (spec 11.4): every stage runs isolated - an API
error, an exhausted limit, an unreachable source, a broken model answer or a timeout is reported and the card waits
for the next run; a temporary error is never turned into a negative verdict about the card.

    python3 core/quality/pipeline.py modes
    python3 core/quality/pipeline.py run --catalog tales --ids a,b [--mode QUALITY_CHECK_ONLY] [--offline]
                                         [--manual] [--report report.txt] [--json summary.json]
    python3 core/quality/pipeline.py status --catalog tales [--ids a,b]
    python3 core/quality/pipeline.py ready --catalog tales --ids a,b
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)  # never shadow the stdlib with core/ modules

import argparse  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PIPELINE_VERSION = "pipeline-1"
STAGES = ("research", "enrichment", "fact_check", "seo_review", "quality_gate", "human_review", "monitoring")
SECTION = {"research": "research", "enrichment": "enrichment", "fact_check": "fact_check", "seo_review": "seo_review",
           "quality_gate": "quality_controller", "human_review": "human_review", "monitoring": "monitoring"}
MODES = {
    "AUDIT_ONLY": ("seo_review", "quality_gate", "human_review"),
    "DRY_RUN": STAGES,
    "ENRICHMENT_ONLY": ("research", "enrichment"),
    "QUALITY_CHECK_ONLY": ("fact_check", "seo_review", "quality_gate", "human_review"),
    "MONITORING_ONLY": ("monitoring",),
    "PRODUCTION_APPROVED": STAGES,
}
DEFAULT_MODE = "DRY_RUN"
MODE_RU = {"AUDIT_ONLY": "только аудит", "DRY_RUN": "пробный (без изменения сайтов)",
           "ENRICHMENT_ONLY": "только тексты", "QUALITY_CHECK_ONLY": "только проверки",
           "MONITORING_ONLY": "только мониторинг", "PRODUCTION_APPROVED": "рабочий (с разрешения владельца)"}


# ---------------------------------------------------------------- modes (pure: no imports of the stages)
def load(root=REPO):
    try:
        with open(os.path.join(root, "core", "quality.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def mode_of(cfg):
    """-> (mode, [warnings]). Anything unknown or not fully permitted falls back to the safe DRY_RUN."""
    p = cfg.get("pipeline") if isinstance(cfg.get("pipeline"), dict) else {}
    m = str(p.get("mode") or DEFAULT_MODE).strip().upper()
    if m not in MODES:
        return DEFAULT_MODE, ["unknown pipeline.mode %r: %s is used" % (p.get("mode"), DEFAULT_MODE)]
    if m == "PRODUCTION_APPROVED":
        appr = p.get("production_approval") if isinstance(p.get("production_approval"), dict) else {}
        qc = cfg.get("quality_controller") if isinstance(cfg.get("quality_controller"), dict) else {}
        missing = [x for x, okay in (("production_approval.by", str(appr.get("by") or "").strip()),
                                     ("production_approval.at", str(appr.get("at") or "").strip()),
                                     ("quality_controller.enforce", qc.get("enforce") is True),
                                     ("mode != observe", str(cfg.get("mode") or "observe") != "observe"))
                   if not okay]
        if missing:
            return DEFAULT_MODE, ["PRODUCTION_APPROVED needs the owner's permission (%s): %s is used"
                                  % (", ".join(missing), DEFAULT_MODE)]
    return m, []


def stage_on(cfg, stage):
    """The kill switch, the stage's own section switch and the run mode together."""
    if not cfg.get("enabled") or stage not in STAGES:
        return False
    sec = cfg.get(SECTION[stage]) if isinstance(cfg.get(SECTION[stage]), dict) else {}
    return sec.get("enabled", True) is not False and stage in MODES[mode_of(cfg)[0]]


def enforcing(cfg):
    return bool(cfg.get("enabled")) and mode_of(cfg)[0] == "PRODUCTION_APPROVED"


# ---------------------------------------------------------------- the stages (imported when used)
def _modules():
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from core.quality import controller as C, enrich as N, evidence as E, factcheck as F, monitor as M  # noqa
    from core.quality import research as RS, review as R, seo as S  # noqa
    return {"C": C, "N": N, "E": E, "F": F, "M": M, "RS": RS, "R": R, "S": S}


def publish_ready(catalog, ids, root=REPO, today=None):
    """-> [{id, may_publish, decision, by, reasons}]: the automatic decision and a person's decision together
    (review.effective); no record / no decision = not ready. Read only.

    Scenario I of spec 13.3 (an attempt to get past the gate): the stored decision is not trusted on its own - the
    record must pass the validator, and the controller's decision is computed again from the stored checks (on a
    copy, nothing is saved); when the two differ, or the record is invalid, the card is not ready."""
    import copy
    m = _modules()
    C, E, R = m["C"], m["E"], m["R"]
    by_id = {c.get("id"): c for c in R.cards(catalog, root)}
    _, qcfg, _ = C.load_config(root)
    out = []
    for iid in ids:
        card, rec = by_id.get(iid), E.get_record(catalog, iid, root) if by_id.get(iid) else None
        if not card or not rec:
            out.append({"id": iid, "may_publish": False, "decision": None, "by": None,
                        "reasons": ["no card" if not card else "no evidence record (not researched)"]})
            continue
        eff = R.effective(rec, card, R.load_decisions(catalog, iid, root))
        qc = R.controller(rec)
        reasons = [f.get("kind") for f in R.L(qc.get("blocking"))] or ([] if eff["decision"] else ["no decision yet"])
        ready = eff["may_publish"]
        try:
            errors, _ = E.validate_record(rec, today=today)
        except Exception as e:  # noqa: BLE001
            errors = ["%s: %s" % (type(e).__name__, e)]
        if errors:
            ready, reasons = False, ["evidence_invalid"] + reasons
        elif ready and eff["by"] == "controller":  # an approval must follow from the stored checks
            again = copy.deepcopy(rec)
            try:
                C.control_card(again, card, catalog, qc.get("checked_at"), qcfg, None, "observe", True)
                redo = R.D(R.D(again.get("quality")).get("controller"))
            except Exception:  # noqa: BLE001
                redo = {}
            if redo.get("decision") not in ("APPROVE", "APPROVE_WITH_WARNINGS"):
                ready = False
                reasons = ["decision_mismatch"] + [f.get("kind") for f in R.L(redo.get("blocking"))]
        out.append({"id": iid, "name": card.get("name_en") or card.get("name"), "may_publish": ready,
                    "decision": eff["decision"] if ready or not eff["may_publish"] else "BLOCKED",
                    "by": eff["by"] if ready or not eff["may_publish"] else "rule",
                    "reasons": reasons})
    return out


def run(catalog, ids, root=REPO, mode=None, today=None, checks=None, fetcher=None, make_gemini=None):
    """One pass of the chain for these card ids (plus what each stage still has pending) -> summary. Each stage is
    isolated: its error is reported, the next stages go on with what is stored."""
    cfg = load(root)
    warnings = []
    if mode:
        cfg = dict(cfg, pipeline=dict(cfg.get("pipeline") or {}, mode=mode))
    eff_mode, w = mode_of(cfg)
    warnings += w
    m = _modules()
    summary = {"catalog": catalog, "pipeline_version": PIPELINE_VERSION, "mode": eff_mode, "warnings": warnings,
               "stages": {}, "enforced": enforcing(cfg)}
    ids = list(ids)

    def more(pending):
        try:
            return ids + [i for i in pending(catalog, root) if i not in ids]
        except Exception:  # noqa: BLE001
            return ids

    steps = [
        ("research", lambda: m["RS"].run(catalog, ids, root, fetcher, m["RS"].load_config(root)["research"], today)
         if ids else {"items": [], "skipped": []}),
        ("enrichment", lambda: m["N"].run(catalog, more(m["N"].pending), root, today=today, make_gemini=make_gemini)),
        ("fact_check", lambda: m["F"].run(catalog, more(m["F"].pending), root, today=today, make_gemini=make_gemini)),
        ("seo_review", lambda: m["S"].run(catalog, more(m["S"].pending), root, today=today)),
        ("quality_gate", lambda: m["C"].run(catalog, more(m["C"].pending), root, today=today, checks=checks,
                                            mode="production" if summary["enforced"] else "observe")),
        ("human_review", lambda: m["R"].summary(m["R"].items(root))),
        ("monitoring", lambda: m["M"].run(catalog, root, fetcher, today=today)),
    ]
    for name, call in steps:
        if not stage_on(cfg, name):
            summary["stages"][name] = {"status": "off"}
            continue
        try:
            s = call()
            touched = [it.get("id") for it in (s.get("items") or []) + (s.get("deep") or [])
                       if isinstance(it, dict) and it.get("id")]
            summary["stages"][name] = {"status": "ok", "items": len(s.get("items") or s.get("deep") or []),
                                       "ids": touched,
                                       "skipped": len(s.get("skipped") or []),
                                       # why a card was left out: a failed save must be seen (pilot, stage 13)
                                       "skipped_why": ["%s: %s" % (x.get("id"), str(x.get("why"))[:160])
                                                       for x in (s.get("skipped") or []) if isinstance(x, dict)][:5],
                                       "detail": {k: s.get(k) for k in ("statuses", "decisions", "actions", "open",
                                                                        "deferred") if s.get(k) is not None}}
        except Exception as e:  # noqa: BLE001 - spec 11.4: reported, never a verdict about the card
            summary["stages"][name] = {"status": "error", "error": ("%s: %s" % (type(e).__name__, e))[:300]}
    try:
        summary["publish_ready"] = publish_ready(catalog, ids, root, today) if ids else []
    except Exception as e:  # noqa: BLE001
        summary["publish_ready"] = []
        summary["stages"]["publish_ready"] = {"status": "error", "error": str(e)[:300]}
    return summary


def status(catalog, ids=None, root=REPO):
    """Where every card stands in the chain (read only) -> rows."""
    m = _modules()
    E, R = m["E"], m["R"]
    by_id = {c.get("id"): c for c in R.cards(catalog, root)}
    d = os.path.join(root, E.STORE, catalog)
    have = sorted(os.path.splitext(n)[0] for n in os.listdir(d)) if os.path.isdir(d) else []
    rows = []
    for iid in ids or have:
        card = by_id.get(iid)
        rec = E.get_record(catalog, iid, root) if card else None
        if not rec:
            rows.append({"id": iid, "stage": "DISCOVER" if card else "missing card"})
            continue
        enr = R.D(rec.get("enrichment"))
        fc, sr, qc = R.current(rec, "fact_check"), R.current(rec, "seo"), R.controller(rec)
        decs = R.load_decisions(catalog, iid, root)
        hs = R.state(rec, card, decs)
        eff = R.effective(rec, card, decs)
        stage = ("RESEARCH" if rec.get("status") in ("new", "research_incomplete", "research_conflict") else
                 "ENRICHMENT" if not enr.get("version") or enr.get("stale") else
                 "FACT_CHECK" if not fc else "SEO_REVIEW" if not sr else "QUALITY_GATE" if not qc else
                 "HUMAN_REVIEW" if hs in ("open", "deferred") else
                 "PUBLISH_READY" if eff["may_publish"] else "BLOCKED")
        rows.append({"id": iid, "stage": stage, "status": rec.get("status"), "text": enr.get("version"),
                     "fact_check": (fc or {}).get("status"), "seo": (sr or {}).get("status"),
                     "decision": qc.get("decision"), "human": hs, "effective": eff["decision"],
                     "monitoring": R.D(R.D(rec.get("quality")).get("monitoring")).get("action")})
    return rows


ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
MAX_IDS = 20


def check_inputs(catalog, ids_text, mode, manual=False):
    """The inputs of a manual run (GitHub workflow_dispatch) -> (ids, [errors]). Nothing of them reaches a shell:
    the workflow passes them through the environment and this check runs before anything else."""
    errors = []
    if catalog not in ("creators", "tales", "classes"):
        errors.append("unknown catalog %r" % str(catalog)[:40])
    ids = [x.strip() for x in str(ids_text or "").split(",") if x.strip()]
    bad = [x for x in ids if not ID_RE.match(x)]
    if bad:
        errors.append("not a card id: %s" % ", ".join(repr(x[:40]) for x in bad[:3]))
    if len(ids) > MAX_IDS:
        errors.append("at most %d cards per run (%d given)" % (MAX_IDS, len(ids)))
    if len(set(ids)) != len(ids):
        errors.append("a card id is given twice")
    m = str(mode or "").strip().upper()
    if m and m not in MODES:
        errors.append("unknown mode %r" % str(mode)[:40])
    if manual and m == "PRODUCTION_APPROVED":
        errors.append("a manual run never publishes: PRODUCTION_APPROVED is set only in core/quality.json")
    return ids, errors


def outcome(summary, root=REPO):
    """-> counts for the report (spec 12.6): processed / successful / with problems / waiting for a person."""
    ids = []
    for name in ("research", "enrichment", "fact_check", "seo_review", "quality_gate"):
        for i in (summary["stages"].get(name) or {}).get("ids") or []:
            if i not in ids:
                ids.append(i)
    rows = [r for r in status(summary["catalog"], ids, root) if r.get("stage") != "missing card"] if ids else []
    ok = [r for r in rows if r.get("effective") in ("APPROVE", "APPROVE_WITH_WARNINGS")]
    human = [r for r in rows if r not in ok and (r.get("human") in ("open", "deferred") or
                                                 r.get("effective") == "HUMAN_REVIEW_REQUIRED")]
    problems = [r for r in rows if r not in ok and r not in human]
    mon = summary["stages"].get("monitoring") or {}
    return {"processed": len(rows), "successful": len(ok), "problems": len(problems), "human": len(human),
            "problem_ids": [r["id"] for r in problems][:10], "human_ids": [r["id"] for r in human][:10],
            "monitored": len(mon.get("ids") or []), "monitor_actions": (mon.get("detail") or {}).get("actions") or {},
            "errors": ["%s: %s" % (k, v.get("error")) for k, v in summary["stages"].items()
                       if v.get("status") == "error"],
            "skipped": ["%s — %s" % (STAGE_RU.get(k, k), w) for k, v in summary["stages"].items()
                        for w in v.get("skipped_why") or []][:8]}


STAGE_RU = {"research": "источники", "enrichment": "тексты", "fact_check": "проверка фактов", "seo_review": "SEO",
            "quality_gate": "контроль качества", "human_review": "очередь человека", "monitoring": "мониторинг",
            "publish_ready": "допуск к публикации"}


def report_text(summary, out, run_url=""):
    """One summary message for Telegram (spec 12.6: no message per operation)."""
    def esc(x):
        return str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    cat = {"creators": "CreatorDirectory", "tales": "TaleNook — сказки", "classes": "TaleNook — занятия"}
    lines = ["<b>Проверка качества — ручной запуск</b> (%s, режим: %s; сайты не меняются)" % (
        cat.get(summary["catalog"], summary["catalog"]), MODE_RU.get(summary["mode"], summary["mode"]))]
    lines += ["⚠ " + esc(w[:200]) for w in summary.get("warnings") or []]
    ran = [STAGE_RU.get(k, k) for k, v in summary["stages"].items() if v.get("status") != "off"]
    lines.append("Этапы: %s." % (", ".join(ran) or "ни одного (выключено)"))
    lines.append("Карточек обработано: %d · успешно: %d · с проблемами: %d · ждут человека: %d." % (
        out["processed"], out["successful"], out["problems"], out["human"]))
    if out["problem_ids"]:
        lines.append("  – с проблемами: %s" % esc(", ".join(out["problem_ids"])))
    if out["human_ids"]:
        lines.append("  – ждут человека: %s" % esc(", ".join(out["human_ids"])))
    if (summary["stages"].get("monitoring") or {}).get("status") == "ok":
        acts = ", ".join("%s — %d" % (k, v) for k, v in sorted(out["monitor_actions"].items()))
        lines.append("Мониторинг: перепроверено %d%s." % (out["monitored"], (" (%s)" % acts) if acts else ""))
    for x in out.get("skipped") or []:
        lines.append("  – пропущено (%s): %s" % ("ошибка" if "failed" in x or "error" in x.lower() else "лимит или нет "
                                                  "данных", esc(x[:220])))
    for e in out["errors"]:
        lines.append("❗ Ошибка этапа (карточкам это не в минус, повторится в следующий раз): %s" % esc(e[:200]))
    if run_url:
        lines.append("Подробности: %s" % run_url)
    return "\n".join(lines) + "\n"


def no_gemini():
    raise RuntimeError("offline: no Gemini")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=REPO)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("modes")
    r = sub.add_parser("run")
    r.add_argument("--catalog", required=True)
    r.add_argument("--ids", default="")
    r.add_argument("--mode", default="")
    r.add_argument("--today", default="")
    r.add_argument("--offline", action="store_true", help="no network and no Gemini (tests)")
    r.add_argument("--manual", action="store_true", help="a run started by hand: the inputs are checked strictly")
    r.add_argument("--report", default="", help="write the Russian summary for Telegram here")
    r.add_argument("--json", default="", help="write the summary as JSON here")
    s = sub.add_parser("status")
    s.add_argument("--catalog", required=True, choices=("creators", "tales", "classes"))
    s.add_argument("--ids", default="")
    q = sub.add_parser("ready")
    q.add_argument("--catalog", required=True, choices=("creators", "tales", "classes"))
    q.add_argument("--ids", required=True)
    q.add_argument("--today", default="")
    a = ap.parse_args(argv)
    cfg = load(a.root)
    if a.cmd == "modes":
        mode, w = mode_of(cfg)
        for k, stages in MODES.items():
            print("%s %-20s %s" % ("*" if k == mode else " ", k, ", ".join(stages)))
        for x in w:
            print("WARNING " + x)
        print("enforced: %s" % enforcing(cfg))
        return 0
    if a.cmd == "run":
        ids, errors = check_inputs(a.catalog, a.ids, a.mode, a.manual)
        if errors:
            for e in errors:
                print("INPUT ERROR " + e)
            return 2
    ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    if a.cmd == "ready":
        res = publish_ready(a.catalog, ids, a.root, a.today or None)
        print("READY_SUMMARY " + json.dumps({"catalog": a.catalog, "enforced": enforcing(cfg), "items": res},
                                            ensure_ascii=False))
        return 0
    if a.cmd == "status":
        for row in status(a.catalog, ids or None, a.root):
            print(json.dumps(row, ensure_ascii=False))
        return 0
    if not cfg.get("enabled"):
        print("PIPELINE_SUMMARY " + json.dumps({"catalog": a.catalog, "disabled": True}))
        return 0
    fetcher, make_gemini = None, None
    if a.offline:
        m = _modules()
        fetcher = m["RS"].Fetcher(opener=m["RS"].offline_opener, delay=0)
        make_gemini = no_gemini
    s = run(a.catalog, ids, a.root, a.mode.strip().upper() or None, a.today or None, None, fetcher, make_gemini)
    for x in s["warnings"]:
        print("WARNING " + x)
    s["outcome"] = outcome(s, a.root)
    print("PIPELINE_SUMMARY " + json.dumps(s, ensure_ascii=False))
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(report_text(s, s["outcome"], os.environ.get("RUN_URL", "")))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            f.write(json.dumps(s, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
