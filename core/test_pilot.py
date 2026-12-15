#!/usr/bin/env python3
"""Pilot report (stage 13): per-card comparison and sample figures, read only."""
import os
import shutil
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys.path and os.path.abspath(sys.path[0]) == os.path.join(REPO, "core"):
    sys.path.pop(0)
sys.path.insert(0, REPO)
from core.quality import pilot as PL  # noqa: E402
from core import test_scenarios as SC  # noqa: E402
from core import test_seo as TS  # noqa: E402


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)


def test_report():
    root = TS.mini()
    try:
        SC.set_cfg(root, SC.OBSERVE)
        SC.full_chain(root)
        before = {f: open(os.path.join(root, f), encoding="utf-8").read() for f in ("tools.json",)}
        rows = [PL.row("creators", "clipper", root), PL.row("creators", "nope", root)]
        r = rows[0]
        ok(r["record"] and r["decision"] in PL.GOOD and r["may_publish"], "the approved card: %s" % r.get("decision"))
        ok(r["card_text"] and r["new_text"] and r["new_text"] != r["card_text"], "old and new text side by side")
        ok(r["claims"] >= r["supported"] > 0 and r["fact_check"] == "fact_check_passed" and r["seo_average"],
           "evidence, fact check and SEO in the row")
        ok(r["ai_requests"] == 3, "Gemini requests counted from the history: %s" % r["ai_requests"])
        ok(rows[1] == {"catalog": "creators", "id": "nope", "name": "nope", "own": False, "card_text": "",
                       "record": False}, "a card that is not in the catalog: %s" % rows[1])
        m = PL.metrics(rows)
        ok(m["cards"] == 2 and m["with_record"] == 1 and m["publish_ready"] == 1 and m["supported_share"] > 0,
           "figures: %s" % m)
        md = PL.markdown(rows, m)
        ok("| creators | Clipper" in md and "Показатели выборки" in md and "нет записи" in md, "markdown")
        out = tempfile.mkdtemp()
        try:
            code = PL.main(["--root", root, "report", "--sample", "creators:clipper", "--out",
                            os.path.join(out, "p.md"), "--json", os.path.join(out, "p.json")])
            ok(code == 0 and os.path.getsize(os.path.join(out, "p.md")) > 200, "CLI writes the report")
            ok(PL.main(["--root", root, "report", "--sample", "wrong:x"]) == 2, "unknown catalog -> 2")
        finally:
            shutil.rmtree(out)
        ok(before == {f: open(os.path.join(root, f), encoding="utf-8").read() for f in before}, "read only")
    finally:
        shutil.rmtree(root)
    print("OK pilot report: old vs new text, evidence, checks, decision, figures; read only")


if __name__ == "__main__":
    test_report()
    print("ALL OK")
