#!/usr/bin/env python3
"""Pilot report (stage 13 of docs/human-enrichment, spec 14): what the chain made of a small sample of real cards.

Read only: the cards, their Evidence Records and the human decisions. For every card (spec 14.3) the original card
text against the new one, the evidence, the Fact Checker, the SEO review, the Quality Controller and a person's
remarks; for the sample (spec 14.4) the shares and counts. Time and the stability of the runs come from GitHub
Actions and are written into the report by hand.

    python3 core/quality/pilot.py report --sample creators:opus-clip,klap tales:epic [--out pilot.md] [--json f]
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)  # never shadow the stdlib with core/ modules

import argparse  # noqa: E402
import json  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
from core.quality import evidence as E  # noqa: E402
from core.quality import review as R  # noqa: E402

GOOD = ("APPROVE", "APPROVE_WITH_WARNINGS")
AI_EVENTS = {"enrichment_saved": 2, "fact_check_saved": 1}  # Gemini requests per saved result (without repairs)


def D(x):
    return x if isinstance(x, dict) else {}


def L(x):
    return x if isinstance(x, list) else []


def card_text(card):
    for k in ("desc_en", "desc_ru", "desc_uk", "desc"):
        if isinstance(card.get(k), str) and card[k].strip():
            return card[k].strip()
    return ""


def new_text(rec):
    en = D(D(D(rec.get("enrichment")).get("languages")).get("en"))
    parts = []
    for k, v in en.items():
        for it in ([v] if isinstance(v, dict) else L(v)):
            if isinstance(it, dict) and isinstance(it.get("text"), str):
                parts.append(it["text"])
    return " ".join(parts)


def row(catalog, iid, root=REPO):
    card = next((c for c in R.cards(catalog, root) if c.get("id") == iid), None)
    rec = E.get_record(catalog, iid, root) if card else None
    out = {"catalog": catalog, "id": iid, "name": (card or {}).get("name_en") or (card or {}).get("name") or iid,
           "own": bool((card or {}).get("own")), "card_text": card_text(card or {}), "record": bool(rec)}
    if not rec:
        return out
    claims = [c for c in L(rec.get("claims")) if isinstance(c, dict)]
    enr, fc, sr = D(rec.get("enrichment")), D(D(rec.get("reviews")).get("fact_check")), D(D(rec.get("reviews")).get("seo"))
    qc = D(D(rec.get("quality")).get("controller"))
    research = D(D(rec.get("quality")).get("research"))
    decs = R.load_decisions(catalog, iid, root)
    eff = R.effective(rec, card, decs) if qc else {"decision": None, "may_publish": False}
    hist = [h for h in L(rec.get("history")) if isinstance(h, dict)]
    out.update({
        "status": rec.get("status"),
        "sources": len(L(rec.get("sources"))),
        "sources_ok": sum(1 for s in L(rec.get("sources")) if D(s).get("available")),
        "blocked_pages": len(L(research.get("blocked"))) + sum(1 for p in L(research.get("pages")) if not D(p).get("read")),
        "claims": len(claims),
        "supported": sum(1 for c in claims if c.get("status") in E.SUPPORTED),
        "verified": sum(1 for c in claims if c.get("status") == "verified"),
        "conflicts": sum(1 for c in L(rec.get("conflicts")) if not D(c).get("resolved_at")),
        "mismatches": [D(m) for m in L(research.get("mismatches"))],
        "unconfirmed": L(research.get("unconfirmed")),
        "text_version": enr.get("version"), "text_status": enr.get("status"), "writer": enr.get("model_version"),
        "new_text": new_text(rec), "text_problems": L(enr.get("problems")),
        "fact_check": fc.get("status"), "checker": fc.get("model_version"),
        "fc_summary": D(fc.get("summary")), "fc_errors": [D(c) for c in L(fc.get("critical_errors"))],
        "fc_warnings": L(fc.get("warnings")),
        "seo": sr.get("status"), "seo_average": sr.get("average"),
        "seo_errors": [D(c) for c in L(sr.get("critical_errors"))], "seo_warnings": L(sr.get("warnings")),
        "template": D(D(sr.get("scores")).get("template_similarity")).get("score"),
        "decision": qc.get("decision"), "score": D(qc.get("score")).get("total"),
        "blocking": [D(f).get("kind") for f in L(qc.get("blocking"))],
        "qc_warnings": [D(f).get("kind") for f in L(qc.get("warnings"))],
        "human": [{"decision": d.get("decision"), "reviewer": d.get("reviewer"), "comment": d.get("comment")}
                  for d in decs],
        "effective": eff.get("decision"), "may_publish": eff.get("may_publish"),
        "ai_requests": sum(AI_EVENTS.get(h.get("event"), 0) for h in hist),
        "repairs": sum(1 for h in hist if h.get("event") == "enrichment_saved" and "repair" in str(h.get("reason"))),
    })
    return out


def metrics(rows):
    have = [r for r in rows if r.get("record")]
    n = len(have) or 1
    claims = sum(r["claims"] for r in have) or 1
    texts = [r for r in have if r.get("text_version")]
    needs_human = [r for r in have if r.get("decision") == "HUMAN_REVIEW_REQUIRED"]
    return {
        "cards": len(rows), "with_record": len(have),
        "enough_sources": sum(1 for r in have if r["status"] not in ("new", "research_incomplete")),
        "enough_sources_share": round(sum(1 for r in have if r["status"] not in ("new", "research_incomplete")) / n, 2),
        "claims": sum(r["claims"] for r in have), "supported": sum(r["supported"] for r in have),
        "supported_share": round(sum(r["supported"] for r in have) / claims, 2),
        "verified_share": round(sum(r["verified"] for r in have) / claims, 2),
        "card_mismatches": sum(len(r["mismatches"]) for r in have),
        "conflicts": sum(r["conflicts"] for r in have),
        "fact_errors": sum(len(r["fc_errors"]) for r in have),
        "texts": len(texts), "texts_rejected_by_writer_checks": sum(1 for r in have if r.get("text_status") ==
                                                                    "enrichment_review"),
        "needs_human": len(needs_human), "needs_human_share": round(len(needs_human) / n, 2),
        "decisions": {d: sum(1 for r in have if r.get("decision") == d) for d in
                      sorted({r.get("decision") for r in have if r.get("decision")})},
        "publish_ready": sum(1 for r in have if r.get("may_publish")),
        "seo_average": round(sum(r["seo_average"] for r in texts if isinstance(r.get("seo_average"), (int, float))) /
                             max(1, sum(1 for r in texts if isinstance(r.get("seo_average"), (int, float)))), 1),
        "template_texts": sum(1 for r in texts if isinstance(r.get("template"), (int, float)) and r["template"] < 7),
        "ai_requests": sum(r["ai_requests"] for r in have), "repairs": sum(r["repairs"] for r in have),
    }


def short(t, n=220):
    t = " ".join(str(t or "").split())
    return t if len(t) <= n else t[:n - 1] + "…"


def markdown(rows, m):
    w = ["| Каталог | Карточка | Источники | Факты (подтв./всего) | Текст | Проверка фактов | SEO | Решение | Выйдет? |",
         "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if not r.get("record"):
            w.append("| %s | %s | — | — | — | — | — | нет записи | нет |" % (r["catalog"], r["name"]))
            continue
        w.append("| %s | %s%s | %d (доступно %d) | %d/%d | %s | %s | %s %s | %s %s | %s |" % (
            r["catalog"], r["name"], " (своё)" if r["own"] else "", r["sources"], r["sources_ok"], r["supported"],
            r["claims"], "v%s %s" % (r["text_version"], r["text_status"]) if r["text_version"] else r["status"],
            r["fact_check"] or "—", r["seo"] or "—", r["seo_average"] if r["seo_average"] is not None else "",
            r["decision"] or "—", r["score"] if r["score"] is not None else "", "да" if r["may_publish"] else "нет"))
    w.append("")
    for r in rows:
        if not r.get("record"):
            continue
        w += ["#### %s (%s/%s)" % (r["name"], r["catalog"], r["id"]), "",
              "- **Было (текст карточки):** %s" % (short(r["card_text"]) or "—"),
              "- **Стало (новый текст, EN):** %s" % (short(r["new_text"], 400) or "— (текст не написан)"),
              "- **Доказательства:** источников %d, фактов %d, подтверждено %d (полностью %d), конфликтов %d%s%s" % (
                  r["sources"], r["claims"], r["supported"], r["verified"], r["conflicts"],
                  "; не подтверждено: %s" % ", ".join(r["unconfirmed"]) if r["unconfirmed"] else "",
                  "; карточка расходится с источниками: %s" % "; ".join(
                      "%s: в карточке %s, в источниках %s" % (x.get("field"), json.dumps(x.get("card"), ensure_ascii=False),
                                                              json.dumps(x.get("evidence"), ensure_ascii=False))
                      for x in r["mismatches"]) if r["mismatches"] else ""),
              "- **Проверка фактов:** %s%s" % (r["fact_check"] or "—", "; ошибки: %s" % "; ".join(
                  short(e.get("text"), 160) for e in r["fc_errors"]) if r["fc_errors"] else ""),
              "- **SEO:** %s, средний балл %s%s" % (r["seo"] or "—", r["seo_average"], "; критично: %s" % "; ".join(
                  short(e.get("text"), 120) for e in r["seo_errors"]) if r["seo_errors"] else ""),
              "- **Контроль качества:** %s, оценка %s%s%s" % (r["decision"] or "—", r["score"],
                                                              "; блокирует: %s" % ", ".join(r["blocking"]) if r["blocking"] else "",
                                                              "; замечания: %s" % ", ".join(r["qc_warnings"]) if r["qc_warnings"] else ""),
              "- **Решение человека:** %s" % ("; ".join("%s (%s): %s" % (h["decision"], h["reviewer"], short(h["comment"], 100))
                                                        for h in r["human"]) or "пока нет"),
              ""]
    w += ["#### Показатели выборки", "",
          "| Показатель | Значение |", "|---|---|",
          "| карточек в выборке / с записью | %d / %d |" % (m["cards"], m["with_record"]),
          "| достаточно источников | %d (%d%%) |" % (m["enough_sources"], m["enough_sources_share"] * 100),
          "| фактов найдено / подтверждено | %d / %d (%d%%; полностью %d%%) |" % (
              m["claims"], m["supported"], m["supported_share"] * 100, m["verified_share"] * 100),
          "| карточка расходится с источниками | %d |" % m["card_mismatches"],
          "| конфликтов источников | %d |" % m["conflicts"],
          "| ошибок, найденных проверкой фактов | %d |" % m["fact_errors"],
          "| текстов написано / отклонено проверками автора | %d / %d |" % (m["texts"], m["texts_rejected_by_writer_checks"]),
          "| требуют человека | %d (%d%%) |" % (m["needs_human"], m["needs_human_share"] * 100),
          "| решения | %s |" % ", ".join("%s — %d" % kv for kv in m["decisions"].items()),
          "| допущены к публикации | %d |" % m["publish_ready"],
          "| средний балл SEO (по написанным текстам) | %s |" % m["seo_average"],
          "| шаблонных текстов (балл шаблонности < 7) | %d |" % m["template_texts"],
          "| запросов Gemini (оценка: 2 на текст, 1 на проверку) / доработок | %d / %d |" % (m["ai_requests"], m["repairs"]),
          ""]
    return "\n".join(w)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=REPO)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("report")
    r.add_argument("--sample", nargs="+", required=True, help="catalog:id,id ...")
    r.add_argument("--out", default="")
    r.add_argument("--json", default="")
    a = ap.parse_args(argv)
    rows = []
    for part in a.sample:
        cat, _, ids = part.partition(":")
        if cat not in E.CATALOGS:
            print("unknown catalog %s" % cat)
            return 2
        rows += [row(cat, i.strip(), a.root) for i in ids.split(",") if i.strip()]
    m = metrics(rows)
    text = markdown(rows, m)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            f.write(json.dumps({"rows": rows, "metrics": m}, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
