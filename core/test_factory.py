#!/usr/bin/env python3
"""Offline tests of step 7: core/gemini.py (rings, pauses), core/factory.py (new catalog), core/review.py (day 60/90).

    python3 core/test_factory.py
No network: Gemini, the link checker and Search Console are replaced by fakes.
"""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(REPO)
from core import catalog, factory, gemini, review  # noqa: E402


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


# ---------------------------------------------------------------- gemini
MODELS = {"models": [
    {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-2.5-pro", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-flash-latest", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-3.1-flash-lite", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-2.5-flash-image", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-2.5-flash-preview-tts", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-embedding-001", "supportedGenerationMethods": ["embedContent"]},
    {"name": "models/gemma-3-27b-it", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/imagen-4.0-generate-001", "supportedGenerationMethods": ["predict"]},
]}


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def ok_answer(text):
    return 200, json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]})


def test_gemini(tmp):
    stacks = gemini.classify(MODELS["models"])
    check(stacks["text"] == ["gemini-3.1-flash-lite", "gemini-2.5-flash", "gemini-2.5-pro", "gemini-flash-latest"] or
          stacks["text"][-1] == "gemini-flash-latest", "text stack order %s" % stacks["text"])
    check(set(stacks["text"]) == {"gemini-2.5-flash", "gemini-2.5-pro", "gemini-flash-latest", "gemini-3.1-flash-lite"},
          "text stack: no image / tts / embedding / gemma / imagen: %s" % stacks["text"])
    check(stacks["image"] == ["gemini-2.5-flash-image"], "image stack %s" % stacks["image"])
    check(stacks["text"].index("gemini-2.5-flash") < stacks["text"].index("gemini-2.5-pro"), "flash before pro")

    # Pacific midnight: 2026-12-10 20:00 UTC = 12:00 PST -> next midnight 2026-12-11 08:00 UTC
    now = datetime.datetime(2026, 12, 10, 20, 0, tzinfo=datetime.timezone.utc).timestamp()
    mid = gemini.next_pacific_midnight(now)
    check(abs(mid - datetime.datetime(2026, 12, 11, 8, 0, 5, tzinfo=datetime.timezone.utc).timestamp()) < 2, "PST midnight")
    check(gemini.pause_for(429, '{"error": {"message": "Quota exceeded, limit: 0"}}', now)[0] == 86400, "limit 0 -> 24h")
    secs, scope, _ = gemini.pause_for(429, '{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}', now)
    check(abs(now + secs - mid) < 2 and scope == "cell", "per day -> Pacific midnight")
    check(gemini.pause_for(429, '{"@type": "RetryInfo", "retryDelay": "33s"}', now)[0] == 34, "retryDelay")
    check(gemini.pause_for(403, "denied", now)[1] == "key", "403 -> whole key")
    check(gemini.pause_for(404, "", now)[0] == 6 * 3600, "404 -> 6h")
    check(gemini.parse_json('```json\n{"a": 1}\n```') == {"a": 1} and gemini.parse_json('text [1, 2] tail') == [1, 2], "parse_json")

    calls = []
    clock = Clock(now)
    behaviour = {}

    def transport(method, url, body, headers, timeout):
        key = headers["x-goog-api-key"]
        if method == "GET":
            calls.append(("models", key))
            return 200, json.dumps(MODELS)
        model = url.split("/models/")[1].split(":")[0]
        calls.append((key, model))
        b = behaviour.get((key, model)) or behaviour.get(model)
        return b if b else ok_answer('{"ok": "%s/%s"}' % (key, model))

    state = os.path.join(tmp, "state.json")
    g = gemini.Gemini(["k1", "k2", "k3"], state, transport, clock, clock.sleep)
    ring = g.ring("text")
    check(len(ring) == 12 and [k for k, _ in ring[:3]] == ["k1", "k2", "k3"], "12 cells, keys interleaved")
    check(ring[0][1] == ring[1][1] == ring[2][1], "same model on the three keys first")
    first = stacks["text"][0]
    behaviour[("k1", first)] = (429, '{"message": "limit: 0"}')
    behaviour[("k2", first)] = (403, "API key not valid")
    behaviour[("k3", first)] = (429, '{"retryDelay": "20s"}')
    out = g.ask_json("hi")
    check(out == {"ok": "k1/%s" % stacks["text"][1]}, "falls through paused cells: %s" % out)
    p = g.state["pauses"]
    check(p["%s|%s" % (gemini.key_id("k1"), first)] - now == 86400, "k1 cell paused 24h")
    check(all(p.get("%s|%s" % (gemini.key_id("k2"), m), 0) - now == 86400 for m in stacks["text"]), "k2 paused entirely")
    check(21 <= p["%s|%s" % (gemini.key_id("k3"), first)] - now <= 22, "k3 paused retryDelay")
    out2 = g.ask_json("again")
    check(out2 == {"ok": "k3/%s" % stacks["text"][1]}, "round robin continues on the next free cell, not k2: %s" % out2)
    check(not any(k == "k2" and m != first for k, m in calls if k != "models"), "no calls to the rejected key")
    # state survives a new process; the model list is cached (no new GET within 6 h)
    gets = sum(1 for c in calls if c[0] == "models")
    g2 = gemini.Gemini(["k1", "k2", "k3"], state, transport, clock, clock.sleep)
    g2.ring("text")
    check(sum(1 for c in calls if c[0] == "models") == gets, "model list cached")
    check(g2.state["pauses"] == g.state["pauses"], "pauses persisted")
    clock.t += 7 * 3600
    g2.ring("text")
    check(sum(1 for c in calls if c[0] == "models") == gets + 3, "model list refreshed after 6 h")
    # every cell paused for long -> clear error, no endless loop
    for m in stacks["text"]:
        behaviour[m] = (429, '{"quotaId": "GenerateRequestsPerDay"}')
    g3 = gemini.Gemini(["k1"], os.path.join(tmp, "s3.json"), transport, clock, clock.sleep)
    try:
        g3.ask_json("x")
        check(False, "must fail")
    except gemini.GeminiError as e:
        check("paused" in str(e) or "no answer" in str(e), str(e))
    # MIN_GAP: two calls of a single cell are spaced
    behaviour.clear()
    g4 = gemini.Gemini(["k9"], os.path.join(tmp, "s4.json"),
                       lambda m, u, b, h, t: (200, json.dumps({"models": MODELS["models"][:1]})) if m == "GET" else ok_answer("[]"),
                       clock, clock.sleep)
    t0 = clock.t
    g4.ask_json("a")
    g4.ask_json("b")
    check(clock.t - t0 >= gemini.MIN_GAP, "a single cell waits MIN_GAP between calls")
    print("OK gemini: model list from the API, text/image stacks, 10+ cells ring, pauses, state")


# ---------------------------------------------------------------- factory
DESIGN = {
    "folder": "pet-adoption",
    "brand": "PawHome",
    "logo_icon": "paw",
    "accent": "#ffcc00",
    "fields": [
        {"id": "type", "kind": "enum", "filter": "chips", "values": ["shelter", "rescue", "app", "foundation"],
         "icons": {"shelter": "home", "rescue": "heart", "app": "app", "foundation": "nope"},
         "labels": {l: {"label": "Type", "all": "All types",
                        "values": {"shelter": "Shelter", "rescue": "Rescue", "app": "App", "foundation": "Foundation"}}
                    for l in ("en", "ru", "uk")}},
        {"id": "name", "kind": "enum", "values": ["a", "b"], "labels": {}},
        {"id": "animals", "kind": "tags", "filter": "select", "values": ["dogs", "cats", "birds"], "icon": "paw",
         "labels": {l: {"label": "Animals", "all": "All animals", "values": {"dogs": "Dogs", "cats": "Cats", "birds": "Birds"}}
                    for l in ("en", "ru", "uk")}},
        {"id": "volunteering", "kind": "flag", "filter": "toggle", "icon": "users",
         "labels": {l: {"label": "Volunteering", "yes": "Yes"} for l in ("en", "ru", "uk")}},
        {"id": "region", "kind": "text", "labels": {l: {"label": "Region"} for l in ("en", "ru", "uk")}},
        {"id": "extra", "kind": "text", "labels": {l: {"label": "Second text field"} for l in ("en", "ru", "uk")}},
    ],
    "collections": [
        {"id": "dog-shelters", "icon": "paw", "rule": {"animals": "dogs"},
         "texts": {l: {"name": "Dogs", "intro": "Places to adopt a dog."} for l in ("en", "ru", "uk")}},
        {"id": "volunteer", "icon": "users", "rule": {"volunteering": True},
         "texts": {l: {"name": "Volunteer", "intro": "Help as a volunteer."} for l in ("en", "ru", "uk")}},
        {"id": "birds", "icon": "leaf", "rule": {"animals": "birds"},
         "texts": {l: {"name": "Birds", "intro": "Bird rescues."} for l in ("en", "ru", "uk")}},
        {"id": "bad-rule", "rule": {"color": "red"}, "texts": {}},
        {"id": "apps", "icon": "app", "rule": {"type": ["app", "rescue"]},
         "texts": {l: {"name": "Apps and rescues", "intro": "Apps and rescue groups."} for l in ("en", "ru", "uk")}},
    ],
    "texts": {l: {"title": "PawHome: pet adoption catalog", "metaDesc": "Animal shelters and adoption platforms " * 3,
                  "heroTitle": "Adopt a pet", "heroSub": "Shelters and rescues in one place.", "itemsTitle": "All shelters",
                  "faq": [["Is it free?", "Yes."], ["bad"]]} for l in ("en",)},
}
DESIGN["texts"]["ru"] = {"title": "PawHome: каталог приютов", "metaDesc": "Приюты для животных и платформы усыновления.",
                         "heroTitle": "Возьмите питомца", "heroSub": "Приюты в одном месте.", "itemsTitle": "Все приюты",
                         "faq": [["Это бесплатно?", "Да."]]}
DESIGN["texts"]["uk"] = {"title": "PawHome: каталог притулків", "metaDesc": "Притулки для тварин і платформи всиновлення.",
                         "heroTitle": "Візьміть улюбленця", "heroSub": "Притулки в одному місці.", "itemsTitle": "Усі притулки",
                         "faq": [["Це безкоштовно?", "Так."]]}


def fake_item(n):
    return {"name": "Paw Shelter %d" % n, "url": "http://paw%d.example.org/?utm_source=x" % n,
            "desc_en": "Animal shelter number %d with adoption and volunteering programs for families." % n,
            "desc_ru": "Приют для животных номер %d с программами усыновления и волонтёрства для семей." % n,
            "desc_uk": "Притулок для тварин номер %d з програмами всиновлення та волонтерства для родин." % n,
            "type": ["shelter", "rescue", "app", "foundation"][n % 4],
            "animals": ["Dogs"] if n % 3 else ["cats", "dogs", "fish"],
            "volunteering": n % 2 == 0,
            "region_en": "Europe", "region_ru": "Европа", "region_uk": "Європа"}


class FakeGemini:
    def __init__(self, score=None, overlap="", per_round=14, ideas=None):
        self.score = score or {"demand": True, "entities": True, "evergreen": True, "monetization": True, "low_risk": False}
        self.overlap, self.per_round, self.ideas = overlap, per_round, ideas or []
        self.n, self.prompts, self.used = 0, [], []

    def ask_json(self, prompt):
        self.prompts.append(prompt)
        self.used.append("gemini-test")
        if prompt.startswith("You evaluate"):
            return {"criteria": self.score, "overlap": self.overlap, "reasons": "Fine topic."}
        if prompt.startswith("Suggest"):
            return self.ideas
        if prompt.startswith("Design"):
            return json.loads(json.dumps(DESIGN))
        out = []
        for _ in range(self.per_round):
            self.n += 1
            out.append(fake_item(self.n))
        out.append({"name": "Приют", "url": "https://x.example/"})
        out.append(dict(fake_item(999), type="hotel"))
        out.append(dict(fake_item(1), name="Paw Shelter 1 Copy"))  # same website as item 1
        return out


def fake_checker(url, name):
    n = int(url.split("paw")[1].split(".")[0])
    if n % 9 == 0:
        return False, url, "HTTP 404"
    if n == 5:
        return True, "https://paw-moved.example.org/", ""
    return True, factory.clean_url(url), ""


def test_check_url():
    import http.server
    import threading
    pages = {"/ok": ("text/html", "<title>Paw Home - adopt</title>"), "/parked": ("text/html", "This domain is for sale!"),
             "/pdf": ("application/pdf", "%PDF"), "/other": ("text/html", "<title>Something else</title>")}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/moved":
                self.send_response(301)
                self.send_header("Location", "/ok")
                self.end_headers()
                return
            ctype, body = pages.get(self.path, ("text/html", ""))
            self.send_response(200 if self.path in pages else 404)
            self.send_header("Content-Type", ctype)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_port
    try:
        check(factory.check_url(base + "/ok", "Paw Home")[0], "good page")
        check(factory.check_url(base + "/moved", "Paw Home")[1].endswith("/ok"), "redirect followed")
        for path, why in (("/parked", "parked"), ("/pdf", "not an HTML"), ("/other", "does not mention"), ("/gone", "HTTP 404")):
            ok, _, reason = factory.check_url(base + path, "Paw Home")
            check(not ok and why in reason, "%s -> %s" % (path, reason))
    finally:
        srv.shutdown()
    print("OK link check: answers, HTML, not parked, mentions the name, redirects")


def test_factory(tmp):
    t = factory.theme("#ffcc00")
    check(factory._lum(factory._hex(t["vars"]["--accent"])) <= 0.19, "light accent darkened for white text: %s" % t)
    check(factory.clean_url("http://A.example.com/x?utm_source=1&id=3#top") == "https://a.example.com/x?id=3", "clean_url")
    check(factory.clean_folder("Пет Адопшн!") == "pet-adopshn" and factory.clean_folder("assets") == "", "clean_folder")

    cfg, i18n = factory.build_config(json.loads(json.dumps(DESIGN)), "Pet adoption", "pet-adoption", "2026-12-10",
                                     {"score": 4, "criteria": {}, "reasons": ""})
    ids = [f["id"] for f in cfg["fields"]]
    check(ids == ["type", "animals", "volunteering", "region"], "fields sanitized (reserved id, 2nd text dropped): %s" % ids)
    check(cfg["fields"][0]["icons"] == {"shelter": "home", "rescue": "heart", "app": "app"}, "unknown icon dropped")
    check([c["id"] for c in cfg["collections"]] == ["dog-shelters", "volunteer", "birds", "apps"], "bad rule dropped")
    check("noindex" not in cfg and "monetization" not in cfg and cfg["factory"]["topic"] == "Pet adoption",
          "monetization off, factory info")
    check(i18n["uk"]["footer"].startswith("PawHome") and len(i18n["en"]["faq"]) == 1, "footer + faq cleaned")

    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    shutil.copytree(os.path.join(REPO, "core", "example"), os.path.join(repo, "learnfree"))
    fcfg = factory.load_config()
    # low score -> nothing; overlap -> nothing
    g = FakeGemini(score={k: False for k in factory.CRITERIA})
    rep = factory.create(g, "Pet adoption", checker=fake_checker, repo=repo, fcfg=fcfg, today="2026-12-10")
    check(not rep["written"] and "score 0/5" in rep["reason"] and len(g.prompts) == 1, "low score stops early: %s" % rep)
    rep = factory.create(FakeGemini(overlap="learnfree"), "Free courses", checker=fake_checker, repo=repo, fcfg=fcfg)
    check(not rep["written"] and "overlaps" in rep["reason"], "overlap %s" % rep.get("reason"))
    # too few checked links -> nothing written
    rep = factory.create(FakeGemini(per_round=2), "Pet adoption", checker=fake_checker, repo=repo, fcfg=fcfg)
    check(not rep["written"] and "checked items" in rep["reason"] and not os.path.exists(os.path.join(repo, "pet-adoption")),
          "too few items %s" % rep.get("reason"))
    # dry run
    rep = factory.create(FakeGemini(), "Pet adoption", checker=fake_checker, repo=repo, fcfg=fcfg, dry_run=True)
    check(not rep["written"] and rep["items"] >= 24 and not os.path.exists(os.path.join(repo, "pet-adoption")), "dry run")

    # the real thing
    g = FakeGemini()
    rep = factory.create(g, "Pet adoption", checker=fake_checker, repo=repo, fcfg=fcfg, today="2026-12-10")
    check(rep["written"] and rep["folder"] == "pet-adoption" and rep["items"] == 36, "created: %s" % rep)
    dest = os.path.join(repo, "pet-adoption")
    check(catalog.validate(dest) == [], "valid catalog")
    data = catalog.load_json(os.path.join(dest, "items.json"))["items"]
    urls = [x["url"] for x in data]
    check(len(set(factory.host_of(u) for u in urls)) == len(urls), "one item per website")
    check(all(u.startswith("https://") and "utm_" not in u for u in urls), "clean https links")
    check("https://paw-moved.example.org/" in urls, "redirected link stored as the final address")
    check(not any(x["name"] in ("Paw Shelter 9", "Paw Shelter 18") for x in data), "dead links rejected")
    check(any("HTTP 404" in r for r in rep["rejected_links"]), "rejected links reported")
    check(any("hotel" in d for d in rep["dropped"]) and any("Latin" in d for d in rep["dropped"]), "bad items reported")
    check("birds" not in rep["collections"] and any("birds dropped" in d for d in rep["dropped"]), "small collection dropped")
    check(sum(1 for x in data if x.get("featured")) == 3, "3 featured")
    check(all(x["animals"] in (["dogs"], ["cats", "dogs"]) for x in data), "unknown tag values dropped")
    check(os.path.isfile(os.path.join(dest, "t", data[0]["id"], "index.html")) and
          os.path.isfile(os.path.join(dest, "uk", "index.html")), "built")
    site = catalog.load_json(os.path.join(dest, "site.json"))
    check(site["factory"]["score"] == 4 and site["factory"]["models"] == ["gemini-test"], "factory info: %s" % site["factory"])
    prompt = g.prompts[-1]
    check("Paw Shelter 1" in prompt and "paw1.example.org" in prompt, "later rounds exclude known names and sites")
    md = factory.report_md(rep, 1)
    check("PawHome" in md and "4/5" in md and "last 7 days: **1**" in md, md)
    # the same topic again: folder exists -> a new folder name, never overwrite
    rep2 = factory.create(FakeGemini(), "Pet adoption", "pet-adoption", checker=fake_checker, repo=repo, fcfg=fcfg,
                          today="2026-12-10")
    check(rep2["written"] and rep2["folder"] == "pet-adoption-2612", "no overwrite: %s" % rep2.get("folder"))

    # topic queue first, then Gemini ideas; tried topics and existing folders are skipped
    existing = factory.existing_catalogs(repo)
    qdir = os.path.join(tmp, "queue")
    os.makedirs(qdir)
    with open(os.path.join(qdir, "topics.txt"), "w", encoding="utf-8") as f:
        f.write("# comment\nlearnfree | Free learning\nMuseums online\nzoo-guide | Zoos and aquariums\n")
    real = factory.FACTORY
    factory.FACTORY = qdir
    try:
        q = factory.queued_topics(["museums online"], existing)
        check(q == [("Zoos and aquariums", "zoo-guide")], "queue skips existing folders and tried topics: %s" % q)
        with open(os.path.join(qdir, "topics.txt"), "w", encoding="utf-8") as f:
            f.write("")
        rep = {}
        g = FakeGemini(ideas=[{"topic": "Pet adoption", "folder": "pet-adoption"}, {"topic": "Online museums", "folder": "Museums"}])
        got = factory.pick_topic(g, ["pet adoption"], existing, rep)
        check(got == ("Online museums", "museums") and rep["source"] == "suggested by Gemini", "ideas: %s" % (got,))
    finally:
        factory.FACTORY = real
    print("OK factory: score gate, overlap, design cleanup, link checks, one item per site, validator, build, report")
    return repo


# ---------------------------------------------------------------- review
def test_review(tmp, repo):
    rc = factory.load_config()["review"]
    fac = {"factory": True, "cfg": {"factory": {}}}
    check(review.decide(fac, 30, (0, 0), rc)[0].startswith("growing"), "young")
    check(review.decide(fac, 65, None, rc) == ("no Search Console data: no decision", ""), "no data -> no noindex")
    check(review.decide(fac, 65, (3, 0), rc)[1] == "noindex", "day 60 low -> noindex")
    check(review.decide(fac, 65, (50, 0), rc) == ("keep", ""), "day 60 ok")
    check("merge" in review.decide(fac, 95, (20, 0), rc)[0], "day 90 low -> merge")
    check(review.decide(fac, 95, (500, 1), rc) == ("keep", ""), "day 90 ok")
    check("merge" in review.decide({"factory": True, "cfg": {"noindex": True}}, 91, (900, 9), rc)[0], "noindexed -> merge at 90")
    check(review.decide({"factory": False, "cfg": {}}, 200, (0, 0), rc)[1] == "", "hand-made catalogs untouched")

    # publish date from git history
    sh = lambda *a: subprocess.run(list(a), cwd=repo, capture_output=True, text=True, check=True)  # noqa: E731
    sh("git", "init", "-q")
    sh("git", "config", "user.email", "t@t")
    sh("git", "config", "user.name", "t")
    sh("git", "add", "-A")
    sh("git", "commit", "-qm", "base")
    path = os.path.join(repo, "pet-adoption", "site.json")
    cfg = catalog.load_json(path)
    cfg.update({"vercel_project": "pet-adoption", "site_url": "https://pet-adoption.vercel.app"})
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    env = dict(os.environ, GIT_COMMITTER_DATE="2026-10-01T12:00:00", GIT_AUTHOR_DATE="2026-10-01T12:00:00")
    subprocess.run(["git", "commit", "-qam", "publish"], cwd=repo, env=env, check=True)
    check(review.published_on("pet-adoption", cfg, repo) == datetime.date(2026, 10, 1), "date from git")
    check(review.published_on("x", {"factory": {"published": "2026-09-01"}}, repo) == datetime.date(2026, 9, 1), "explicit date")

    seen = []

    def fetch(url, start, end):
        seen.append((url, start, end))
        if "creator" in url:
            raise RuntimeError("HTTP 403: not verified")
        return (2, 0)
    res = review.review(datetime.date(2026, 12, 10), fetch, apply=True, repo=repo, rc=rc)
    check(res["changed"] == ["pet-adoption"], "noindex applied: %s" % res["changed"])
    check(seen[1][1:] == ("2026-11-10", "2026-12-07"), "28-day window ending 3 days ago: %s" % (seen[1],))
    site = catalog.load_json(path)
    check(site["noindex"] is True and site["factory"]["noindex_since"] == "2026-12-10", "site.json noindex")
    html = open(os.path.join(repo, "pet-adoption", "index.html"), encoding="utf-8").read()
    check('<meta name="robots" content="noindex">' in html, "pages carry noindex")
    md = review.report_md(res)
    check("not verified" in md and "pet-adoption" in md and "too early" in md, md)
    res = review.review(datetime.date(2026, 12, 10), None, apply=True, repo=repo, rc=rc)
    check(not res["changed"] and "No GOOGLE_SA_JSON" in review.report_md(res), "without the secret nothing changes")
    rows = [{"site": {"factory": True, "published": datetime.date(2026, 1, i + 1)}, "age": 70, "data": (i % 2, 0)} for i in range(6)]
    check("keep 1-2" in review.speed_gate(rows, rc), "3 of 6 with impressions (< 60%) -> keep the pace")
    rows = [{"site": {"factory": True, "published": datetime.date(2026, 1, i + 1)}, "age": 70, "data": (5, 0)} for i in range(6)]
    check("speed up" in review.speed_gate(rows, rc), "all have impressions -> speed up")
    print("OK review: day 60 noindex, day 90 merge, no data = no decision, git publish date, speed gate")


def main():
    tmp = tempfile.mkdtemp()
    try:
        test_gemini(tmp)
        test_check_url()
        repo = test_factory(tmp)
        test_review(tmp, repo)
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
