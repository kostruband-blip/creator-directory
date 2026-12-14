#!/usr/bin/env python3
"""Validate kids-directory/tales.json + collections.json and classes.json (online classes, ex-KiddoLearn). Stdlib only.
Exit code 1 on errors."""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.dirname(ROOT))  # repo root, for core/
from core.monetize import MONEY_FIELDS, check_item  # noqa: E402
TYPES = {"app", "audio", "website", "youtube", "telegram", "podcast"}
AGES = ["0-3", "3-5", "5-7", "7-10"]
LANGS = {"en", "ru", "uk", "multi"}
PLATFORMS = {"web", "ios", "android", "podcast", "youtube", "telegram", "device"}
PRICING = {"free", "freemium", "paid"}
REQUIRED = ["id", "name", "name_en", "type", "ages", "langs", "platforms", "pricing", "price_en", "price_ru", "price_uk",
            "ads", "offline", "url", "desc_en", "desc_ru", "desc_uk", "featured", "plan", "added_at"]
RULE_KEYS = {"lang", "types", "pricing", "age", "ads", "offline", "songs"}
# own: our own product (at most build_site.OWN_TOP of them lead a list); section "games": a learning game, listed on
# games/ and not among the fairy tales; songs: the resource has children's songs ("kids") and / or lullabies
# ("lullabies") - shown as a "Songs" tag on the card and used by the song collections (rule {"songs": kind or "any"})
OPTIONAL = {"own", "section", "songs"}
SECTIONS = {"games"}
SONG_KINDS = ["lullabies", "kids"]
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CYR = re.compile("[\u0400-\u04ff]")
RU_ONLY = re.compile("[\u044b\u044d\u044a\u0451\u042b\u042d\u042a\u0401]")
UK_ONLY = re.compile("[\u0456\u0457\u0454\u0491\u0406\u0407\u0404\u0490]")


def matches(t, rule):
    """Shared by the generator: does tale t belong to a collection rule?"""
    if "lang" in rule and rule["lang"] not in t["langs"]:
        return False
    if "types" in rule and t["type"] not in rule["types"]:
        return False
    if "pricing" in rule and t["pricing"] not in rule["pricing"]:
        return False
    if "age" in rule and rule["age"] not in t["ages"]:
        return False
    if "ads" in rule and t["ads"] is not rule["ads"]:
        return False
    if "offline" in rule and t["offline"] is not rule["offline"]:
        return False
    if "songs" in rule:
        kinds = t.get("songs") or []
        if not kinds or (rule["songs"] != "any" and rule["songs"] not in kinds):
            return False
    return True


# online classes (classes.json: moved here from KiddoLearn Online in December 2026)
SUBJECTS = ["coding", "math", "english", "chess", "art"]
LEARN_LANGS = ["ukrainian", "english-lang", "bilingual"]
CLASS_REQUIRED = ["id", "name", "url", "desc_en", "desc_ru", "desc_uk", "subject", "learning_lang", "added_at"]
CLASS_OPTIONAL = {"featured", "plan"}
CLASS_RULE_KEYS = {"subject", "learning_lang"}
BLOCKED_HOSTS = re.compile(r"^https://[^/]*\.(ru|by|su|xn--p1ai)(/|$)")
# Brands the owner excluded (2026-12-12, "сомнительные пункты убрать"): Ukrainian, but with past ties to Russia
# (worked mostly on the Russian market until 2022, Russia-linked investors). Matched on the name and the link with
# spaces / dashes / dots removed, so "All Right", "all-right", allright.com and "Олрайт" are all caught.
EXCLUDED_BRANDS = ("allright", "олрайт", "englishdom", "инглишдом")


def excluded(*texts):
    """The excluded brand found in a name / link, or ""."""
    flat = re.sub(r"[\W_]+", "", " ".join(str(t or "") for t in texts).lower())
    return next((b for b in EXCLUDED_BRANDS if b in flat), "")


def class_matches(x, rule):
    return all(x.get(k) == v for k, v in rule.items())


def validate_classes(path=None):
    path = path or os.path.join(ROOT, "classes.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:  # noqa: BLE001
        return ["cannot read %s: %s" % (os.path.basename(path), e)]
    errors = []
    if not DATE.match(str(data.get("updated", ""))):
        errors.append("classes.json: 'updated' must be YYYY-MM-DD")
    items = data.get("classes", [])
    seen_id, seen_url = set(), set()
    for i, v in enumerate(items):
        where = "class #%d (%s)" % (i + 1, v.get("id", "?"))
        missing = [k for k in CLASS_REQUIRED if k not in v]
        errors += ["%s: missing '%s'" % (where, k) for k in missing]
        extra = set(v) - set(CLASS_REQUIRED) - CLASS_OPTIONAL - MONEY_FIELDS
        if extra:
            errors.append("%s: unknown fields %s" % (where, sorted(extra)))
        errors += check_item(v, where)
        if missing:
            continue
        if not re.match(r"^[a-z0-9]+(-[a-z0-9]+)*$", v["id"]):
            errors.append("%s: id must be lowercase-with-dashes" % where)
        if v["id"] in seen_id:
            errors.append("%s: duplicate id" % where)
        seen_id.add(v["id"])
        if v["url"] and v["url"] in seen_url:
            errors.append("%s: duplicate url" % where)
        seen_url.add(v["url"])
        if v["url"] and not str(v["url"]).startswith("https://"):
            errors.append("%s: url must start with https://" % where)
        if BLOCKED_HOSTS.match(str(v["url"])):
            errors.append("%s: .ru / .by / .su sites are never listed" % where)
        if excluded(v.get("name"), v.get("url")):
            errors.append("%s: %s is excluded by the owner (past ties to Russia)" % (where, excluded(v.get("name"), v.get("url"))))
        if v["subject"] not in SUBJECTS:
            errors.append("%s: subject must be one of %s" % (where, SUBJECTS))
        if v["learning_lang"] not in LEARN_LANGS:
            errors.append("%s: learning_lang must be one of %s" % (where, LEARN_LANGS))
        if not str(v["name"]).strip():
            errors.append("%s: name is required" % where)
        for k in ("desc_en", "desc_ru", "desc_uk"):
            if not 20 <= len(v[k]) <= 460:
                errors.append("%s: %s must be 20-460 characters" % (where, k))
        if CYR.search(v["desc_en"] + v["name"]):
            errors.append("%s: name / desc_en must not contain Cyrillic" % where)
        if RU_ONLY.search(v["desc_uk"]) or UK_ONLY.search(v["desc_ru"]):
            errors.append("%s: desc_uk / desc_ru are mixed up" % where)
        if not CYR.search(v["desc_ru"]) or not CYR.search(v["desc_uk"]):
            errors.append("%s: desc_ru / desc_uk must be translated" % where)
        if "featured" in v and not isinstance(v["featured"], bool):
            errors.append("%s: featured must be true/false" % where)
        if v.get("plan", "free") not in ("free", "fast", "top"):
            errors.append("%s: plan must be free / fast / top" % where)
        if not DATE.match(str(v["added_at"])):
            errors.append("%s: added_at must be YYYY-MM-DD" % where)
    seen_c = set()
    for c in data.get("collections", []):
        where = "class collection %s" % c.get("id", "?")
        keys = ["id", "icon", "rule"] + ["%s_%s" % (f, l) for f in ("name", "intro") for l in ("en", "ru", "uk")]
        missing = [k for k in keys if k not in c]
        errors += ["%s: missing '%s'" % (where, k) for k in missing]
        if missing:
            continue
        if c["id"] in seen_c:
            errors.append("%s: duplicate id" % where)
        seen_c.add(c["id"])
        if not c["rule"] or set(c["rule"]) - CLASS_RULE_KEYS:
            errors.append("%s: rule keys must be from %s" % (where, sorted(CLASS_RULE_KEYS)))
            continue
        n = sum(1 for x in items if class_matches(x, c["rule"]))
        if n < 3:
            errors.append("%s: only %d matching classes (need 3+)" % (where, n))
    return errors


def _list(where, v, key, allowed, errors):
    val = v[key]
    if not isinstance(val, list) or not val:
        errors.append("%s: %s must be a non-empty list" % (where, key))
        return
    bad = [x for x in val if x not in allowed]
    if bad:
        errors.append("%s: unknown %s %s" % (where, key, bad))
    if len(set(val)) != len(val):
        errors.append("%s: duplicate values in %s" % (where, key))


def validate(path=None):
    path = path or os.path.join(ROOT, "tales.json")
    errors = []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        with open(os.path.join(ROOT, "collections.json"), encoding="utf-8") as f:
            colls = json.load(f)["collections"]
    except Exception as e:  # noqa: BLE001
        return ["cannot read data: %s" % e]
    if not DATE.match(str(data.get("updated", ""))):
        errors.append("'updated' must be YYYY-MM-DD")
    tales = data.get("tales", [])
    seen_id, seen_url = set(), set()
    for i, v in enumerate(tales):
        where = "tale #%d (%s)" % (i + 1, v.get("id", "?"))
        missing = [k for k in REQUIRED if k not in v]
        for k in missing:
            errors.append("%s: missing '%s'" % (where, k))
        extra = set(v) - set(REQUIRED) - MONEY_FIELDS - OPTIONAL
        if extra:
            errors.append("%s: unknown fields %s" % (where, sorted(extra)))
        if "own" in v and not isinstance(v["own"], bool):
            errors.append("%s: own must be true/false" % where)
        if "section" in v and v["section"] not in SECTIONS:
            errors.append("%s: section must be one of %s" % (where, sorted(SECTIONS)))
        if "songs" in v and (not isinstance(v["songs"], list) or not v["songs"] or len(set(v["songs"])) != len(v["songs"])
                             or set(v["songs"]) - set(SONG_KINDS)):
            errors.append("%s: songs must be a non-empty list from %s" % (where, SONG_KINDS))
        errors += check_item(v, where)
        if missing:
            continue
        if not re.match(r"^[a-z0-9]+(-[a-z0-9]+)*$", v["id"]):
            errors.append("%s: id must be lowercase-with-dashes" % where)
        if v["id"] in seen_id:
            errors.append("%s: duplicate id" % where)
        seen_id.add(v["id"])
        if v["url"] and v["url"] in seen_url:  # "url": "" = no link yet: the card offers "Request on Telegram" (core/monetize.py)
            errors.append("%s: duplicate url" % where)
        seen_url.add(v["url"])
        if v["url"] and not str(v["url"]).startswith("https://"):
            errors.append("%s: url must start with https://" % where)
        if BLOCKED_HOSTS.match(str(v["url"])):
            errors.append("%s: .ru / .by / .su sites are never listed" % where)
        if excluded(v.get("name"), v.get("name_en"), v.get("url")):
            errors.append("%s: %s is excluded by the owner (past ties to Russia)" % (
                where, excluded(v.get("name"), v.get("name_en"), v.get("url"))))
        if v["type"] not in TYPES:
            errors.append("%s: unknown type '%s'" % (where, v["type"]))
        _list(where, v, "ages", set(AGES), errors)
        _list(where, v, "langs", LANGS, errors)
        _list(where, v, "platforms", PLATFORMS, errors)
        if v["pricing"] not in PRICING:
            errors.append("%s: pricing must be free / freemium / paid" % where)
        if v["ads"] not in (True, False, None):
            errors.append("%s: ads must be true, false or null (unknown)" % where)
        if not isinstance(v["offline"], bool):
            errors.append("%s: offline must be true/false" % where)
        if not v["name"].strip() or not v["name_en"].strip():
            errors.append("%s: name and name_en are required" % where)
        for k in ("desc_en", "desc_ru", "desc_uk"):
            if not 20 <= len(v[k]) <= 460:
                errors.append("%s: %s must be 20-460 characters" % (where, k))
        for k in ("price_en", "price_ru", "price_uk"):
            if not 2 <= len(v[k]) <= 60:
                errors.append("%s: %s must be 2-60 characters" % (where, k))
        if CYR.search(v["desc_en"] + v["name_en"] + v["price_en"]):
            errors.append("%s: EN fields (name_en, desc_en, price_en) must not contain Cyrillic" % where)
        if RU_ONLY.search(v["desc_uk"] + v["price_uk"]):
            errors.append("%s: desc_uk / price_uk contain Russian-only letters" % where)
        if UK_ONLY.search(v["desc_ru"] + v["price_ru"]):
            errors.append("%s: desc_ru / price_ru contain Ukrainian-only letters" % where)
        if not CYR.search(v["desc_ru"]) or not CYR.search(v["desc_uk"]):
            errors.append("%s: desc_ru / desc_uk must be translated" % where)
        if not isinstance(v["featured"], bool):
            errors.append("%s: featured must be true/false" % where)
        if v["plan"] not in ("free", "fast", "top"):
            errors.append("%s: plan must be free / fast / top" % where)
        if not DATE.match(str(v["added_at"])):
            errors.append("%s: added_at must be YYYY-MM-DD" % where)
    if errors:
        return errors
    classes = os.path.join(os.path.dirname(path), "classes.json")
    if os.path.isfile(classes):
        errors += validate_classes(classes)
        try:
            with open(classes, encoding="utf-8") as f:
                cc = {c.get("id") for c in json.load(f).get("collections", [])}
        except ValueError:
            cc = set()
        clash = cc & {c.get("id") for c in colls}
        if clash:
            errors.append("collections.json and classes.json share collection ids %s (both live under /best/)" % sorted(clash))
    seen_c = set()
    for c in colls:
        where = "collection %s" % c.get("id", "?")
        for k in ["id", "icon", "rule"] + ["%s_%s" % (f, l) for f in ("name", "intro") for l in ("en", "ru", "uk")]:
            if k not in c:
                errors.append("%s: missing '%s'" % (where, k))
        if any(k not in c for k in ("id", "rule", "name_en", "intro_en")):
            continue
        if c["id"] in seen_c:
            errors.append("%s: duplicate id" % where)
        seen_c.add(c["id"])
        if not re.match(r"^[a-z0-9]+(-[a-z0-9]+)*$", c["id"]):
            errors.append("%s: id must be lowercase-with-dashes" % where)
        if set(c["rule"]) - RULE_KEYS or not c["rule"]:
            errors.append("%s: rule keys must be from %s" % (where, sorted(RULE_KEYS)))
            continue
        if "songs" in c["rule"] and c["rule"]["songs"] not in SONG_KINDS + ["any"]:
            errors.append("%s: rule songs must be one of %s" % (where, SONG_KINDS + ["any"]))
            continue
        if CYR.search(c["name_en"] + c["intro_en"]):
            errors.append("%s: EN fields must not contain Cyrillic" % where)
        n = sum(1 for t in tales if matches(t, c["rule"]))
        if n < 3:
            errors.append("%s: only %d matching tales (need 3+)" % (where, n))
    return errors


if __name__ == "__main__":
    errs = validate(sys.argv[1] if len(sys.argv) > 1 else None)
    if errs:
        print("%d problem(s):" % len(errs))
        for e in errs:
            print("  - " + e)
        sys.exit(1)
    n = len(json.load(open(os.path.join(ROOT, "tales.json"), encoding="utf-8"))["tales"])
    k = len(json.load(open(os.path.join(ROOT, "classes.json"), encoding="utf-8"))["classes"])
    print("tales.json OK: %d resources; classes.json OK: %d online classes" % (n, k))
