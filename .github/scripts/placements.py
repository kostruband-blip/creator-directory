#!/usr/bin/env python3
"""Paid placements: the one script that changes monetization/placements.json (stdlib only).

Every way a placement can appear goes through here, so there is one code path to trust:
  * by hand      - workflow "Paid placements" -> Run workflow (action=add, catalog, item, plan, days)
  * webhook      - a payment webhook (Vercel Function on Pro, see docs/core.md) checks the provider's signature
                   and sends repository_dispatch {"event_type": "payment", "client_payload": {...same fields...}}
  * polling      - a provider sync job can call `add` for every successful payment it finds
  * every day    - action=expire moves "as_of" to today and drops placements whose "until" has passed

Usage:
  placements.py add    --catalog wedding-directory --item big-mirror-balls --plan top --days 30 --source wayforpay:ORDER1
  placements.py remove --catalog wedding-directory --item big-mirror-balls
  placements.py expire [--today 2026-12-10]
Arguments can also come from env (ACTION, CATALOG, ITEM, PLAN, DAYS, SOURCE, TODAY) for GitHub Actions.

After a change the affected catalogs are rebuilt (build_site.py or core/catalog.py) - only those whose site.json has paid
placements switched on; for the others the entry is stored but no page changes (a warning says so).
Writes "changed=true|false" and "summary=..." to $GITHUB_OUTPUT.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

REPO = os.environ.get("REPO_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
from core.monetize import PAID_PLANS, Monetization  # noqa: E402

FILE = os.path.join(REPO, "monetization", "placements.json")
ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_DAYS = 400


def load():
    if not os.path.isfile(FILE):
        return {"as_of": "", "placements": []}
    with open(FILE, encoding="utf-8") as f:
        return json.load(f)


def save(data):
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    data["placements"].sort(key=lambda r: (r["catalog"], r["id"]))
    with open(FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


ROOT_CATALOG = "creator-directory"  # CreatorDirectory lives in the repository root (build_site.py there)


def catalog_dir(catalog):
    return REPO if catalog == ROOT_CATALOG else os.path.join(REPO, catalog)


def catalog_cfg(catalog):
    path = os.path.join(catalog_dir(catalog), "site.json")
    if not ID.match(catalog or "") or not os.path.isfile(path):
        raise SystemExit("unknown catalog '%s' (a folder with site.json)" % catalog)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def item_exists(catalog, item):
    """Any top-level list of objects with this id and a url in the catalog's JSON files (tales/vendors/tools...)."""
    folder = catalog_dir(catalog)
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json") or name in ("site.json", "i18n.json", "vercel.json", "collections.json"):
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                data = json.load(f)
        except ValueError:
            continue
        for v in (data.values() if isinstance(data, dict) else []):
            if isinstance(v, list) and any(isinstance(x, dict) and x.get("id") == item and x.get("url") for x in v):
                return True
    return False


def rebuild(catalogs, notes):
    for cat in sorted(catalogs):
        if not Monetization(catalog_cfg(cat), cat).placements_on:
            notes.append("%s: paid placements are off in site.json - saved, pages not changed" % cat)
            continue
        folder = catalog_dir(cat)
        cmd = ["build_site.py"] if os.path.isfile(os.path.join(folder, "build_site.py")) else \
            [os.path.join(REPO, "core", "catalog.py"), "."]  # config-driven catalog (site.json "engine": "core")
        r = subprocess.run([sys.executable] + cmd, cwd=folder, capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit("%s: build failed\n%s%s" % (cat, r.stdout, r.stderr))
        notes.append("%s: rebuilt" % cat)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("action", nargs="?", default=os.environ.get("ACTION", ""), choices=["add", "remove", "expire"])
    ap.add_argument("--catalog", default=os.environ.get("CATALOG", ""))
    ap.add_argument("--item", default=os.environ.get("ITEM", ""))
    ap.add_argument("--plan", default=os.environ.get("PLAN", "") or "top")
    ap.add_argument("--days", default=os.environ.get("DAYS", "") or "30")
    ap.add_argument("--source", default=os.environ.get("SOURCE", "") or "manual")
    ap.add_argument("--today", default=os.environ.get("TODAY", "") or datetime.date.today().isoformat())
    a = ap.parse_args(argv)
    today = datetime.date.fromisoformat(a.today)
    data = load()
    touched, notes = set(), []
    # Expire first, for every action: moving "as_of" without dropping expired rows would silently change
    # pages of catalogs we do not rebuild (and break their "build = committed pages" CI check).
    rows = [r for r in data["placements"] if r["until"] >= today.isoformat()]
    for r in data["placements"]:
        if r not in rows:
            touched.add(r["catalog"])
            notes.append("%s/%s: %s expired on %s" % (r["catalog"], r["id"], r["plan"], r["until"]))
    data["placements"] = rows

    if a.action in ("add", "remove"):
        catalog_cfg(a.catalog)
        if not ID.match(a.item or "") or not item_exists(a.catalog, a.item):
            raise SystemExit("%s has no item with id '%s'" % (a.catalog, a.item))
        current = [r for r in rows if r["catalog"] == a.catalog and r["id"] == a.item]
        if a.action == "remove":
            if not current:
                notes.append("%s/%s: no placement to remove" % (a.catalog, a.item))
            data["placements"] = [r for r in rows if r not in current]
            if current:
                touched.add(a.catalog)
                notes.append("%s/%s: placement removed" % (a.catalog, a.item))
        else:
            if a.plan not in PAID_PLANS:
                raise SystemExit("plan must be one of %s" % (PAID_PLANS,))
            days = int(a.days)
            if not 1 <= days <= MAX_DAYS:
                raise SystemExit("days must be 1..%d" % MAX_DAYS)
            start = today
            if current and current[0]["until"] >= today.isoformat():
                start = datetime.date.fromisoformat(current[0]["until"])  # paying again extends, never shortens
            row = {"catalog": a.catalog, "id": a.item, "plan": a.plan,
                   "until": (start + datetime.timedelta(days=days)).isoformat(), "source": a.source[:120]}
            data["placements"] = [r for r in rows if r not in current] + [row]
            touched.add(a.catalog)
            notes.append("%s/%s: %s until %s (%s)" % (a.catalog, a.item, a.plan, row["until"], row["source"]))
    if touched and data.get("as_of", "") < today.isoformat():
        data["as_of"] = today.isoformat()  # nothing changed -> file left alone (no daily commit)

    data["placements"].sort(key=lambda r: (r["catalog"], r["id"]))
    before = json.dumps(load(), sort_keys=True)
    changed = json.dumps(data, sort_keys=True) != before
    if changed:
        save(data)
    if touched:
        rebuild(touched, notes)
    summary = "; ".join(notes) or "no changes"
    print(summary)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write("changed=%s\nsummary=%s\n" % ("true" if changed else "false", summary.replace("\n", " ")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
