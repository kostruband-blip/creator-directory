#!/usr/bin/env python3
"""Validate wedding-directory/vendors.json (stdlib only). Exit code 1 on errors."""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.dirname(ROOT))  # repo root, for core/
from core.monetize import MONEY_FIELDS, check_item  # noqa: E402
CATS = {"magnets", "shows", "guestbook", "booths", "live_art", "decor"}
CURRENCIES = {"USD", "GBP", "EUR", "AUD", "AED", "UAH", "PLN", "CZK", "MDL", "KZT", "GEL", "ILS"}
UNITS = {"", "hour", "day", "item"}
REQUIRED = ["id", "name", "cat", "country", "city", "url", "price", "price_level",
            "desc_en", "desc_ru", "desc_uk", "featured", "plan", "added_at"]
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CYR = re.compile("[\u0400-\u04ff]")


def validate(path=None):
    path = path or os.path.join(ROOT, "vendors.json")
    errors = []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:  # noqa: BLE001
        return ["cannot read %s: %s" % (path, e)]
    i18n = json.load(open(os.path.join(ROOT, "i18n.json"), encoding="utf-8"))
    countries = set(i18n["en"]["country"])
    if not DATE.match(str(data.get("updated", ""))):
        errors.append("'updated' must be YYYY-MM-DD")
    seen_id, seen_url = set(), set()
    for i, v in enumerate(data.get("vendors", [])):
        where = "vendor #%d (%s)" % (i + 1, v.get("id", "?"))
        for k in REQUIRED:
            if k not in v:
                errors.append("%s: missing '%s'" % (where, k))
        extra = set(v) - set(REQUIRED) - MONEY_FIELDS
        if extra:
            errors.append("%s: unknown fields %s" % (where, sorted(extra)))
        errors += check_item(v, where)
        if any(k not in v for k in REQUIRED):
            continue
        if not re.match(r"^[a-z0-9]+(-[a-z0-9]+)*$", v["id"]):
            errors.append("%s: id must be lowercase-with-dashes" % where)
        if v["id"] in seen_id:
            errors.append("%s: duplicate id" % where)
        seen_id.add(v["id"])
        if v["url"] and v["url"] in seen_url:  # "url": "" = no link yet: the card offers "Request on Telegram" (core/monetize.py)
            errors.append("%s: duplicate url" % where)
        seen_url.add(v["url"])
        if v["cat"] not in CATS:
            errors.append("%s: unknown cat '%s'" % (where, v["cat"]))
        if v["city"]:
            for lg in ("ru", "uk"):
                if v["city"] not in i18n[lg].get("places", {}):
                    errors.append("%s: city '%s' has no %s translation in i18n.json places" % (where, v["city"], lg))
        if v["country"] not in countries:
            errors.append("%s: country '%s' has no translation in i18n.json" % (where, v["country"]))
        if v["url"] and not str(v["url"]).startswith("https://"):
            errors.append("%s: url must start with https://" % where)
        p = v["price"]
        if p is not None:
            if not isinstance(p, dict) or set(p) != {"amount", "currency", "unit"}:
                errors.append("%s: price must be null or {amount, currency, unit}" % where)
            elif not isinstance(p["amount"], (int, float)) or p["amount"] <= 0 or p["currency"] not in CURRENCIES or p["unit"] not in UNITS:
                errors.append("%s: bad price %r" % (where, p))
        if v["price_level"] not in (0, 1, 2, 3):
            errors.append("%s: price_level must be 0-3" % where)
        if (p is None) != (v["price_level"] == 0):
            errors.append("%s: price_level 0 means 'on request' and needs price null (and vice versa)" % where)
        for k in ("desc_en", "desc_ru", "desc_uk"):
            if not 20 <= len(v[k]) <= 460:
                errors.append("%s: %s must be 20-460 characters" % (where, k))
        if CYR.search(v["desc_en"] + v["name"] + v["city"]):
            errors.append("%s: EN fields (name, city, desc_en) must not contain Cyrillic" % where)
        if re.search("[\u044b\u044d\u044a\u0451\u042b\u042d\u042a\u0401]", v["desc_uk"]):
            errors.append("%s: desc_uk contains Russian-only letters" % where)
        if not CYR.search(v["desc_ru"]) or not CYR.search(v["desc_uk"]):
            errors.append("%s: desc_ru / desc_uk must be translated" % where)
        if not isinstance(v["featured"], bool):
            errors.append("%s: featured must be true/false" % where)
        if v["plan"] not in ("free", "fast", "top"):
            errors.append("%s: plan must be free / fast / top" % where)
        if not DATE.match(str(v["added_at"])):
            errors.append("%s: added_at must be YYYY-MM-DD" % where)
    return errors


if __name__ == "__main__":
    errs = validate(sys.argv[1] if len(sys.argv) > 1 else None)
    if errs:
        print("%d problem(s):" % len(errs))
        for e in errs:
            print("  - " + e)
        sys.exit(1)
    n = len(json.load(open(os.path.join(ROOT, "vendors.json"), encoding="utf-8"))["vendors"])
    print("vendors.json OK: %d vendors" % n)
