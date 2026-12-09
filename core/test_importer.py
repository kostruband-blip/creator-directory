#!/usr/bin/env python3
"""Offline tests of the CSV importer (core/importer.py): python3 core/test_importer.py"""
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(REPO)
from core import importer  # noqa: E402

EXAMPLE = os.path.join(REPO, "core", "example")
HEAD = ["name", "url", "type", "subjects", "pricing", "certificate", "price_en", "price_ru", "price_uk",
        "desc_en", "desc_ru", "desc_uk"]
BRILLIANT = ["Brilliant", "https://brilliant.org/", "Курсы", "Math; Наука", "Безкоштовно + платні опції", "ні",
             "Free trial, then paid", "Пробный период, затем платно", "Пробний період, потім платно",
             "Interactive problem solving courses in math, science and computer science with short visual lessons.",
             "Интерактивные курсы с задачами по математике, естественным наукам и информатике с короткими уроками.",
             "Інтерактивні курси із задачами з математики, природничих наук та інформатики з короткими уроками."]


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def folder(tmp, name):
    d = os.path.join(tmp, name)
    shutil.copytree(EXAMPLE, d)
    return d


def table(tmp, rows, header=HEAD, delim=",", name="in.csv"):
    path = os.path.join(tmp, name)
    with open(path, "w", encoding="utf-8", newline="") as f:
        csv.writer(f, delimiter=delim).writerows([header] + rows)
    return path


def items(d):
    with open(os.path.join(d, "items.json"), encoding="utf-8") as f:
        return json.load(f)


def raw(d):
    with open(os.path.join(d, "items.json"), "rb") as f:
        return f.read()


def run(d, src, **kw):
    return importer.import_items(d, src, today="2026-12-10", **kw)


def main():
    tmp = tempfile.mkdtemp()
    try:
        # template: right columns, one example row; importing it back changes nothing
        d = folder(tmp, "tpl")
        text = importer.template(d)
        header = next(csv.reader(io.StringIO(text)))
        check(header == importer.columns(json.load(open(os.path.join(d, "site.json")))), "template columns")
        check("khan-academy" in text and ",Courses,Math; Science; Coding,Free,no," in text, "template uses English labels: " + text)
        before = raw(d)
        rep = run(d, table(tmp, list(csv.reader(io.StringIO(text)))[1:], header=header))
        check(rep["skipped"] and not rep["errors"] and raw(d) == before, "template row is already in the catalog: %s" % rep)

        # dry run: report only
        d = folder(tmp, "dry")
        before = raw(d)
        rep = run(d, table(tmp, [BRILLIANT]), dry_run=True)
        check(rep["added"] == ["row 2: brilliant"] and not rep["errors"] and not rep["written"] and raw(d) == before, "dry run %s" % rep)

        # real import: labels in any language, tags separators, flags; new item at the end, others untouched
        d = folder(tmp, "add")
        old = items(d)["items"]
        rep = run(d, table(tmp, [BRILLIANT]))
        check(rep["written"] and not rep["errors"], "import %s" % rep)
        data = items(d)
        new = data["items"][-1]
        check(data["updated"] == "2026-12-10" and data["items"][:-1] == old, "existing items unchanged, date updated")
        check(new["id"] == "brilliant" and new["type"] == "courses" and new["subjects"] == ["math", "science"]
              and new["pricing"] == "freemium" and new["certificate"] is False, "parsed values: %s" % new)
        check(list(new)[:5] == ["id", "name", "url", "desc_en", "desc_ru"], "key order of a new item")
        r = subprocess.run([sys.executable, os.path.join(REPO, "core", "catalog.py"), d], capture_output=True, text=True)
        check(r.returncode == 0 and os.path.isfile(os.path.join(d, "t", "brilliant", "index.html")), "builds after import")

        # existing items: found by link written differently; skipped without --update; --update changes non-empty cells only
        d = folder(tmp, "upd")
        rows = [["", "https://WWW.Coursera.org", "", "", "", "no", "Free to audit", "", "", "", "", ""]]
        rep = run(d, table(tmp, rows))
        check(rep["skipped"] == ["row 2: coursera is already in the catalog"] and not rep["written"], "skip %s" % rep)
        rep = run(d, table(tmp, rows), update=True)
        c = [x for x in items(d)["items"] if x["id"] == "coursera"][0]
        check(rep["updated"] == ["row 2: coursera (certificate, price_en)"], "update report %s" % rep)
        check(c["certificate"] is False and c["price_en"] == "Free to audit" and c["url"] == "https://www.coursera.org/"
              and c["price_ru"].startswith("Слушать"), "only non-empty cells, stored link kept: %s" % c)
        rep = run(d, table(tmp, rows), update=True)
        check(rep["unchanged"] and not rep["written"], "re-import is a no-op")

        # ids are never changed
        d = folder(tmp, "ids")
        rep = run(d, table(tmp, [["new-id", "https://www.coursera.org/"]], header=["id", "url"]), update=True)
        check(any("ids are never changed" in e for e in rep["errors"]) and not rep["written"], "id change refused %s" % rep)

        # auto id collision and same-site warning
        d = folder(tmp, "ids2")
        row = list(BRILLIANT)
        row[0], row[1] = "edX", "https://www.edx.org/school/mitx"
        rep = run(d, table(tmp, [row]))
        check(rep["added"] == ["row 2: edx-2"] and any("same site as edx" in w for w in rep["warnings"]), "id + warning %s" % rep)

        # errors: nothing is written
        cases = [
            ([BRILLIANT, BRILLIANT], HEAD, "the same link as row 2"),
            ([BRILLIANT[:2] + ["Book"] + BRILLIANT[3:]], HEAD, "unknown value 'Book'"),
            ([BRILLIANT[:3] + ["Math; Cooking"] + BRILLIANT[4:]], HEAD, "unknown values ['Cooking']"),
            ([BRILLIANT[:5] + ["maybe"] + BRILLIANT[6:]], HEAD, "'maybe' is not yes/no"),
            ([BRILLIANT + ["x"]], HEAD + ["colour"], "unknown columns ['colour']"),
            ([BRILLIANT[:10] + ["", ""]], HEAD, "after import"),
            ([["", "https://x.example/"]], ["name", "url"], "after import"),
            ([["No link"]], ["name"], "needs a 'url' column"),
            ([["Bad", "https://bad.example/"]], ["id", "url"], "id 'Bad'"),
        ]
        for i, (rows, hdr, want) in enumerate(cases):
            d = folder(tmp, "err%d" % i)
            before = raw(d)
            rep = run(d, table(tmp, rows, header=hdr))
            check(any(want in e for e in rep["errors"]) and not rep["written"] and raw(d) == before,
                  "error '%s' expected, got %s" % (want, rep["errors"]))
        # a comma inside an unquoted text shifts the columns
        d = folder(tmp, "comma")
        path = os.path.join(tmp, "comma.csv")
        with open(path, "w", encoding="utf-8") as f:
            f.write("name,url,desc_en\nX,https://x.example/,Courses in math, science and art\n")
        rep = run(d, path)
        check(any("more cells than the header" in e for e in rep["errors"]), "unquoted comma %s" % rep["errors"])

        # TSV and semicolon files (Excel in RU/UK locales)
        for delim, name in (("\t", "in.tsv"), (";", "in-semi.csv")):
            d = folder(tmp, "delim" + name)
            rep = run(d, table(tmp, [BRILLIANT], delim=delim, name=name))
            check(rep["written"] and rep["added"] == ["row 2: brilliant"], "%r file %s" % (delim, rep))

        # only config-driven catalogs
        try:
            importer.import_items(os.path.join(REPO, "kids-directory"), table(tmp, [BRILLIANT]))
            check(False, "old catalogs are refused")
        except SystemExit:
            pass
        # CLI exit codes
        d = folder(tmp, "cli")
        r = subprocess.run([sys.executable, os.path.join(REPO, "core", "importer.py"), d, table(tmp, [BRILLIANT]), "--dry-run"],
                           capture_output=True, text=True)
        check(r.returncode == 0 and "Dry run: nothing was written." in r.stdout, r.stdout + r.stderr)
        r = subprocess.run([sys.executable, os.path.join(REPO, "core", "importer.py"), d,
                            table(tmp, [BRILLIANT, BRILLIANT])], capture_output=True, text=True)
        check(r.returncode == 1 and "Nothing was written" in r.stdout, r.stdout + r.stderr)
    finally:
        shutil.rmtree(tmp)
    print("OK: importer - template, dry run, add, update, ids kept, duplicates, errors write nothing, CSV/TSV/;")


if __name__ == "__main__":
    main()
