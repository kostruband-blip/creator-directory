#!/usr/bin/env python3
"""Publish new catalog folders to Vercel automatically.

A "catalog" is any top-level folder with a site.json file. A catalog that has no
"vercel_project" key in site.json is treated as new. For every new catalog this script:

  1. creates a Vercel project (Root Directory = the folder, Framework = Other,
     linked to this GitHub repository) under the first free name from the candidate list;
  2. starts the first production deployment from the current commit and waits for it;
  3. picks the first free <name>.vercel.app subdomain from the same candidate list;
  4. optionally creates a Yandex Metrika counter (when YANDEX_METRIKA_TOKEN is set);
  5. writes site_url / vercel_project / metrika_id back into site.json and adds the folder
     to the root .vercelignore, so the CreatorDirectory project does not publish it.

The workflow then rebuilds the catalog pages and commits the result; vercel_deploy.yml (started after this
workflow) redeploys the catalog with correct canonical URLs and sitemap. Vercel's own Git deployments are off
("git": {"deploymentEnabled": false} in the catalog's vercel.json), see vercel_deploy.py.

Candidate names come from site.json "vercel_names" (optional list). Without it they are
derived from the folder name: kids-directory -> kids, kids-catalog, kids-site, kids-hub, ...

Environment:
  VERCEL_TOKEN           required
  VERCEL_TEAM_ID         optional (only for team scopes)
  GITHUB_REPOSITORY      owner/repo (set by GitHub Actions)
  GITHUB_REPOSITORY_ID   numeric repository id (set by GitHub Actions)
  GITHUB_SHA             commit to deploy (set by GitHub Actions)
  YANDEX_METRIKA_TOKEN   optional OAuth token with metrika:write
  ONLY_FOLDER            optional: process just this folder
  VERCEL_API / METRIKA_API / POLL_SECONDS / DEPLOY_TIMEOUT   overrides (used by tests)

Exit code 0 = nothing to do or everything published; 1 = an error (details printed).
"""
import json
import os
import random
import re
import string
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.abspath(os.environ.get("REPO_ROOT", os.path.join(os.path.dirname(__file__), "..", "..")))
API = os.environ.get("VERCEL_API", "https://api.vercel.com").rstrip("/")
METRIKA_API = os.environ.get("METRIKA_API", "https://api-metrika.yandex.net").rstrip("/")
POLL = float(os.environ.get("POLL_SECONDS", "10"))
DEPLOY_TIMEOUT = float(os.environ.get("DEPLOY_TIMEOUT", "900"))
NO_ACCESS = ("VERCEL_TOKEN is invalid, expired or has the wrong scope (HTTP %s). Create a token whose Scope is the "
             "account that owns talenook/wedwonders; for a team scope also set the Actions variable VERCEL_TEAM_ID.")
SKIP_DIRS = {".git", ".github", "node_modules", "api", "assets", "tools", "best", "docs"}


class ApiError(Exception):
    def __init__(self, status, body):
        self.status = status
        self.body = body
        super().__init__("HTTP %s: %s" % (status, str(body)[:500]))


def log(msg):
    print(msg, flush=True)


def request(method, url, token, body=None, auth="Bearer"):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "%s %s" % (auth, token))
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = raw.decode("utf-8", "replace")
        raise ApiError(e.code, parsed)


class Vercel:
    def __init__(self, token, team_id=""):
        self.token = token
        self.team_id = team_id

    def url(self, path, **query):
        if self.team_id:
            query["teamId"] = self.team_id
        q = ("?" + urllib.parse.urlencode(query)) if query else ""
        return API + path + q

    def call(self, method, path, body=None, **query):
        return request(method, self.url(path, **query), self.token, body)

    def resolve_scope(self, known_projects):
        """Without VERCEL_TEAM_ID: find the scope (personal or a team) that owns the existing catalogs."""
        if self.team_id or not known_projects:
            return self.team_id
        probe = known_projects[0]

        def owns_all():
            return all(self.get_project(n) for n in known_projects)

        if owns_all():
            return ""
        try:
            teams = self.call("GET", "/v2/teams", limit="100").get("teams", [])
        except ApiError as e:
            log("  could not list teams (HTTP %s)" % e.status)
            return ""
        for t in teams:
            self.team_id = t.get("id", "")
            if self.team_id and owns_all():
                log("  existing project '%s' lives in team '%s' (%s); using that scope"
                    % (probe, t.get("slug") or t.get("name"), self.team_id))
                return self.team_id
        self.team_id = ""
        log("  ::warning::existing project '%s' was not found in any scope the token can see" % probe)
        return ""

    def get_project(self, name):
        try:
            return self.call("GET", "/v9/projects/" + urllib.parse.quote(name))
        except ApiError as e:
            if e.status == 404:
                return None
            raise

    def create_project(self, name, root_dir, repo):
        return self.call("POST", "/v11/projects", {
            "name": name,
            "rootDirectory": root_dir,
            "framework": None,
            "gitRepository": {"type": "github", "repo": repo},
        })

    def deploy(self, project, repo_id, sha):
        return self.call("POST", "/v13/deployments", {
            "name": project["name"],
            "project": project["id"],
            "target": "production",
            "gitSource": {"type": "github", "repoId": int(repo_id), "ref": "main", "sha": sha},
        }, skipAutoDetectionConfirmation="1", forceNew="1")

    def get_deployment(self, dep_id):
        return self.call("GET", "/v13/deployments/" + urllib.parse.quote(dep_id))

    def domains(self, project_id):
        data = self.call("GET", "/v9/projects/%s/domains" % urllib.parse.quote(project_id))
        return [d.get("name", "") for d in data.get("domains", [])]

    def add_domain(self, project_id, domain):
        return self.call("POST", "/v10/projects/%s/domains" % urllib.parse.quote(project_id), {"name": domain})

    def patch_project(self, project_id, body):
        return self.call("PATCH", "/v9/projects/" + urllib.parse.quote(project_id), body)


def slugify(s):
    s = re.sub(r"[^a-z0-9-]+", "-", s.lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)
    return s[:52].strip("-")


def candidates(folder, cfg):
    names = [slugify(n) for n in cfg.get("vercel_names") or [] if slugify(n)]
    if not names:
        base = slugify(re.sub(r"-(directory|catalog|site)$", "", folder)) or slugify(folder) or "catalog"
        names = [base] + [base + suf for suf in ("-catalog", "-site", "-hub", "-guide")]
    rnd = "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(4))
    names.append(names[0] + "-" + rnd)
    seen, out = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def known_projects():
    out = []
    for name in sorted(os.listdir(ROOT)):
        site = os.path.join(ROOT, name, "site.json")
        if not name.startswith(".") and os.path.isfile(site):
            try:
                proj = json.load(open(site, encoding="utf-8")).get("vercel_project")
            except ValueError:
                proj = None
            if proj:
                out.append(proj)
    return out


def find_catalogs(only=""):
    out = []
    for name in sorted(os.listdir(ROOT)):
        path = os.path.join(ROOT, name)
        if name.startswith(".") or name in SKIP_DIRS or not os.path.isdir(path):
            continue
        if only and name != only:
            continue
        site = os.path.join(path, "site.json")
        if not os.path.isfile(site):
            continue
        with open(site, encoding="utf-8") as f:
            cfg = json.load(f)
        if cfg.get("vercel_project"):
            log("- %s: already published as Vercel project '%s', skipping" % (name, cfg["vercel_project"]))
            continue
        out.append((name, site, cfg))
    return out


def find_or_create_project(v, folder, names, repo):
    for name in names:
        try:
            existing = v.get_project(name)
        except ApiError as e:
            if e.status in (401, 403):
                raise SystemExit(NO_ACCESS % e.status)
            raise
        if existing:
            if (existing.get("rootDirectory") or "") == folder:
                log("  project '%s' already exists for this folder, reusing it" % name)
                return existing
            log("  project name '%s' is used by another project, trying the next one" % name)
            continue
        try:
            proj = v.create_project(name, folder, repo)
            log("  created Vercel project '%s'" % name)
            return proj
        except ApiError as e:
            if e.status in (400, 409):
                log("  cannot create '%s' (%s), trying the next name" % (name, e))
                continue
            if e.status in (401, 403):
                raise SystemExit(NO_ACCESS % e.status)
            raise
    raise SystemExit("No free project name among: %s. Add other names to site.json 'vercel_names'." % ", ".join(names))


def wait_ready(v, dep):
    dep_id = dep.get("id") or dep.get("uid")
    started = time.time()
    state = dep.get("readyState") or dep.get("status") or "QUEUED"
    while state not in ("READY", "ERROR", "CANCELED"):
        if time.time() - started > DEPLOY_TIMEOUT:
            raise SystemExit("Deployment %s did not finish in %d s (last state %s)" % (dep_id, DEPLOY_TIMEOUT, state))
        time.sleep(POLL)
        dep = v.get_deployment(dep_id)
        state = dep.get("readyState") or dep.get("status") or state
        log("  deployment %s: %s" % (dep_id, state))
    if state != "READY":
        raise SystemExit("First deployment failed (%s). Open the Vercel project to see the build log." % state)
    return dep


def pick_domain(v, project_id, names):
    current = v.domains(project_id)
    for name in names:
        domain = name + ".vercel.app"
        if domain in current:
            return domain
        try:
            v.add_domain(project_id, domain)
            log("  subdomain %s is free, attached it" % domain)
            return domain
        except ApiError as e:
            log("  subdomain %s is not available (HTTP %s)" % (domain, e.status))
    own = sorted((d for d in current if d.endswith(".vercel.app")), key=len)
    if own:
        log("  no preferred subdomain was free, keeping %s" % own[0])
        return own[0]
    raise SystemExit("The project has no *.vercel.app domain; check the project in Vercel.")


def create_metrika(token, title, domain):
    data = request("POST", METRIKA_API + "/management/v1/counters", token,
                   {"counter": {"name": title, "site2": {"site": domain}}}, auth="OAuth")
    return str(data["counter"]["id"])


def ensure_vercelignore(folder):
    path = os.path.join(ROOT, ".vercelignore")
    lines = open(path, encoding="utf-8").read().splitlines() if os.path.exists(path) else []
    entry = "/" + folder
    if entry not in lines:
        lines.append(entry)
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        log("  added %s to the root .vercelignore" % entry)


def ensure_git_config(folder):
    """Vercel must not deploy on Git pushes: on Hobby every deployment, even one cancelled by the Ignored
    Build Step, counts toward the 100-per-day account limit. vercel_deploy.yml deploys only what changed."""
    path = os.path.join(ROOT, folder, "vercel.json")
    cfg = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {"$schema": "https://openapi.vercel.sh/vercel.json"}
    git_cfg = cfg.setdefault("git", {})
    if git_cfg.get("deploymentEnabled") is not False:
        git_cfg["deploymentEnabled"] = False
        if list(cfg)[0] == "$schema" and list(cfg).index("git") != 1:  # keep "git" right after "$schema"
            cfg = {"$schema": cfg["$schema"], "git": git_cfg, **{k: v for k, v in cfg.items() if k not in ("$schema", "git")}}
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
        log("  %s/vercel.json: Git deployments off (vercel_deploy.yml deploys changed catalogs)" % folder)


def write_output(key, value):
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write("%s=%s\n" % (key, value))


def check_secrets():
    """CHECK_ONLY=1: verify the secrets without creating anything. Returns an exit code."""
    ok = True
    token = os.environ.get("VERCEL_TOKEN", "").strip()
    if not token:
        log("::error::VERCEL_TOKEN: missing")
        ok = False
    else:
        v = Vercel(token, os.environ.get("VERCEL_TEAM_ID", "").strip())
        try:
            known = known_projects()
            team = v.resolve_scope(known)
            projects = v.call("GET", "/v9/projects", limit="100").get("projects", [])
            names = sorted(p.get("name", "") for p in projects)
            log("::notice::VERCEL_TOKEN: OK, scope=%s, sees %d project(s): %s"
                % (team or "personal", len(names), ", ".join(names)))
            missing = [k for k in known if k not in names]
            if missing:
                log("::warning::VERCEL_TOKEN works but does not see %s - wrong token Scope?" % ", ".join(missing))
                ok = False
        except ApiError as e:
            log("::error::VERCEL_TOKEN: rejected by Vercel (HTTP %s). %s" % (e.status, NO_ACCESS % e.status))
            ok = False
    mtok = os.environ.get("YANDEX_METRIKA_TOKEN", "").strip()
    if not mtok:
        log("YANDEX_METRIKA_TOKEN: not set (optional, counters will not be created automatically)")
    else:
        try:
            data = request("GET", METRIKA_API + "/management/v1/counters?per_page=100", mtok, auth="OAuth")
            ids = [str(c.get("id")) for c in data.get("counters", [])]
            log("::notice::YANDEX_METRIKA_TOKEN: OK, the token sees %d counter(s): %s" % (len(ids), ", ".join(ids)))
        except ApiError as e:
            if e.status == 401:
                log("::error::YANDEX_METRIKA_TOKEN: invalid or expired (HTTP 401)")
                ok = False
            else:
                log("::warning::YANDEX_METRIKA_TOKEN: accepted but cannot list counters (HTTP %s); "
                    "creating counters may still work if the app has metrika:write" % e.status)
    return 0 if ok else 1


def main():
    if os.environ.get("CHECK_ONLY", "").strip().lower() in ("1", "true", "yes"):
        return check_secrets()
    token = os.environ.get("VERCEL_TOKEN", "").strip()
    catalogs = find_catalogs(os.environ.get("ONLY_FOLDER", "").strip())
    if not catalogs:
        log("No new catalogs to publish.")
        write_output("published", "")
        return 0
    if not token:
        log("::error::Secret VERCEL_TOKEN is missing. Add it in Settings -> Secrets and variables -> Actions.")
        return 1
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    repo_id = os.environ.get("GITHUB_REPOSITORY_ID", "")
    sha = os.environ.get("GITHUB_SHA", "")
    if not (repo and repo_id and sha):
        log("::error::GITHUB_REPOSITORY, GITHUB_REPOSITORY_ID and GITHUB_SHA must be set (run inside GitHub Actions).")
        return 1
    v = Vercel(token, os.environ.get("VERCEL_TEAM_ID", "").strip())
    v.resolve_scope(known_projects())
    metrika_token = os.environ.get("YANDEX_METRIKA_TOKEN", "").strip()
    published = []
    summary = ["| Folder | Vercel project | URL | Metrika |", "|---|---|---|---|"]
    for folder, site_path, cfg in catalogs:
        log("== %s ==" % folder)
        names = candidates(folder, cfg)
        log("  candidate names: %s" % ", ".join(names))
        project = find_or_create_project(v, folder, names, repo)
        dep = v.deploy(project, repo_id, sha)
        log("  started deployment %s" % (dep.get("id") or dep.get("uid")))
        wait_ready(v, dep)
        domain = pick_domain(v, project["id"], [project["name"]] + [n for n in names if n != project["name"]])
        if metrika_token and not cfg.get("metrika_id"):
            try:
                cfg["metrika_id"] = create_metrika(metrika_token, cfg.get("title") or project["name"], domain)
                log("  created Yandex Metrika counter %s" % cfg["metrika_id"])
            except (ApiError, KeyError, ValueError) as e:
                log("  ::warning::Yandex Metrika counter was not created: %s" % e)
        cfg["site_url"] = "https://" + domain
        cfg["vercel_project"] = project["name"]
        with open(site_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.write("\n")
        ensure_vercelignore(folder)
        ensure_git_config(folder)
        published.append(folder)
        summary.append("| %s | %s | %s | %s |" % (folder, project["name"], cfg["site_url"], cfg.get("metrika_id") or "-"))
        log("  DONE: %s -> %s" % (folder, cfg["site_url"]))
    write_output("published", " ".join(published))
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as f:
            f.write("## Published catalogs\n\n" + "\n".join(summary) + "\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ApiError as e:
        log("::error::Vercel API error: %s" % e)
        sys.exit(1)
