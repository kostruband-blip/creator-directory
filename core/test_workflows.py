#!/usr/bin/env python3
"""Checks of the GitHub Actions workflows (stage 11 of docs/human-enrichment, spec 12.4):

    python3 core/test_workflows.py

Every workflow: valid YAML, explicit minimal permissions (no write-all), every action pinned to a full commit SHA,
no user or external data (workflow inputs, comments, issue / pull request texts, branch names) put into a shell
command by ${{ }} - they must go through env; no GitHub `schedule:` trigger (the timetable is cron-job.org).
The quality workflows: the manual run cannot publish (no PRODUCTION_APPROVED, the writing job is separate and only
touches quality/evidence and quality/monitor), shares the concurrency group of the daily update, and the human review
decisions are taken only from the allowed roles.
"""
import glob
import os
import re
import sys

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF = os.path.join(REPO, ".github", "workflows")
UNSAFE = re.compile(r"\$\{\{[^}]*\b(inputs\.|github\.event\.inputs|github\.event\.comment|github\.event\.issue\."
                    r"(title|body)|github\.event\.pull_request\.(title|body|head\.ref|head\.label)|github\.head_ref|"
                    r"github\.event\.review|github\.event\.head_commit\.message|steps\.[a-z_]+\.outputs\.names)")
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
WRITE_OK = {"contents", "pull-requests", "actions"}


def ok(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


def load(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    return text, yaml.safe_load(text)


def triggers(doc):
    return doc.get("on", doc.get(True)) or {}  # PyYAML reads the key `on` as True


def steps(doc):
    for name, job in (doc.get("jobs") or {}).items():
        for st in job.get("steps") or []:
            yield name, job, st


def test_all_workflows():
    files = sorted(glob.glob(os.path.join(WF, "*.yml")) + glob.glob(os.path.join(WF, "*.yaml")))
    ok(len(files) >= 20, "workflows found: %d" % len(files))
    for path in files:
        fn = os.path.basename(path)
        text, doc = load(path)
        ok(isinstance(doc, dict) and doc.get("jobs"), "%s: valid workflow" % fn)
        ok("schedule" not in triggers(doc), "%s: no GitHub schedule (cron-job.org starts the workflows)" % fn)
        top = doc.get("permissions", None)
        ok(top is not None, "%s: explicit permissions" % fn)
        ok(top not in ("write-all", "read-all"), "%s: no blanket permissions" % fn)
        for scope in [top] + [j.get("permissions") for j in doc["jobs"].values() if j.get("permissions") is not None]:
            ok(isinstance(scope, dict), "%s: permissions as a list of scopes: %r" % (fn, scope))
            for k, v in scope.items():
                ok(v in ("read", "none") or (v == "write" and k in WRITE_OK), "%s: permission %s: %s" % (fn, k, v))
        for job, _, st in steps(doc):
            if "uses" in st:
                ok(PINNED.match(st["uses"]) or st["uses"].startswith("./"),
                   "%s/%s: action pinned to a commit SHA: %s" % (fn, job, st["uses"]))
            run = st.get("run") or ""
            bad = UNSAFE.search(run)
            ok(not bad, "%s/%s step %r: %s in a shell command - pass it through env" % (fn, job, st.get("name"),
                                                                                       bad and bad.group(0)))
        ok("secrets." not in "".join(str(st.get("run") or "") for _, _, st in steps(doc)),
           "%s: secrets only through env, never in the command text" % fn)


def test_quality_workflows():
    text, doc = load(os.path.join(WF, "human_enrichment_manual.yml"))
    inputs = triggers(doc)["workflow_dispatch"]["inputs"]
    ok("PRODUCTION_APPROVED" not in inputs["mode"]["options"] and "PRODUCTION_APPROVED" not in text.split("on:")[1]
       .split("permissions:")[0], "a manual run cannot choose production")
    ok(inputs["save"]["default"] is False, "saving is opt-in")
    ok(doc["permissions"] == {}, "no rights by default")
    jobs = doc["jobs"]
    ok(jobs["check"]["permissions"] == {"contents": "read"}, "the run itself is read-only")
    ok(jobs["save"]["permissions"] == {"contents": "write"} and jobs["save"]["needs"] == "check" and
       jobs["save"]["if"] == "inputs.save", "only the separate save job writes, after a good check")
    run = "\n".join(str(st.get("run") or "") for st in jobs["check"]["steps"])
    ok("--manual" in run and '"$IDS"' in run and "evidence.py check" in run, "inputs checked, store validated")
    save = "\n".join(str(st.get("run") or "") for st in jobs["save"]["steps"])
    ok("quality/evidence quality/monitor" in save and "Only quality/evidence and quality/monitor" in save,
       "the save job commits only the quality files")
    ok(doc["concurrency"]["group"] == load(os.path.join(WF, "daily_update.yml"))[1]["concurrency"]["group"],
       "never at the same time as the daily update (the same cards)")
    ok(jobs["check"]["steps"][0]["with"].get("persist-credentials") is False, "the read-only job keeps no token")
    _, hr = load(os.path.join(WF, "human_review.yml"))
    cond = hr["jobs"]["decide"]["if"]
    ok("author_association" in cond and "OWNER" in cond and "startsWith(github.event.comment.body, '/review')" in cond,
       "decisions only from allowed roles")
    _, du = load(os.path.join(WF, "daily_update.yml"))
    names = [st.get("name") or "" for st in du["jobs"]["update"]["steps"]]
    ok(any(n.startswith("Quality monitoring") for n in names) and any("human review queue" in n for n in names),
       "the quality stages stay inside the one daily update")
    mon = [st for st in du["jobs"]["update"]["steps"] if (st.get("name") or "").startswith("Quality monitoring")][0]
    ok(mon.get("continue-on-error") is True, "monitoring never breaks the daily update")


def test_detector():
    for bad in ('echo "${{ inputs.ids }}"', 'x=${{ github.event.inputs.count }}', 'echo ${{ github.event.comment.body }}',
                'git checkout ${{ github.head_ref }}', 'echo "${{ github.event.pull_request.title }}"'):
        ok(UNSAFE.search(bad), "detected: %s" % bad)
    for good in ('echo "$IDS"', 'echo ${{ github.run_id }}', 'gh api repos/${{ github.repository }}/pulls',
                 'echo ${{ runner.temp }}', 'echo "${{ github.event_name }}"'):
        ok(not UNSAFE.search(good), "allowed: %s" % good)
    ok(PINNED.match("actions/checkout@11d5960a326750d5838078e36cf38b85af677262") and
       not PINNED.match("actions/checkout@v4"), "SHA pin detector")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print("ALL OK (%d)" % len(tests))
    sys.exit(0)
