#!/usr/bin/env python3
"""Validate contentfactory-hub data files (stdlib only). Exit code 1 on errors.

Checks tools.json, stacks.json, collections.json and i18n.json:
required fields, allowed values, unique ids, https links, language of descriptions
and that every stack / collection points at real tools.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.dirname(ROOT))  # repo root, for core/
from core.monetize import MONEY_FIELDS, check_item  # noqa: E402
STAGES = ["ideas", "script", "voice", "visuals", "editing", "publish", "money"]
PRICES = ["free", "oss", "freemium", "trial", "paid", "commission"]
REQUIRED = ["id", "name", "url", "stage", "price", "api", "oss", "desc_en", "desc_ru", "desc_uk"]
OPTIONAL = {"own", "featured", "price_en", "price_ru", "price_uk", "tg"}
RULE_KEYS = {"stages", "prices", "api", "oss"}
LANGS = ["en", "ru", "uk"]
ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CYR = re.compile("[\u0400-\u04ff]")
RU_ONLY = re.compile("[\u044b\u044d\u044a\u0451\u042b\u042d\u042a\u0401]")
UK_ONLY = re.compile("[\u0456\u0457\u0454\u0491\u0406\u0407\u0404\u0490]")


def matches(t, rule):
    """Shared by the generator: does tool t belong to a collection rule?"""
    if "stages" in rule and t["stage"] not in rule["stages"]:
        return False
    if "prices" in rule and t["price"] not in rule["prices"]:
        return False
    if "api" in rule and bool(t["api"]) != rule["api"]:
        return False
    if "oss" in rule and bool(t["oss"]) != rule["oss"]:
        return False
    return True


def load(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return json.load(f)


def check_text(errors, where, key, value, lang, min_len=40, max_len=320):
    if not isinstance(value, str) or not value.strip():
        errors.append("%s: %s is empty" % (where, key))
        return
    if not (min_len <= len(value) <= max_len):
        errors.append("%s: %s length %d (expected %d-%d)" % (where, key, len(value), min_len, max_len))
    if lang == "en" and CYR.search(value):
        errors.append("%s: %s contains Cyrillic" % (where, key))
    if lang in ("ru", "uk") and not CYR.search(value):
        errors.append("%s: %s is not in Cyrillic" % (where, key))
    if lang == "ru" and UK_ONLY.search(value):
        errors.append("%s: %s has Ukrainian-only letters" % (where, key))
    if lang == "uk" and RU_ONLY.search(value):
        errors.append("%s: %s has Russian-only letters" % (where, key))


def validate(path=None):
    """path: another tools.json to check (the weekly replenishment checks a draft); stacks etc. stay from ROOT."""
    errors = []
    if path:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = load("tools.json")
    if not DATE.match(str(data.get("updated", ""))):
        errors.append("tools.json: 'updated' must be YYYY-MM-DD")
    tools = data.get("tools")
    if not isinstance(tools, list) or not tools:
        return errors + ["tools.json: 'tools' must be a non-empty list"]
    ids, urls = set(), {}
    for i, t in enumerate(tools):
        where = "tool #%d (%s)" % (i, t.get("id", "?"))
        for k in REQUIRED:
            if k not in t:
                errors.append("%s: missing '%s'" % (where, k))
        extra = set(t) - set(REQUIRED) - OPTIONAL - MONEY_FIELDS
        if extra:
            errors.append("%s: unknown fields %s" % (where, sorted(extra)))
        errors += check_item(t, where)
        if any(k not in t for k in REQUIRED):
            continue
        if not ID.match(t["id"]):
            errors.append("%s: bad id" % where)
        if t["id"] in ids:
            errors.append("%s: duplicate id" % where)
        ids.add(t["id"])
        if t["url"] and not t["url"].startswith("https://"):  # "url": "" = no link yet: the card offers "Request on Telegram" (core/monetize.py)
            errors.append("%s: url must start with https://" % where)
        key = t["url"].rstrip("/").lower()
        if key and key in urls and not t.get("own"):
            errors.append("%s: same url as %s" % (where, urls[key]))
        urls.setdefault(key, t["id"])
        if t["stage"] not in STAGES:
            errors.append("%s: stage must be one of %s" % (where, STAGES))
        if t["price"] not in PRICES:
            errors.append("%s: price must be one of %s" % (where, PRICES))
        for k in ("api", "oss"):
            if not isinstance(t[k], bool):
                errors.append("%s: %s must be true/false" % (where, k))
        if t["price"] == "oss" and not t["oss"]:
            errors.append("%s: price 'oss' requires oss=true" % where)
        if CYR.search(t["name"]):
            errors.append("%s: name must be Latin (it is shown on EN pages)" % where)
        for l in LANGS:
            check_text(errors, where, "desc_" + l, t["desc_" + l], l)
        has_price = [k for k in ("price_en", "price_ru", "price_uk") if k in t]
        if has_price and len(has_price) != 3:
            errors.append("%s: give price_en, price_ru and price_uk together" % where)
        for l in LANGS:
            if "price_" + l in t:
                check_text(errors, where, "price_" + l, t["price_" + l], l, 4, 140)
        for k in ("own", "featured"):
            if k in t and t[k] is not True:
                errors.append("%s: '%s' must be true or absent" % (where, k))
        if "tg" in t and not str(t["tg"]).startswith("https://t.me/"):
            errors.append("%s: tg must be a https://t.me/ link" % where)

    for s in STAGES:
        if not any(t.get("stage") == s for t in tools):
            errors.append("stage '%s' has no tools" % s)

    stacks = load("stacks.json").get("stacks", [])
    seen = set()
    for s in stacks:
        where = "stack %s" % s.get("id", "?")
        if not ID.match(s.get("id", "")) or s["id"] in seen:
            errors.append("%s: bad or duplicate id" % where)
        seen.add(s.get("id"))
        for l in LANGS:
            for k in ("name_", "budget_", "intro_"):
                if not s.get(k + l):
                    errors.append("%s: missing %s%s" % (where, k, l))
            if s.get("intro_" + l):
                check_text(errors, where, "intro_" + l, s["intro_" + l], l, 60, 400)
        steps = s.get("steps", {})
        if list(steps) != STAGES:
            errors.append("%s: steps must list all stages in pipeline order" % where)
        for stage, tids in steps.items():
            for tid in tids:
                t = next((x for x in tools if x.get("id") == tid), None)
                if t is None:
                    errors.append("%s: unknown tool '%s'" % (where, tid))
                elif t["stage"] != stage:
                    errors.append("%s: tool '%s' is in stage '%s', not '%s'" % (where, tid, t["stage"], stage))

    colls = load("collections.json").get("collections", [])
    for c in colls:
        where = "collection %s" % c.get("id", "?")
        if not ID.match(c.get("id", "")) or c["id"] in seen or c["id"] in STAGES:
            errors.append("%s: bad or duplicate id" % where)
        seen.add(c.get("id"))
        rule = c.get("rule", {})
        if not rule or set(rule) - RULE_KEYS:
            errors.append("%s: rule keys must be from %s" % (where, sorted(RULE_KEYS)))
        for l in LANGS:
            if not c.get("name_" + l):
                errors.append("%s: missing name_%s" % (where, l))
            if c.get("intro_" + l):
                check_text(errors, where, "intro_" + l, c["intro_" + l], l, 60, 400)
            else:
                errors.append("%s: missing intro_%s" % (where, l))
        if rule and not set(rule) - RULE_KEYS:
            n = sum(1 for t in tools if all(k in t for k in REQUIRED) and matches(t, rule))
            if n < 3:
                errors.append("%s: only %d tools match" % (where, n))

    i18n = load("i18n.json")
    keys = set(i18n.get("en", {}))
    for l in LANGS:
        if l not in i18n:
            errors.append("i18n.json: missing language %s" % l)
            continue
        if set(i18n[l]) != keys:
            errors.append("i18n.json: %s keys differ from en: %s" % (l, sorted(set(i18n[l]) ^ keys)))
        if set(i18n[l].get("stages", {})) != set(STAGES):
            errors.append("i18n.json: %s stages must be %s" % (l, STAGES))
        if set(i18n[l].get("prices", {})) != set(PRICES):
            errors.append("i18n.json: %s prices must be %s" % (l, PRICES))
    return errors


def main():
    errors = validate()
    if errors:
        print("Found %d problem(s):" % len(errors))
        for e in errors:
            print("  - " + e)
        sys.exit(1)
    data = load("tools.json")
    print("OK: %d tools, %d stacks, %d collections" % (
        len(data["tools"]), len(load("stacks.json")["stacks"]), len(load("collections.json")["collections"])))


if __name__ == "__main__":
    main()
