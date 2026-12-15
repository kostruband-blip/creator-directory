#!/usr/bin/env python3
"""Integration test and the negative scenarios A-J of spec 13 (stage 12 of docs/human-enrichment, TESTING.md):

    python3 core/test_scenarios.py

Every scenario goes through the real stages (the same functions the daily update runs) in a small repository
with a fake website and a fake Gemini, and ends where it matters: is the card allowed to go out (PUBLISH_READY),
and would the daily update's gate stop it once production is allowed (PRODUCTION_APPROVED). The unit tests of
each module are in core/test_<module>.py; these tests prove the chain.
"""
import copy
import json
import os
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys.path and os.path.abspath(sys.path[0]) == os.path.join(REPO, "core"):
    sys.path.pop(0)
sys.path.insert(0, REPO)
from core.quality import controller as C  # noqa: E402
from core.quality import enrich as N  # noqa: E402
from core.quality import evidence as E  # noqa: E402
from core.quality import factcheck as F  # noqa: E402
from core.quality import monitor as M  # noqa: E402
from core.quality import pipeline as P  # noqa: E402
from core.quality import research as RS  # noqa: E402
from core.quality import review as R  # noqa: E402
from core.quality import seo as S  # noqa: E402
from core import daily_update as DU  # noqa: E402
from core import test_controller as TC  # noqa: E402
from core import test_enrich as TE  # noqa: E402
from core import test_factcheck as TF  # noqa: E402
from core import test_research as TR  # noqa: E402
from core import test_seo as TS  # noqa: E402

TODAY = "2026-12-16"
PERMIT = {"by": "kostruband-blip", "at": "2026-12-20"}
PRODUCTION = {"enabled": True, "mode": "enforce", "research": {"delay_seconds": 0},
              "pipeline": {"mode": "PRODUCTION_APPROVED", "production_approval": PERMIT},
              "quality_controller": {"enforce": True}}
OBSERVE = {"enabled": True, "mode": "observe", "research": {"delay_seconds": 0}}
RESULTS = []


def ok(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


def set_cfg(root, c):
    with open(os.path.join(root, "core", "quality.json"), "w", encoding="utf-8") as f:
        json.dump(c, f)


def clip_site():
    return TR.Site({TR.CLIP: (200, TR.CLIP_HOME), TR.CLIP + "pricing": (200, TR.CLIP_PRICING)})


def research(root, site, iid="clipper", cat="creators"):
    s = RS.run(cat, [iid], root, TR.fetcher(site), RS.load_config(root)["research"], TODAY)
    ok(s["items"] or s["skipped"], "research ran: %s" % s)
    return E.get_record(cat, iid, root)


def gate(root, cat, iid):
    """-> (publish_ready row, the daily update's gate problems in PRODUCTION_APPROVED)."""
    row = P.publish_ready(cat, [iid], root)[0]
    with open(os.path.join(root, "core", "quality.json"), encoding="utf-8") as f:
        before = f.read()
    set_cfg(root, PRODUCTION)
    try:
        problems = DU.quality_gate(cat, [iid], root)
    finally:
        with open(os.path.join(root, "core", "quality.json"), "w", encoding="utf-8") as f:
            f.write(before)
    return row, problems


def blocked(root, cat, iid, why):
    row, problems = gate(root, cat, iid)
    ok(not row["may_publish"], "%s: not publish-ready: %s" % (why, row))
    ok(len(problems) == 1 and problems[0].startswith("quality gate: "),
       "%s: the daily update would not publish it in production: %s" % (why, problems))
    return row, problems


def full_chain(root, fc_answer=None):
    """research -> enrichment -> fact check -> SEO -> decision, through the run() of each stage (the daily path)."""
    rec = research(root, clip_site())
    ok(rec["status"] == "researched", "researched")
    s = N.run("creators", ["clipper"], root, g=TE.FakeGemini([TE.good_card(rec), {"ru": TE.RU, "uk": TE.UK}]),
              today=TODAY)
    ok(s["statuses"] == {"enriched": 1}, "enriched: %s" % s)
    rec = E.get_record("creators", "clipper", root)
    s = F.run("creators", ["clipper"], root, g=TF.gem(fc_answer(rec) if fc_answer else TF.answer(rec)), today=TODAY)
    ok(s["items"], "fact checked: %s" % s)
    ok(S.run("creators", ["clipper"], root, today=TODAY)["items"], "SEO reviewed")
    ok(C.run("creators", ["clipper"], root, today=TODAY, checks=[])["items"], "decided")
    return E.get_record("creators", "clipper", root)


def done(name):
    RESULTS.append(name)
    print("ok", name)


# ---------------------------------------------------------------- spec 13.2: the whole process
def test_integration_full_process():
    root = TS.mini()
    try:
        set_cfg(root, OBSERVE)
        cards_before = open(os.path.join(root, "tools.json"), encoding="utf-8").read()
        rec = full_chain(root)
        ok(rec["status"] == "enriched" and rec["reviews"]["fact_check"]["status"] == "fact_check_passed" and
           rec["reviews"]["seo"]["status"] in ("seo_passed", "seo_warning"), "every stage left its result")
        qc = rec["quality"]["controller"]
        ok(qc["decision"] in ("APPROVE", "APPROVE_WITH_WARNINGS") and qc["may_publish"], "approved: %s" % qc["blocking"])
        errors, _, n = E.validate_store(root, TODAY)
        ok(n == 1 and not errors, "the store validates: %s" % errors)
        row, problems = gate(root, "creators", "clipper")
        ok(row["may_publish"] and problems == [], "PUBLISH_READY and the production gate lets it through: %s" % row)
        ok(P.status("creators", ["clipper"], root)[0]["stage"] == "PUBLISH_READY", "status PUBLISH_READY")
        ok(R.items(root) == [], "nobody needs to look at it")
        ok(open(os.path.join(root, "tools.json"), encoding="utf-8").read() == cards_before,
           "observe mode: the card file never changes")
        # the same day again: nothing is redone, nothing duplicated (spec 11.3)
        before = open(os.path.join(root, E.STORE, "creators", "clipper.json"), encoding="utf-8").read()
        P.run("creators", ["clipper"], root, mode="QUALITY_CHECK_ONLY", today=TODAY, make_gemini=P.no_gemini)
        ok(open(os.path.join(root, E.STORE, "creators", "clipper.json"), encoding="utf-8").read() == before,
           "a re-run changes nothing when nothing changed")
    finally:
        shutil.rmtree(root)
    done("integration: card -> sources -> record -> text -> fact check -> SEO -> decision -> publish-ready")


# ---------------------------------------------------------------- spec 13.3: scenarios A-J
def test_a_insufficient_data():
    root = TS.mini()
    try:
        set_cfg(root, OBSERVE)
        thin = TR.Site({TR.CLIP: (200, TR.page("Clipper", "<p>Welcome.</p>"))})
        rec = research(root, thin)
        ok(rec["status"] == "research_incomplete", "A: research_incomplete: %s" % rec["status"])
        g = TE.FakeGemini([TE.good_card(TE.creators_rec())])
        s = N.run("creators", ["clipper"], root, g=g, today=TODAY)
        ok(not g.prompts and not (E.get_record("creators", "clipper", root).get("enrichment") or {}).get("version"),
           "A: no text is written from missing facts (only researched cards go on): %s" % s)
        C.run("creators", ["clipper"], root, today=TODAY, checks=[])
        rec = E.get_record("creators", "clipper", root)
        ok(rec["quality"]["controller"]["decision"] == "INSUFFICIENT_DATA", "A: INSUFFICIENT_DATA")
        blocked(root, "creators", "clipper", "A")
    finally:
        shutil.rmtree(root)
    done("A: not enough data -> research_incomplete, nothing invented, not published")


def test_b_invented_feature():
    root = TS.mini()
    try:
        set_cfg(root, OBSERVE)
        rec = research(root, clip_site())
        card = TE.good_card(rec)
        card["features"].append({"text": "Exports straight to TikTok and Instagram.",
                                 "claims": [TE.cid(rec, "purpose")]})
        ru, uk = dict(TE.RU, **{"features.3": "Экспортирует прямо в TikTok и Instagram."}), \
            dict(TE.UK, **{"features.3": "Експортує просто в TikTok та Instagram."})
        rec["enrichment"] = {}
        draft = N.normalize(card, "creators")
        N.save_version(rec, "creators", "enriched", TODAY + "T10:00:00Z", "creators", E.fact_hash(rec), TF.Writer(),
                       draft, {"ru": ru, "uk": uk}, card["alternatives"], [])
        E.save_record(rec, root, today=TODAY)
        a = TF.answer(rec, {"features.3": ("not_found", None, "")}, [{"id": "features.3", "ru": "same", "uk": "same"}])
        F.run("creators", ["clipper"], root, g=TF.gem(a), today=TODAY)
        S.run("creators", ["clipper"], root, today=TODAY)
        C.run("creators", ["clipper"], root, today=TODAY, checks=[])
        rec = E.get_record("creators", "clipper", root)
        fc = rec["reviews"]["fact_check"]
        ok(fc["status"] == "fact_check_failed" and any(c["id"] == "features.3" for c in fc["critical_errors"]),
           "B: the Fact Checker finds the unsupported statement")
        qc = rec["quality"]["controller"]
        ok(qc["decision"] in ("REVISE", "REJECT") and any(f["kind"] == "fact_errors" for f in qc["blocking"]),
           "B: the Quality Controller blocks: %s %s" % (qc["decision"], qc["blocking"]))
        ok(any("features.3" in r for r in fc["recommendations"]), "B: a remark for the fix")
        blocked(root, "creators", "clipper", "B")
    finally:
        shutil.rmtree(root)
    done("B: invented feature -> unconfirmed, blocked, remark")


def test_c_price_change():
    root = TR.mini_repo()
    try:
        s = clip_site()
        RS.run("creators", ["clipper"], root, TR.fetcher(s), dict(RS.DEFAULTS, delay_seconds=0), TODAY)
        old = [c for c in E.get_record("creators", "clipper", root)["claims"] if c["field"] == "pricing.paid_from"]
        s.pages[TR.CLIP + "pricing"] = (200, TR.page("Pricing", "<p>Free plan 3 videos a month, watermark. "
                                                                "Pro $19/month. 7-day free trial.</p>"))
        out = M.run("creators", root, TR.fetcher(s), copy.deepcopy(M.DEFAULTS), dict(RS.DEFAULTS, delay_seconds=0),
                    "2026-12-24")
        it = out["deep"][0]
        ok(it["action"] == "UPDATE_REQUIRED", "C: monitoring finds the change: %s" % it)
        rec = E.get_record("creators", "clipper", root)
        prices = [c for c in rec["claims"] if c["field"] == "pricing.paid_from"]
        ok(any(c["claim_id"] == old[0]["claim_id"] and c["status"] == "outdated" for c in prices),
           "C: the old price claim is kept as outdated (not overwritten): %s" % prices)
        ok(any(c["status"] in E.SUPPORTED and c["claim_id"] != old[0]["claim_id"] for c in prices),
           "C: the new price is a new claim")
        ok(any(h["event"] == "source_updated" for h in rec["history"]), "C: the history keeps the change")
        ok(not E.validate_record(rec, today="2026-12-24")[0] and rec["publication"] == "published",
           "C: valid record, the page is not taken down")
    finally:
        shutil.rmtree(root)
    done("C: price changed -> monitoring sees it, the claim is re-checked, the old value stays as outdated")


def test_d_conflicting_sources():
    root = TR.mini_repo()
    try:
        card = {"id": "moonbeds", "name": "Moonbeds", "name_en": "Moonbeds", "url": TR.KID, "type": "app",
                "ages": ["3-5", "5-7"], "langs": ["en", "uk"], "platforms": ["android"], "pricing": "free", "ads": False}
        with open(os.path.join(root, "kids-directory", "tales.json"), "w", encoding="utf-8") as f:
            json.dump({"tales": [card]}, f)
        gp = TR.page("Moonbeds - Apps on Google Play", "<p>Moonbeds</p><p>Contains ads · In-app purchases</p>"
                                                       "<p>Rated for 3+</p>")
        site = TR.Site({TR.KID: (200, TR.kid_home()), TR.GP: (200, gp)})
        set_cfg(root, OBSERVE)
        rec = research(root, site, "moonbeds", "tales")
        ok(rec["status"] == "research_conflict", "D: a conflict: %s" % rec["status"])
        ads = [c for c in rec["conflicts"] if c["field"] == "ads"][0]
        ok(len(ads["values"]) == 2 and all(v["source_ids"] for v in ads["values"]) and
           len({s["id"] for s in rec["sources"]}) >= 2, "D: both sources and both values are kept")
        C.run("tales", ["moonbeds"], root, today=TODAY, checks=[])
        rec = E.get_record("tales", "moonbeds", root)
        ok(rec["quality"]["controller"]["decision"] in ("HUMAN_REVIEW_REQUIRED", "INSUFFICIENT_DATA") and any(
            f["kind"] == "source_conflict" for f in rec["quality"]["controller"]["blocking"]),
           "D: the conflict goes to a person: %s" % rec["quality"]["controller"]["blocking"])
        ok(any(i["id"] == "moonbeds" for i in R.items(root)), "D: the card is in the human review queue")
        blocked(root, "tales", "moonbeds", "D")
    finally:
        shutil.rmtree(root)
    done("D: conflicting sources -> both kept, conflict recorded, a person decides")


def test_e_duplicate_pages():
    root = TS.mini()
    try:
        set_cfg(root, OBSERVE)
        rec = TC.chain(root)
        en = [t for _, _, t in S.text_items(rec["enrichment"]["languages"]["en"], "creators")]
        S.review_card(rec, TS.CARD, "creators", TS.ALL, root, TS.AT4, TS.CFG, refresh=True,
                      ctx={"corpus": [TS.other("shortsy", "Shortsy", [t.replace("Clipper", "Shortsy") for t in en])]})
        sr = rec["reviews"]["seo"]
        ok(sr["status"] == "seo_failed" and any(x.get("id") == "shortsy" for x in sr["similar_cards"]),
           "E: the SEO review sees the near-copy: %s %s" % (sr["status"], sr["similar_cards"]))
        TC.decide(rec)
        E.save_record(rec, root, today=TODAY)
        qc = rec["quality"]["controller"]
        ok(qc["decision"] == "REJECT" and any(f["kind"] == "duplicate" for f in qc["blocking"]),
           "E: a near-copy is blocked: %s" % qc["decision"])
        blocked(root, "creators", "clipper", "E")
        # a milder likeness is only a warning
        rec2 = TC.chain(root)
        S.review_card(rec2, TS.CARD, "creators", TS.ALL, root, TS.AT4, TS.CFG, refresh=True,
                      ctx={"corpus": [TS.other("shortsy", "Shortsy", [en[0].replace("Clipper", "Shortsy"),
                                                                     "Shortsy makes podcasts from blog posts.",
                                                                     "Paid plans only, from $30 a month."])]})
        TC.decide(rec2)
        ok(rec2["quality"]["controller"]["decision"] != "REJECT", "E: a little likeness is not a reject: %s"
           % rec2["quality"]["controller"]["blocking"])
    finally:
        shutil.rmtree(root)
    done("E: near-duplicate pages -> found by SEO, blocked (mild likeness only a warning)")


def test_f_unconfirmed_age():
    root = TR.mini_repo()
    try:
        rec, card = TF.moonbeds()
        with open(os.path.join(root, "kids-directory", "tales.json"), "w", encoding="utf-8") as f:
            json.dump({"tales": [card]}, f)
        set_cfg(root, OBSERVE)
        E.save_record(rec, root, today=TODAY)
        a = TF.kid_answer(rec, {"verdict": "supported", "refs": [TF.ref(rec, "age_rating")], "quote": "Rated for 3+"})
        F.run("tales", ["moonbeds"], root, g=TF.gem(a), today=TODAY)
        rec = E.get_record("tales", "moonbeds", root)
        s = [x for x in rec["reviews"]["fact_check"]["statements"] if x["id"] == "audience.1"][0]
        ok(s["status"] != "VERIFIED" and s["kind"] == "age", "F: the age claim is never VERIFIED: %s" % s["status"])
        S.run("tales", ["moonbeds"], root, today=TODAY)
        C.run("tales", ["moonbeds"], root, today=TODAY, checks=[])
        rec = E.get_record("tales", "moonbeds", root)
        qc = rec["quality"]["controller"]
        ok(qc["decision"] in ("HUMAN_REVIEW_REQUIRED", "REJECT") and not qc["may_publish"],
           "F: the TaleNook card goes to an extra check: %s %s" % (qc["decision"], qc["blocking"]))
        blocked(root, "tales", "moonbeds", "F")
        # the age taken from the name only: research never writes it
        url = "https://babyshark.example.com/"
        site = TR.Site({url: (200, TR.page("Baby Shark 3+ Stories for Kids 5", "<p>Songs and stories.</p>"))})
        r2 = E.new_record("tales", "baby-shark", at=TODAY + "T09:00:00Z")
        RS.research_card(r2, {"id": "baby-shark", "name": "Baby Shark 3+ Stories for Kids 5", "url": url,
                              "type": "website", "ages": ["0-3"], "langs": ["en"]}, "tales", TR.fetcher(site),
                         at=TODAY + "T09:00:00Z")
        ok(not [c for c in r2["claims"] if c["field"] == "ages"] and r2["status"] == "research_incomplete",
           "F: no age from the name")
    finally:
        shutil.rmtree(root)
    done("F: unconfirmed age -> never VERIFIED, the TaleNook card is checked by a person, not published")


def test_g_broken_ai_answer():
    root = TS.mini()
    try:
        set_cfg(root, OBSERVE)
        rec = research(root, clip_site())
        g = TE.FakeGemini(["not json at all", {"broken": True}])
        N.run("creators", ["clipper"], root, g=g, today=TODAY)
        rec = E.get_record("creators", "clipper", root)
        ok(len(g.prompts) <= 2 and not (rec.get("enrichment") or {}).get("languages", {}).get("ru"),
           "G: a broken writer answer is not accepted (limited retry): %d prompts" % len(g.prompts))
        ok(rec["status"] in ("researched", "enrichment_review", "enrichment_failed"),
           "G: the card waits or goes to review, never a verdict on its facts: %s" % rec["status"])
        # the checker breaks: nothing accepted, error kept, a person looks
        root2 = TS.mini()
        try:
            set_cfg(root2, OBSERVE)
            rec = research(root2, clip_site())
            N.run("creators", ["clipper"], root2, g=TE.FakeGemini([TE.good_card(rec), {"ru": TE.RU, "uk": TE.UK}]),
                  today=TODAY)
            g = TF.gem({"nonsense": 1}, ["junk"])
            F.run("creators", ["clipper"], root2, g=g, today=TODAY)
            rec = E.get_record("creators", "clipper", root2)
            fc = rec["reviews"]["fact_check"]
            ok(len(g.prompts) == 2 and fc["error"] and fc["status"] == "fact_check_human_review",
               "G: the schema is refused, the error recorded, one more request only")
            S.run("creators", ["clipper"], root2, today=TODAY)
            C.run("creators", ["clipper"], root2, today=TODAY, checks=[])
            blocked(root2, "creators", "clipper", "G")
        finally:
            shutil.rmtree(root2)
    finally:
        shutil.rmtree(root)
    done("G: broken JSON from the model -> refused, error recorded, one retry, not published")


def test_h_source_unavailable():
    root = TR.mini_repo()
    try:
        s = clip_site()
        RS.run("creators", ["clipper"], root, TR.fetcher(s), dict(RS.DEFAULTS, delay_seconds=0), TODAY)
        before = E.get_record("creators", "clipper", root)
        s.pages[TR.CLIP] = (OSError("connection refused"), "")
        out = M.run("creators", root, TR.fetcher(s), copy.deepcopy(M.DEFAULTS), dict(RS.DEFAULTS, delay_seconds=0),
                    "2026-12-24")
        ok(out["deep"][0]["action"] == "RECHECK_REQUIRED", "H: a re-check is planned: %s" % out["deep"])
        rec = E.get_record("creators", "clipper", root)
        ok(rec["sources"] == before["sources"] and rec["claims"] == before["claims"],
           "H: the source is not declared false, the earlier evidence stays as it was")
        ok(rec["quality"]["monitoring"]["failures"] == 1 and rec["status"] == before["status"],
           "H: the availability result is stored, the status is unchanged")
        # a new card whose site is down: not verified, but nothing false is written either
        root2 = TS.mini()
        try:
            set_cfg(root2, OBSERVE)
            down = TR.Site({TR.CLIP: (OSError("timeout"), "")})
            RS.run("creators", ["clipper"], root2, TR.fetcher(down), RS.load_config(root2)["research"], TODAY)
            r2 = E.get_record("creators", "clipper", root2)
            ok(r2 is None or not [c for c in r2["claims"] if c["status"] in ("contradicted",)],
               "H: an unreachable site produces no contradicted facts")
        finally:
            shutil.rmtree(root2)
    finally:
        shutil.rmtree(root)
    done("H: source down -> not false, evidence kept, availability stored, re-check planned")


def test_i_bypass_attempt():
    root = TS.mini()
    try:
        set_cfg(root, OBSERVE)
        bad = lambda rec: TF.answer(rec, {"pricing": ("contradicted", "pricing.paid_from", "Pro $12/month")})  # noqa
        rec = full_chain(root, bad)
        ok(rec["reviews"]["fact_check"]["status"] == "fact_check_failed", "I: fixture - the fact check failed")
        ok(not rec["quality"]["controller"]["may_publish"], "I: the decision blocks")
        blocked(root, "creators", "clipper", "I (honest record)")
        # 1. the decision is edited by hand to APPROVE
        path = os.path.join(root, E.STORE, "creators", "clipper.json")
        hacked = copy.deepcopy(rec)
        q = hacked["quality"]["controller"]
        q.update(decision="APPROVE", may_publish=True, blocking=[], warnings=[])
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(hacked, indent=2, ensure_ascii=False) + "\n")
        row, problems = blocked(root, "creators", "clipper", "I (hand-edited APPROVE)")
        ok("decision_mismatch" in row["reasons"], "I: the decision is computed again from the checks: %s" % row)
        # 2. APPROVE with the blocking findings left in: the validator refuses the record
        hacked = copy.deepcopy(rec)
        hacked["quality"]["controller"].update(decision="APPROVE", may_publish=True)
        ok(any("scores never compensate" in e for e in E.validate_record(hacked, today=TODAY)[0]),
           "I: the validator refuses an approval with blocking findings")
        try:
            E.save_record(hacked, root, today=TODAY)
            saved = True
        except Exception:  # noqa: BLE001
            saved = False
        ok(not saved, "I: such a record cannot be saved")
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(hacked, indent=2, ensure_ascii=False) + "\n")
        row, _ = blocked(root, "creators", "clipper", "I (invalid record)")
        ok("evidence_invalid" in row["reasons"], "I: invalid record -> not ready: %s" % row)
        # 3. a person approves a card the owner's rules forbid (.ru): still REJECT
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(rec, indent=2, ensure_ascii=False) + "\n")
        R_cards = json.load(open(os.path.join(root, "tools.json"), encoding="utf-8"))
        R_cards["tools"][0]["url"] = "https://clipper.example.ru/"
        json.dump(R_cards, open(os.path.join(root, "tools.json"), "w", encoding="utf-8"))
        C.run("creators", ["clipper"], root, today=TODAY, checks=[], refresh=True)
        good, msg = R.decide("creators", "clipper", "APPROVE", "kostruband-blip", "looks fine", root=root,
                             association="OWNER", at="2026-12-17T10:00:00Z")
        row, _ = gate(root, "creators", "clipper")
        ok(good and "stays rejected" in msg and not row["may_publish"] and row["by"] == "rule" and
           row["decision"] == "REJECT", "I: a person cannot approve past the owner's rules: %s %s" % (msg, row))
        # 4. the gate cannot answer (broken store): in production nothing goes out
        os.makedirs(os.path.join(root, "core", "quality"), exist_ok=True)
        set_cfg(root, PRODUCTION)
        with open(os.path.join(root, E.STORE, "creators", "clipper.json"), "w", encoding="utf-8") as f:
            f.write("{broken")
        problems = DU.quality_gate("creators", ["clipper"], root)
        ok(problems and problems[0].startswith("quality gate"), "I: a broken record stops publishing: %s" % problems)
    finally:
        shutil.rmtree(root)
    done("I: bypass attempts (hand-edited decision, invalid record, approval past the rules, broken store) -> "
         "blocked by Python")


def test_j_translation_error():
    root = TS.mini()
    try:
        set_cfg(root, OBSERVE)
        rec = research(root, clip_site())
        badtr = {"ru": dict(TE.RU, summary="Clipper нарезает длинные видео на готовые Shorts с субтитрами и озвучкой "
                                           "на 30 языках."), "uk": TE.UK}
        g = TE.FakeGemini([TE.good_card(rec), badtr, badtr])
        N.run("creators", ["clipper"], root, g=g, today=TODAY)
        rec = E.get_record("creators", "clipper", root)
        ok(rec["status"] == "enrichment_review" and set(rec["enrichment"]["languages"]) == {"en"},
           "J: the writer's own check refuses the translation (English kept): %s" % rec["status"])
        ok(rec["enrichment"]["problems"], "J: the problem is written down for the fix")
        # a translation that slips past the writer is caught by the Fact Checker
        rec2 = TF.clip()
        rec2["enrichment"]["languages"]["ru"]["summary"]["text"] = \
            "Clipper нарезает длинные видео на готовые Shorts с субтитрами и озвучкой на 30 языках."
        E.save_record(rec2, root, today=TODAY)
        F.run("creators", ["clipper"], root, g=TF.gem(TF.answer(rec2, translations=[
            {"id": "summary", "ru": "adds", "uk": "same", "explanation": "adds voice-over"}])), today=TODAY, refresh=True)
        S.run("creators", ["clipper"], root, today=TODAY)
        C.run("creators", ["clipper"], root, today=TODAY, checks=[])
        rec2 = E.get_record("creators", "clipper", root)
        ok(any(c["kind"] == "translation" for c in rec2["reviews"]["fact_check"]["critical_errors"]),
           "J: the Fact Checker finds the added fact")
        qc = rec2["quality"]["controller"]
        ok(qc["decision"] in ("REVISE", "REJECT", "HUMAN_REVIEW_REQUIRED") and not qc["may_publish"],
           "J: not accepted: %s" % qc["decision"])
        ok(qc["decision"] != "REVISE" or (qc.get("revision_request") or {}).get("reasons") or qc.get("actions"),
           "J: a task for the fix is created")
        blocked(root, "creators", "clipper", "J")
    finally:
        shutil.rmtree(root)
    done("J: a translation adds a fact -> found, not accepted, task for the fix")


def test_k_research_again_after_the_text():
    """Pilot (stage 13): research run again on a card that already has a text and a fact check. Before the fix the
    page's quotes were renumbered, the old fact check pointed at vanished quotes, the record failed the validator
    and the run silently kept nothing."""
    root = TS.mini()
    try:
        set_cfg(root, OBSERVE)
        rec = full_chain(root)
        refs = {r: t for s in rec["sources"] for x in s["snippets"] for r, t in [("%s#%s" % (s["id"], x["id"]), x["text"])]}
        # 1. the same pages again: nothing breaks, nothing is re-numbered, the decision stands
        s = RS.run("creators", ["clipper"], root, TR.fetcher(clip_site()), RS.load_config(root)["research"], TODAY)
        ok(s["items"] and not s["skipped"], "K: the same pages again are saved: %s" % s["skipped"])
        rec2 = E.get_record("creators", "clipper", root)
        refs2 = {"%s#%s" % (src["id"], x["id"]): x["text"] for src in rec2["sources"] for x in src["snippets"]}
        ok(all(refs2.get(r) == t for r, t in refs.items()), "K: every quote keeps its id")
        ok(rec2["quality"]["controller"]["decision"] == rec["quality"]["controller"]["decision"]
           and not rec2["enrichment"].get("stale"), "K: nothing to check again")
        # 2. the pages change wording: quotes the fact check used are gone -> the text is checked again, not lost
        home = TR.CLIP_HOME.replace("<p>", "<p>Updated December 2026. ", 1)
        pricing = TR.CLIP_PRICING.replace("<p>", "<p>New look, same plans. ", 1)
        site = TR.Site({TR.CLIP: (200, home), TR.CLIP + "pricing": (200, pricing)})
        s = RS.run("creators", ["clipper"], root, TR.fetcher(site), RS.load_config(root)["research"], TODAY)
        ok(s["items"] and not s["skipped"], "K: a changed page is saved: %s" % s["skipped"])
        rec3 = E.get_record("creators", "clipper", root)
        errors, _ = E.validate_record(rec3, today=TODAY)
        ok(not errors, "K: the record stays valid: %s" % errors)
        refs3 = {"%s#%s" % (src["id"], x["id"]): x["text"] for src in rec3["sources"] for x in src["snippets"]}
        ok(all(refs3[r] == t for r, t in refs.items() if r in refs3), "K: an old id never points at another text")
        ok(E.broken_quotes(rec3), "K: the new wording removed quotes the fact check used")
        ok(rec3["enrichment"].get("stale") and rec3["status"] == "researched",
           "K: the fact check's quotes are gone -> the text is checked again: %s" % rec3["status"])
        ok(not P.publish_ready("creators", ["clipper"], root, today=TODAY)[0]["may_publish"],
           "K: not ready until it is checked again")
        ok(json.load(open(os.path.join(root, "tools.json"), encoding="utf-8")), "cards readable")
    finally:
        shutil.rmtree(root)
    done("K: research again after the text -> saved, quotes keep their ids, an outdated check is redone")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print("ALL OK (%d): %s" % (len(RESULTS), "; ".join(r.split(" ->")[0] for r in RESULTS)))
