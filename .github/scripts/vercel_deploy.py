#!/usr/bin/env python3
"""Deploy to Vercel only the projects whose files changed.

Vercel's own Git deployments are switched off in every vercel.json ("git": {"deploymentEnabled": false}):
otherwise each push to main starts a deployment in EVERY project of this repository, and on Hobby each one,
even when the Ignored Build Step cancels it, counts toward the 100-deployments-per-day account limit.

Instead, for every project this script:
  1. finds the commit of its latest READY production deployment (meta.githubCommitSha);
  2. lists the files changed between that commit and HEAD (git diff --name-only --no-renames);
  3. keeps only the files the project actually publishes:
       * a catalog (top-level folder with site.json + "vercel_project") -> files inside the folder,
         minus the folder's .vercelignore;
       * CreatorDirectory (the repository root)                         -> files outside all catalog folders,
         minus the root .vercelignore;
  4. if anything is left, creates a production deployment of HEAD from the Git source (the same API call the
     catalog publisher uses; it works with Git deployments switched off).

The comparison is against what is really live, so the script is idempotent: run it on every push, after bot
commits and on a schedule. A deployment refused by the daily limit is reported as "deferred" (exit code 0); the
next run deploys it as soon as the limit has room.

Daily limit (Hobby: 100 deployments per 24 hours for the whole account, every project and repository together):
before deploying, the script lists every deployment the account created in the last 24 hours and reports how many
are used, which projects and sources (git = Git integration of any repository, previews and cancelled builds
included) used them and when the next slot frees up by that count. It still tries to deploy: Vercel's own counting
for API deployments does not always match the list (observed: Git deployments keep going through while API ones are
refused), and a refused request creates no deployment, so trying costs nothing. The limit is per account, so after
the first refusal in a run the other projects are deferred without another request.

Environment:
  VERCEL_TOKEN          required
  VERCEL_TEAM_ID        optional (team scope)
  GITHUB_REPOSITORY_ID  numeric repository id (set by GitHub Actions)
  ROOT_PROJECT          Vercel project of the repository root (default: creator-directory)
  FORCE                 comma-separated project or folder names to deploy even without changes, or "all"
  DRY_RUN               1/true: only report what would be deployed
  DAILY_LIMIT           deployments per 24 hours of the account (default 100 = Vercel Hobby)
  WAIT                  1/true (default): wait until the started deployments finish
  REPO_ROOT / VERCEL_API / POLL_SECONDS / DEPLOY_TIMEOUT   overrides (used by tests)

Exit code: 0 = done (including deferred by the limit), 1 = an error or a failed deployment.
"""
import datetime
import fnmatch
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vercel_catalog import ApiError, Vercel, known_projects  # noqa: E402

ROOT = os.path.abspath(os.environ.get("REPO_ROOT", os.path.join(os.path.dirname(__file__), "..", "..")))
POLL = float(os.environ.get("POLL_SECONDS", "10"))
DEPLOY_TIMEOUT = float(os.environ.get("DEPLOY_TIMEOUT", "900"))
TRUE = ("1", "true", "yes", "on")
DAY_MS = 24 * 3600 * 1000


def log(msg=""):
    print(msg, flush=True)


def git(*args):
    return subprocess.run(["git", "-C", ROOT] + list(args), capture_output=True, text=True)


# ---------- .vercelignore (the subset of the .gitignore syntax used in this repository) ----------

def read_ignore(path):
    if not os.path.isfile(path):
        return []
    out = []
    for line in open(path, encoding="utf-8").read().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            log("  ::warning::%s: negated pattern '%s' is not supported, ignoring the line" % (path, line))
            continue
        out.append(line)
    return out


def _match_segments(pat_segs, path_segs):
    """True if the pattern matches the leading path segments (the file itself or one of its folders)."""
    if not pat_segs:
        return True
    if pat_segs[0] == "**":
        return any(_match_segments(pat_segs[1:], path_segs[i:]) for i in range(len(path_segs) + 1))
    if not path_segs or not fnmatch.fnmatchcase(path_segs[0], pat_segs[0]):
        return False
    return _match_segments(pat_segs[1:], path_segs[1:])


def ignored(rel_path, patterns):
    segs = rel_path.split("/")
    for pat in patterns:
        p = pat.rstrip("/")
        if "/" in p:  # anchored to the folder of the .vercelignore
            if _match_segments(p.lstrip("/").split("/"), segs):
                return True
        elif any(fnmatch.fnmatchcase(s, p) for s in segs):
            return True
    return False


# ---------- projects ----------

def catalogs():
    """[(folder, vercel_project or None)] for every top-level folder with site.json."""
    out = []
    for name in sorted(os.listdir(ROOT)):
        site = os.path.join(ROOT, name, "site.json")
        if name.startswith(".") or not os.path.isfile(site):
            continue
        try:
            proj = json.load(open(site, encoding="utf-8")).get("vercel_project")
        except ValueError:
            proj = None
        out.append((name, proj))
    return out


def project_list():
    """[(vercel project, folder or "" for the root, function: changed path -> published?)]"""
    cats = catalogs()
    folders = {f for f, _ in cats}
    root_ign = read_ignore(os.path.join(ROOT, ".vercelignore"))

    def root_owns(path):
        return path.split("/")[0] not in folders and not ignored(path, root_ign)

    out = [(os.environ.get("ROOT_PROJECT", "").strip() or "creator-directory", "", root_owns)]
    for folder, proj in cats:
        if not proj:
            continue  # not published yet: the catalog publisher creates its first deployment
        ign = read_ignore(os.path.join(ROOT, folder, ".vercelignore"))

        def owns(path, folder=folder, ign=ign):
            return path.startswith(folder + "/") and not ignored(path[len(folder) + 1:], ign)
        out.append((proj, folder, owns))
    return out


def last_deployed_sha(v, project_id):
    data = v.call("GET", "/v6/deployments", projectId=project_id, target="production", state="READY", limit="1")
    deps = data.get("deployments") or []
    return ((deps[0].get("meta") or {}).get("githubCommitSha") or "") if deps else ""


def latest_attempt(v, project_id):
    """(sha, state) of the newest production deployment in any state."""
    data = v.call("GET", "/v6/deployments", projectId=project_id, target="production", limit="1")
    deps = data.get("deployments") or []
    if not deps:
        return "", ""
    return (deps[0].get("meta") or {}).get("githubCommitSha") or "", deps[0].get("state") or deps[0].get("readyState") or ""


def changed_files(since, head):
    if not since:
        return None, "no READY production deployment found"
    if git("cat-file", "-e", since + "^{commit}").returncode != 0:
        return None, "live commit %s is not in the history" % since[:7]
    r = git("diff", "--name-only", "--no-renames", since, head)
    if r.returncode != 0:
        return None, "git diff failed: " + r.stderr.strip()
    return [f for f in r.stdout.splitlines() if f], ""


# ---------- daily limit ----------

def created_ms(d):
    return int(d.get("created") or d.get("createdAt") or 0)


def recent_deployments(v, now_ms):
    """Every deployment of the account (all projects, states and sources) created in the last 24 hours."""
    since = now_ms - DAY_MS
    out, seen, until = [], set(), None
    for _ in range(30):  # 30 pages x 100 - far above any daily limit
        query = {"since": str(since), "limit": "100"}
        if until:
            query["until"] = str(until)
        data = v.call("GET", "/v6/deployments", **query)
        new = 0
        for d in data.get("deployments") or []:
            uid = d.get("uid") or d.get("id") or "%s@%s" % (d.get("name"), created_ms(d))
            if uid in seen or created_ms(d) < since:
                continue
            seen.add(uid)
            out.append(d)
            new += 1
        nxt = (data.get("pagination") or {}).get("next")
        if not new or not nxt:
            break
        until = nxt
    return out


def quota(deps, limit):
    """(used, free, free_at_ms or None, {project: count}, {source: count}) for a rolling 24-hour limit."""
    created = sorted(created_ms(d) for d in deps)
    used = len(created)
    free_at = created[used - limit] + DAY_MS if used >= limit else None  # when the count drops below the limit
    by_project, by_source = {}, {}
    for d in deps:
        by_project[d.get("name") or "?"] = by_project.get(d.get("name") or "?", 0) + 1
        src = d.get("source") or "?"
        by_source[src] = by_source.get(src, 0) + 1
    return used, max(0, limit - used), free_at, by_project, by_source


def fmt_time(ms):
    t = datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        kyiv = t.astimezone(ZoneInfo("Europe/Kyiv")).strftime("%H:%M")
        return "%s UTC (%s по Киеву)" % (t.strftime("%d.%m %H:%M"), kyiv)
    except Exception:  # no tz database: UTC only
        return t.strftime("%d.%m %H:%M UTC")


def top(counts, n=6):
    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    rest = sum(c for _, c in items[n:])
    return ", ".join("%s %d" % kv for kv in items[:n]) + (", прочие %d" % rest if rest else "")


def is_limit_error(e):
    text = str(e).lower()
    return e.status in (402, 429) or "rate limit" in text or "rate_limit" in text or ("limit" in text and "deploy" in text)


def clear_ignore_step(v, project):
    """The old Ignored Build Step ("git diff --quiet HEAD^ HEAD -- .") would cancel a deployment of a commit that
    does not itself touch the folder. This script decides what to deploy, so the step is removed."""
    if not project.get("commandForIgnoringBuildStep"):
        return
    try:
        v.patch_project(project["id"], {"commandForIgnoringBuildStep": None})
    except ApiError:
        v.patch_project(project["id"], {"commandForIgnoringBuildStep": "exit 1"})  # 1 = always build
    log("  removed the Ignored Build Step (this workflow decides what to deploy)")


def wait_all(v, started):
    pending = dict(started)
    states = {}
    t0 = time.time()
    while pending:
        if time.time() - t0 > DEPLOY_TIMEOUT:
            for name in pending:
                states[name] = "TIMEOUT"
            break
        time.sleep(POLL)
        for name, dep_id in list(pending.items()):
            try:
                state = v.get_deployment(dep_id).get("readyState") or "QUEUED"
            except ApiError as e:
                log("  %s: could not read deployment %s (%s)" % (name, dep_id, e))
                continue
            if state in ("READY", "ERROR", "CANCELED"):
                states[name] = state
                del pending[name]
                log("  %s: %s" % (name, state))
    return states


def notice(lines):
    text = "%0A".join(lines)
    log("::notice title=Деплой Vercel::" + text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## Деплой Vercel\n\n" + "\n".join("- " + x for x in lines) + "\n")


def main():
    token = os.environ.get("VERCEL_TOKEN", "").strip()
    if not token:
        log("::error::Secret VERCEL_TOKEN is missing. Add it in Settings -> Secrets and variables -> Actions.")
        return 1
    repo_id = os.environ.get("GITHUB_REPOSITORY_ID", "").strip()
    dry = os.environ.get("DRY_RUN", "").strip().lower() in TRUE
    wait = os.environ.get("WAIT", "1").strip().lower() in TRUE
    force = {x.strip() for x in os.environ.get("FORCE", "").split(",") if x.strip()}
    head = git("rev-parse", "HEAD").stdout.strip()
    if not head:
        log("::error::not a git checkout: " + ROOT)
        return 1
    if not repo_id and not dry:
        log("::error::GITHUB_REPOSITORY_ID must be set (run inside GitHub Actions).")
        return 1

    v = Vercel(token, os.environ.get("VERCEL_TEAM_ID", "").strip())
    v.resolve_scope(known_projects())
    log("HEAD %s%s" % (head[:7], " (dry run)" if dry else ""))

    started, report, failed, deferred, failed_before = {}, [], [], [], []
    limit = int(os.environ.get("DAILY_LIMIT", "") or 100)
    blocked, free_at, counted_free = False, None, None  # counted_free None = the list could not be read
    limit_line = ""
    now_ms = int(time.time() * 1000)
    try:
        used, counted_free, free_at, by_project, by_source = quota(recent_deployments(v, now_ms), limit)
        line = "лимит Vercel: за 24 ч создано %d из %d деплоев аккаунта" % (used, limit)
        if used:
            line += " (по проектам: %s; источники: %s)" % (top(by_project), top(by_source))
        line += "; свободно %d" % counted_free if counted_free else "; по подсчёту лимит занят, место освободится %s" % fmt_time(free_at)
        log(line)
        limit_line = line
    except ApiError as e:
        log("  ::warning::could not list the account's deployments (%s); trying without the limit check" % e)
        limit_line = "лимит Vercel: не удалось посчитать деплои за 24 ч (HTTP %s) — пробую без проверки" % e.status
    for name, folder, owns in project_list():
        where = folder + "/" if folder else "корень репозитория"
        log("== %s (%s) ==" % (name, where))
        project = v.get_project(name)
        if not project:
            log("  ::warning::Vercel project '%s' not found, skipping" % name)
            report.append("%s: проект не найден в Vercel, пропущен" % name)
            continue
        since = last_deployed_sha(v, project["id"])
        files, why = changed_files(since, head)
        forced = bool(force & {"all", name, folder})
        if since == head and not forced:
            log("  live = HEAD, nothing to do")
            continue
        if forced:
            reason = "принудительно (FORCE)"
        elif files is None:
            reason = why
        else:
            mine = [f for f in files if owns(f)]
            if not mine:
                log("  live %s: %d changed file(s) in the repo, none published by this project" % (since[:7], len(files)))
                continue
            reason = "%d изм. файл(ов), напр. %s" % (len(mine), ", ".join(mine[:3]))
        if not forced:
            att_sha, att_state = latest_attempt(v, project["id"])
            if att_sha == head and att_state in ("ERROR", "BUILDING", "QUEUED", "INITIALIZING"):
                msg = ("сборка этого коммита уже упала — жду нового коммита или запуска с force"
                       if att_state == "ERROR" else "деплой этого коммита уже идёт (%s)" % att_state)
                log("  skip: " + msg)
                report.append("%s: пропущен — %s" % (name, msg))
                if att_state == "ERROR":
                    failed_before.append(name)
                continue
        log("  deploy: " + reason)
        if blocked:
            when = " — по подсчёту место освободится %s" % fmt_time(free_at) if free_at else ""
            msg = ("отложен — Vercel уже отказал в этом запуске (лимит на весь аккаунт)%s; повторно не обращался, "
                   "повторю при следующем запуске" % when)
            log("  ::warning::%s: %s" % (name, msg))
            deferred.append(name)
            report.append("%s: %s" % (name, msg))
            continue
        if dry:
            report.append("%s: будет задеплоен — %s" % (name, reason))
            continue
        try:
            clear_ignore_step(v, project)
            dep = v.deploy(project, repo_id, head)
        except ApiError as e:
            if is_limit_error(e):
                log("  ::warning::%s: refused by the Vercel limit, will retry on the next run (%s)" % (name, e))
                deferred.append(name)
                note = ""
                if counted_free:
                    note = (" (по подсчёту было свободно %d из %d — значит, Vercel считает лимит иначе, "
                            "например учитывает отклонённые попытки)" % (counted_free, limit))
                report.append("%s: отложен — лимит Vercel%s, повторю при следующем запуске" % (name, note))
                blocked = True  # the limit is per account: do not knock again in this run
                continue
            log("::error::%s: Vercel API error: %s" % (name, e))
            failed.append(name)
            report.append("%s: ошибка API — %s" % (name, str(e)[:200]))
            continue
        dep_id = dep.get("id") or dep.get("uid")
        log("  started deployment %s" % dep_id)
        started[name] = dep_id
        report.append("%s: запущен деплой (%s)" % (name, reason))

    if started and wait:
        states = wait_all(v, started)
        for name, state in states.items():
            if state != "READY":
                failed.append(name)
            report.append("%s: итог %s" % (name, state))

    if not report:
        report.append("изменений для публикации нет — ни одного деплоя")
    if limit_line:
        report.append(limit_line)
    notice(report)
    if deferred:
        log("Deferred by the daily limit: %s" % ", ".join(deferred))
    if failed_before:
        log("::warning::the last build of HEAD failed for: %s (open the project in Vercel to see the log)"
            % ", ".join(failed_before))
    if failed:
        log("::error::failed: %s" % ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ApiError as e:
        log("::error::Vercel API error: %s" % e)
        sys.exit(1)
