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
    python3 core/quality/pipeline.py status --catalog tales [--ids a,b]
    python3 core/quality/pipeline.py ready --catalog tales --ids a,b
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)  # never shadow the stdlib with core/ modules

import argparse  # noqa: E402
import json  # noqa: E402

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


def publish_ready(catalog, ids, root=REPO):
    """-> [{id, may_publish, decision, by, reasons}]: the automatic decision and a person's decision together
    (review.effective); no record / no decision = not ready. Read only."""
    m = _modules()
    E, R = m["E"], m["R"]
    by_id = {c.get("id"): c for c in R.cards(catalog, root)}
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
        out.append({"id": iid, "name": card.get("name_en") or card.get("name"), "may_publish": eff["may_publish"],
                    "decision": eff["decision"], "by": eff["by"], "reasons": reasons})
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
            summary["stages"][name] = {"status": "ok", "items": len(s.get("items") or s.get("deep") or []),
                                       "skipped": len(s.get("skipped") or []),
                                       "detail": {k: s.get(k) for k in ("statuses", "decisions", "actions", "open",
                                                                        "deferred") if s.get(k) is not None}}
        except Exception as e:  # noqa: BLE001 - spec 11.4: reported, never a verdict about the card
            summary["stages"][name] = {"status": "error", "error": ("%s: %s" % (type(e).__name__, e))[:300]}
    try:
        summary["publish_ready"] = publish_ready(catalog, ids, root) if ids else []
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


def no_gemini():
    raise RuntimeError("offline: no Gemini")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=REPO)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("modes")
    r = sub.add_parser("run")
    r.add_argument("--catalog", required=True, choices=("creators", "tales", "classes"))
    r.add_argument("--ids", default="")
    r.add_argument("--mode", default="", choices=[""] + sorted(MODES))
    r.add_argument("--today", default="")
    r.add_argument("--offline", action="store_true", help="no network and no Gemini (tests)")
    s = sub.add_parser("status")
    s.add_argument("--catalog", required=True, choices=("creators", "tales", "classes"))
    s.add_argument("--ids", default="")
    q = sub.add_parser("ready")
    q.add_argument("--catalog", required=True, choices=("creators", "tales", "classes"))
    q.add_argument("--ids", required=True)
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
    ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    if a.cmd == "ready":
        res = publish_ready(a.catalog, ids, a.root)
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
    s = run(a.catalog, ids, a.root, a.mode or None, a.today or None, None, fetcher, make_gemini)
    for x in s["warnings"]:
        print("WARNING " + x)
    print("PIPELINE_SUMMARY " + json.dumps(s, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
