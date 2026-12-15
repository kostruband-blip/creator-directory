#!/usr/bin/env python3
"""Offline tests of the Quality Controller (core/quality/controller.py, stage 7 of docs/human-enrichment, spec 8):

    python3 core/test_controller.py

The whole chain on fixtures (research -> text -> fact check -> SEO review -> decision), Gemini faked. Each of the six
decisions comes from the rule meant for it; a blocking finding is never compensated by a high score (spec 8.3: good
SEO never makes up for an invented price); TaleNook child-safety rules; the revision loop (spec 8.7): the remarks go
to the Enrichment Engine, the new version is checked again, the attempts are limited and then a person decides; the
report has the fields of spec 8.8; the validator refuses inconsistent decisions; the CLI, the kill switch, cards
never change, junk never crashes.
"""
import copy
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys.path and os.path.abspath(sys.path[0]) == os.path.join(REPO, "core"):
    sys.path.pop(0)
sys.path.insert(0, REPO)
from core.quality import controller as C  # noqa: E402
from core.quality import enrich as N  # noqa: E402
from core.quality import evidence as E  # noqa: E402
from core.quality import factcheck as F  # noqa: E402
from core.quality import seo as S  # noqa: E402
from core import test_enrich as TE  # noqa: E402
from core import test_factcheck as TF  # noqa: E402
from core import test_seo as TS  # noqa: E402

TODAY = "2026-12-16"
AT6, AT7, AT8 = "2026-12-16T14:00:00Z", "2026-12-16T15:00:00Z", "2026-12-16T16:00:00Z"
CFG = copy.deepcopy(C.DEFAULTS)
CARD = TS.CARD


def ok(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


# ---------------------------------------------------------------- fixtures
def chain(root, rec=None, fc_answer=None, card=CARD):
    """Enriched Clipper -> fact check -> SEO review (in the mini repo with its built pages)."""
    rec = rec or TF.clip()
    F.check_card(rec, card, "creators", TF.gem(fc_answer or TF.answer(rec)), N.Budget(4), TS.ALL, TF.AT3, TF.CFG,
                 refresh=True)
    S.review_card(rec, card, "creators", TS.ALL, root, TS.AT4, TS.CFG, refresh=True, ctx={"corpus": []})
    return rec


def decide(rec, card=CARD, catalog="creators", at=AT6, cfg=None, checks=None, refresh=True):
    out = C.control_card(rec, card, catalog, at, cfg or CFG, checks, "observe", refresh)
    errors, _ = E.validate_record(rec, today=at[:10])
    ok(not [e for e in errors if "quality.controller" in e], "the decision is valid: %s" % errors)
    return out


def qc(rec):
    return rec["quality"]["controller"]


def kinds(rec, route=None):
    return {f["kind"] for f in qc(rec)["blocking"] if route is None or f["route"] == route}


# ---------------------------------------------------------------- tests
def test_approve_and_report():
    root = TS.mini()
    try:
        rec = chain(root)
        d, _ = decide(rec)
        q = qc(rec)
        ok(d == "APPROVE" and q["may_publish"], "a good card is approved: %s %s %s" % (d, q["blocking"], q["warnings"]))
        for k in ("item_id", "catalog", "pipeline_version", "checked_at", "components", "score", "blocking",
                  "warnings", "decision", "actions", "links"):
            ok(k in q, "report field %s (spec 8.8)" % k)
        ok(q["components"]["fact_check"]["current"] and q["components"]["seo"]["current"] and
           q["components"]["enrichment"]["model_version"] and q["components"]["fact_check"]["prompt_version"],
           "components with model and prompt versions")
        ok(q["links"]["evidence"] == "quality/evidence/creators/clipper.json", "link to the Evidence Record")
        ok(0 <= q["score"]["total"] <= 100 and q["score"]["complete"] and set(q["score"]["parts"]) ==
           set(C.DEFAULTS["weights"]), "score 0-100 from the six parts of spec 8.4: %s" % q["score"])
        ok(not q["enforced"] and q["mode"] == "observe", "observe mode: nothing enforced")
        ok(rec["history"][-1]["event"] == "quality_decision", "history")
        d, why = decide(rec, refresh=False)
        ok(d == "skipped" and "nothing changed" in why, "the same state is not decided twice")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK approve: report fields of spec 8.8, score 0-100, observe mode, no double decisions")


def test_warnings_and_score():
    root = TS.mini()
    try:
        rec = chain(root)
        S.review_card(rec, CARD, "creators", TS.ALL, root, TS.AT4, TS.CFG, refresh=True, ctx={"corpus": [
            TS.other("a", "Alpha", ["Alpha cuts long videos into ready Shorts with captions."]),
            TS.other("b", "Beta", ["Beta cuts long videos into ready Shorts with captions."])]})
        d, _ = decide(rec)
        ok(d == "APPROVE_WITH_WARNINGS" and qc(rec)["warnings"] and qc(rec)["may_publish"],
           "an SEO warning -> approved with warnings: %s" % d)
        rec = chain(root)
        d, _ = decide(rec, cfg=dict(CFG, approve_score=99))
        ok(d == "APPROVE_WITH_WARNINGS", "a score below the approve bar -> with warnings")
        d, _ = decide(rec, cfg=dict(CFG, revise_below=99, approve_score=99))
        ok(d == "REVISE" and "low_score" in kinds(rec, "revise"), "a score below the revise bar -> REVISE")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK warnings: SEO warnings / middling score -> APPROVE_WITH_WARNINGS, low score -> REVISE")


def test_no_compensation():
    root = TS.mini()
    try:
        rec = TF.clip()
        TF.with_item(rec, "features", "Exports in 8K with 50 free videos a month.", "Экспорт в 8K и 50 бесплатных видео.",
                     "Експорт у 8K і 50 безкоштовних відео.")
        bad = TF.answer(rec, {"features.3": ("supported", "purpose", "Shorts with captions")})
        rec = chain(root, rec, bad)
        ok(rec["reviews"]["fact_check"]["status"] == "fact_check_failed", "fixture: an invented feature / price")
        d, _ = decide(rec)
        ok(d == "REVISE" and "fact_errors" in kinds(rec, "revise") and not qc(rec)["may_publish"],
           "an invented price blocks: %s %s" % (d, qc(rec)["blocking"]))
        ok(qc(rec)["score"]["parts"]["technical"] == 100, "even with perfect technical SEO (no compensation)")
        rec = chain(root, card=dict(CARD, pricing_type="paid"))
        d, _ = decide(rec, card=dict(CARD, pricing_type="paid"))
        ok(d == "REJECT" and "card_field_contradicted" in kinds(rec, "reject"),
           "the card's own price contradicted by the sources -> REJECT: %s %s" % (d, qc(rec)["blocking"]))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK no compensation: an invented price blocks whatever the score; a contradicted card field rejects")


def test_reject_and_human():
    root = TS.mini()
    try:
        rec = chain(root)
        en = [t for _, _, t in S.text_items(rec["enrichment"]["languages"]["en"], "creators")]
        S.review_card(rec, CARD, "creators", TS.ALL, root, TS.AT4, TS.CFG, refresh=True,
                      ctx={"corpus": [TS.other("shortsy", "Shortsy", [t.replace("Clipper", "Shortsy") for t in en])]})
        d, _ = decide(rec)
        ok(d == "REJECT" and "duplicate" in kinds(rec), "a near-copy of another card -> REJECT")
        for card, kind in ((dict(CARD, url="https://clipper.example.ru/"), "excluded_domain"),
                           (dict(CARD, url=""), "card_invalid")):
            rec = chain(root)
            d, _ = decide(rec, card=card)
            ok(d == "REJECT" and kind in kinds(rec), "%s -> REJECT" % kind)
        rec = chain(root)
        rec["reviews"]["fact_check"]["status"] = "fact_check_human_review"
        d, _ = decide(rec)
        ok(d == "HUMAN_REVIEW_REQUIRED" and "fact_human" in kinds(rec, "human"), "fact checker asks a person")
        rec = chain(root)
        d, _ = decide(rec, checks=["validate_tools.py failed: tools[3].url is not https"])
        ok(d == "HUMAN_REVIEW_REQUIRED" and "publish_checks" in kinds(rec) and qc(rec)["technical_checks"] == "run",
           "failed publishing checks -> a person")
        rec = chain(root)
        rec["conflicts"].append({"conflict_id": "conflict-001", "field": "pricing.type",
                                 "values": [{"value": "free", "source_ids": ["src-001"]},
                                            {"value": "paid", "source_ids": ["src-002"]}],
                                 "detected_at": TF.AT3, "resolved_at": None, "resolution": None})
        d, _ = decide(rec)
        ok(d == "HUMAN_REVIEW_REQUIRED" and "source_conflict" in kinds(rec), "conflicting sources -> a person: %s" % d)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    root = TS.mini(noindex=True)
    try:
        rec = chain(root)
        d, _ = decide(rec)
        ok(d == "HUMAN_REVIEW_REQUIRED" and "page_problem" in kinds(rec), "a page that says noindex -> a person")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK reject (duplicate, .ru, no url) and human review (fact checker, publishing checks, conflict, page)")


def test_insufficient():
    root = TS.mini()
    try:
        rec = TE.creators_rec()
        rec["claims"] = [c for c in rec["claims"] if c["field"] != "purpose"]
        rec["status"] = "research_incomplete"
        d, _ = decide(rec)
        ok(d == "INSUFFICIENT_DATA" and "research_incomplete" in kinds(rec), "research incomplete: %s" % d)
        rec = TE.creators_rec()
        d, _ = decide(rec)
        ok(d == "INSUFFICIENT_DATA" and "no_text" in kinds(rec), "researched, no text yet")
        rec = TF.clip()
        d, _ = decide(rec)
        ok(d == "INSUFFICIENT_DATA" and "fact_check_pending" in kinds(rec), "no fact check yet")
        F.check_card(rec, CARD, "creators", TF.gem(TF.answer(rec)), N.Budget(4), TS.ALL, TF.AT3, TF.CFG)
        d, _ = decide(rec)
        ok(d == "INSUFFICIENT_DATA" and kinds(rec) == {"seo_pending"}, "no SEO review yet: %s" % kinds(rec))
        rec = chain(root)
        rec["enrichment"]["stale"] = True
        d, _ = decide(rec)
        ok(d == "INSUFFICIENT_DATA" and "text_stale" in kinds(rec), "stale text")
        rec = E.new_record("creators", "clipper", at=TF.AT)
        d, _ = decide(rec)
        ok(d == "INSUFFICIENT_DATA" and "no_evidence" in kinds(rec), "no sources at all")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK insufficient data: research incomplete, no text, no fact check, no SEO review, stale, no sources")


def test_child_safety():
    rec, card = TF.moonbeds()
    F.check_card(rec, card, "tales", TF.gem(TF.kid_answer(rec, {"verdict": "supported", "refs": [TF.ref(rec, "ages")],
                                                                "quote": "children aged 3-6 years"})),
                 N.Budget(4), [card], TF.AT3, TF.CFG)
    f = C.safety_group(rec, card, "tales")
    ok(not [x for x in f if x["severity"] == "blocking"] and "licence_unknown" in {x["kind"] for x in f},
       "confirmed age, no promises: nothing blocks (licence unknown is a warning): %s" % f)
    rec, card = TF.moonbeds()
    F.check_card(rec, card, "tales", TF.gem(TF.kid_answer(rec, {"verdict": "supported",
                                                                "refs": [TF.ref(rec, "age_rating")],
                                                                "quote": "Rated for 3+"})), N.Budget(4), [card],
                 TF.AT3, TF.CFG)
    d, _ = decide(rec, card=card, catalog="tales")
    ok(d == "HUMAN_REVIEW_REQUIRED" and "child_safety" in kinds(rec, "human"),
       "an age from a rating -> a person (15.12: not published unconfirmed): %s %s" % (d, kinds(rec)))
    rec, card = TF.moonbeds()
    TF.with_item(rec, "advantages", "100% safe for kids.", "На 100% безопасно для детей.", "На 100% безпечно для дітей.",
                 "type")
    F.check_card(rec, card, "tales", TF.gem(TF.kid_answer(rec, {"verdict": "supported", "refs": [TF.ref(rec, "ages")],
                                                                "quote": "children aged 3-6 years"})),
                 N.Budget(4), [card], TF.AT3, TF.CFG)
    d, _ = decide(rec, card=card, catalog="tales")
    ok(d == "HUMAN_REVIEW_REQUIRED" and "child_safety" in kinds(rec), "a safety promise -> a person")
    rec, card = TF.moonbeds()
    for c in rec["claims"]:
        if c["field"] == "ages":
            c["status"] = "unverified"
    f = C.safety_group(rec, dict(card, ages=["3-5"]), "tales")
    ok("age_unconfirmed" in {x["kind"] for x in f if x["route"] == "human"}, "card ages without a source -> a person")
    rec, card = TF.moonbeds()
    rec["claims"] = [c for c in rec["claims"] if c["field"] != "ads"]
    ok("ads_unknown" in {x["kind"] for x in C.safety_group(rec, card, "tales")}, "ads unknown -> warning")
    ok(C.safety_group(rec, card, "creators") == [], "child rules only for TaleNook")
    print("OK child safety: unconfirmed age / safety promise -> a person; ads and licence unknown -> warnings")


def test_revision_loop():
    root = TS.mini()
    try:
        rec = TF.clip()
        TF.with_item(rec, "features", "Exports in 8K with 50 free videos a month.", "Экспорт в 8K и 50 бесплатных видео.",
                     "Експорт у 8K і 50 безкоштовних відео.")
        bad = TF.answer(rec, {"features.3": ("supported", "purpose", "Shorts with captions")})
        rec = chain(root, rec, bad)
        d, _ = decide(rec)
        rev = qc(rec)["revision"]
        ok(d == "REVISE" and rev["requested"] and rev["attempt"] == 1 and rev["for_version"] == 1 and
           any("fact_errors" in p for p in rev["problems"]), "REVISE asks for a new version with the remarks: %s" % rev)
        d, _ = decide(rec, at=AT7)
        ok(d == "REVISE" and qc(rec)["revision"]["attempt"] == 1, "while waiting: still REVISE, not asked twice")
        root2 = TS.mini()
        try:
            E.save_record(rec, root2, today=TODAY)
            ok("clipper" in N.pending("creators", root2), "the Enrichment Engine sees the request (pending)")
        finally:
            shutil.rmtree(root2, ignore_errors=True)
        g = TE.FakeGemini([TE.good_card(rec), {"ru": dict(TE.RU), "uk": dict(TE.UK)}])
        out, _ = N.enrich_card(rec, CARD, "creators", g, TS.ALL, N.Budget(6), AT7)
        ok(out == "enriched" and rec["enrichment"]["version"] == 2, "a new text version: %s" % out)
        ok("independent quality check" in g.prompts[0] and "fact_errors" in g.prompts[0] and "8K" in g.prompts[0],
           "the writer got the remarks and the current version")
        ok(not qc(rec)["revision"]["requested"] and qc(rec)["revision"]["answered_version"] == 2, "request closed")
        ok(not N.revision_request(rec), "no open request")
        # the new version is checked again; suppose it still fails -> the attempts are used up -> a person
        rec2 = copy.deepcopy(rec)
        TF.with_item(rec2, "features", "Exports in 8K.", "Экспорт в 8K.", "Експорт у 8K.")
        chain(root, rec2, TF.answer(rec2, {"features.3": ("supported", "purpose", "Shorts with captions")}))
        d, _ = decide(rec2, at=AT8)
        ok(d == "HUMAN_REVIEW_REQUIRED" and "revisions_used_up" in kinds(rec2) and
           not qc(rec2)["revision"]["requested"], "after max_revisions a person decides - no endless loop: %s" % d)
        ok(qc(rec2)["previous"] and qc(rec2)["previous"][0]["decision"] == "REVISE", "previous decisions kept")
        # the good new version passes
        chain(root, rec)
        d, _ = decide(rec, at=AT8)
        ok(d == "APPROVE", "the revised version is approved: %s %s" % (d, qc(rec)["blocking"]))
        rec3 = copy.deepcopy(rec2)
        d, _ = decide(rec3, at=AT8, cfg=dict(CFG, max_revisions=0))
        ok(d == "HUMAN_REVIEW_REQUIRED", "max_revisions 0: never rewritten automatically")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK revision loop: remarks -> new version -> checked again; limited attempts, then a person (spec 8.7)")


def test_validator():
    root = TS.mini()
    try:
        rec = chain(root)
        decide(rec)
        for change, msg in (
                (lambda q: q["blocking"].append(C.finding("C", "fact_errors", "x", "revise")), "with blocking"),
                (lambda q: q.update(may_publish=False), "may_publish"),
                (lambda q: q.update(decision="REJECT", may_publish=False), "REJECT without"),
                (lambda q: q.update(decision="HUMAN_REVIEW_REQUIRED", may_publish=False), "question for a person"),
                (lambda q: q.update(decision="MAYBE"), "decision must be"),
                (lambda q: q.update(enforced=True), "enforced in observe"),
                (lambda q: q["warnings"].append(C.finding("D", "x", "y", severity="warning")), "APPROVE with warnings"),
                (lambda q: q["score"].update(total=140), "0-100")):
            bad = copy.deepcopy(rec)
            change(bad["quality"]["controller"])
            errors, _ = E.validate_record(bad, today=TODAY)
            ok(any(msg in e for e in errors), "validator: %s -> %s" % (msg, errors))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK validator: a decision must follow from its findings")


def test_run_and_cli():
    root = TS.mini()
    try:
        rec = chain(root)
        E.save_record(rec, root, today=TODAY)
        ok(C.pending("creators", root) == ["clipper"], "pending: no decision yet")
        before = open(os.path.join(root, "tools.json"), encoding="utf-8").read()
        s = C.run("creators", ["clipper", "nope"], root, cfg=CFG, today=TODAY)
        ok(s["decisions"] == {"APPROVE": 1} and s["skipped"][0]["id"] == "nope" and not s["enforced"], "run: %s" % s)
        ok(open(os.path.join(root, "tools.json"), encoding="utf-8").read() == before, "cards never change")
        ok(E.get_record("creators", "clipper", root)["publication"] == rec["publication"], "publication untouched")
        ok(C.pending("creators", root) == [], "decided -> not pending")
        ok(E.validate_store(root, TODAY)[0] == [], "store valid")
        checks = os.path.join(tempfile.mkdtemp(), "checks.json")
        with open(checks, "w", encoding="utf-8") as f:
            json.dump(["build_site.py failed: KeyError 'name'"], f)
        cli = [sys.executable, os.path.join(REPO, "core", "quality", "controller.py")]
        out = subprocess.run(cli + ["run", "--catalog", "creators", "--ids", "clipper", "--checks", checks, "--root",
                                    root], capture_output=True, text=True)
        ok(out.returncode == 0 and '"HUMAN_REVIEW_REQUIRED": 1' in out.stdout, "CLI with checks: %s %s" % (
            out.stdout[-400:], out.stderr[-400:]))
        shutil.rmtree(os.path.dirname(checks), ignore_errors=True)
        out = subprocess.run(cli + ["show", "creators", "clipper", "--root", root], capture_output=True, text=True)
        ok(out.returncode == 0 and "HUMAN_REVIEW_REQUIRED" in out.stdout and "publish_checks" in out.stdout,
           "show: %s" % out.stdout)
        s = C.run("creators", ["clipper"], root, cfg=dict(CFG, max_items_per_run=0), today=TODAY, refresh=True)
        ok("limit" in s["skipped"][0]["why"], "per-run limit")
        with open(os.path.join(root, "core", "quality.json"), "w", encoding="utf-8") as f:
            json.dump({"enabled": False}, f)
        out = subprocess.run(cli + ["run", "--catalog", "creators", "--ids", "clipper", "--root", root],
                             capture_output=True, text=True)
        ok('"disabled": true' in out.stdout, "kill switch")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK run / CLI: pending, cards and publication untouched, publishing checks file, show, limit, kill switch")


def test_never_crashes():
    rnd = random.Random(5)
    root = TS.mini()
    try:
        base = chain(root)
        junk = [None, 1, "x", [], {}, {"status": "fact_check_failed"}, {"critical_errors": [None, 1, {"kind": None}]},
                {"statements": [None, {"types": None}]}, {"summary": {"checked": "x"}}, {"scores": {"x": 1}}]
        for n in range(200):
            rec = copy.deepcopy(base)
            for _ in range(rnd.randint(1, 3)):
                part = rnd.choice(["fact_check", "seo", "enrichment", "conflicts", "claims"])
                v = copy.deepcopy(rnd.choice(junk))
                if part in ("fact_check", "seo"):
                    if isinstance(v, dict):
                        rec["reviews"][part].update(v)
                elif part == "enrichment" and isinstance(v, dict):
                    rec["enrichment"].update(v)
                elif part == "conflicts" and isinstance(v, dict):
                    rec["conflicts"].append(dict(v, field="pricing.type", resolved_at=None))
                elif part == "claims" and rec["claims"]:
                    rnd.choice(rec["claims"])["status"] = rnd.choice(E.CLAIM_STATUSES)
            try:
                d, _ = C.control_card(rec, CARD, "creators", AT6, CFG, None, "observe", True)
            except Exception as e:  # noqa: BLE001
                raise SystemExit("FAIL: junk %d crashed: %r" % (n, e))
            ok(d in E.QC_DECISIONS, "decision %s" % d)
            errors, _ = E.validate_record(rec, today=TODAY)
            ok(not [e for e in errors if "quality.controller" in e], "junk %d: the decision stays valid: %s" % (
                n, [e for e in errors if "quality.controller" in e]))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK 200 junk records: never crashes, the decision stays consistent")


if __name__ == "__main__":
    test_approve_and_report()
    test_warnings_and_score()
    test_no_compensation()
    test_reject_and_human()
    test_insufficient()
    test_child_safety()
    test_revision_loop()
    test_validator()
    test_run_and_cli()
    test_never_crashes()
    print("ALL OK")
