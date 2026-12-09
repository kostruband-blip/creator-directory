#!/usr/bin/env python3
"""Import items into a config-driven catalog from CSV / TSV (Google Sheets, Excel export) - step 6.

    python3 core/importer.py <folder> <file.csv | https://...csv> [--dry-run] [--update] [--today YYYY-MM-DD]
    python3 core/importer.py <folder> --template [out.csv]      empty table with the right columns + 1 example row

Rules (the same every time, so a sheet can be re-imported safely):
  * an existing item is found by id, else by its link (host without www + path, case-insensitive);
  * existing ids are never changed: they are the page addresses;
  * without --update existing items are left alone (reported as "already in the catalog");
    with --update only the non-empty cells of the row overwrite the item;
  * new items get an id from the "id" column or from the name (latin, lowercase-with-dashes, unique);
  * enum / tags cells accept the value id or its label in any language ("Courses", "Курсы", "courses");
    tags are separated by ";" or "|" or ","; flags accept yes/no/true/false/1/0/да/нет/так/ні (empty = unknown);
  * rows with the same link inside the file, and unknown columns, are errors;
  * a new item on a host that is already in the catalog is imported but reported (possible duplicate);
  * the result is checked by the catalog validator (core/catalog.py) BEFORE anything is written:
    one bad row -> nothing is written, every problem is listed.
With --dry-run nothing is written; the report shows what would happen. After a real import run
`python3 core/catalog.py <folder>` (the "Import items" workflow does it and opens a pull request).
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)  # run as a script: core/html.py must not shadow the stdlib html module
import csv  # noqa: E402
import datetime  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import unicodedata  # noqa: E402
import urllib.request  # noqa: E402
from urllib.parse import urlsplit  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.append(REPO)
from core import catalog  # noqa: E402
from core.monetize import host_of  # noqa: E402

TRUE = {"yes", "y", "true", "1", "+", "да", "так", "є", "есть"}
FALSE = {"no", "n", "false", "0", "-", "нет", "ні", "немає"}
BASE_COLUMNS = ["id", "name", "name_ru", "name_uk", "url", "desc_en", "desc_ru", "desc_uk", "featured"]
TRANSLIT = dict(zip("абвгґдеєёжзиіїйклмнопрстуфхцчшщъыьэюя",
                    ["a", "b", "v", "h", "g", "d", "e", "ie", "e", "zh", "z", "y", "i", "i", "i", "k", "l", "m", "n", "o", "p",
                     "r", "s", "t", "u", "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "iu", "ia"]))
MAX_ROWS = 2000


def link_key(url):
    """Same link = same host (without www) + path (+ query), case-insensitive, trailing slash ignored."""
    p = urlsplit(str(url).strip())
    return (host_of(url) + p.path.rstrip("/") + ("?" + p.query if p.query else "")).lower()


def slugify(name):
    s = "".join(TRANSLIT.get(ch, ch) for ch in str(name).lower())
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:60].strip("-") or "item"


def columns(cfg):
    cols = list(BASE_COLUMNS)
    for f in cfg["fields"]:
        cols += ["%s_%s" % (f["id"], l) for l in catalog.LANGS] if f["kind"] == "text" else [f["id"]]
    return cols


def read_table(source):
    """Rows (dicts) from a CSV/TSV file path or an https:// link (e.g. Google Sheets 'Publish to web' as CSV)."""
    if source.startswith("https://"):
        with urllib.request.urlopen(urllib.request.Request(source, headers={"User-Agent": "catalog-importer"}), timeout=60) as r:
            text = r.read().decode("utf-8-sig")
    elif source.startswith("http://"):
        raise SystemExit("only https:// links are accepted")
    else:
        with open(source, encoding="utf-8-sig", newline="") as f:
            text = f.read()
    sample = text[:4096]
    delim = "\t" if sample.count("\t") > sample.count(",") and sample.count("\t") > sample.count(";") else \
        ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delim)
    header = [h.strip() for h in (reader.fieldnames or [])]
    rows = []
    for raw in reader:
        extra = raw.pop(None, None)  # more cells than columns: usually a comma inside an unquoted text
        row = {(k or "").strip(): (v or "").strip() for k, v in raw.items()}
        if extra and any(str(x).strip() for x in extra):
            row["\0extra"] = "line %d has more cells than the header has columns - put texts with commas in quotes" % reader.line_num
        if any(row.values()):
            rows.append(row)
    return header, rows


def label_index(field, i18n):
    """'courses' / 'Courses' / 'Курсы' / 'Курси' -> 'courses'."""
    idx = {}
    for v in field["values"]:
        idx[v.lower()] = v
        for lang in catalog.LANGS:
            lab = ((i18n.get(lang, {}).get("fields") or {}).get(field["id"]) or {}).get("values", {}).get(v)
            if lab:
                idx[lab.strip().lower()] = v
    return idx


def parse_cell(field, cell, labels):
    """(value, error)"""
    kind = field["kind"]
    if kind == "enum":
        v = labels.get(cell.lower())
        return (v, None) if v else (None, "%s: unknown value '%s' (use one of %s)" % (field["id"], cell, field["values"]))
    if kind == "tags":
        parts = [p.strip() for p in re.split(r"[;|,]", cell) if p.strip()]
        vals, bad = [], []
        for p in parts:
            v = labels.get(p.lower())
            if v is None:
                bad.append(p)
            elif v not in vals:
                vals.append(v)
        if bad:
            return None, "%s: unknown values %s (use %s)" % (field["id"], bad, field["values"])
        return [v for v in field["values"] if v in vals], None
    if kind == "flag":
        c = cell.lower()
        if c in TRUE:
            return True, None
        if c in FALSE:
            return False, None
        return None, "%s: '%s' is not yes/no" % (field["id"], cell)
    return cell, None


def plan_import(root, header, rows, update=False):
    """Work out the new items.json without writing anything. Returns (data, report)."""
    cfg = catalog.load_json(os.path.join(root, "site.json"))
    i18n = catalog.load_json(os.path.join(root, "i18n.json"))
    it = catalog.items_cfg(cfg)
    data = catalog.load_json(os.path.join(root, it["file"]))
    items = [dict(x) for x in data["items"]]
    rep = {"added": [], "updated": [], "unchanged": [], "skipped": [], "warnings": [], "errors": []}
    allowed = columns(cfg)
    unknown = [h for h in header if h and h not in allowed]
    if unknown:
        rep["errors"].append("unknown columns %s; allowed: %s" % (unknown, ", ".join(allowed)))
    if "url" not in header:
        rep["errors"].append("the table needs a 'url' column")
    if len(rows) > MAX_ROWS:
        rep["errors"].append("more than %d rows: split the file" % MAX_ROWS)
    if rep["errors"]:
        return data, rep
    fields = {f["id"]: f for f in cfg["fields"]}
    labels = {fid: label_index(f, i18n) for fid, f in fields.items() if f["kind"] in ("enum", "tags")}
    by_id = {x["id"]: x for x in items}
    by_link = {link_key(x["url"]): x for x in items}
    hosts = {}
    for x in items:
        hosts.setdefault(host_of(x["url"]), []).append(x["id"])
    seen_links = {}
    for n, row in enumerate(rows, start=2):  # line 1 is the header
        where = "row %d" % n
        if "\0extra" in row:
            rep["errors"].append(row["\0extra"])
            continue
        url = row.get("url", "")
        if not url:
            rep["errors"].append("%s: url is empty" % where)
            continue
        key = link_key(url)
        if key in seen_links:
            rep["errors"].append("%s: the same link as row %d (%s)" % (where, seen_links[key], url))
            continue
        seen_links[key] = n
        values, errs = {}, []
        for col in header:
            cell = row.get(col, "")
            if not col or cell == "" or col == "id":
                continue
            if col == "featured":
                v, e = parse_cell({"id": "featured", "kind": "flag"}, cell, {})
            elif col in fields and fields[col]["kind"] != "text":
                v, e = parse_cell(fields[col], cell, labels.get(col, {}))
            else:
                v, e = cell, None
            if e:
                errs.append("%s: %s" % (where, e))
            else:
                values[col] = v
        if errs:
            rep["errors"] += errs
            continue
        want_id = row.get("id", "").strip()
        existing = by_id.get(want_id) if want_id else None
        if existing is None:
            existing = by_link.get(key)
        if existing is not None:
            if want_id and want_id != existing["id"]:
                rep["errors"].append("%s: link belongs to '%s', but the id column says '%s' - ids are never changed"
                                     % (where, existing["id"], want_id))
                continue
            if not update:
                rep["skipped"].append("%s: %s is already in the catalog" % (where, existing["id"]))
                continue
            if "url" in values and link_key(values["url"]) == link_key(existing["url"]):
                values.pop("url")  # same link written differently (www, case, slash): keep the stored one
            changed = sorted(k for k, v in values.items() if existing.get(k) != v)
            if "url" in changed and link_key(values["url"]) in by_link and by_link[link_key(values["url"])] is not existing:
                rep["errors"].append("%s: new link of %s belongs to %s" % (where, existing["id"], by_link[link_key(values["url"])]["id"]))
                continue
            if changed:
                existing.update({k: values[k] for k in changed})
                rep["updated"].append("%s: %s (%s)" % (where, existing["id"], ", ".join(changed)))
            else:
                rep["unchanged"].append("%s: %s" % (where, existing["id"]))
            continue
        # new item
        if want_id and not catalog.ID.match(want_id):
            rep["errors"].append("%s: id '%s' must be lowercase-with-dashes" % (where, want_id))
            continue
        iid = want_id or slugify(values.get("name", "") or host_of(url).split(".")[0])
        base, i = iid, 2
        while iid in by_id:
            if want_id:
                break
            iid, i = "%s-%d" % (base, i), i + 1
        if iid in by_id:
            rep["errors"].append("%s: id '%s' is taken by another item" % (where, iid))
            continue
        item = {"id": iid}
        item.update(values)
        items.append(item)
        by_id[iid] = item
        by_link[key] = item
        h = host_of(url)
        if hosts.get(h):
            rep["warnings"].append("%s: %s is on the same site as %s - check it is not a duplicate" % (where, iid, ", ".join(hosts[h])))
        hosts.setdefault(h, []).append(iid)
        rep["added"].append("%s: %s" % (where, iid))
    # new items get the usual key order; existing items keep theirs (small, readable diffs)
    order = ["id", "name", "name_ru", "name_uk", "url", "desc_en", "desc_ru", "desc_uk"]
    for f in cfg["fields"]:
        order += ["%s_%s" % (f["id"], l) for l in catalog.LANGS] if f["kind"] == "text" else [f["id"]]
    old = {x["id"] for x in data["items"]}
    new_items = [x if x["id"] in old else dict(sorted(x.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else len(order)))
                 for x in items]
    return dict(data, items=new_items), rep


def check_result(root, data):
    """Catalog validator on a temporary copy with the new items.json."""
    tmp = tempfile.mkdtemp()
    try:
        cfg = catalog.load_json(os.path.join(root, "site.json"))
        for f in ("site.json", "i18n.json"):
            shutil.copyfile(os.path.join(root, f), os.path.join(tmp, f))
        with open(os.path.join(tmp, catalog.items_cfg(cfg)["file"]), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return catalog.validate(tmp)
    finally:
        shutil.rmtree(tmp)


def import_items(root, source, dry_run=False, update=False, today=None):
    root = os.path.abspath(root)
    if not catalog.is_core_catalog(root):
        raise SystemExit('%s is not a config-driven catalog (site.json needs "engine": "core")' % root)
    header, rows = read_table(source)
    data, rep = plan_import(root, header, rows, update)
    changed = bool(rep["added"] or rep["updated"])
    if changed and not rep["errors"]:
        data["updated"] = today or datetime.date.today().isoformat()
        rep["errors"] = ["after import: " + e for e in check_result(root, data)]
    rep["written"] = False
    if changed and not rep["errors"] and not dry_run:
        path = os.path.join(root, catalog.items_cfg(catalog.load_json(os.path.join(root, "site.json")))["file"])
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        rep["written"] = True
    return rep


def report_text(rep, dry_run):
    lines = []
    for key, title in (("added", "Added"), ("updated", "Updated"), ("unchanged", "No changes"),
                       ("skipped", "Already in the catalog (use --update to change them)"),
                       ("warnings", "Check"), ("errors", "Errors")):
        if rep[key]:
            lines.append("%s: %d" % (title, len(rep[key])))
            lines += ["  - " + x for x in rep[key]]
    if rep["errors"]:
        lines.append("Nothing was written: fix the errors and run again.")
    elif dry_run:
        lines.append("Dry run: nothing was written.")
    elif rep["written"]:
        lines.append("items.json updated. Next: python3 core/catalog.py <folder>")
    else:
        lines.append("Nothing to change.")
    return "\n".join(lines)


def template(root, out=None):
    """CSV with the catalog's columns and one example row taken from the first item."""
    cfg = catalog.load_json(os.path.join(root, "site.json"))
    i18n = catalog.load_json(os.path.join(root, "i18n.json"))
    data = catalog.load_json(os.path.join(root, catalog.items_cfg(cfg)["file"]))
    cols = columns(cfg)
    x = data["items"][0]
    row = {}
    for c in cols:
        v = x.get(c, "")
        f = next((f for f in cfg["fields"] if f["id"] == c), None)
        if f and f["kind"] in ("enum", "tags"):
            labs = (i18n["en"].get("fields") or {}).get(c, {}).get("values", {})
            v = "; ".join(labs.get(y, y) for y in (v if isinstance(v, list) else [v] if v else []))
        elif isinstance(v, bool):
            v = "yes" if v else "no"
        elif v is None:
            v = ""
        row[c] = v
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    w.writeheader()
    w.writerow(row)
    if out:
        with open(out, "w", encoding="utf-8", newline="") as f:
            f.write(buf.getvalue())
    return buf.getvalue()


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    opts = {a.split("=")[0]: a for a in argv if a.startswith("--")}
    today = None
    if "--today" in argv:
        today = argv[argv.index("--today") + 1]
        args.remove(today)
    if "--template" in opts and args:
        sys.stdout.write(template(os.path.abspath(args[0]), args[1] if len(args) > 1 else None))
        return 0
    if len(args) != 2:
        print(__doc__)
        return 2
    dry = "--dry-run" in opts
    rep = import_items(args[0], args[1], dry_run=dry, update="--update" in opts, today=today)
    text = report_text(rep, dry)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## Import into %s\n\n```\n%s\n```\n" % (os.path.basename(os.path.abspath(args[0])), text))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write("written=%s\nadded=%d\nupdated=%d\n" % ("true" if rep["written"] else "false", len(rep["added"]), len(rep["updated"])))
    return 1 if rep["errors"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
