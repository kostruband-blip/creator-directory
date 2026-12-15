#!/usr/bin/env python3
"""Offline tests of the quality pipeline (core/quality/pipeline.py, stage 10 of docs/human-enrichment, spec 11):

    python3 core/test_pipeline.py

The run modes (spec 11.6) and their safe default; PRODUCTION_APPROVED counts only with every condition of the owner's
permission; the stage switches in the daily update follow the mode; one pass of the chain with isolated stages - an
unavailable model or a broken stage is reported, never a verdict about the card (spec 11.4); a re-run creates no
duplicates and keeps the evidence and the person's decision (spec 11.3); PUBLISH_READY joins the automatic and the
human decision; the gate stops the daily update only in PRODUCTION_APPROVED; the CLI; cards never change.
"""
import json
import os
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys.path and os.path.abspath(sys.path[0]) == os.path.join(REPO, "core"):
    sys.path.pop(0)
sys.path.insert(0, REPO)
from core.quality import evidence as E  # noqa: E402
from core.quality import pipeline as P  # noqa: E402
from core.quality import review as R  # noqa: E402
from core import daily_update as DU  # noqa: E402
from core import test_controller as TC  # noqa: E402
from core import test_research as TR  # noqa: E402
from core import test_seo as TS  # noqa: E402

TODAY = TC.TODAY
AT = "2026-12-17T10:00:00Z"
CLI = [sys.executable, os.path.join(REPO, "core", "quality", "pipeline.py")]
PERMIT = {"by": "kostruband-blip", "at": "2026-12-20"}


def ok(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


def cfg(mode=None, approval=None, enforce=False, top="observe", **extra):
    c = {"enabled": True, "mode": top, "quality_controller": {"enforce": enforce}}
    if mode is not None or approval is not None:
        c["pipeline"] = {"mode": mode, "production_approval": approval}
    c.update(extra)
    return c


def set_cfg(root, c):
    with open(os.path.join(root, "core", "quality.json"), "w", encoding="utf-8") as f:
        json.dump(c, f)


def read(root, *p):
    with open(os.path.join(root, *p), encoding="utf-8") as f:
        return f.read()


def no_gemini():
    raise RuntimeError("no Gemini in tests")


# ---------------------------------------------------------------- tests
def test_modes():
    ok(P.mode_of({}) == ("DRY_RUN", []), "no setting -> the safe default")
    ok(P.mode_of(cfg("dry_run"))[0] == "DRY_RUN", "case does not matter")
    m, w = P.mode_of(cfg("PUBLISH_EVERYTHING"))
    ok(m == "DRY_RUN" and w and "unknown" in w[0], "unknown mode -> DRY_RUN with a warning")
    for c, missing in ((cfg("PRODUCTION_APPROVED"), "production_approval.by"),
                       (cfg("PRODUCTION_APPROVED", {"by": "x"}, True, "enforce"), "production_approval.at"),
                       (cfg("PRODUCTION_APPROVED", PERMIT, False, "enforce"), "quality_controller.enforce"),
                       (cfg("PRODUCTION_APPROVED", PERMIT, True, "observe"), "mode != observe"),
                       (cfg("PRODUCTION_APPROVED", "yes", True, "enforce"), "production_approval.by")):
        m, w = P.mode_of(c)
        ok(m == "DRY_RUN" and w and missing in w[0], "PRODUCTION_APPROVED without %s -> DRY_RUN: %s" % (missing, w))
        ok(not P.enforcing(c), "not enforced without permission")
    full = cfg("PRODUCTION_APPROVED", PERMIT, True, "enforce")
    ok(P.mode_of(full) == ("PRODUCTION_APPROVED", []) and P.enforcing(full), "every condition -> production")
    ok(not P.enforcing(dict(full, enabled=False)), "the kill switch wins over everything")
    want = {"AUDIT_ONLY": {"seo_review", "quality_gate", "human_review"},
            "ENRICHMENT_ONLY": {"research", "enrichment"},
            "QUALITY_CHECK_ONLY": {"fact_check", "seo_review", "quality_gate", "human_review"},
            "MONITORING_ONLY": {"monitoring"}, "DRY_RUN": set(P.STAGES)}
    for mode, stages in want.items():
        got = {s for s in P.STAGES if P.stage_on(cfg(mode), s)}
        ok(got == stages, "%s runs %s, not %s" % (mode, sorted(stages), sorted(got)))
        ok(not any(P.stage_on(dict(cfg(mode), enabled=False), s) for s in P.STAGES), "kill switch: %s" % mode)
    ok(not P.stage_on(cfg("DRY_RUN", fact_check={"enabled": False}), "fact_check") and
       P.stage_on(cfg("DRY_RUN", fact_check={"enabled": False}), "seo_review"), "a section switch stops one stage")
    ok(not P.stage_on(cfg(), "publish") and not P.stage_on({"enabled": True, "pipeline": "junk"}, "nope"),
       "unknown stage is off")
    ok(P.mode_of({"pipeline": ["junk"], "quality_controller": "junk"})[0] == "DRY_RUN", "junk config -> DRY_RUN")
    real = P.load(REPO)
    ok(P.mode_of(real) == ("DRY_RUN", []) and not P.enforcing(real),
       "the repository runs the safe DRY_RUN (production needs the owner's permission)")


def test_daily_update_follows_mode():
    root = TS.mini()
    try:
        for mode in ("MONITORING_ONLY", "AUDIT_ONLY"):
            set_cfg(root, cfg(mode))
            ok(DU.research("creators", ["clipper"], root) == [], "%s: no research" % mode)
            ok(DU.enrich("creators", ["clipper"], root) == [], "%s: no texts" % mode)
            ok(DU.factcheck("creators", ["clipper"], root) == [], "%s: no fact check" % mode)
        set_cfg(root, cfg("ENRICHMENT_ONLY"))
        ok(DU.factcheck("creators", ["clipper"], root) == [] and DU.seo_review("creators", ["clipper"], root) == []
           and DU.quality_decision("creators", ["clipper"], [], root) == [], "ENRICHMENT_ONLY: no checks")
        set_cfg(root, cfg())
        ok(DU.pipeline_note(root) == [], "the default mode adds no report line")
        set_cfg(root, cfg("MONITORING_ONLY"))
        ok("только мониторинг" in DU.pipeline_note(root)[0], "another mode is named in the report")
        set_cfg(root, cfg("PRODUCTION_APPROVED"))
        note = DU.pipeline_note(root)
        ok("пробный" in note[0] and "не принята" in note[1], "a refused production setting is explained: %s" % note)
        ok(DU.quality_gate("creators", ["clipper"], root) == [], "not enforced -> the gate asks nothing")
        set_cfg(root, dict(cfg("MONITORING_ONLY"), monitoring={"enabled": True}))
        r = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "monitor.py"), "run", "--root", root,
                            "--catalog", "creators", "--offline"], capture_output=True, text=True)
        ok(r.returncode == 0 and '"disabled"' not in r.stdout, "MONITORING_ONLY runs the monitor: %s" % r.stdout[-300:])
        set_cfg(root, cfg("ENRICHMENT_ONLY"))
        r = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "monitor.py"), "run", "--root", root,
                            "--catalog", "creators", "--offline"], capture_output=True, text=True)
        ok(r.returncode == 0 and '"disabled": true' in r.stdout, "ENRICHMENT_ONLY: no monitoring: %s" % r.stdout[-300:])
    finally:
        shutil.rmtree(root)


def test_run_isolated_and_rerun():
    root = TS.mini()
    try:
        set_cfg(root, {"enabled": True, "research": {"delay_seconds": 0}})
        before = read(root, "tools.json")
        site = TR.Site({TR.CLIP: (200, TR.CLIP_HOME), TR.CLIP + "pricing": (200, TR.CLIP_PRICING)})
        s = P.run("creators", ["clipper"], root, mode="ENRICHMENT_ONLY", today=TODAY, fetcher=TR.fetcher(site),
                  make_gemini=no_gemini)
        ok(s["mode"] == "ENRICHMENT_ONLY" and s["stages"]["research"]["status"] == "ok" and
           s["stages"]["fact_check"] == {"status": "off"} and s["stages"]["monitoring"] == {"status": "off"},
           "only the stages of the mode run: %s" % s["stages"])
        ok(s["stages"]["enrichment"]["status"] in ("ok", "error"), "enrichment reported: %s" % s["stages"])
        rec = E.get_record("creators", "clipper", root)
        ok(rec["status"] == "researched", "no model is not a verdict: the card waits, status %s" % rec["status"])
        ok(not (rec.get("enrichment") or {}).get("version"), "no text invented without the model")
        claims = len(rec["claims"])
        ok(s["publish_ready"][0]["may_publish"] is False, "nothing decided -> not publish-ready")
        # a stage that breaks does not stop the next ones (spec 11.4)
        broken = dict(P._modules())

        class Boom:
            def __getattr__(self, name):
                def f(*a, **k):
                    raise ValueError("broken JSON from somewhere")
                return f
        real = P._modules
        P._modules = lambda: dict(broken, F=Boom())
        try:
            s = P.run("creators", ["clipper"], root, mode="QUALITY_CHECK_ONLY", today=TODAY, make_gemini=no_gemini)
        finally:
            P._modules = real
        ok(s["stages"]["fact_check"]["status"] == "error" and "broken JSON" in s["stages"]["fact_check"]["error"] and
           s["stages"]["seo_review"]["status"] in ("ok", "error") and
           s["stages"]["quality_gate"]["status"] == "ok", "an error stays in its stage: %s" % s["stages"])
        rec = E.get_record("creators", "clipper", root)
        ok(rec["status"] == "researched", "a broken stage gives no negative verdict: %s" % rec["status"])
        # re-run (spec 11.3): no duplicates, the evidence is kept
        P.run("creators", ["clipper"], root, mode="DRY_RUN", today=TODAY, fetcher=TR.fetcher(site),
              make_gemini=no_gemini)
        rec2 = E.get_record("creators", "clipper", root)
        ok(len(rec2["claims"]) >= claims and len({c["claim_id"] for c in rec2["claims"]}) == len(rec2["claims"]),
           "a re-run keeps every claim once")
        ok(len(os.listdir(os.path.join(root, E.STORE, "creators"))) == 1, "one record per card")
        errors, _, n = E.validate_store(root, TODAY)
        ok(n == 1 and not errors, "the store validates after the runs: %s" % errors)
        ok(read(root, "tools.json") == before, "cards never change")
    finally:
        shutil.rmtree(root)


def test_publish_ready_and_status():
    root = TS.mini()
    try:
        rec = TC.chain(root)
        TC.decide(rec, checks=["build_site.py failed: KeyError 'name'"])
        E.save_record(rec, root, today=TODAY)
        r = P.publish_ready("creators", ["clipper", "opus-clip", "ghost"], root)
        ok([x["may_publish"] for x in r] == [False, False, False], "person needed / no record / no card: %s" % r)
        ok(r[0]["decision"] == "HUMAN_REVIEW_REQUIRED" and "no evidence" in r[1]["reasons"][0] and
           r[2]["reasons"] == ["no card"], "the reasons: %s" % r)
        row = P.status("creators", ["clipper", "ghost"], root)
        ok(row[0]["stage"] == "HUMAN_REVIEW" and row[1]["stage"] == "missing card", "status rows: %s" % row)
        good, msg = R.decide("creators", "clipper", "APPROVE", "kostruband-blip", "the build error is unrelated",
                             root=root, association="OWNER", at=AT)
        ok(good, msg)
        r = P.publish_ready("creators", ["clipper"], root)[0]
        ok(r["may_publish"] and r["by"] == "human" and r["decision"] == "APPROVE", "the person's decision: %s" % r)
        ok(P.status("creators", None, root)[0]["stage"] == "PUBLISH_READY", "status of every record")
        # a re-run of the checks keeps the person's decision (spec 11.3)
        P.run("creators", ["clipper"], root, mode="AUDIT_ONLY", today="2026-12-18", make_gemini=no_gemini)
        ok(len(R.load_decisions("creators", "clipper", root)) == 1 and
           P.publish_ready("creators", ["clipper"], root)[0]["may_publish"], "a re-run never resets a decision")
        # the gate of the daily update: only in PRODUCTION_APPROVED
        set_cfg(root, cfg("PRODUCTION_APPROVED", PERMIT, True, "enforce"))
        ok(DU.quality_gate("creators", ["clipper"], root) == [], "an approved card passes the gate")
        g = DU.quality_gate("creators", ["opus-clip"], root)
        ok(len(g) == 1 and g[0].startswith("quality gate: ") and "no evidence" in g[0],
           "a card without a decision is stopped in production: %s" % g)
        set_cfg(root, cfg("DRY_RUN", PERMIT, True, "enforce"))
        ok(DU.quality_gate("creators", ["opus-clip"], root) == [], "DRY_RUN never stops publishing")
    finally:
        shutil.rmtree(root)


def test_cli():
    root = TS.mini()
    try:
        r = subprocess.run(CLI + ["--root", root, "modes"], capture_output=True, text=True)
        ok(r.returncode == 0 and "* DRY_RUN" in r.stdout and "enforced: False" in r.stdout, r.stdout)
        set_cfg(root, cfg("PRODUCTION_APPROVED"))
        r = subprocess.run(CLI + ["--root", root, "modes"], capture_output=True, text=True)
        ok("WARNING PRODUCTION_APPROVED needs" in r.stdout and "* DRY_RUN" in r.stdout, r.stdout)
        set_cfg(root, {"enabled": True, "research": {"delay_seconds": 0}})
        r = subprocess.run(CLI + ["--root", root, "run", "--catalog", "creators", "--ids", "clipper", "--mode",
                                  "ENRICHMENT_ONLY", "--offline", "--today", TODAY], capture_output=True, text=True)
        line = [x for x in r.stdout.splitlines() if x.startswith("PIPELINE_SUMMARY ")]
        ok(r.returncode == 0 and line, "run prints a summary: %s %s" % (r.stdout[-300:], r.stderr[-600:]))
        s = json.loads(line[0][len("PIPELINE_SUMMARY "):])
        ok(s["mode"] == "ENRICHMENT_ONLY" and s["stages"]["research"]["status"] == "ok", s)
        r = subprocess.run(CLI + ["--root", root, "status", "--catalog", "creators"], capture_output=True, text=True)
        ok(r.returncode == 0 and '"id": "clipper"' in r.stdout, r.stdout + r.stderr)
        r = subprocess.run(CLI + ["--root", root, "ready", "--catalog", "creators", "--ids", "clipper"],
                           capture_output=True, text=True)
        ok(r.returncode == 0 and r.stdout.startswith("READY_SUMMARY ") and '"may_publish": false' in r.stdout,
           r.stdout + r.stderr)
        set_cfg(root, {"enabled": False})
        r = subprocess.run(CLI + ["--root", root, "run", "--catalog", "creators", "--ids", "clipper"],
                           capture_output=True, text=True)
        ok('"disabled": true' in r.stdout, "kill switch: %s" % r.stdout)
    finally:
        shutil.rmtree(root)


def test_inputs_and_report():
    ids, e = P.check_inputs("tales", " moon-beds, a.b_c ,", "quality_check_only", manual=True)
    ok(ids == ["moon-beds", "a.b_c"] and e == [], "good inputs: %s %s" % (ids, e))
    for args, why in ((("wedding", "", ""), "unknown catalog"), (("tales", "a;rm -rf /", ""), "not a card id"),
                      (("tales", "$(id)", ""), "not a card id"), (("tales", "A", ""), "not a card id"),
                      (("tales", ",".join("x%d" % i for i in range(21)), ""), "at most 20"),
                      (("tales", "a,a", ""), "twice"), (("tales", "", "PUBLISH"), "unknown mode"),
                      (("tales", "", "production_approved"), "never publishes")):
        _, e = P.check_inputs(*args, manual=True)
        ok(any(why in x for x in e), "%s -> %s: %s" % (args, why, e))
    ok(P.check_inputs("tales", "", "PRODUCTION_APPROVED")[1] == [], "outside a manual run the config decides")
    r = subprocess.run(CLI + ["run", "--manual", "--catalog", "tales", "--ids", "x;y", "--mode", "AUDIT_ONLY"],
                       capture_output=True, text=True)
    ok(r.returncode == 2 and "INPUT ERROR not a card id" in r.stdout and "PIPELINE_SUMMARY" not in r.stdout,
       "bad inputs stop the run before anything: %s" % r.stdout)
    root = TS.mini()
    try:
        set_cfg(root, {"enabled": True, "research": {"delay_seconds": 0}})
        rep, js = os.path.join(root, "r.txt"), os.path.join(root, "s.json")
        env = dict(os.environ, RUN_URL="https://github.com/x/actions/runs/1")
        r = subprocess.run(CLI + ["--root", root, "run", "--manual", "--catalog", "creators", "--ids", "clipper",
                                  "--mode", "ENRICHMENT_ONLY", "--offline", "--today", TODAY, "--report", rep, "--json",
                                  js], capture_output=True, text=True, env=env)
        ok(r.returncode == 0, r.stdout[-300:] + r.stderr[-600:])
        text = read(root, "r.txt")
        s = json.loads(read(root, "s.json"))
        o = s["outcome"]
        ok(o["processed"] == 1 and o["successful"] == 0 and o["problems"] + o["human"] == 1,
           "the researched card counted (no text, no decision yet): %s" % o)
        for want in ("ручной запуск", "только тексты", "Карточек обработано: 1", "успешно: 0", "ждут человека",
                     "Подробности: https://github.com/x/actions/runs/1"):
            ok(want in text, "report has %r: %s" % (want, text))
        ok("<" not in text.replace("<b>", "").replace("</b>", ""), "no raw markup from data")
        fake = {"catalog": "tales", "mode": "DRY_RUN", "warnings": [], "stages": {
            "fact_check": {"status": "error", "error": "GeminiError: <quota>"}, "monitoring": {"status": "ok"}}}
        t = P.report_text(fake, {"processed": 0, "successful": 0, "problems": 0, "human": 0, "problem_ids": [],
                                 "human_ids": [], "monitored": 2, "monitor_actions": {"NO_ACTION": 2},
                                 "errors": ["fact_check: GeminiError: <quota>"]})
        ok("❗ Ошибка этапа" in t and "&lt;quota&gt;" in t and "не в минус" in t and "перепроверено 2" in t,
           "critical errors are reported, escaped: %s" % t)
        # a card left out because its save failed is named (pilot, stage 13: it used to be silent)
        fake["stages"]["research"] = {"status": "ok", "ids": [], "skipped_why": ["robocode: research failed: <x>"]}
        o = P.outcome(fake, root)
        ok(o["skipped"] == ["источники — robocode: research failed: <x>"], "skips in the outcome: %s" % o["skipped"])
        t = P.report_text(fake, dict(o, monitored=0))
        ok("пропущено (ошибка): источники — robocode: research failed: &lt;x&gt;" in t, "skips reported: %s" % t)
    finally:
        shutil.rmtree(root)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print("ALL OK (%d)" % len(tests))
