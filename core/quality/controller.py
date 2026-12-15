#!/usr/bin/env python3
"""Quality Controller (stage 7 of docs/human-enrichment, spec section 8): one decision per card from the checks.

It writes and rewrites nothing. It reads what the independent stages left in the Evidence Record and the card:

  research (stage 3)   sources, claims, conflicts, the research status;
  enrichment (stage 4) the text version and its status;
  fact check (stage 5) reviews.fact_check of THIS text version;
  SEO review (stage 6) reviews.seo of THIS text version and the built page;
  technical            the Evidence Store validator, the card's own fields (id, name, url, no .ru / .by), and - in
                       the daily run - the publishing checks (catalog validator, second build, tests, pages kept);
  history              its own previous decisions and the revisions it already asked for.

Six groups of checks (spec 8.2): A evidence, B enrichment, C facts, D SEO, E technical, F child safety (TaleNook).
Every finding is one of four kinds (spec 8.3): BLOCKING (with the route it needs: reject / human / insufficient /
revise), a SCORE, a WARNING, or a QUESTION FOR A PERSON. A blocking finding is never compensated by scores (spec
8.3: good SEO never makes up for an invented price).

The decision (spec 8.5), in this order:
  REJECT                 the card itself must not go out: a near-copy of another card, the card's own fields
                         contradicted by the sources, a .ru / .by site, a card without id / name / url;
  HUMAN_REVIEW_REQUIRED  a person must decide: conflicting sources, age / safety / learning promises on TaleNook,
                         the Fact Checker or the SEO review asks for a person, the page or the build is broken, the
                         publishing checks failed, the revisions are used up;
  INSUFFICIENT_DATA      not enough evidence or not checked yet: research incomplete, no text yet, the text is stale,
                         the fact check / SEO review of this version is missing, a page with almost no content;
  REVISE                 the text can be fixed: fact errors in the text, template / filler / superlatives / invented
                         experience, translation problems, a score below the bar. The remarks go to the Enrichment
                         Engine; a new version is checked again (fact check, SEO, this controller). At most
                         `max_revisions` times (spec 8.7), then a person decides - no endless loop;
  APPROVE_WITH_WARNINGS  nothing blocks, but there are warnings or the score is below `approve_score`;
  APPROVE                nothing blocks, no warnings, the score is at least `approve_score`.

Score 0-100 (spec 8.4, preliminary weights in core/quality.json): facts 30, value 25, editing 15, originality 15,
technical SEO 10, structure 5. It never overrides a blocking finding.

Observe mode: the decision is written to quality.controller and reported; it does not stop publishing yet
(`enforce` stays false until you allow it - spec 15). Nothing on the sites changes.

    python3 core/quality/controller.py run --catalog creators --ids a,b [--pending] [--checks problems.json]
    python3 core/quality/controller.py show creators a
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)
import argparse  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
from urllib.parse import urlsplit  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.append(REPO)
from core.quality import enrich as N  # noqa: E402
from core.quality import evidence as E  # noqa: E402

PIPELINE_VERSION = "quality-1"
DEFAULTS = {"enabled": True, "enforce": False, "max_items_per_run": 20, "max_revisions": 1, "approve_score": 75,
            "revise_below": 60, "keep_decisions": 3,
            "weights": {"facts": 30, "value": 25, "editing": 15, "originality": 15, "technical": 10, "structure": 5}}
DECISIONS = E.QC_DECISIONS
PUBLISHABLE = {"APPROVE", "APPROVE_WITH_WARNINGS"}
ROUTE_ORDER = ["reject", "human", "insufficient", "revise"]
ROUTE_DECISION = {"reject": "REJECT", "human": "HUMAN_REVIEW_REQUIRED", "insufficient": "INSUFFICIENT_DATA",
                  "revise": "REVISE"}
GROUPS = {"A": "evidence", "B": "enrichment", "C": "facts", "D": "seo", "E": "technical", "F": "safety"}
SEO_TECH = {"noindex", "canonical", "schema", "fake_rating", "title", "h1"}
SEO_REJECT = {"near_duplicate"}
SEO_INSUFFICIENT = {"thin_content"}
CHILD_TYPES = {"age_claim", "safety_claim", "educational_claim"}
EXCLUDED_TLDS = (".ru", ".by")

ACTIONS = {
    "no_evidence": "research the card (no sources yet)",
    "research_incomplete": "research again: required facts are not confirmed",
    "sources_unavailable": "check the official pages again later (all unavailable)",
    "source_conflict": "a person compares the conflicting sources and resolves the conflict",
    "evidence_invalid": "fix the Evidence Record (validator errors)",
    "no_text": "wait for the Enrichment Engine (text not written yet)",
    "text_stale": "wait for a new text version (the facts changed)",
    "enrichment_failed": "write the text again",
    "enrichment_review": "write the text again with the checks' remarks",
    "wrong_structure": "write the text again with the right profile",
    "fact_check_pending": "wait for the Fact Checker",
    "fact_errors": "a new text version without the unsupported / wrong statements",
    "card_field_contradicted": "a person corrects the card's field from the sources (or drops the card)",
    "fact_human": "a person decides the statements the Fact Checker could not",
    "seo_pending": "wait for the SEO review",
    "duplicate": "merge with the similar card or drop it",
    "thin": "research more facts - the page has no value of its own yet",
    "page_problem": "fix the page / build (a developer)",
    "seo_text": "a new text version without the SEO / editorial problems",
    "seo_human": "a person decides the SEO reviewer's question",
    "card_invalid": "fix the card (id, name and url are required)",
    "excluded_domain": "drop the card (.ru / .by sites are never listed)",
    "publish_checks": "fix what the publishing checks found",
    "age_unconfirmed": "a person confirms the age from the publisher, or the age is removed",
    "child_safety": "a person decides the age / safety / learning statements",
    "low_score": "a new text version: the quality score is below the bar",
    "revisions_used_up": "a person decides: the automatic revisions are used up",
}
KIND_RU = {
    "no_evidence": "нет источников", "research_incomplete": "не подтверждены обязательные факты",
    "sources_unavailable": "официальные страницы недоступны", "source_conflict": "источники противоречат друг другу",
    "evidence_invalid": "запись доказательств с ошибками", "no_text": "текст ещё не написан",
    "text_stale": "факты изменились, текст устарел", "enrichment_failed": "текст не получился",
    "enrichment_review": "в тексте остались замечания", "wrong_structure": "структура текста не та",
    "fact_check_pending": "проверка фактов ещё не сделана", "fact_errors": "ошибки в фактах текста",
    "card_field_contradicted": "поля карточки противоречат источникам", "fact_human": "факты решает человек",
    "seo_pending": "SEO-проверка ещё не сделана", "duplicate": "почти копия другой карточки",
    "thin": "почти нет содержания", "page_problem": "ошибка страницы или сборки",
    "seo_text": "редакторские или SEO-ошибки текста", "seo_human": "SEO-вопрос к человеку",
    "card_invalid": "в карточке нет id, названия или ссылки", "excluded_domain": "сайт .ru / .by",
    "publish_checks": "не прошли проверки публикации", "age_unconfirmed": "возраст не подтверждён издателем",
    "child_safety": "заявления о возрасте, безопасности или обучении без подтверждения",
    "low_score": "низкая оценка качества", "revisions_used_up": "автоматические доработки исчерпаны",
}


def log(msg):
    print(msg, flush=True)


def load_config(root=REPO):
    try:
        with open(os.path.join(root, "core", "quality.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    c = dict(DEFAULTS, **(cfg.get("quality_controller") or {}))
    c["weights"] = dict(DEFAULTS["weights"], **(c.get("weights") or {}))
    return bool(cfg.get("enabled")), c, str(cfg.get("mode") or "observe")


def card_sha(card):
    return hashlib.sha256(json.dumps(card, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def decision_key(rec, card, checks=None):
    enr = rec.get("enrichment") or {}
    rv = rec.get("reviews") or {}
    rev = ((rec.get("quality") or {}).get("controller") or {}).get("revision") or {}
    return "%s:%s:%s:%s:%s:%s:%s:%s" % (rec.get("status"), enr.get("version"), enr.get("status"),
                                        (rv.get("fact_check") or {}).get("version"), (rv.get("seo") or {}).get("version"),
                                        E.fact_hash(rec)[:12], card_sha(card)[:12], 1 if rev.get("requested") else 0) + \
        (":checks" if checks else "")


def finding(group, kind, text, route=None, severity="blocking"):
    """route: reject / human / insufficient / revise for a blocking finding; severity warning / question otherwise."""
    return {"group": group, "kind": kind, "route": route, "severity": severity if route is None else "blocking",
            "text": str(text)[:300], "action": ACTIONS.get(kind, "")}


def dicts(x):
    """Only the objects of a list (damaged reviews never crash a decision)."""
    return [v for v in x if isinstance(v, dict)] if isinstance(x, list) else []


def D(x):
    return x if isinstance(x, dict) else {}


def num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


def host(url):
    h = (urlsplit(str(url or "")).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


# ---------------------------------------------------------------- the groups (spec 8.2)
def evidence_group(rec, today):
    out = []
    if not rec.get("sources"):
        return [finding("A", "no_evidence", "no sources in the Evidence Record", "insufficient")]
    st = rec.get("status")
    open_c = [c for c in rec.get("conflicts", []) if not c.get("resolved_at")]
    if open_c or st == "research_conflict":
        out.append(finding("A", "source_conflict", "conflicting sources for %s" % ", ".join(
            sorted({str(c.get("field")) for c in open_c})) or "a field", "human"))
    elif st == "research_incomplete" or E.derive_status(rec) == "research_incomplete":
        missing = ((rec.get("quality") or {}).get("research") or {}).get("unconfirmed") or [
            f for f in E.REQUIRED[rec["catalog"]] if f not in {c["field"] for c in rec["claims"]
                                                               if c["status"] in E.SUPPORTED}]
        out.append(finding("A", "research_incomplete", "required facts not confirmed: %s" % ", ".join(missing),
                           "insufficient"))
    if rec.get("sources") and not any(s.get("available") is True for s in rec["sources"]):
        out.append(finding("A", "sources_unavailable", "none of the sources was available", "insufficient"))
    errors, warnings = E.validate_record(rec, today=today)
    if errors:
        out.append(finding("A", "evidence_invalid", "%d validator error(s): %s" % (len(errors), errors[0]), "human"))
    for w in warnings[:3]:
        out.append(finding("A", "evidence_warning", w, severity="warning"))
    return out


def enrichment_group(rec, card, catalog):
    enr = rec.get("enrichment") or {}
    if not enr.get("status"):
        return [finding("B", "no_text", "no text written yet", "insufficient")] if rec.get("status") == "researched" \
            else []
    if enr.get("stale"):
        return [finding("B", "text_stale", "the facts changed after text version %s" % enr.get("version"),
                        "insufficient")]
    if enr["status"] == "enrichment_failed":
        return [finding("B", "enrichment_failed", "; ".join(enr.get("problems") or [])[:200] or "no usable text",
                        "revise")]
    if enr["status"] == "enrichment_review":
        return [finding("B", "enrichment_review", "; ".join(enr.get("problems") or [])[:200] or "remarks", "revise")]
    if enr.get("profile") != N.profile_of(card, catalog):
        return [finding("B", "wrong_structure", "profile %s, the card needs %s" % (enr.get("profile"),
                                                                                N.profile_of(card, catalog)), "revise")]
    return []


def current(rec, review):
    enr = D(rec.get("enrichment"))
    r = D(D(rec.get("reviews")).get(review))
    return r if r and r.get("enrichment_version") == enr.get("version") and \
        r.get("fact_base_sha256") == E.fact_hash(rec) and enr.get("status") == "enriched" else None


def fact_group(rec):
    enr = rec.get("enrichment") or {}
    if enr.get("status") != "enriched" or enr.get("stale"):
        return []
    fc = current(rec, "fact_check")
    if not fc:
        return [finding("C", "fact_check_pending", "no fact check of text version %s" % enr.get("version"),
                        "insufficient")]
    out = []
    crit = dicts(fc.get("critical_errors"))
    card_side = [c for c in crit if c.get("kind") == "card_field"]
    text_side = [c for c in crit if c.get("kind") != "card_field"]
    if card_side:
        out.append(finding("C", "card_field_contradicted", "; ".join(str(c.get("text", "")) for c in card_side[:2]),
                           "reject"))
    if text_side:
        out.append(finding("C", "fact_errors", "; ".join(str(c.get("text", "")) for c in text_side[:3]), "revise"))
    if fc.get("status") == "fact_check_human_review" or (fc.get("status") == "fact_check_failed" and any(
            s.get("human_review") for s in dicts(fc.get("statements")))):
        hs = [s.get("id") for s in dicts(fc.get("statements")) if s.get("human_review")]
        out.append(finding("C", "fact_human", "statements for a person: %s" % ", ".join(map(str, hs[:5])), "human"))
    for w in (fc.get("warnings") if isinstance(fc.get("warnings"), list) else [])[:3]:
        out.append(finding("C", "fact_warning", w, severity="warning"))
    outdated = [s.get("id") for s in dicts(fc.get("statements")) if s.get("status") == "OUTDATED"]
    if outdated:
        out.append(finding("C", "outdated", "outdated sources for %s" % ", ".join(map(str, outdated[:4])),
                           severity="warning"))
    return out


def seo_group(rec):
    enr = rec.get("enrichment") or {}
    if enr.get("status") != "enriched" or enr.get("stale"):
        return []
    sr = current(rec, "seo")
    if not sr:
        return [finding("D", "seo_pending", "no SEO review of text version %s" % enr.get("version"), "insufficient")]
    fc = (rec.get("reviews") or {}).get("fact_check") or {}
    if sr.get("fact_check_version") != fc.get("version"):
        return [finding("D", "seo_pending", "the SEO review predates the latest fact check", "insufficient")]
    out = []
    crit = [i for i in dicts(sr.get("critical_errors")) if not str(i.get("kind", "")).startswith("fact_check")]
    for kinds, kind, route in ((SEO_REJECT, "duplicate", "reject"), (SEO_INSUFFICIENT, "thin", "insufficient"),
                               (SEO_TECH, "page_problem", "human")):
        hit = [i for i in crit if i.get("kind") in kinds]
        if hit:
            out.append(finding("D", kind, "; ".join(str(i.get("text", "")) for i in hit[:2]), route))
    rest = [i for i in crit if i.get("kind") not in SEO_REJECT | SEO_INSUFFICIENT | SEO_TECH]
    if rest:
        out.append(finding("D", "seo_text", "; ".join(str(i.get("text", "")) for i in rest[:3]), "revise"))
    human = [i for i in dicts(sr.get("human_review")) if not str(i.get("kind", "")).startswith("fact_check")]
    if human:
        out.append(finding("D", "seo_human", "; ".join(str(i.get("text", "")) for i in human[:2]), "human"))
    for i in [x for x in dicts(sr.get("warnings")) if not str(x.get("kind", "")).startswith("fact_check")][:4]:
        out.append(finding("D", "seo_" + str(i.get("kind")), i.get("text", ""), severity="warning"))
    return out


def technical_group(card, checks):
    out = []
    missing = [k for k in ("id", "name", "url") if not str(card.get(k) or "").strip()]
    if missing:
        out.append(finding("E", "card_invalid", "the card has no %s" % ", ".join(missing), "reject"))
    h = host(card.get("url"))
    if h and h.endswith(EXCLUDED_TLDS):
        out.append(finding("E", "excluded_domain", "%s is a .ru / .by site" % h, "reject"))
    if card.get("url") and urlsplit(str(card["url"])).scheme not in ("http", "https"):
        out.append(finding("E", "card_invalid", "the card url is not a web address", "reject"))
    elif card.get("url") and urlsplit(str(card["url"])).scheme == "http":
        out.append(finding("E", "http_url", "the card url is not https", severity="warning"))
    for p in checks or []:
        out.append(finding("E", "publish_checks", p, "human"))
    return out


def safety_group(rec, card, catalog):
    if catalog not in ("tales", "classes"):
        return []
    out = []
    sup = {c["field"] for c in rec.get("claims", []) if c.get("status") in E.SUPPORTED}
    if card.get("ages") and not sup & {"ages"}:
        out.append(finding("F", "age_unconfirmed", "the card says ages %s, no publisher source confirms it" % ", ".join(
            map(str, card["ages"])), "human"))
    fc = current(rec, "fact_check")
    if fc:
        bad = [s for s in dicts(fc.get("statements")) + dicts(fc.get("card_description"))
               if set(x for x in (s.get("types") if isinstance(s.get("types"), list) else [s.get("type")])
                      if isinstance(x, str)) & CHILD_TYPES and s.get("status") != "VERIFIED"]
        if bad:
            out.append(finding("F", "child_safety", "; ".join("%s (%s): %s" % (s.get("id"), s.get("type"),
                                                                              str(s.get("text", ""))[:60])
                                                             for s in bad[:3]), "human"))
    if catalog == "tales" and "ads" not in sup:
        out.append(finding("F", "ads_unknown", "ads are not confirmed either way", severity="warning"))
    if "license" not in sup:
        out.append(finding("F", "licence_unknown", "no licence found: nothing of the source may be copied",
                           severity="warning"))
    return out


# ---------------------------------------------------------------- scores (spec 8.4)
def scores(rec, weights):
    fc, sr = current(rec, "fact_check"), current(rec, "seo")
    s = D((sr or {}).get("scores"))

    def avg(*names):
        v = [min(10, max(0, num(s[n]["score"]))) for n in names if isinstance(s.get(n), dict) and
             isinstance(s[n].get("score"), (int, float)) and not isinstance(s[n]["score"], bool)]
        return sum(v) / len(v) / 10.0 if v else None

    facts = None
    if fc:
        sm = D(fc.get("summary"))
        n = num(sm.get("checked"))
        facts = min(1.0, max(0.0, (num(sm.get("verified")) + num(sm.get("not_applicable")) +
                                   0.5 * num(sm.get("partially_verified"))) / float(n))) if n > 0 else None
    orig = [x for x in (avg("originality"), avg("template_similarity")) if x is not None]
    parts = {"facts": facts, "value": avg("information_value", "search_intent_match"),
             "editing": avg("editorial_quality", "language_quality"), "originality": min(orig) if orig else None,
             "technical": avg("technical_seo"), "structure": avg("content_depth")}
    got = [(weights[k], v) for k, v in parts.items() if v is not None]
    total = round(100.0 * sum(w * v for w, v in got) / sum(w for w, _ in got)) if got else None
    return {"total": total, "parts": {k: (None if v is None else round(100 * v)) for k, v in parts.items()},
            "weights": dict(weights), "complete": len(got) == len(parts)}


# ---------------------------------------------------------------- the decision
def decide(findings, score, cfg, attempts):
    blocking = [f for f in findings if f["severity"] == "blocking"]
    routes = {f["route"] for f in blocking}
    for r in ROUTE_ORDER:
        if r in routes:
            if r == "revise" and attempts >= int(cfg["max_revisions"]):
                return "HUMAN_REVIEW_REQUIRED", True
            return ROUTE_DECISION[r], False
    if score["total"] is not None and score["total"] < cfg["revise_below"]:
        return ("HUMAN_REVIEW_REQUIRED", True) if attempts >= int(cfg["max_revisions"]) else ("REVISE", False)
    if any(f["severity"] in ("warning", "question") for f in findings) or score["total"] is None or \
            score["total"] < cfg["approve_score"]:
        return "APPROVE_WITH_WARNINGS", False
    return "APPROVE", False


def revision_state(rec):
    """(attempts so far for this lineage of facts, the open request or None)."""
    rev = ((rec.get("quality") or {}).get("controller") or {}).get("revision") or {}
    if rev.get("fact_base_sha256") != E.fact_hash(rec):
        return 0, None
    return int(rev.get("attempt") or 0), rev if rev.get("requested") else None


def control_card(rec, card, catalog, at=None, cfg=None, checks=None, mode="observe", refresh=False):
    """-> (decision, detail) or ('skipped', why)."""
    cfg = cfg or DEFAULTS
    at = at or E.now_ts()
    key = decision_key(rec, card, checks)
    old = (rec.get("quality") or {}).get("controller") or {}
    if old.get("decision_key") == key and not refresh:
        return "skipped", "already decided: nothing changed since"
    findings = evidence_group(rec, at[:10]) + enrichment_group(rec, card, catalog) + fact_group(rec) + \
        seo_group(rec) + technical_group(card, checks) + safety_group(rec, card, catalog)
    score = scores(rec, cfg["weights"])
    attempts, open_req = revision_state(rec)
    # a revision already asked for and not answered yet is not counted twice: the decision stays REVISE, waiting
    decision, used_up = decide(findings, score, cfg, attempts - (1 if open_req else 0))
    if used_up:
        findings.append(finding("B", "revisions_used_up", "%d automatic revision(s) done, still not good enough"
                                % attempts, "human"))
    if decision == "REVISE" and score["total"] is not None and score["total"] < cfg["revise_below"] and \
            not any(f["route"] == "revise" for f in findings):
        findings.append(finding("B", "low_score", "score %s below %s" % (score["total"], cfg["revise_below"]),
                                "revise"))
    save(rec, catalog, at, decision, findings, score, cfg, key, attempts, mode, checks is not None, open_req)
    blocking = [f for f in findings if f["severity"] == "blocking"]
    return decision, "; ".join("%s: %s" % (f["kind"], f["text"][:80]) for f in blocking[:2])


def components(rec):
    enr = rec.get("enrichment") or {}
    rv = rec.get("reviews") or {}
    res = (rec.get("quality") or {}).get("research") or {}
    fc, sr = rv.get("fact_check") or {}, rv.get("seo") or {}
    return {
        "research": {"status": rec.get("status"), "engine": res.get("engine"), "at": res.get("at"),
                     "sources": len(rec.get("sources") or []), "claims": len(rec.get("claims") or []),
                     "open_conflicts": sum(1 for c in rec.get("conflicts") or [] if not c.get("resolved_at"))},
        "enrichment": {"status": enr.get("status"), "version": enr.get("version"), "stale": bool(enr.get("stale")),
                       "model_version": enr.get("model_version"), "prompt_version": enr.get("prompt_version")},
        "fact_check": {"status": fc.get("status"), "version": fc.get("version"),
                       "enrichment_version": fc.get("enrichment_version"), "model_version": fc.get("model_version"),
                       "prompt_version": fc.get("prompt_version"), "current": current(rec, "fact_check") is not None},
        "seo": {"status": sr.get("status"), "version": sr.get("version"), "enrichment_version":
                sr.get("enrichment_version"), "reviewer_version": sr.get("reviewer_version"),
                "current": current(rec, "seo") is not None},
    }


def save(rec, catalog, at, decision, findings, score, cfg, key, attempts, mode, checks_run, open_req=None):
    q = rec.setdefault("quality", {})
    old = q.get("controller") or {}
    previous = ([{k: old.get(k) for k in ("decision", "checked_at", "score", "enrichment_version")}] +
                list(old.get("previous") or []))[:int(cfg.get("keep_decisions", 3))] if old.get("decision") else []
    blocking = [f for f in findings if f["severity"] == "blocking"]
    revision = dict(old.get("revision") or {})
    if revision.get("fact_base_sha256") != E.fact_hash(rec):
        revision = {}
    enr = rec.get("enrichment") or {}
    if decision == "REVISE" and open_req:
        pass  # still waiting for the text the open request asked for
    elif decision == "REVISE":
        problems = []
        for f in blocking:
            problems.append("%s: %s" % (f["kind"], f["text"]))
        sr = current(rec, "seo") or {}
        problems += [r for r in (sr.get("recommendations") if isinstance(sr.get("recommendations"), list) else [])
                     if isinstance(r, str) and "research" not in r][:5]
        revision = {"requested": True, "attempt": attempts + 1, "for_version": enr.get("version"),
                    "fact_base_sha256": E.fact_hash(rec), "requested_at": at, "problems": problems[:15]}
    actions = []
    for f in findings:
        if f["severity"] == "blocking" and f["action"] and f["action"] not in actions:
            actions.append(f["action"])
    q["controller"] = {
        "item_id": rec["item_id"], "catalog": catalog, "pipeline_version": PIPELINE_VERSION, "checked_at": at,
        "mode": mode, "enforced": bool(cfg.get("enforce")) and mode != "observe",
        "decision": decision, "may_publish": decision in PUBLISHABLE, "decision_key": key,
        "enrichment_version": enr.get("version"), "score": score,
        "blocking": blocking, "warnings": [f for f in findings if f["severity"] == "warning"][:20],
        "questions": [f for f in findings if f["route"] == "human"],
        "actions": actions, "components": components(rec),
        "links": {"evidence": "%s/%s/%s.json" % (E.STORE.replace(os.sep, "/"), catalog, rec["item_id"]),
                  "reports": ["quality.research", "enrichment", "reviews.fact_check", "reviews.seo"]},
        "technical_checks": "run" if checks_run else "not run (only in the daily update)",
        "revision": revision, "previous": previous,
    }
    E._log(rec, "quality_decision", rec["item_id"], old={"decision": old.get("decision")} if old.get("decision")
           else None, new={"decision": decision, "score": score["total"]},
           reason="Quality Controller (%s): %s" % (PIPELINE_VERSION, ", ".join(sorted({f["kind"] for f in blocking}))
                                                   or "nothing blocks"), at=at)
    rec["checked_at"] = max(rec["checked_at"], at)
    return decision


# ---------------------------------------------------------------- runs
def pending(catalog, root=REPO):
    """Records whose decision is missing or older than their current state."""
    d = os.path.join(root, E.STORE, catalog)
    if not os.path.isdir(d):
        return []
    by_id = {c.get("id"): c for c in N.cards(catalog, root)}
    out = []
    for n in sorted(os.listdir(d)):
        try:
            rec = E.load_record(os.path.join(d, n))
        except (OSError, ValueError):
            continue
        card = by_id.get(rec.get("item_id"))
        qc = (rec.get("quality") or {}).get("controller") or {}
        if card is not None and qc.get("decision_key") != decision_key(rec, card):
            out.append(rec.get("item_id"))
    return out


def run(catalog, ids, root=REPO, cfg=None, today=None, checks=None, refresh=False, mode=None):
    on, c, m = load_config(root)
    cfg = cfg or c
    mode = mode or m
    by_id = {x.get("id"): x for x in N.cards(catalog, root)}
    summary = {"catalog": catalog, "pipeline_version": PIPELINE_VERSION, "mode": mode,
               "enforced": bool(cfg.get("enforce")) and mode != "observe", "items": [], "skipped": [], "decisions": {}}
    done = 0
    for iid in ids:
        card = by_id.get(iid)
        rec = E.get_record(catalog, iid, root) if card else None
        if not card or not rec:
            summary["skipped"].append({"id": iid, "why": "no card" if not card else "no evidence record"})
            continue
        if done >= int(cfg["max_items_per_run"]):
            summary["skipped"].append({"id": iid, "why": "over the per-run limit (next run)"})
            continue
        at = E.now_ts()
        if today and today < at[:10]:
            at = today + "T12:00:00Z"
        try:
            outcome, detail = control_card(rec, card, catalog, at, cfg, (checks or {}).get(iid, checks.get("*"))
                                           if isinstance(checks, dict) else checks, mode, refresh)
            if outcome != "skipped":
                E.save_record(rec, root, today=today)
        except Exception as e:  # noqa: BLE001
            outcome, detail = "skipped", "decision failed to save: %s" % str(e)[:200]
        if outcome == "skipped":
            summary["skipped"].append({"id": iid, "why": detail})
            continue
        done += 1
        qc = rec["quality"]["controller"]
        summary["decisions"][outcome] = summary["decisions"].get(outcome, 0) + 1
        summary["items"].append({"id": iid, "name": card.get("name_en") or card.get("name"), "decision": outcome,
                                 "kinds": sorted({f["kind"] for f in qc["blocking"]}), "score": qc["score"]["total"],
                                 "may_publish": qc["may_publish"], "revision": bool(qc["revision"].get("requested"))})
        log("%s/%s: %s (score %s)%s" % (catalog, iid, outcome, qc["score"]["total"], "; " + detail if detail else ""))
    return summary


def show(catalog, iid, root=REPO):
    rec = E.get_record(catalog, iid, root)
    qc = ((rec or {}).get("quality") or {}).get("controller")
    if not qc:
        print("no decision for %s/%s" % (catalog, iid))
        return 1
    print("%s/%s: %s (score %s of 100%s), %s, %s" % (catalog, iid, qc["decision"], qc["score"]["total"],
                                                     "" if qc["score"]["complete"] else ", incomplete",
                                                     "may publish" if qc["may_publish"] else "blocked",
                                                     "enforced" if qc["enforced"] else "observe mode"))
    for k, v in qc["score"]["parts"].items():
        print("  %-12s %4s  (weight %s)" % (k, "-" if v is None else v, qc["score"]["weights"][k]))
    for f in qc["blocking"]:
        print("  BLOCK [%s %s -> %s] %s" % (f["group"], f["kind"], f["route"], f["text"]))
    for f in qc["warnings"]:
        print("  warn  [%s %s] %s" % (f["group"], f["kind"], f["text"]))
    for a in qc["actions"]:
        print("  todo: " + a)
    if qc["revision"].get("requested"):
        print("  revision %d asked for text version %s" % (qc["revision"]["attempt"], qc["revision"]["for_version"]))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--catalog", required=True, choices=sorted(E.CATALOGS))
    r.add_argument("--ids", default="")
    r.add_argument("--pending", action="store_true", help="also records whose state changed since the last decision")
    r.add_argument("--checks", default="", help="JSON file: the publishing checks' problems (list, or {id: list})")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--refresh", action="store_true")
    r.add_argument("--today", default="")
    r.add_argument("--root", default=REPO)
    s = sub.add_parser("show")
    s.add_argument("catalog", choices=sorted(E.CATALOGS))
    s.add_argument("item_id")
    s.add_argument("--root", default=REPO)
    a = ap.parse_args(argv)
    if a.cmd == "show":
        return show(a.catalog, a.item_id, a.root)
    on, cfg, mode = load_config(a.root)
    if not on or not cfg.get("enabled", True):
        print("quality controller: switched off in core/quality.json")
        print("QC_SUMMARY " + json.dumps({"catalog": a.catalog, "disabled": True}))
        return 0
    checks = None
    if a.checks:
        with open(a.checks, encoding="utf-8") as f:
            checks = json.load(f)
    ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    if a.pending:
        ids += [i for i in pending(a.catalog, a.root) if i not in ids]
    if a.limit > 0:
        ids = ids[:a.limit]
    summary = run(a.catalog, ids, a.root, cfg=cfg, today=a.today or None, checks=checks, refresh=a.refresh, mode=mode)
    print("QC_SUMMARY " + json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
