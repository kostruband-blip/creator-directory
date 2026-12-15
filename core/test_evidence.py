#!/usr/bin/env python3
"""Offline tests of the Evidence Store (core/quality/evidence.py, stage 2 of docs/human-enrichment):

    python3 core/test_evidence.py

Required by the specification (3.7): a card with a correct source, without a source, with an invalid URL,
sources that contradict each other, an outdated source, a missing claim, damaged JSON, an unknown schema version,
duplicate IDs. Plus: history keeps old values, secrets are refused, snippets stay short, the store layout, the CLI,
the folder is never deployed, and the committed store validates.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys.path and os.path.abspath(sys.path[0]) == os.path.join(REPO, "core"):
    sys.path.pop(0)  # core/html.py must not shadow the stdlib html module
sys.path.insert(0, REPO)
from core.quality import evidence as E  # noqa: E402

T0, T1, T2 = "2026-12-15T10:00:00Z", "2026-12-15T10:05:00Z", "2026-12-16T09:00:00Z"
TODAY = "2026-12-16"
PAGE = """<html><head><title>Clipper</title><script>var t = Date.now()</script></head>
<body><h1>Clipper</h1><p>Turn long videos into Shorts.</p><p>Free plan: 3 videos a month.</p></body></html>"""


def ok(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


def errs(rec, **kw):
    return E.validate_record(rec, today=TODAY, **kw)[0]


def has(errors, part):
    return any(part in e for e in errors)


def good_record(catalog="creators", item_id="clipper"):
    """A researched CreatorDirectory card: every required claim quotes the official site."""
    rec = E.new_record(catalog, item_id, publication="published", at=T0)
    site = E.add_source(rec, "https://clipper.example.com/", "official_website", 200,
                        final_url="https://clipper.example.com/", title="Clipper", language="en", primary=True,
                        snippets=["Clipper", "Turn long videos into Shorts.", "Free plan: 3 videos a month."],
                        page_text=PAGE, at=T0)
    E.set_claim(rec, "name", "Clipper", "verified", [site], [site + "#s1"], "high", at=T0)
    E.set_claim(rec, "url", "https://clipper.example.com/", "verified", [site], [site + "#s1"], "high", at=T0)
    E.set_claim(rec, "purpose", "Turns long videos into Shorts", "verified", [site], [site + "#s2"], "high", at=T0)
    E.set_claim(rec, "pricing.type", "freemium", "verified", [site], [site + "#s3"], "high", at=T0)
    E.set_claim(rec, "pricing.free_plan", "3 videos a month", "verified", [site], [site + "#s3"], "high", at=T0)
    E.set_claim(rec, "api", None, "unknown", at=T0)
    E.set_status(rec, E.derive_status(rec), at=T0)
    return rec


def test_correct_source():
    rec = good_record()
    ok(rec["status"] == "researched", "all required claims verified -> researched")
    ok(errs(rec) == [], "a correct record validates: %s" % errs(rec))
    src = rec["sources"][0]
    ok(src["available"] and src["primary"] and len(src["content_sha256"]) == 64, "source fields filled")
    ok("script" not in json.dumps(rec) and "Date.now" not in json.dumps(rec), "no page markup is stored")
    ok([h["event"] for h in rec["history"]][:2] == ["created", "source_added"], "history starts with created")


def test_no_source():
    rec = good_record()
    rec["claims"][2]["source_ids"], rec["claims"][2]["evidence"] = [], []
    e = errs(rec)
    ok(has(e, "needs at least one source") and has(e, "must quote a snippet"), "verified without a source: %s" % e)
    rec = good_record()
    rec["claims"][2]["evidence"] = []
    ok(has(errs(rec), "must quote a snippet"), "a source without a quoted snippet is not enough")
    # an unverified claim may have no source - that is the honest status
    rec = good_record()
    E.set_claim(rec, "integrations", ["YouTube"], "unverified", at=T1)
    ok(errs(rec) == [], "unverified without a source is allowed")
    # without sources the evidence supports only research_incomplete
    bare = E.new_record("creators", "bare", at=T0)
    E.set_claim(bare, "name", "Bare", "unverified", at=T0)
    ok(E.derive_status(bare) == "research_incomplete", "no evidence -> research_incomplete")
    bare["status"] = "researched"
    ok(has(errs(bare), "not verified: name, url, purpose, pricing.type"), "researched cannot be claimed")


def test_invalid_url():
    for bad, why in (("ftp://clipper.example.com/", "https://"), ("https://clip per.com/", "spaces"),
                     ("https://user:pw@clipper.example.com/", "login or password"), ("https://localhost/", "no host"),
                     ("https://clipper.ru/", ".ru / .by / .su"), ("", "empty")):
        rec = good_record()
        rec["sources"][0]["url"] = bad
        ok(has(errs(rec), why), "invalid url %r -> %s" % (bad, errs(rec)))
    rec = good_record()
    rec["sources"][0]["final_url"] = "https://shop.by/x"
    ok(has(errs(rec), "final_url"), "the final address is checked too")
    rec = good_record()
    rec["sources"][0]["available"], rec["sources"][0]["http_status"] = True, 404
    ok(has(errs(rec), "available with HTTP 404"), "a 404 page is not available")


def test_conflicting_sources():
    rec = good_record()
    rev = E.add_source(rec, "https://reviews.example.org/clipper", "independent_review", 200, language="en",
                       snippets=["Clipper is paid only, from $19 a month."], page_text="paid only", at=T1)
    E.set_claim(rec, "pricing.type", "paid", "unverified", [rev], [rev + "#s1"], "low", at=T1)
    cid = E.open_conflict(rec, "pricing.type", [("freemium", ["src-001"]), ("paid", [rev])], at=T1)
    ok([c["status"] for c in rec["claims"] if c["field"] == "pricing.type"] == ["contradicted", "unverified"],
       "the verified claim becomes contradicted, nothing is picked")
    ok(E.derive_status(rec) == "research_conflict", "open conflict -> research_conflict")
    ok(has(errs(rec), "status researched with an open conflict"), "researched is refused while sources disagree")
    E.set_status(rec, E.derive_status(rec), at=T1)
    ok(errs(rec) == [], "research_conflict record validates: %s" % errs(rec))
    vals = [v["value"] for v in rec["conflicts"][0]["values"]]
    ok(vals == ["freemium", "paid"], "both values are kept")
    # marking the field verified again while the conflict is open is refused
    rec["claims"][3]["status"] = "verified"
    ok(has(errs(rec), "open conflict) - status must be contradicted"), "verified on a disputed field")
    rec["claims"][3]["status"] = "contradicted"
    # a person resolves it: the decision is written down
    E.resolve_conflict(rec, cid, "owner checked the pricing page on 16.12: free plan exists", at=T2)
    ok(has(errs(rec), "contradicted needs an open conflict"), "after the decision the claims must follow it")
    E.set_claim(rec, "pricing.type", "freemium", "verified", ["src-001"], ["src-001#s3"], "high", claim_id="claim-004",
                at=T2, reason="conflict-001 resolved by the owner")
    E.set_status(rec, E.derive_status(rec), at=T2)
    ok(rec["status"] == "researched" and rec["conflicts"][0]["resolved_at"] == T2 and errs(rec) == [],
       "resolved conflict validates: %s" % errs(rec))
    rec["conflicts"][0]["resolution"] = ""
    ok(has(errs(rec), "needs a resolution"), "a resolved conflict without a resolution")
    bad = good_record()
    bad["conflicts"].append({"conflict_id": "conflict-001", "field": "pricing.type", "values": [
        {"value": "free", "source_ids": ["src-001"]}], "detected_at": T1, "resolved_at": None, "resolution": ""})
    ok(has(errs(bad), "two different values"), "a conflict needs two different values")


def test_outdated_source():
    rec = good_record()
    e, w = E.validate_record(rec, today="2027-08-01")
    ok(e == [] and len(w) == 5 and has(w, "re-check"), "sources older than 180 days -> warnings: %s %s" % (e, w))
    ok(E.validate_record(rec, today="2027-01-10")[1] == [], "fresh sources -> no warning")
    # the site went down: the quoted source is no longer available
    E.add_source(rec, "https://clipper.example.com/", "official_website", 404, at=T2)
    ok(rec["history"][-1]["event"] == "source_updated" and rec["history"][-1]["old"] == {"available": True},
       "availability change is in the history")
    ok(has(errs(rec), "the claim is outdated"), "verified on an unavailable source is refused")
    for c in rec["claims"]:
        if c["status"] == "verified":
            E.set_claim(rec, c["field"], c["value"], "outdated", c["source_ids"], c["evidence"], "low",
                        claim_id=c["claim_id"], at=T2, reason="official site answers 404")
    E.set_status(rec, E.derive_status(rec), at=T2)
    ok(rec["status"] == "research_incomplete" and errs(rec) == [], "outdated claims -> research_incomplete")
    # a date in the future and a check before retrieval are both wrong
    rec = good_record()
    rec["sources"][0]["last_checked_at"] = "2026-12-14T00:00:00Z"
    ok(has(errs(rec), "earlier than retrieved_at"), "check before retrieval")
    rec["sources"][0]["last_checked_at"] = "2027-03-01T00:00:00Z"
    ok(has(errs(rec), "in the future"), "date in the future")
    rec["sources"][0]["last_checked_at"] = "2026-02-30T00:00:00Z"
    ok(has(errs(rec), "not a real date"), "impossible date")
    rec["sources"][0]["last_checked_at"] = "15.12.2026"
    ok(has(errs(rec), "UTC time"), "wrong date format")


def test_missing_claim():
    rec = good_record()
    rec["claims"] = [c for c in rec["claims"] if c["field"] != "purpose"]
    ok(has(errs(rec), "not verified: purpose"), "researched without a required claim")
    ok(E.derive_status(rec) == "research_incomplete", "missing claim -> research_incomplete")
    tale = E.new_record("tales", "moon-tales", at=T0)
    s = E.add_source(tale, "https://moon.example.com/", "official_website", 200, primary=True,
                     snippets=["Moon Tales: bedtime audio stories"], at=T0)
    for f, v in (("name", "Moon Tales"), ("url", "https://moon.example.com/"), ("type", "audio"),
                 ("langs", ["uk"]), ("pricing.type", "free")):
        E.set_claim(tale, f, v, "verified", [s], [s + "#s1"], at=T0)
    E.set_claim(tale, "ages", ["3-5"], "unverified", notes="age only guessed from the name", at=T0)
    ok(E.derive_status(tale) == "research_incomplete", "TaleNook: unverified age -> research_incomplete")
    tale["status"] = "researched"
    ok(has(errs(tale), "not verified: ages"), "TaleNook: researched needs a verified age")
    rec = good_record()
    del rec["claims"][0]["status"]
    ok(has(errs(rec), "missing 'status'"), "a claim without a status")
    rec = good_record()
    rec["claims"][0]["field"] = "awards"
    ok(has(errs(rec), "unknown field 'awards'"), "a field the catalog does not have")


def test_damaged_json():
    root = tempfile.mkdtemp()
    try:
        d = os.path.join(root, E.STORE, "creators")
        os.makedirs(d)
        open(os.path.join(d, "broken.json"), "w").write('{"schema_version": "1.0", "item_id": ')
        e, _, n = E.validate_store(root, TODAY)
        ok(n == 1 and has(e, "damaged JSON"), "damaged JSON is reported, not a crash: %s" % e)
        open(os.path.join(d, "broken.json"), "w").write("[1, 2]")
        ok(has(E.validate_store(root, TODAY)[0], "not a JSON object"), "JSON that is not an object")
    finally:
        shutil.rmtree(root)


def test_schema_version():
    rec = good_record()
    for v, why in (("2.0", "not supported"), ("1.9", "newer than this code"), ("one", "must look like 1.0"),
                   (None, "must look like 1.0")):
        rec["schema_version"] = v
        ok(has(errs(rec), why), "schema_version %r -> %s" % (v, errs(rec)))
    rec["schema_version"] = "1.0"
    ok(errs(rec) == [], "1.0 is current")


def test_duplicate_ids():
    rec = good_record()
    rec["claims"][1]["claim_id"] = rec["claims"][0]["claim_id"]
    ok(has(errs(rec), "duplicate claim id"), "duplicate claim id")
    rec = good_record()
    rec["sources"].append(dict(rec["sources"][0], url="https://clipper.example.com/pricing"))
    ok(has(errs(rec), "duplicate source id"), "duplicate source id")
    rec = good_record()
    rec["claims"].append(dict(rec["claims"][0], claim_id="claim-099"))
    ok(has(errs(rec), "recorded twice"), "the same statement twice")
    rec = good_record()
    rec["sources"][0]["snippets"].append({"id": "s1", "text": "again"})
    ok(has(errs(rec), "duplicate snippet id"), "duplicate snippet id")
    root = tempfile.mkdtemp()
    try:
        d = os.path.join(root, E.STORE, "creators")
        os.makedirs(d)
        a = good_record()
        json.dump(a, open(os.path.join(d, "clipper.json"), "w"))
        json.dump(a, open(os.path.join(d, "clipper-2.json"), "w"))
        e = E.validate_store(root, TODAY)[0]
        ok(has(e, "duplicate item_id clipper") and has(e, "must be stored as creators/clipper.json"),
           "two files with one item_id: %s" % e)
    finally:
        shutil.rmtree(root)


def test_dangling_and_rules():
    rec = good_record()
    rec["claims"][0]["source_ids"] = ["src-404"]
    ok(has(errs(rec), "source src-404 does not exist"), "link to a source that does not exist")
    rec = good_record()
    rec["claims"][0]["evidence"] = ["src-001#s9"]
    ok(has(errs(rec), "evidence src-001#s9 does not exist"), "link to a snippet that does not exist")
    rec = good_record()
    rec["claims"][0]["status"] = "certain"
    ok(has(errs(rec), "status must be one of"), "unknown claim status")
    rec = good_record()
    rec["status"] = "approved"
    ok(has(errs(rec), "status must be one of"), "unknown record status")
    rec = good_record()
    rec["claims"][0]["value"] = ""
    ok(has(errs(rec), "needs a value"), "verified claim with an empty value")
    # one independent review is not enough for "verified"; partially_verified is the honest status
    rec = E.new_record("creators", "x", at=T0)
    r = E.add_source(rec, "https://blog.example.org/x", "independent_review", 200, snippets=["X has an API"], at=T0)
    E.set_claim(rec, "api", True, "verified", [r], [r + "#s1"], at=T0)
    ok(has(errs(rec), "primary source or two independent"), "verified on one review")
    E.set_claim(rec, "api", True, "partially_verified", [r], [r + "#s1"], claim_id="claim-001", at=T0)
    ok(errs(rec) == [], "partially_verified on one review is fine")
    rec["sources"][0]["primary"] = True
    ok(has(errs(rec), "never a primary source"), "a review cannot be primary")
    rec = good_record()
    rec["sources"][0]["type"] = "blog"
    ok(has(errs(rec), "type must be one of"), "unknown source type")


def test_secrets_and_size():
    for secret in ("AIza" + "B" * 35, "ghp_" + "a" * 36, "123456789:AA" + "x" * 33, "sk-" + "z" * 30,
                   "https://x.example.com/?api_key=abcdef123456", "-----BEGIN RSA PRIVATE KEY-----"):
        rec = good_record()
        rec["claims"][0]["notes"] = "copied from the page: " + secret
        ok(has(errs(rec), "secrets never go into the repository"), "secret refused: %s" % secret[:10])
        try:
            E.save_record(rec, tempfile.mkdtemp(), today=TODAY)
            raise SystemExit("FAIL: a record with a secret was saved")
        except E.EvidenceError:
            pass
    rec = good_record()
    rec["sources"][0]["snippets"].append({"id": "s9", "text": "x" * 301})
    ok(has(errs(rec), "301 characters"), "snippet limit")
    rec = good_record()
    rec["sources"][0]["snippets"].append({"id": "s9", "text": "<script>alert(1)</script>"})
    ok(has(errs(rec), "contains HTML"), "no markup in snippets")
    rec = good_record()
    rec["sources"][0]["snippets"] = [{"id": "s%d" % i, "text": "x"} for i in range(25)]
    ok(has(errs(rec), "25 snippets"), "snippets per source limit")
    long = E.make_snippet("word " * 200)
    ok(len(long) <= 300 and long.endswith("…"), "make_snippet clips at a word")
    ok(E.make_snippet("<p>Free&nbsp;plan &amp; &#8364;5 &#x2014; &bogus;</p>") == "Free plan & €5 — &bogus;",
       "make_snippet gives plain text")
    ok(E.text_hash("<p>Hello</p><script>x=1</script>") == E.text_hash("<div>hello</div>"),
       "the checksum is of the text, not the markup")


def test_history():
    rec = good_record()
    n = len(rec["history"])
    E.set_claim(rec, "pricing.free_plan", "5 videos a month", "verified", ["src-001"], ["src-001#s3"], "high",
                claim_id="claim-005", at=T2, reason="pricing page changed", model="gemini-x", prompt_version="enrich-1")
    h = rec["history"][-1]
    ok(len(rec["history"]) == n + 1 and h["event"] == "claim_changed", "a change adds a history entry")
    ok(h["old"]["value"] == "3 videos a month" and h["new"]["value"] == "5 videos a month", "old value kept")
    ok(h["model"] == "gemini-x" and h["prompt_version"] == "enrich-1" and h["reason"], "model / prompt / reason")
    E.set_claim(rec, "pricing.free_plan", "5 videos a month", "verified", ["src-001"], ["src-001#s3"], "high",
                claim_id="claim-005", at=T2)
    ok(len(rec["history"]) == n + 1, "no change -> no history entry")
    old_hash = rec["sources"][0]["content_sha256"]
    E.add_source(rec, "https://clipper.example.com/", "official_website", 200, page_text=PAGE + "<p>New!</p>",
                 snippets=["New!"], at=T2)
    h = rec["history"][-1]
    ok(h["event"] == "source_updated" and h["old"]["content_sha256"] == old_hash and h["old"]["snippets"],
       "page change keeps the old checksum and snippets")
    ok(len(rec["sources"]) == 1 and rec["sources"][0]["last_checked_at"] == T2, "same address -> same source")
    rec["history"] = []
    ok(has(errs(rec), "history is empty"), "history cannot be wiped")


def test_store_files():
    root = tempfile.mkdtemp()
    try:
        rec = good_record()
        p = E.save_record(rec, root, today=TODAY)
        ok(p.endswith(os.path.join("quality", "evidence", "creators", "clipper.json")), "store layout")
        txt = open(p, encoding="utf-8").read()
        ok(txt == json.dumps(rec, indent=2, ensure_ascii=False) + "\n", "standard repository JSON format")
        ok(E.get_record("creators", "clipper", root) == rec, "read back")
        # published records need a card in the catalog
        json.dump({"tools": [{"id": "other"}]}, open(os.path.join(root, "tools.json"), "w"))
        e = E.validate_store(root, TODAY)[0]
        ok(has(e, "no card with this id"), "published record without a card: %s" % e)
        rec["publication"] = "quarantine"
        E.save_record(rec, root, today=TODAY)
        ok(E.validate_store(root, TODAY)[0] == [], "a quarantined card is not on the site, that is fine")
        os.makedirs(os.path.join(root, E.STORE, "weddings"))
        ok(has(E.validate_store(root, TODAY)[0], "unknown catalog"), "unknown catalog folder")
        shutil.rmtree(os.path.join(root, E.STORE, "weddings"))
        r = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "evidence.py"), "check", "--root", root,
                            "--today", TODAY], capture_output=True, text=True)
        ok(r.returncode == 0 and "1 records, 0 errors" in r.stdout, "CLI check: " + r.stdout + r.stderr)
        r = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "evidence.py"), "show", "creators",
                            "clipper", "--root", root], capture_output=True, text=True)
        ok(r.returncode == 0 and "[verified] pricing.type = \"freemium\"" in r.stdout, "CLI show: " + r.stdout)
        open(p, "w").write("{")
        r = subprocess.run([sys.executable, os.path.join(REPO, "core", "quality", "evidence.py"), "check", "--root", root,
                            "--today", TODAY], capture_output=True, text=True)
        ok(r.returncode == 1 and "damaged JSON" in r.stdout, "CLI exit code 1 on errors")
        bad = good_record()
        bad["claims"][0]["source_ids"] = ["src-404"]
        try:
            E.save_record(bad, root, today=TODAY)
            raise SystemExit("FAIL: an invalid record was saved")
        except E.EvidenceError as ex:
            ok("src-404" in str(ex), "save_record refuses invalid records")
    finally:
        shutil.rmtree(root)


def test_never_crashes():
    """Any wrong type in any field -> an error message, never a traceback (a damaged record must not stop the run)."""
    base = good_record()
    E.open_conflict(base, "api", [(True, ["src-001"]), (False, ["src-001"])], at=T1)
    junk = [None, 0, 1.5, True, "", "x", [], ["x"], {}, {"x": 1}, [None], [{}]]

    def paths(o, pre=()):
        yield pre
        if isinstance(o, dict):
            for k, v in o.items():
                yield from paths(v, pre + (k,))
        elif isinstance(o, list):
            for i, v in enumerate(o):
                yield from paths(v, pre + (i,))
    n = 0
    for path in list(paths(base))[1:]:
        for j in junk:
            rec = json.loads(json.dumps(base))
            o = rec
            for k in path[:-1]:
                o = o[k]
            o[path[-1]] = j
            try:
                E.validate_record(rec, today=TODAY)
            except Exception as ex:  # noqa: BLE001
                raise SystemExit("FAIL: validator crashed on %s = %r: %r" % ("/".join(map(str, path)), j, ex))
            n += 1
    for j in junk:
        E.validate_record(j, today=TODAY)
    ok(n > 1000, "fuzzed %d variants" % n)


def test_repository():
    ign = open(os.path.join(REPO, ".vercelignore"), encoding="utf-8").read().split()
    ok("/quality" in ign, "quality/ is never published to Vercel")
    sys.path.insert(0, os.path.join(REPO, ".github", "scripts"))
    import vercel_deploy
    owners = [proj for proj, _, owns in vercel_deploy.project_list() if owns("quality/evidence/creators/x.json")]
    ok(owners == [], "no Vercel project publishes (or redeploys for) quality/: %s" % owners)
    ok([p for p, _, owns in vercel_deploy.project_list() if owns("tools.json")] == ["creator-directory"],
       "the deploy check itself still works")
    e, w, n = E.validate_store(REPO)
    ok(e == [], "the committed Evidence Store validates: %s" % e[:5])


def test_stable_snippet_ids():
    """Pilot (stage 13): quotes extracted again keep their ids; a quote still cited stays while the page is the same;
    an id is never given to another text."""
    rec = E.new_record("creators", "clipper", at=T1)
    url = "https://clipper.example.com/"
    sid = E.add_source(rec, url, "official_website", 200, snippets=["Alpha quote.", "Beta quote."],
                       page_text="<p>page one</p>", at=T1)
    E.set_claim(rec, "purpose", "x", "verified", [sid], ["%s#s2" % sid], "high", at=T1)
    E.add_source(rec, url, "official_website", 200, snippets=["Gamma quote.", "Alpha quote."],
                 page_text="<p>page one</p>", at=T2)  # same page, quotes extracted again
    sn = {x["id"]: x["text"] for x in rec["sources"][0]["snippets"]}
    ok(sn.get("s1") == "Alpha quote." and sn.get("s2") == "Beta quote." and sn.get("s3") == "Gamma quote.",
       "same page: ids kept, the cited quote stays, the new one gets s3: %s" % sn)
    E.add_source(rec, url, "official_website", 200, snippets=["Delta quote."], page_text="<p>page two</p>", at=T2)
    sn = {x["id"]: x["text"] for x in rec["sources"][0]["snippets"]}
    ok(sn == {"s4": "Delta quote."}, "a changed page: old quotes leave, the new one never reuses an id: %s" % sn)
    ok(E.snippet_refs(rec) == {"%s#s2" % sid}, "references found anywhere outside sources and history")
    print("OK snippet ids are stable; a cited quote stays while the page is the same")


def main():
    for t in (test_correct_source, test_no_source, test_invalid_url, test_conflicting_sources, test_outdated_source,
              test_missing_claim, test_damaged_json, test_schema_version, test_duplicate_ids, test_dangling_and_rules,
              test_secrets_and_size, test_history, test_store_files, test_never_crashes, test_repository, test_stable_snippet_ids):
        t()
    print("OK: Evidence Store - sources, claims, conflicts, history, validator, store files")


if __name__ == "__main__":
    main()
