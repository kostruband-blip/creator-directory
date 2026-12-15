#!/usr/bin/env python3
"""Security checks of spec 13.5 (stage 12 of docs/human-enrichment, TESTING.md):

    python3 core/test_security.py

No secret in any tracked file (API keys, tokens, private keys, ping addresses); the repository runs the safe mode
(no production without the owner's permission); the quality data are never deployed; the daily update's dry run
and the test runs cannot publish. The workflow rules (minimal rights, pinned actions, no inputs in commands, secrets
only through env) are in core/test_workflows.py; the gate that cannot be bypassed in core/test_scenarios.py (I).
"""
import os
import re
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys.path and os.path.abspath(sys.path[0]) == os.path.join(REPO, "core"):
    sys.path.pop(0)
sys.path.insert(0, REPO)
from core.quality import pipeline as P  # noqa: E402

SECRETS = [
    ("Google API key", re.compile(r"AIza[0-9A-Za-z_\-]{35}")),
    ("GitHub token", re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[0-9A-Za-z]{36}\b|\bgithub_pat_[0-9A-Za-z_]{40,}")),
    ("Telegram bot token", re.compile(r"\b\d{8,10}:AA[0-9A-Za-z_\-]{33}\b")),
    ("OpenAI-style key", re.compile(r"\bsk-[0-9A-Za-z]{32,}\b")),
    ("Cloudflare / Vercel token", re.compile(r"(?i)\b(cf|vercel)[_-]?(api[_-]?)?token\s*[:=]\s*['\"][0-9A-Za-z_\-]{24,}")),
    ("private key", re.compile(r"-----BEGIN (RSA |EC |OPENSSH |)PRIVATE KEY-----\s*[A-Za-z0-9+/=]{40,}")),
    ("Healthchecks ping address", re.compile(r"hc-ping\.com/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")),
    ("Yandex OAuth token", re.compile(r"\by0_[0-9A-Za-z_\-]{50,}")),
    ("Stripe secret key", re.compile(r"\b(sk|rk)_live_[0-9A-Za-z]{20,}")),
]
SKIP_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".woff", ".woff2", ".ttf", ".pdf", ".mp3", ".mp4", ".zip")


def ok(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


def tracked():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8", "replace").split("\0") if p and not p.lower().endswith(SKIP_EXT)]


def scan(text):
    return [name for name, rx in SECRETS if rx.search(text)]


def test_detector():
    fake = {"Google API key": "AIza" + "B" * 35, "GitHub token": "ghp_" + "a" * 36,
            "Telegram bot token": "123456789:AA" + "x" * 33, "private key": "-----BEGIN RSA PRIVATE KEY-----\n" + "M" * 64,
            "Healthchecks ping address": "https://hc-ping.com/12345678-1234-1234-1234-123456789abc"}
    for name, text in fake.items():
        ok(name in scan("x = '%s'" % text), "detects a %s" % name)
    ok(scan("-----BEGIN RSA PRIVATE KEY-----\")") == [], "a bare header (a test fixture) is not a key")
    ok(scan("GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}  https://hc-ping.com/... t.me/remtex_shorts_ai_bot") == [],
       "names of secrets and placeholders are not secrets")


def test_no_secrets_in_repository():
    files = tracked()
    ok(len(files) > 100, "tracked files found: %d" % len(files))
    found = []
    for rel in files:
        path = os.path.join(REPO, rel)
        try:
            if os.path.getsize(path) > 5_000_000:
                continue
            with open(path, encoding="utf-8", errors="ignore") as f:
                text = f.read()
        except OSError:
            continue
        if rel == "core/test_security.py":
            continue  # the patterns themselves
        for name in scan(text):
            found.append("%s: %s" % (rel, name))
    ok(not found, "secrets in tracked files: %s" % found[:10])
    ok(not [p for p in files if os.path.basename(p) in (".env", ".netrc", "credentials.json", "service-account.json")
            or p.endswith((".pem", ".key"))], "no key / credential files are tracked")


def test_safe_defaults():
    cfg = P.load(REPO)
    mode, warnings = P.mode_of(cfg)
    ok(mode == "DRY_RUN" and not warnings and not P.enforcing(cfg),
       "the repository runs DRY_RUN: production needs the owner's permission (spec 15)")
    ok(cfg.get("mode") == "observe" and cfg["quality_controller"]["enforce"] is False and
       not (cfg.get("pipeline") or {}).get("production_approval"), "observe mode, not enforced, no permission recorded")
    ok(cfg["seo_review"]["ai_review"] is False, "the optional AI editor is off until the owner turns it on")
    with open(os.path.join(REPO, ".vercelignore"), encoding="utf-8") as f:
        ok("/quality" in f.read().split(), "the quality data are never deployed to Vercel")
    with open(os.path.join(REPO, "core", "daily_update.py"), encoding="utf-8") as f:
        src = f.read()
    ok("if problems or dry_run:\n        discard(cat, repo)" in src, "a dry run is thrown away: nothing is published")
    with open(os.path.join(REPO, ".github", "workflows", "daily_update.yml"), encoding="utf-8") as f:
        wf = f.read()
    ok("github.event.inputs.dry_run != 'true'" in wf, "a dry run of the workflow sends nothing and saves no monitoring")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print("ALL OK (%d)" % len(tests))
