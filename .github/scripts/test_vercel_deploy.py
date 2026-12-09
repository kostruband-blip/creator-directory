"""Offline test for vercel_deploy.py: a temporary git repository + a fake Vercel API.

Run: python .github/scripts/test_vercel_deploy.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vercel_deploy  # noqa: E402

STATE = {}


def reset(live, ignore_step=None, limited=()):
    STATE.clear()
    STATE.update({
        "projects": {
            "creator-directory": {"id": "prj_root", "name": "creator-directory", "rootDirectory": None},
            "talenook": {"id": "prj_kids", "name": "talenook", "rootDirectory": "kids",
                         "commandForIgnoringBuildStep": ignore_step},
            "wedwonders": {"id": "prj_wed", "name": "wedwonders", "rootDirectory": "wed"},
        },
        "live": dict(live),           # project id -> sha of the latest READY production deployment
        "latest": {},                 # project id -> (sha, state) of the newest production deployment
        "limited": set(limited),      # project names refused with 429
        "deploys": [],                # (project name, sha)
        "attempts": [],               # every POST /v13/deployments, refused ones too
        "patched": [],
        "recent": [],                 # account deployments for the 24-hour limit list
        "list_error": False,
        "list_calls": 0,
    })


def fake_recent(n, project="lunnye-skazki", source="git", start_min=60):
    """n deployments, one a minute, the oldest start_min minutes after the 24-hour window opened."""
    now = int(time.time() * 1000)
    t0 = now - 24 * 3600 * 1000 + start_min * 60 * 1000
    return [{"uid": "dpl_%s_%d" % (project, i), "name": project, "created": t0 + i * 60000, "source": source}
            for i in range(n)]


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(raw)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n)) if n else {}

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(url.query))
        parts = url.path.strip("/").split("/")
        if parts[:2] == ["v9", "projects"] and len(parts) == 3:
            p = STATE["projects"].get(parts[2])
            return self.send(200, p) if p else self.send(404, {"error": {"code": "not_found"}})
        if url.path == "/v6/deployments" and "projectId" not in q:  # account list for the daily limit
            STATE["list_calls"] += 1
            if STATE["list_error"]:
                return self.send(500, {"error": {"code": "internal"}})
            since, until, limit = int(q["since"]), int(q.get("until") or 1 << 62), int(q["limit"])
            rows = sorted((d for d in STATE["recent"] if since <= d["created"] <= until),  # until inclusive, like
                          key=lambda d: -d["created"])                                    # a careless API
            page = rows[:limit]
            nxt = page[-1]["created"] if len(rows) > limit else None
            return self.send(200, {"deployments": page, "pagination": {"count": len(page), "next": nxt}})
        if url.path == "/v6/deployments":
            assert q["target"] == "production" and q["limit"] == "1", q
            if "state" not in q:
                sha, state = STATE["latest"].get(q["projectId"]) or (STATE["live"].get(q["projectId"]), "READY")
                return self.send(200, {"deployments": [{"meta": {"githubCommitSha": sha}, "state": state}] if sha else []})
            assert q["state"] == "READY", q
            sha = STATE["live"].get(q["projectId"])
            return self.send(200, {"deployments": [{"meta": {"githubCommitSha": sha}}] if sha else []})
        if parts[:2] == ["v13", "deployments"]:
            return self.send(200, {"id": parts[2], "readyState": "READY"})
        self.send(404, {})

    def do_POST(self):
        b = self.body()
        if self.path.split("?")[0] == "/v13/deployments":
            assert b["target"] == "production" and b["gitSource"]["repoId"] == 42 and b["gitSource"]["ref"] == "main"
            STATE["attempts"].append(b["name"])
            if b["name"] in STATE["limited"]:
                return self.send(429, {"error": {"code": "rate_limited",
                                                 "message": "Resource is limited - try again in 24 hours"}})
            STATE["deploys"].append((b["name"], b["gitSource"]["sha"]))
            return self.send(200, {"id": "dpl_" + b["name"], "readyState": "QUEUED"})
        self.send(404, {})

    def do_PATCH(self):
        STATE["patched"].append((self.path.split("?")[0], self.body()))
        self.send(200, {})


def sh(repo, *args):
    r = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def write(repo, rel, text):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write(text)


def commit(repo, msg):
    sh(repo, "add", "-A")
    sh(repo, "commit", "-q", "-m", msg)
    return sh(repo, "rev-parse", "HEAD")


def run(env, **extra):
    r = subprocess.run([sys.executable, os.path.join(HERE, "vercel_deploy.py")], env=dict(env, **extra),
                       capture_output=True, text=True, timeout=60)
    return r


def test_ignore_matcher():
    pats = ["/*.py", "/research", "README.md", "__pycache__", ".github", "/kids", "docs", "/api/crypto_*.py"]
    ig = vercel_deploy.ignored
    assert ig("build_site.py", pats) and not ig("lib/build.py", pats)
    assert ig("research/raw.tsv", pats) and not ig("x/research/raw.tsv", pats)
    assert ig("README.md", pats) and ig("t/abc/README.md", pats)
    assert ig("a/__pycache__/m.pyc", pats) and ig(".github/workflows/x.yml", pats)
    assert ig("kids/index.html", pats) and not ig("kidsx/index.html", pats)
    assert ig("docs/a.md", pats) and ig("api/crypto_submit.py", pats) and not ig("api/other.py", pats)
    assert not ig("index.html", pats) and not ig("tools/opus/index.html", pats)
    assert ig("a/b/c.txt", ["**/c.txt"]) and ig("c.txt", ["**/c.txt"])


def main():
    test_ignore_matcher()
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    repo = tempfile.mkdtemp()
    try:
        sh(repo, "init", "-q", "-b", "main")
        sh(repo, "config", "user.email", "t@t")
        sh(repo, "config", "user.name", "t")
        write(repo, ".vercelignore", ".github\n/*.py\nREADME.md\ndocs\n/kids\n/wed\n/api/crypto_*.py\n")
        write(repo, "index.html", "root")
        write(repo, "build_seo.py", "")
        write(repo, "kids/site.json", json.dumps({"vercel_project": "talenook"}))
        write(repo, "kids/.vercelignore", "/*.py\n/research\nREADME.md\n__pycache__\n")
        write(repo, "kids/index.html", "kids")
        write(repo, "wed/site.json", json.dumps({"vercel_project": "wedwonders"}))
        write(repo, "wed/index.html", "wed")
        write(repo, "newcat/site.json", json.dumps({"site_url": ""}))  # not published yet
        c1 = commit(repo, "c1")

        env = dict(os.environ, REPO_ROOT=repo, VERCEL_API="http://127.0.0.1:%d" % srv.server_port,
                   VERCEL_TOKEN="vtok", GITHUB_REPOSITORY_ID="42", POLL_SECONDS="0")
        env.pop("GITHUB_STEP_SUMMARY", None)
        all_live = {"prj_root": c1, "prj_kids": c1, "prj_wed": c1}

        # 1. only files that no project publishes changed -> no deployment at all
        write(repo, "README.md", "x")
        write(repo, ".github/workflows/x.yml", "x")
        write(repo, "kids/build_site.py", "x")
        write(repo, "kids/research/raw.tsv", "x")
        write(repo, "docs/a.md", "x")
        write(repo, "api/crypto_submit.py", "x")
        write(repo, "newcat/index.html", "x")  # unpublished catalog: not the root project's file either
        commit(repo, "c2")
        reset(all_live)
        r = run(env)
        assert r.returncode == 0, r.stdout + r.stderr
        assert STATE["deploys"] == [], STATE["deploys"]
        assert "ни одного деплоя" in r.stdout, r.stdout

        # 2. a page of one catalog changed -> only that project, at HEAD; its Ignored Build Step is removed
        write(repo, "kids/t/abc/index.html", "page")
        head = commit(repo, "c3")
        reset(all_live, ignore_step="git diff --quiet HEAD^ HEAD -- .")
        r = run(env)
        assert r.returncode == 0, r.stdout + r.stderr
        assert STATE["deploys"] == [("talenook", head)], STATE["deploys"]
        assert STATE["patched"] == [("/v9/projects/prj_kids", {"commandForIgnoringBuildStep": None})], STATE["patched"]
        assert "talenook: итог READY" in r.stdout, r.stdout

        # 3. the change is older than HEAD (HEAD itself touches only docs) -> still deployed
        write(repo, "docs/b.md", "x")
        head = commit(repo, "c4")
        reset(all_live)
        r = run(env)
        assert STATE["deploys"] == [("talenook", head)], STATE["deploys"]

        # 4. live = HEAD everywhere -> nothing; FORCE deploys anyway
        reset({"prj_root": head, "prj_kids": head, "prj_wed": head})
        r = run(env)
        assert r.returncode == 0 and STATE["deploys"] == [], STATE["deploys"]
        r = run(env, FORCE="wed")
        assert STATE["deploys"] == [("wedwonders", head)], STATE["deploys"]
        reset({"prj_root": head, "prj_kids": head, "prj_wed": head})
        r = run(env, FORCE="all")
        assert sorted(n for n, _ in STATE["deploys"]) == ["creator-directory", "talenook", "wedwonders"], STATE["deploys"]

        # 5. a root page changed + unknown live commit for wedwonders + no deployment at all for talenook
        write(repo, "index.html", "root v2")
        head = commit(repo, "c5")
        reset({"prj_root": c1, "prj_wed": "f" * 40})
        r = run(env)
        assert r.returncode == 0, r.stdout + r.stderr
        assert sorted(STATE["deploys"]) == sorted([("creator-directory", head), ("talenook", head), ("wedwonders", head)])
        assert "not in the history" in r.stdout and "no READY production deployment" in r.stdout, r.stdout

        # 6. the daily limit refuses the first project -> deferred, exit 0, and no more requests in this run
        #    (the limit is per account); the refusal is reported as a mismatch with the counted free slots
        reset({"prj_root": c1, "prj_kids": c1, "prj_wed": head}, limited={"creator-directory"})
        r = run(env)
        assert r.returncode == 0, r.stdout + r.stderr
        assert STATE["deploys"] == [] and STATE["attempts"] == ["creator-directory"], STATE["attempts"]
        assert "creator-directory: отложен — лимит Vercel (по подсчёту было свободно 100 из 100" in r.stdout, r.stdout
        assert "talenook: отложен — дневной лимит Vercel занят; в Vercel не обращался" in r.stdout, r.stdout

        # 6b. HEAD already failed to build for talenook / is building for wedwonders -> no automatic retry
        reset({"prj_root": head, "prj_kids": c1, "prj_wed": "f" * 40})
        STATE["latest"] = {"prj_kids": (head, "ERROR"), "prj_wed": (head, "BUILDING")}
        r = run(env)
        assert r.returncode == 0 and STATE["deploys"] == [], r.stdout
        assert "talenook: пропущен — сборка этого коммита уже упала" in r.stdout and "уже идёт (BUILDING)" in r.stdout, r.stdout
        r = run(env, FORCE="talenook")  # force retries anyway
        assert STATE["deploys"] == [("talenook", head)], STATE["deploys"]

        # 7. dry run: report only
        reset({"prj_root": c1, "prj_kids": c1, "prj_wed": c1})
        r = run(env, DRY_RUN="true")
        assert r.returncode == 0 and STATE["deploys"] == [] and STATE["patched"] == [], r.stdout
        assert "creator-directory: будет задеплоен" in r.stdout and "talenook: будет задеплоен" in r.stdout, r.stdout

        # 9. the limit is full (150 deployments in 24 h over 2 pages, plus older ones outside the window):
        #    nothing is requested from Vercel, the report says who used the slots and when one frees up
        reset({"prj_root": c1, "prj_kids": c1, "prj_wed": head})
        STATE["recent"] = (fake_recent(120) + fake_recent(30, "creator-directory", "api-trigger-git-deploy", 300)
                           + fake_recent(5, "old", start_min=-120))
        r = run(env)
        assert r.returncode == 0, r.stdout + r.stderr
        assert STATE["attempts"] == [] and STATE["list_calls"] >= 2, (STATE["attempts"], STATE["list_calls"])
        assert "за 24 ч создано 150 из 100" in r.stdout, r.stdout
        assert "по проектам: lunnye-skazki 120, creator-directory 30" in r.stdout, r.stdout
        assert "источники: git 120, api-trigger-git-deploy 30" in r.stdout, r.stdout
        assert "лимит занят, место освободится" in r.stdout and " UTC" in r.stdout, r.stdout
        assert "creator-directory: отложен — дневной лимит Vercel занят — место освободится" in r.stdout, r.stdout
        assert "talenook: отложен" in r.stdout and "old" not in r.stdout.split("по проектам:")[1].split(";")[0], r.stdout
        # the slot that frees first: with 150 used, the 51st oldest must leave the window
        dep = vercel_deploy.quota(STATE["recent"][:150], 100)
        assert dep[0] == 150 and dep[1] == 0 and dep[2] == sorted(d["created"] for d in STATE["recent"][:150])[50] + 86400000

        # 10. one slot left, two projects to deploy -> the first goes out, the second waits without a request
        reset({"prj_root": c1, "prj_kids": c1, "prj_wed": head})
        STATE["recent"] = fake_recent(99)
        r = run(env)
        assert r.returncode == 0, r.stdout + r.stderr
        assert STATE["attempts"] == ["creator-directory"] and STATE["deploys"] == [("creator-directory", head)], r.stdout
        assert "свободно 1" in r.stdout and "talenook: отложен — дневной лимит Vercel занят" in r.stdout, r.stdout

        # 11. the list cannot be read -> warning, deploys go on as before
        reset({"prj_root": c1, "prj_kids": c1, "prj_wed": head})
        STATE["list_error"] = True
        r = run(env)
        assert r.returncode == 0, r.stdout + r.stderr
        assert sorted(STATE["attempts"]) == ["creator-directory", "talenook"], STATE["attempts"]
        assert "не удалось посчитать деплои за 24 ч (HTTP 500)" in r.stdout, r.stdout

        # 12. dry run with the limit full: reports the wait, deploys nothing
        reset({"prj_root": c1, "prj_kids": c1, "prj_wed": head})
        STATE["recent"] = fake_recent(100)
        r = run(env, DRY_RUN="1")
        assert r.returncode == 0 and STATE["attempts"] == [], r.stdout
        assert "creator-directory: отложен — дневной лимит Vercel занят" in r.stdout, r.stdout

        # 8. no token -> clear error
        r = run(env, VERCEL_TOKEN="")
        assert r.returncode == 1 and "VERCEL_TOKEN is missing" in r.stdout, r.stdout
        print("OK: all checks passed")
    finally:
        srv.shutdown()
        shutil.rmtree(repo)


if __name__ == "__main__":
    main()
