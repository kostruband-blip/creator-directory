"""Offline test for vercel_catalog.py against a fake Vercel + Metrika API.

Run: python .github/scripts/test_vercel_catalog.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = {
    "projects": {"busy": {"id": "prj_busy", "name": "busy", "rootDirectory": "other"}},
    "global_domains": {"busy.vercel.app", "pets.vercel.app"},  # taken by other accounts
    "domains": {},
    "deploy_polls": 0,
    "patched": [],
    "metrika": [],
    "auth": set(),
    "writes": [],
}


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
        STATE["auth"].add(self.headers.get("Authorization"))
        path = self.path.split("?")[0]
        parts = path.strip("/").split("/")
        team = "teamId=team_1" in self.path
        if parts == ["v2", "teams"]:
            return self.send(200, {"teams": [{"id": "team_0", "slug": "empty"}, {"id": "team_1", "slug": "kb"}]})
        if parts[:2] == ["v9", "projects"] and len(parts) == 3 and parts[2] == "old":
            return self.send(200, {"id": "prj_old", "name": "old"}) if team else self.send(404, {})
        if parts == ["v9", "projects"]:
            if team:
                return self.send(200, {"projects": list(STATE["projects"].values()) + [{"name": "old"}]})
            return self.send(200, {"projects": list(STATE["projects"].values())})
        if path == "/management/v1/counters":
            return self.send(200, {"counters": [{"id": 777}]})
        if parts[:2] == ["v9", "projects"] and len(parts) == 3:
            p = STATE["projects"].get(parts[2])
            return self.send(200, p) if p else self.send(404, {"error": {"code": "not_found"}})
        if parts[:2] == ["v9", "projects"] and parts[3:] == ["domains"]:
            return self.send(200, {"domains": [{"name": d} for d in STATE["domains"].get(parts[2], [])]})
        if parts[:2] == ["v13", "deployments"]:
            STATE["deploy_polls"] += 1
            return self.send(200, {"id": parts[2], "readyState": "READY" if STATE["deploy_polls"] > 1 else "BUILDING"})
        self.send(404, {})

    def do_POST(self):
        STATE["auth"].add(self.headers.get("Authorization"))
        if not self.path.startswith("/management"):
            STATE["writes"].append(self.path)
        path = self.path.split("?")[0]
        b = self.body()
        if path == "/v11/projects":
            assert b["rootDirectory"] and b["framework"] is None and b["gitRepository"]["repo"] == "o/r", b
            if b["name"] in STATE["projects"]:
                return self.send(409, {"error": {"code": "conflict"}})
            pid = "prj_" + b["name"]
            STATE["projects"][b["name"]] = {"id": pid, "name": b["name"], "rootDirectory": b["rootDirectory"]}
            auto = b["name"] + ".vercel.app"
            if auto in STATE["global_domains"]:
                auto = b["name"] + "-owner.vercel.app"
            STATE["global_domains"].add(auto)
            STATE["domains"][pid] = [auto]
            return self.send(200, STATE["projects"][b["name"]])
        if path == "/v13/deployments":
            assert "skipAutoDetectionConfirmation=1" in self.path
            assert b["target"] == "production" and b["gitSource"]["repoId"] == 42 and b["gitSource"]["sha"] == "abc"
            return self.send(200, {"id": "dpl_1", "readyState": "QUEUED"})
        if path.startswith("/v10/projects/") and path.endswith("/domains"):
            pid = path.split("/")[3]
            if b["name"] in STATE["global_domains"]:
                return self.send(409, {"error": {"code": "domain_taken"}})
            STATE["global_domains"].add(b["name"])
            STATE["domains"][pid].append(b["name"])
            return self.send(200, {"name": b["name"], "verified": True})
        if path == "/management/v1/counters":
            assert self.headers.get("Authorization") == "OAuth ytok"
            STATE["metrika"].append(b)
            return self.send(200, {"counter": {"id": 777}})
        self.send(404, {})

    def do_PATCH(self):
        STATE["patched"].append(self.body())
        self.send(200, {})


def main():
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_port
    tmp = tempfile.mkdtemp()
    try:
        os.makedirs(os.path.join(tmp, "pets-directory"))
        os.makedirs(os.path.join(tmp, "old"))
        os.makedirs(os.path.join(tmp, "busy"))
        json.dump({"site_url": "", "title": "PetPals"}, open(os.path.join(tmp, "pets-directory", "site.json"), "w"))
        json.dump({"site_url": "https://old.vercel.app", "vercel_project": "old"}, open(os.path.join(tmp, "old", "site.json"), "w"))
        json.dump({"site_url": "", "metrika_id": "5", "vercel_names": ["busy", "Busy Box"]}, open(os.path.join(tmp, "busy", "site.json"), "w"))
        open(os.path.join(tmp, ".vercelignore"), "w").write("/old\n")
        out_file = os.path.join(tmp, "out.txt")
        env = dict(os.environ, REPO_ROOT=tmp, VERCEL_API=base, METRIKA_API=base, POLL_SECONDS="0",
                   VERCEL_TOKEN="vtok", YANDEX_METRIKA_TOKEN="ytok", GITHUB_REPOSITORY="o/r",
                   GITHUB_REPOSITORY_ID="42", GITHUB_SHA="abc", GITHUB_OUTPUT=out_file)
        r = subprocess.run([sys.executable, os.path.join(HERE, "vercel_catalog.py")], env=env,
                           capture_output=True, text=True, timeout=60)
        print(r.stdout, r.stderr)
        assert r.returncode == 0, r.returncode

        pets = json.load(open(os.path.join(tmp, "pets-directory", "site.json")))
        # "pets.vercel.app" is taken globally -> project auto got pets-owner; script attaches pets-catalog.vercel.app
        assert pets["vercel_project"] == "pets", pets
        assert pets["site_url"] == "https://pets-catalog.vercel.app", pets
        assert pets["metrika_id"] == "777", pets
        assert STATE["metrika"][0] == {"counter": {"name": "PetPals", "site2": {"site": "pets-catalog.vercel.app"}}}

        busy = json.load(open(os.path.join(tmp, "busy", "site.json")))
        # project name "busy" belongs to another folder -> "busy-box"; busy-box.vercel.app is free
        assert busy["vercel_project"] == "busy-box", busy
        assert busy["site_url"] == "https://busy-box.vercel.app", busy
        assert busy["metrika_id"] == "5" and len(STATE["metrika"]) == 1

        old = json.load(open(os.path.join(tmp, "old", "site.json")))
        assert old == {"site_url": "https://old.vercel.app", "vercel_project": "old"}
        assert open(os.path.join(tmp, ".vercelignore")).read().splitlines() == ["/old", "/busy", "/pets-directory"]
        assert "published=busy pets-directory" in open(out_file).read()
        assert STATE["patched"] == [], STATE["patched"]  # no Ignored Build Step any more
        for folder in ("pets-directory", "busy"):
            vj = json.load(open(os.path.join(tmp, folder, "vercel.json")))
            assert list(vj) == ["$schema", "git"] and vj["git"] == {"deploymentEnabled": False}, vj
        assert "Bearer vtok" in STATE["auth"]
        assert all("teamId=team_1" in u for u in STATE["writes"]), STATE["writes"]

        # second run is a no-op
        r2 = subprocess.run([sys.executable, os.path.join(HERE, "vercel_catalog.py")], env=env,
                            capture_output=True, text=True, timeout=60)
        assert r2.returncode == 0 and "No new catalogs" in r2.stdout, r2.stdout

        # missing token with a new catalog -> clear error
        os.makedirs(os.path.join(tmp, "fresh"))
        json.dump({"site_url": ""}, open(os.path.join(tmp, "fresh", "site.json"), "w"))
        env3 = dict(env, VERCEL_TOKEN="")
        r3 = subprocess.run([sys.executable, os.path.join(HERE, "vercel_catalog.py")], env=env3,
                            capture_output=True, text=True, timeout=60)
        assert r3.returncode == 1 and "VERCEL_TOKEN is missing" in r3.stdout, r3.stdout
        # check-only mode creates nothing and reports both tokens
        r4 = subprocess.run([sys.executable, os.path.join(HERE, "vercel_catalog.py")], env=dict(env, CHECK_ONLY="true"),
                            capture_output=True, text=True, timeout=60)
        assert r4.returncode == 0 and "VERCEL_TOKEN: OK, scope=team_1" in r4.stdout and "YANDEX_METRIKA_TOKEN: OK" in r4.stdout, r4.stdout
        assert not os.path.exists(os.path.join(tmp, "fresh", "x")) and json.load(open(os.path.join(tmp, "fresh", "site.json"))) == {"site_url": ""}
        r5 = subprocess.run([sys.executable, os.path.join(HERE, "vercel_catalog.py")], env=dict(env, CHECK_ONLY="1", VERCEL_TOKEN=""),
                            capture_output=True, text=True, timeout=60)
        assert r5.returncode == 1 and "VERCEL_TOKEN: missing" in r5.stdout, r5.stdout
        print("OK: all checks passed")
    finally:
        srv.shutdown()
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
