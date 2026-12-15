#!/usr/bin/env python3
"""Offline tests of Human Review (core/quality/review.py, stage 8 of docs/human-enrichment, spec 9):

    python3 core/test_review.py

Who goes to a person (spec 9.1), the packet a person sees (spec 9.2), the six decisions (spec 9.3) recorded with
all fields and next to the automatic result, which is never replaced (spec 9.4), GitHub comment commands and roles
(spec 9.5, 9.6: a bot never decides), a decision answers only the current text / facts / card, REQUEST_REVISION
reaches the Enrichment Engine, the user's standing rules cannot be approved, the append-only check, the CLI and the
kill switch, the daily report line; cards and Evidence Records never change; junk never crashes.
"""
import copy
import json
import os
import random
import shutil
import subprocess
import sys
import traceback

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys.path and os.path.abspath(sys.path[0]) == os.path.join(REPO, "core"):
    sys.path.pop(0)
sys.path.insert(0, REPO)
from core.quality import enrich as N  # noqa: E402
from core.quality import evidence as E  # noqa: E402
from core.quality import review as R  # noqa: E402
from core import daily_update as DU  # noqa: E402
from core import test_controller as TC  # noqa: E402
from core import test_enrich as TE  # noqa: E402
from core import test_factcheck as TF  # noqa: E402
from core import test_seo as TS  # noqa: E402

TODAY = TC.TODAY
AT = "2026-12-17T10:00:00Z"
CLI = [sys.executable, os.path.join(REPO, "core", "quality", "review.py")]


def ok(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


def human_case(root, checks=("build_site.py failed: KeyError 'name'",)):
    """Clipper, checked, the controller sends it to a person (failed publishing checks); saved in the mini repo."""
    rec = TC.chain(root)
    TC.decide(rec, checks=list(checks) if checks else None)
    E.save_record(rec, root, today=TODAY)
    return rec


def rec_file(root):
    with open(os.path.join(root, E.STORE, "creators", "clipper.json"), encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- tests
def test_queue_and_packet():
    root = TS.mini()
    try:
        rec = human_case(root)
        ok(TC.qc(rec)["decision"] == "HUMAN_REVIEW_REQUIRED", "fixture: a person must decide")
        its = R.items(root)
        ok(len(its) == 1 and its[0]["state"] == "open" and its[0]["reasons"][0][0] == "publish_checks",
           "the card is in the queue with its reason: %s" % [(i["id"], i["reasons"]) for i in its])
        R.write_queue(root)
        p = os.path.join(root, R.DIR, "items", "creators--clipper.md")
        md = open(p, encoding="utf-8").read()
        for part in ("# Clipper (creators/clipper)", "## Почему на проверке", "не прошли проверки публикации",
                     "## Как решить", "/review creators clipper approve", "## Исходная карточка", '"desc_en"',
                     "## Новая версия", "**EN**", "**RU**", "**UK**", "## Отличия", "## Источники",
                     "https://clipper.example.com/", "## Факты и подтверждающие фрагменты", "«", "## Проверка фактов",
                     "## SEO-проверка", "## Контроль качества", "HUMAN_REVIEW_REQUIRED", "## История"):
            ok(part in md, "the packet shows %r (spec 9.2)" % part)
        q = open(os.path.join(root, R.DIR, "QUEUE.md"), encoding="utf-8").read()
        ok("items/creators--clipper.md" in q and "ждёт" in q, "QUEUE.md lists the card")
        # an approved card is not in the queue; its old packet is removed
        rec = TC.chain(root)
        TC.decide(rec)
        E.save_record(rec, root, today=TODAY)
        ok(R.items(root) == [], "an approved card needs no person")
        R.write_queue(root)
        ok(not os.path.exists(p) and "пуста" in open(os.path.join(root, R.DIR, "QUEUE.md"), encoding="utf-8").read(),
           "the stale packet is removed, the queue says it is empty")
        # research conflict before any controller decision also counts; a licence note and disagreeing checks shown
        rec, card = TF.moonbeds()
        rec["conflicts"] = [{"field": "ages", "values": [["3-6"], ["5+"]], "source_ids": ["a", "b"]}]
        why, _ = R.reasons(rec, card)
        ok(("source_conflict" in {k for k, _ in why}), "open conflicts go to a person (spec 9.1): %s" % why)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK queue: who goes to a person, the packet with everything of spec 9.2, QUEUE.md, stale packets removed")


def test_decisions_and_effect():
    root = TS.mini()
    try:
        rec = human_case(root)
        before_rec, before_cards = rec_file(root), open(os.path.join(root, "tools.json"), encoding="utf-8").read()
        for args, why in (((("creators", "clipper", "APPROVE", "github-actions[bot]"), {}), "a bot never decides"),
                          ((("creators", "clipper", "REJECT", "kostruband-blip"), {}), "REJECT needs a comment"),
                          ((("creators", "clipper", "APPROVE_WITH_EDITS", "kostruband-blip", "ok"), {}),
                           "APPROVE_WITH_EDITS needs the changed fields"),
                          ((("creators", "clipper", "APPROVE", "kostruband-blip", "ok", {"desc_ru": "x"}), {}),
                           "only APPROVE_WITH_EDITS changes fields"),
                          ((("creators", "nope", "APPROVE", "kostruband-blip"), {}), "unknown card"),
                          ((("creators", "clipper", "MAYBE", "kostruband-blip"), {}), "unknown decision"),
                          ((("creators", "clipper", "APPROVE", "someone"), {"association": "CONTRIBUTOR"}),
                           "a role without the right to decide"),
                          ((("creators", "clipper", "APPROVE_WITH_EDITS", "helper", "ok", {"desc_ru": "Текст"}),
                            {"association": "COLLABORATOR"}), "deciding is not editing (spec 9.6)")):
            a, kw = args
            good, msg = R.decide(*a, root=root, at=AT, **kw)
            ok(not good, "%s: %s" % (why, msg))
        ok(R.load_decisions("creators", "clipper", root) == [], "nothing recorded by refused decisions")
        good, msg = R.decide("creators", "clipper", "APPROVE", "kostruband-blip", "the build error is unrelated",
                             root=root, association="OWNER", source="https://github.com/x/pull/1#c1", at=AT)
        ok(good, msg)
        d = R.load_decisions("creators", "clipper", root)[0]
        for k in ("reviewer", "at", "decision", "comment", "changed_fields", "grounds", "basis", "reports",
                  "automatic", "role", "source", "seq"):
            ok(k in d, "decision field %s (spec 9.4)" % k)
        ok(d["automatic"]["decision"] == "HUMAN_REVIEW_REQUIRED" and d["basis"]["enrichment_version"] == 1 and
           any("publish_checks" in g for g in d["grounds"]), "the automatic result and the grounds are kept: %s" % d)
        ok(rec_file(root) == before_rec, "the Evidence Record (the automatic result) is not touched")
        ok(open(os.path.join(root, "tools.json"), encoding="utf-8").read() == before_cards, "cards never change")
        eff = R.effective(rec, TS.CARD, R.load_decisions("creators", "clipper", root))
        ok(eff["decision"] == "APPROVE" and eff["by"] == "human" and eff["automatic"] == "HUMAN_REVIEW_REQUIRED"
           and eff["may_publish"], "both results; the person's decision counts: %s" % eff)
        ok(R.items(root) == [], "decided -> out of the queue")
        # a decision answers only the current text: a new version brings the card back
        rec2 = copy.deepcopy(rec)
        rec2["enrichment"]["version"] = 2
        ok(R.state(rec2, TS.CARD, R.load_decisions("creators", "clipper", root)) is None or
           R.latest(R.load_decisions("creators", "clipper", root), rec2, TS.CARD) is None,
           "the decision does not answer another text version")
        ok(R.latest(R.load_decisions("creators", "clipper", root), rec, dict(TS.CARD, desc_en="changed")) is None,
           "a changed card needs a new decision")
        # DEFER keeps it in the queue, marked
        good, _ = R.decide("creators", "clipper", "DEFER", "kostruband-blip", "wait for the new pricing page",
                           root=root, at="2026-12-17T11:00:00Z")
        its = R.items(root)
        ok(good and len(its) == 1 and its[0]["state"] == "deferred", "DEFER: still in the queue, marked deferred")
        ok(R.effective(rec, TS.CARD, R.load_decisions("creators", "clipper", root))["decision"] ==
           "HUMAN_REVIEW_REQUIRED", "deferred: not publishable")
        n, errors = R.check(root)
        ok(n == 2 and errors == [], "check: %s" % errors)
        # the user's standing rules cannot be approved
        card = dict(TS.CARD, url="https://clipper.ru/")
        r3 = TC.chain(root)
        TC.decide(r3, card=card)
        dec = {"decision": "APPROVE", "basis": R.basis(r3, card), "reviewer": "kostruband-blip", "at": AT}
        eff = R.effective(r3, card, [dec])
        ok(eff["decision"] == "REJECT" and eff["by"] == "rule" and not eff["may_publish"],
           ".ru stays rejected even if a person approves: %s" % eff)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK decisions: validated, all fields of spec 9.4, both results kept, roles, only the current version, "
          "DEFER, standing rules")


def test_request_revision_reaches_enrichment():
    root = TS.mini()
    try:
        rec = human_case(root)
        good, msg = R.decide("creators", "clipper", "REQUEST_REVISION", "kostruband-blip",
                             "say plainly that the API is only mentioned", root=root, at=AT)
        ok(good, msg)
        req = R.human_request(rec, "creators", root)
        ok(req and req["by"] == "human" and "API is only mentioned" in req["problems"][0], "a request: %s" % req)
        ok("clipper" in N.pending("creators", root), "the Enrichment Engine sees the person's request")
        ok(R.effective(rec, TS.CARD, R.load_decisions("creators", "clipper", root))["decision"] == "REVISE",
           "REQUEST_REVISION -> REVISE")
        g = TE.FakeGemini([TE.good_card(rec), {"ru": dict(TE.RU), "uk": dict(TE.UK)}])
        s = N.run("creators", ["clipper"], root, g=g, cfg=dict(N.load_config(root)[1], max_items_per_run=5),
                  today=TODAY)
        ok(s["items"] and not s["skipped"], "the request was taken: %s" % s)
        new = E.get_record("creators", "clipper", root)
        ok(new["enrichment"]["version"] == 2, "version 2 written")
        ok("A human reviewer" in g.prompts[0] and "API is only mentioned" in g.prompts[0],
           "the writer got the person's remarks")
        ok(R.human_request(new, "creators", root) is None and "clipper" not in N.pending("creators", root),
           "answered by the new version")
        ok(not E.validate_record(new, today=TODAY)[0], "the record stays valid")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK REQUEST_REVISION: the person's remarks -> the Enrichment Engine -> a new version, then answered")


def test_comments_and_check():
    cmds, errors = R.parse_comment("Thanks!\n/review creators clipper approve looks right\n"
                                   "/review tales moonbeds approve_with_edits desc_ru=\"Новый текст\" ages=3-6 -- "
                                   "fixed the age\n/review creators x approve_with_edits \"broken\n")
    ok(len(cmds) == 2 and cmds[0]["decision"] == "APPROVE" and cmds[0]["comment"] == "looks right" and
       cmds[1]["changed"] == {"desc_ru": "Новый текст", "ages": "3-6"} and cmds[1]["comment"] == "fixed the age" and
       len(errors) == 1, "comment commands: %s %s" % (cmds, errors))
    root = TS.mini()
    try:
        human_case(root)
        good, lines = R.apply_comment("/review creators clipper reject", "kostruband-blip", "OWNER", "url", root, AT)
        ok(not good and "comment" in lines[0], "refused with the reason: %s" % lines)
        good, lines = R.apply_comment("/review creators clipper approve fine", "visitor", "NONE", "url", root, AT)
        ok(not good and "not decide" in lines[0], "a visitor may read, not decide: %s" % lines)
        good, lines = R.apply_comment("/review creators clipper approve fine", "kostruband-blip", "OWNER", "url",
                                      root, AT)
        ok(good, "owner decides: %s" % lines)
        path = R.decisions_path("creators", "clipper", root)
        data = json.load(open(path, encoding="utf-8"))
        data["decisions"].append(dict(data["decisions"][0], seq=3, reviewer="github-actions[bot]"))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        n, errors = R.check(root)
        ok(any("numbering" in e for e in errors) and any("a person must decide" in e for e in errors),
           "check finds a removed decision and a bot: %s" % errors)
        out = subprocess.run(CLI + ["--root", root, "check"], capture_output=True, text=True)
        ok(out.returncode == 1 and "ERROR" in out.stdout, "check CLI fails")
        os.remove(path)
        out = subprocess.run(CLI + ["--root", root, "queue", "--json"], capture_output=True, text=True)
        ok(out.returncode == 0 and '"open": 1' in out.stdout, "queue CLI: %s %s" % (out.stdout, out.stderr[-500:]))
        out = subprocess.run(CLI + ["--root", root, "decide", "--catalog", "creators", "--id", "clipper", "--decision",
                                    "need_more_evidence", "--reviewer", "kostruband-blip", "--comment",
                                    "no pricing page"], capture_output=True, text=True)
        ok(out.returncode == 0, "decide CLI: %s %s" % (out.stdout, out.stderr[-500:]))
        out = subprocess.run(CLI + ["--root", root, "show", "creators", "clipper"], capture_output=True, text=True)
        ok("NEED_MORE_EVIDENCE" in out.stdout and "INSUFFICIENT_DATA" in out.stdout, "show: %s" % out.stdout)
        env = dict(os.environ, BODY="/review creators clipper defer later")
        out = subprocess.run(CLI + ["--root", root, "comment", "--body-env", "BODY", "--reviewer", "kostruband-blip",
                                    "--association", "OWNER"], capture_output=True, text=True, env=env)
        ok(out.returncode == 0 and "✅" in out.stdout and os.path.isfile(os.path.join(root, R.DIR, "QUEUE.md")),
           "comment CLI: %s %s" % (out.stdout, out.stderr[-500:]))
        with open(os.path.join(root, "core", "quality.json"), "w", encoding="utf-8") as f:
            json.dump({"enabled": False}, f)
        out = subprocess.run(CLI + ["--root", root, "queue", "--json"], capture_output=True, text=True)
        ok('"disabled": true' in out.stdout, "kill switch")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    lines = DU.review_lines({"open": 2, "deferred": 1}, "o/r", "quality/review-queue")
    ok(len(lines) == 1 and "Ждут решения человека: 2" in lines[0] and "отложено: 1" in lines[0] and
       "head%3Aquality/review-queue" in lines[0], "daily report line: %s" % lines)
    ok(DU.review_lines({"open": 0, "deferred": 0}, "o/r", "b") == [], "no line when nobody waits")
    print("OK comments, roles, append-only check, CLI (queue / decide / show / comment), kill switch, report line")


def test_never_crashes():
    rnd = random.Random(8)
    root = TS.mini()
    try:
        base = human_case(root)
        junk = [None, 1, "x", [], {}, {"decision": None}, [None, {"kind": None}], {"total": "x"}]
        for _ in range(150):
            rec = copy.deepcopy(base)
            for k in rnd.sample(["enrichment", "reviews", "quality", "conflicts", "sources", "claims", "history"], 3):
                rec[k] = rnd.choice(junk)
            decs = rnd.choice([[], [None], [{"basis": rnd.choice(junk)}], [{"decision": "APPROVE", "basis": {}}]])
            try:
                R.reasons(rec, TS.CARD)
                R.effective(rec, TS.CARD, [d for d in decs if isinstance(d, dict)])
                R.packet({"rec": rec, "card": TS.CARD, "catalog": "creators", "id": "clipper", "name": "Clipper",
                          "state": "open", "reasons": [("x", None)], "notes": [], "automatic": None, "score": None,
                          "decs": [d for d in decs if isinstance(d, dict)]})
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                raise SystemExit("FAIL: junk crashed: %r" % e)
        d = os.path.join(root, R.DIR, "decisions", "creators")
        os.makedirs(d, exist_ok=True)
        for i, content in enumerate(["{", "[]", '{"decisions": [1, null]}', '{"decisions": [{"seq": 1}]}']):
            with open(os.path.join(d, "junk%d.json" % i), "w", encoding="utf-8") as f:
                f.write(content)
        n, errors = R.check(root)
        ok(len(errors) >= 4, "junk decision files are reported, not crashed: %s" % errors)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("OK never crashes: 150 damaged records, junk decision files")


if __name__ == "__main__":
    test_queue_and_packet()
    test_decisions_and_effect()
    test_request_revision_reaches_enrichment()
    test_comments_and_check()
    test_never_crashes()
    print("ALL OK")
