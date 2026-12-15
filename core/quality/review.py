#!/usr/bin/env python3
"""Human Review (stage 8 of docs/human-enrichment, spec section 9): a person decides what the checks cannot.

Who goes to a person (spec 9.1). The Quality Controller (stage 7) sends a card with HUMAN_REVIEW_REQUIRED: conflicting
sources, unconfirmed essential statements or a low-confidence fact check, disputed ages, child-safety / learning
statements, revisions used up (repeated AI errors), page problems, failed publishing checks. Fact Checker / SEO
review questions and open conflicts count even before the controller has looked. Notes shown with them: possible
copyright problems (no licence found), checks that disagree (one passed, the other failed).

What the person sees (spec 9.2): one Markdown packet per card in the queue pull request (branch
`quality/review-queue`): the card, the new text version, the differences between versions, the Evidence Record with
sources and supporting snippets, the Fact Checker / SEO / Quality Controller reports, the history, the reasons.

Decisions (spec 9.3): APPROVE, APPROVE_WITH_EDITS, REQUEST_REVISION, REJECT, NEED_MORE_EVIDENCE, DEFER. They are
written to quality/review/decisions/<catalog>/<id>.json - a separate file, append-only, with the reviewer, the date,
the comment, the changed fields, the grounds, the card / text / report versions and a copy of the automatic
decision (spec 9.4): the automatic result in the Evidence Record is never replaced, both are kept.

Rights (spec 9.6): anyone can read the queue (public repository); deciding and editing need the GitHub roles listed
in core/quality.json (`human_review.roles`); a bot account can never decide (the AI never replaces a person).

Effects: REQUEST_REVISION sends the person's remarks to the Enrichment Engine (a new text version, then the checks
again); NEED_MORE_EVIDENCE keeps the card out until its evidence changes; a decision answers the CURRENT text, facts
and card only - when any of them changes the card comes back to the queue. `effective()` combines both results for
the pipeline (stage 10); the user's standing rules (.ru / .by, a card without id / name / url) cannot be approved.
Observe mode: nothing is published or unpublished by a decision yet, cards and pages never change here.

    python3 core/quality/review.py queue [--write] [--json]
    python3 core/quality/review.py decide --catalog tales --id moonbeds --decision REQUEST_REVISION \\
        --reviewer kostruband-blip --comment "remove the sleep promise"
    python3 core/quality/review.py comment --body-env COMMENT --reviewer LOGIN --association OWNER [--source URL]
    python3 core/quality/review.py show tales moonbeds
    python3 core/quality/review.py check
"""
import os
import sys

if sys.path and os.path.abspath(sys.path[0]) == os.path.dirname(os.path.abspath(__file__)):
    sys.path.pop(0)  # never shadow the stdlib with core/ modules

import argparse  # noqa: E402
import difflib  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from core.quality import evidence as E  # noqa: E402

REVIEW_VERSION = "review-1"
DIR = os.path.join("quality", "review")
DECISIONS = ("APPROVE", "APPROVE_WITH_EDITS", "REQUEST_REVISION", "REJECT", "NEED_MORE_EVIDENCE", "DEFER")
EFFECT = {"APPROVE": "APPROVE", "APPROVE_WITH_EDITS": "APPROVE", "REQUEST_REVISION": "REVISE", "REJECT": "REJECT",
          "NEED_MORE_EVIDENCE": "INSUFFICIENT_DATA", "DEFER": "HUMAN_REVIEW_REQUIRED"}
DECISION_RU = {"APPROVE": "одобрить", "APPROVE_WITH_EDITS": "одобрить с правками", "REQUEST_REVISION":
               "на доработку", "REJECT": "отклонить", "NEED_MORE_EVIDENCE": "нужны доказательства",
               "DEFER": "отложить"}
NEEDS_COMMENT = ("REQUEST_REVISION", "REJECT", "NEED_MORE_EVIDENCE")
HARD = ("excluded_domain", "card_invalid")  # the user's standing rules: a person's approval cannot lift them
DEFAULTS = {"enabled": True, "branch": "quality/review-queue", "max_items": 50,
            "roles": {"decide": ["OWNER", "MEMBER", "COLLABORATOR"], "edit": ["OWNER"]}}
FIELD_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}(\.[a-z0-9_]{1,40}){0,3}$")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
TS_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
REASON_RU = {
    "source_conflict": "источники противоречат друг другу",
    "fact_human": "неподтверждённые существенные утверждения или низкая уверенность проверки фактов",
    "seo_human": "SEO-проверка просит человека",
    "age_unconfirmed": "спорный возраст: издатель его не подтверждает",
    "child_safety": "сомнительные сведения о безопасности или обучающие обещания",
    "revisions_used_up": "повторяющиеся ошибки AI: автоматические доработки исчерпаны",
    "page_problem": "ошибка страницы или сборки",
    "publish_checks": "не прошли проверки публикации",
    "evidence_invalid": "запись доказательств с ошибками",
    "licence_unknown": "возможные проблемы с авторскими правами: лицензия не найдена",
    "checks_disagree": "автоматические проверки дают противоположные выводы",
}


def log(msg):
    print(msg, flush=True)


def load_config(root=REPO):
    try:
        with open(os.path.join(root, "core", "quality.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    c = dict(DEFAULTS, **(cfg.get("human_review") or {}))
    c["roles"] = dict(DEFAULTS["roles"], **(c.get("roles") if isinstance(c.get("roles"), dict) else {}))
    return bool(cfg.get("enabled")), c


def D(x):
    return x if isinstance(x, dict) else {}


def L(x):
    return [v for v in x if isinstance(v, dict)] if isinstance(x, list) else []


def fh(rec):
    """The fact checksum; a damaged record has none (it never matches a decision)."""
    try:
        return E.fact_hash(rec)
    except Exception:  # noqa: BLE001
        return ""


def card_sha(card):  # the same as the Quality Controller's
    return hashlib.sha256(json.dumps(card, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def cards(catalog, root=REPO):
    c = E.CATALOGS[catalog]
    try:
        with open(os.path.join(root, c["data"]), encoding="utf-8") as f:
            return [x for x in json.load(f)[c["key"]] if isinstance(x, dict)]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def current(rec, review):
    enr = D(rec.get("enrichment"))
    r = D(D(rec.get("reviews")).get(review))
    return r if r and r.get("enrichment_version") == enr.get("version") and \
        r.get("fact_base_sha256") == fh(rec) and enr.get("status") == "enriched" else None


def controller(rec):
    """The controller's decision when it is about the current text version, else {}."""
    qc = D(D(rec.get("quality")).get("controller"))
    return qc if qc.get("decision") and qc.get("enrichment_version") == D(rec.get("enrichment")).get("version") else {}


# ---------------------------------------------------------------- decisions file
def decisions_path(catalog, iid, root=REPO):
    return os.path.join(root, DIR, "decisions", catalog, "%s.json" % iid)


def load_decisions(catalog, iid, root=REPO):
    try:
        with open(decisions_path(catalog, iid, root), encoding="utf-8") as f:
            d = json.load(f)
        return L(d.get("decisions")) if isinstance(d, dict) else []
    except (OSError, ValueError):
        return []


def basis(rec, card):
    """What a decision answers: this text version, these facts, this card, these reports."""
    enr = D(rec.get("enrichment"))
    qc = controller(rec)
    fc, sr = current(rec, "fact_check") or {}, current(rec, "seo") or {}
    return {"enrichment_version": enr.get("version"), "fact_base_sha256": fh(rec),
            "card_sha256": card_sha(card), "status": rec.get("status"),
            "fact_check_version": fc.get("version"), "seo_version": sr.get("version"),
            "controller_checked_at": qc.get("checked_at"), "controller_version": qc.get("pipeline_version")}


def answers(dec, rec, card):
    b = D(dec.get("basis"))
    return b.get("enrichment_version") == D(rec.get("enrichment")).get("version") and \
        b.get("fact_base_sha256") == fh(rec) and b.get("card_sha256") == card_sha(card)


def latest(decs, rec, card):
    """The newest decision about the CURRENT text, facts and card, or None."""
    for d in reversed(decs):
        if answers(d, rec, card):
            return d
    return None


def human_request(rec, catalog, root=REPO):
    """A person's REQUEST_REVISION of the current text version not answered yet -> request for the Enrichment
    Engine (the same shape as the controller's), else None. A new text version answers it."""
    enr = D(rec.get("enrichment"))
    for d in reversed(load_decisions(catalog, rec.get("item_id"), root)):
        b = D(d.get("basis"))
        if b.get("enrichment_version") != enr.get("version") or b.get("fact_base_sha256") != fh(rec):
            continue
        if d.get("decision") != "REQUEST_REVISION":
            return None
        problems = ["a person (%s): %s" % (d.get("reviewer"), str(d.get("comment") or "")[:600])]
        return {"requested": True, "by": "human", "for_version": enr.get("version"), "problems": problems,
                "requested_at": d.get("at")}
    return None


# ---------------------------------------------------------------- who needs a person (spec 9.1)
def reasons(rec, card):
    """-> (reasons that put the card in the queue, notes shown with it), each [(kind, text)]."""
    out, notes = [], []
    qc = controller(rec)
    for f in L(qc.get("blocking")):
        if f.get("route") == "human":
            out.append((str(f.get("kind")), str(f.get("text") or "")[:300]))
    for f in L(qc.get("questions")):
        out.append((str(f.get("kind")), str(f.get("text") or "")[:300]))
    seen = {k for k, _ in out}
    open_c = [c for c in L(rec.get("conflicts")) if not c.get("resolved_at")]
    if open_c and "source_conflict" not in seen:
        out.append(("source_conflict", "; ".join(str(c.get("field")) for c in open_c[:5])))
    fc, sr = current(rec, "fact_check"), current(rec, "seo")
    if fc and (fc.get("status") == "fact_check_human_review" or fc.get("human_review")) and "fact_human" not in seen:
        out.append(("fact_human", "the Fact Checker asks a person (%s)" % fc.get("status")))
    if sr and (sr.get("status") == "seo_human_review" or sr.get("human_review")) and "seo_human" not in seen:
        out.append(("seo_human", "the SEO review asks a person (%s)" % sr.get("status")))
    if out:
        for f in L(qc.get("warnings")):
            if f.get("kind") == "licence_unknown":
                notes.append(("licence_unknown", str(f.get("text") or "")))
        st = {str(D(fc).get("status") or "").rsplit("_", 1)[-1], str(D(sr).get("status") or "").rsplit("_", 1)[-1]}
        if fc and sr and st == {"passed", "failed"}:
            notes.append(("checks_disagree", "fact check %s, SEO review %s" % (fc.get("status"), sr.get("status"))))
    return out, notes


def state(rec, card, decs):
    """open / deferred / decided / None (no person needed and nothing decided)."""
    d = latest(decs, rec, card)
    if d:
        return "deferred" if d.get("decision") == "DEFER" else "decided"
    return "open" if reasons(rec, card)[0] else None


def effective(rec, card, decs):
    """Both results together (spec 9.4): the automatic one is kept, a person's decision about the current text wins,
    except the user's standing rules (HARD) which nobody can approve."""
    qc = controller(rec)
    auto = qc.get("decision") or None
    d = latest(decs, rec, card)
    out = {"automatic": auto, "human": None, "decision": auto, "by": "controller"}
    if d:
        out.update(human={"decision": d.get("decision"), "reviewer": d.get("reviewer"), "at": d.get("at")},
                   decision=EFFECT.get(d.get("decision"), auto), by="human")
    hard = [f for f in L(qc.get("blocking")) if f.get("kind") in HARD]
    if hard:
        out.update(decision="REJECT", by="rule", rule=hard[0].get("kind"))
    out["may_publish"] = out["decision"] in ("APPROVE", "APPROVE_WITH_WARNINGS")
    return out


# ---------------------------------------------------------------- recording a decision (spec 9.4, 9.6)
def allowed(action, association, cfg):
    """None = a local run by someone who can commit; a GitHub comment needs a role listed in the config."""
    return association is None or str(association).upper() in [str(x).upper() for x in cfg["roles"].get(action, [])]


def validate_decision(d, catalog=None, iid=None, seq=None):
    errors = []
    p = "decision %s: " % (seq if seq is not None else d.get("seq"))
    if d.get("decision") not in DECISIONS:
        errors.append(p + "unknown decision %r" % d.get("decision"))
    who = d.get("reviewer")
    if not isinstance(who, str) or not who.strip() or who.lower().endswith("[bot]") or \
            who.lower() in ("github-actions", "dependabot", "gemini", "ai", "bot"):
        errors.append(p + "a person must decide (reviewer %r)" % who)
    if not isinstance(d.get("at"), str) or not TS_RE.match(d["at"]):
        errors.append(p + "date missing")
    if d.get("decision") in NEEDS_COMMENT and not str(d.get("comment") or "").strip():
        errors.append(p + "%s needs a comment (what to fix / why)" % d.get("decision"))
    ch = d.get("changed_fields")
    if d.get("decision") == "APPROVE_WITH_EDITS":
        if not isinstance(ch, dict) or not ch:
            errors.append(p + "APPROVE_WITH_EDITS needs the changed fields")
    elif ch:
        errors.append(p + "only APPROVE_WITH_EDITS changes fields")
    for k, v in (ch.items() if isinstance(ch, dict) else []):
        if not FIELD_RE.match(str(k)):
            errors.append(p + "bad field name %r" % k)
        if not isinstance(v, (str, int, float, bool, list)) or len(json.dumps(v, ensure_ascii=False)) > 3000:
            errors.append(p + "bad value of %s" % k)
    b = d.get("basis")
    if not isinstance(b, dict) or "enrichment_version" not in b or not b.get("fact_base_sha256") or \
            not b.get("card_sha256"):
        errors.append(p + "the versions it answers are missing (basis)")
    if not isinstance(d.get("automatic"), dict):
        errors.append(p + "the automatic result is not kept (automatic)")
    if not isinstance(d.get("grounds"), list):
        errors.append(p + "the grounds (why it came to a person) are missing")
    if catalog and (d.get("catalog"), d.get("item_id")) != (catalog, iid):
        errors.append(p + "belongs to %s/%s" % (d.get("catalog"), d.get("item_id")))
    return errors


def decide(catalog, iid, decision, reviewer, comment="", changed=None, root=REPO, association=None, source="cli",
           at=None, cfg=None):
    """-> (ok, message). Appends one decision; never rewrites an earlier one."""
    cfg = cfg or load_config(root)[1]
    decision = str(decision or "").upper().replace("-", "_")
    if catalog not in E.CATALOGS or not ID_RE.match(str(iid or "")):
        return False, "unknown card %s/%s" % (catalog, iid)
    if not allowed("decide", association, cfg):
        return False, "%s may read the queue but not decide (roles in core/quality.json)" % reviewer
    if changed and not allowed("edit", association, cfg):
        return False, "%s may decide but not change the content (roles in core/quality.json)" % reviewer
    card = next((c for c in cards(catalog, root) if c.get("id") == iid), None)
    rec = E.get_record(catalog, iid, root) if card else None
    if not card or not rec:
        return False, "%s/%s: %s" % (catalog, iid, "no such card" if not card else "no evidence record")
    at = at or E.now_ts()
    decs = load_decisions(catalog, iid, root)
    why, notes = reasons(rec, card)
    eff = effective(rec, card, decs)
    qc = controller(rec)
    enr = D(rec.get("enrichment"))
    d = {"seq": len(decs) + 1, "item_id": iid, "catalog": catalog, "review_version": REVIEW_VERSION,
         "reviewer": str(reviewer or "").strip(), "role": association, "source": source, "at": at,
         "decision": decision, "comment": str(comment or "").strip()[:2000], "changed_fields": changed or {},
         "grounds": ["%s: %s" % (k, t) for k, t in why + notes],
         "basis": basis(rec, card),
         "reports": {"enrichment": {"version": enr.get("version"), "model_version": enr.get("model_version"),
                                    "prompt_version": enr.get("prompt_version")},
                     "fact_check": {k: (current(rec, "fact_check") or {}).get(k)
                                    for k in ("version", "status", "checker_version", "model_version")},
                     "seo": {k: (current(rec, "seo") or {}).get(k) for k in ("version", "status", "reviewer_version")},
                     "controller": {k: qc.get(k) for k in ("decision", "checked_at", "pipeline_version")}},
         "automatic": {"decision": eff["automatic"], "score": D(qc.get("score")).get("total"),
                       "blocking": [f.get("kind") for f in L(qc.get("blocking"))]}}
    errors = validate_decision(d, catalog, iid)
    if errors:
        return False, "; ".join(errors)
    path = decisions_path(catalog, iid, root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps({"schema_version": 1, "item_id": iid, "catalog": catalog, "decisions": decs + [d]},
                           indent=2, ensure_ascii=False) + "\n")
    msg = "%s/%s: %s by %s" % (catalog, iid, decision, d["reviewer"])
    if decision in ("APPROVE", "APPROVE_WITH_EDITS") and eff.get("by") == "rule":
        msg += " (recorded, but the card stays rejected: %s)" % ", ".join(
            f.get("kind") for f in L(qc.get("blocking")) if f.get("kind") in HARD)
    return True, msg


# ---------------------------------------------------------------- GitHub comment commands
CMD_RE = re.compile(r"^\s*/review\s+(\S+)\s+(\S+)\s+(\S+)[ \t]*(.*)$")


def parse_comment(body):
    """'/review <catalog> <id> <decision> [field=value ... --] comment' per line -> [commands] / [errors]."""
    cmds, errors = [], []
    for line in str(body or "").splitlines():
        m = CMD_RE.match(line)
        if not m:
            continue
        cat, iid, dec, rest = m.groups()
        dec = dec.upper().replace("-", "_")
        changed, comment = {}, rest.strip()
        if dec == "APPROVE_WITH_EDITS":
            left, sep, right = rest.partition(" -- ")
            try:
                toks = shlex.split(left)
            except ValueError as e:
                errors.append("%s: %s" % (line[:80], e))
                continue
            bad = [t for t in toks if "=" not in t]
            if bad and not sep:
                errors.append("%s: write the edits as field=\"value\" and the comment after ' -- '" % line[:80])
                continue
            changed = dict(t.split("=", 1) for t in toks if "=" in t)
            comment = right.strip()
        cmds.append({"catalog": cat, "id": iid, "decision": dec, "changed": changed, "comment": comment})
    return cmds, errors


def apply_comment(body, reviewer, association, source, root=REPO, at=None):
    cfg = load_config(root)[1]
    cmds, errors = parse_comment(body)
    lines = ["❌ " + e for e in errors]
    for c in cmds:
        ok, msg = decide(c["catalog"], c["id"], c["decision"], reviewer, c["comment"], c["changed"], root,
                         association, source, at, cfg)
        lines.append(("✅ " if ok else "❌ ") + msg)
    if not cmds and not errors:
        lines.append("❌ no command: write /review <catalog> <id> <decision> <comment>")
    return all(x.startswith("✅") for x in lines), lines


# ---------------------------------------------------------------- the queue and the packets (spec 9.2, 9.5)
def items(root=REPO, cfg=None):
    cfg = cfg or load_config(root)[1]
    out = []
    for cat in sorted(E.CATALOGS):
        by_id = {c.get("id"): c for c in cards(cat, root)}
        d = os.path.join(root, E.STORE, cat)
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            try:
                rec = E.load_record(os.path.join(d, n))
            except (OSError, ValueError):
                continue
            card = by_id.get(rec.get("item_id"))
            if not isinstance(card, dict):
                continue
            decs = load_decisions(cat, rec.get("item_id"), root)
            st = state(rec, card, decs)
            if st not in ("open", "deferred"):
                continue
            why, notes = reasons(rec, card)
            qc = controller(rec)
            out.append({"catalog": cat, "id": rec.get("item_id"), "name": card.get("name_en") or card.get("name"),
                        "state": st, "reasons": why, "notes": notes, "automatic": qc.get("decision"),
                        "score": D(qc.get("score")).get("total"), "since": qc.get("checked_at") or
                        D(rec.get("enrichment")).get("created_at"), "rec": rec, "card": card, "decs": decs})
    out.sort(key=lambda x: (x["state"] != "open", str(x["since"] or "")))
    return out[:int(cfg.get("max_items", 50))]


def esc(s, n=400):
    s = re.sub(r"\s+", " ", str("" if s is None else s)).strip()[:n]
    return s.replace("|", "\\|").replace("<", "&lt;").replace("`", "'")


def text_lines(lang_block):
    """A text version as readable lines: section: text."""
    out = []
    for k, v in D(lang_block).items():
        if k == "language":
            continue
        for x in (v if isinstance(v, list) else [v]):
            t = D(x).get("text") if isinstance(x, dict) else x
            if t:
                out.append("%s: %s" % (k, re.sub(r"\s+", " ", str(t)).strip()))
    return out


def packet(it):
    rec, card, cat = it["rec"], it["card"], it["catalog"]
    enr, qc = D(rec.get("enrichment")), controller(rec)
    fc, sr = current(rec, "fact_check") or {}, current(rec, "seo") or {}
    w = ["# %s (%s/%s)" % (esc(it["name"], 120), cat, it["id"]), ""]
    w.append("**Состояние:** %s · автоматическое решение: **%s** (оценка %s) · текст версии %s" % (
        "отложено" if it["state"] == "deferred" else "ждёт решения", it["automatic"] or "ещё нет",
        it["score"] if it["score"] is not None else "—", enr.get("version") or "—"))
    w += ["", "## Почему на проверке"]
    w += ["- **%s** — %s" % (REASON_RU.get(k, k), esc(t)) for k, t in it["reasons"]]
    w += ["- _заметка:_ %s — %s" % (REASON_RU.get(k, k), esc(t)) for k, t in it["notes"]]
    w += ["", "## Как решить", "Напишите комментарий в этом PR (одна строка — одно решение):", "", "```",
          "/review %s %s approve <комментарий>" % (cat, it["id"]),
          "/review %s %s request_revision <что исправить>" % (cat, it["id"]),
          "/review %s %s reject <почему>" % (cat, it["id"]),
          "/review %s %s need_more_evidence <каких данных не хватает>" % (cat, it["id"]),
          "/review %s %s defer <почему>" % (cat, it["id"]),
          '/review %s %s approve_with_edits desc_ru="новый текст" -- <комментарий>' % (cat, it["id"]), "```",
          "Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).",
          "", "## Исходная карточка", "```json",
          json.dumps(card, indent=2, ensure_ascii=False).replace("```", "'''")[:4000], "```"]
    w += ["", "## Новая версия (текст %s, %s, %s)" % (enr.get("version") or "—", enr.get("status") or "—",
                                                       enr.get("prompt_version") or "—")]
    langs = D(enr.get("languages"))
    for lang in ("en", "ru", "uk"):
        ls = text_lines(langs.get(lang))
        if ls:
            w += ["", "**%s**" % lang.upper()] + ["- " + esc(x, 600) for x in ls]
    w += ["", "## Отличия"]
    prev = L(enr.get("previous"))
    old = text_lines(D(D(prev[0]).get("languages")).get("en")) if prev else []
    new = text_lines(langs.get("en"))
    if old:
        diff = list(difflib.unified_diff(old, new, "версия %s" % D(prev[0]).get("version"),
                                         "версия %s" % enr.get("version"), lineterm="", n=0))
        w += ["```diff"] + [x.replace("```", "'''")[:600] for x in diff[:80]] + ["```"] if diff else \
            ["Текст EN не изменился."]
    else:
        w.append("Предыдущей версии текста нет. Описание в карточке сейчас: «%s»" % esc(card.get("desc_ru") or
                                                                                      card.get("desc_en"), 600))
    w += ["", "## Источники", "| id | адрес | тип | HTTP | проверен |", "|---|---|---|---|---|"]
    snippets = {}
    for s in L(rec.get("sources")):
        w.append("| %s | %s | %s | %s | %s |" % (esc(s.get("id"), 20), esc(s.get("url"), 200), esc(s.get("type"), 30),
                                                 esc(s.get("http_status"), 5), esc(s.get("last_checked_at"), 20)))
        for sn in L(s.get("snippets")):
            snippets["%s#%s" % (s.get("id"), sn.get("id"))] = sn.get("text")
    w += ["", "## Факты и подтверждающие фрагменты"]
    for c in L(rec.get("claims")):
        ev = "; ".join("«%s»" % esc(snippets.get(r, r), 200) for r in (c.get("evidence") or [])[:2]
                       if isinstance(r, str))
        w.append("- `%s` = %s — **%s** %s" % (esc(c.get("field"), 40), esc(json.dumps(c.get("value"),
                                                                                       ensure_ascii=False), 120),
                                             esc(c.get("status"), 30), ev))
    if L(rec.get("conflicts")):
        w += ["", "## Конфликты источников"]
        w += ["- `%s`: %s%s" % (esc(c.get("field"), 40), esc(json.dumps(c.get("values"), ensure_ascii=False), 300),
                                " (решён)" if c.get("resolved_at") else "") for c in L(rec.get("conflicts"))]
    w += ["", "## Проверка фактов", "Статус: **%s** (версия %s, %s)" % (fc.get("status") or "нет для этой версии",
                                                                      fc.get("version") or "—",
                                                                      fc.get("model_version") or "—")]
    for s in L(fc.get("statements")) + L(fc.get("card_description")):
        if s.get("status") != "VERIFIED":
            w.append("- %s **%s** (%s): %s" % (esc(s.get("id"), 30), esc(s.get("status"), 20), esc(s.get("type"), 30),
                                               esc(s.get("text"), 300)))
    w += ["", "## SEO-проверка", "Статус: **%s** (версия %s)" % (sr.get("status") or "нет для этой версии",
                                                               sr.get("version") or "—")]
    for key, title in (("critical_errors", "ошибка"), ("human_review", "человеку"), ("warnings", "замечание")):
        for x in (sr.get(key) if isinstance(sr.get(key), list) else [])[:8]:
            w.append("- %s: %s" % (title, esc(D(x).get("text") or D(x).get("kind") if isinstance(x, dict) else x)))
    w += ["", "## Контроль качества", "Решение: **%s**, оценка %s, %s" % (
        qc.get("decision") or "—", D(qc.get("score")).get("total"), qc.get("checked_at") or "—")]
    for f in L(qc.get("blocking")):
        w.append("- блокирует [%s %s → %s]: %s" % (f.get("group"), f.get("kind"), f.get("route"), esc(f.get("text"))))
    for f in L(qc.get("warnings")):
        w.append("- замечание [%s %s]: %s" % (f.get("group"), f.get("kind"), esc(f.get("text"))))
    w += ["", "## История"]
    for h in L(rec.get("history"))[-10:]:
        w.append("- %s %s: %s" % (esc(h.get("at"), 20), esc(h.get("event"), 30), esc(h.get("reason"), 200)))
    for p in L(qc.get("previous")):
        w.append("- раньше: решение %s (%s)" % (esc(p.get("decision"), 30), esc(p.get("checked_at"), 20)))
    for d in it["decs"]:
        w.append("- человек %s: %s (%s) — %s" % (esc(d.get("reviewer"), 40), esc(d.get("decision"), 30),
                                                 esc(d.get("at"), 20), esc(d.get("comment"), 200)))
    return "\n".join(w) + "\n"


def write_queue(root=REPO, cfg=None):
    """quality/review/QUEUE.md + one packet per card (old packets removed) -> the items."""
    its = items(root, cfg)
    d = os.path.join(root, DIR, "items")
    os.makedirs(d, exist_ok=True)
    keep = set()
    for it in its:
        name = "%s--%s.md" % (it["catalog"], it["id"])
        keep.add(name)
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write(packet(it))
    for n in os.listdir(d):
        if n.endswith(".md") and n not in keep:
            os.remove(os.path.join(d, n))
    with open(os.path.join(root, DIR, "QUEUE.md"), "w", encoding="utf-8") as f:
        f.write(queue_md(its))
    return its


def queue_md(its):
    w = ["# Очередь ручной проверки", "",
         "Карточки, по которым автоматические проверки не могут решить сами. Подробности — в файле карточки, "
         "решение — комментарием `/review <каталог> <id> <решение> <комментарий>` в PR очереди.", ""]
    if not its:
        return "\n".join(w + ["Сейчас очередь пуста."]) + "\n"
    w += ["| Карточка | Каталог | Почему | Авто | Состояние |", "|---|---|---|---|---|"]
    for it in its:
        w.append("| [%s](items/%s--%s.md) | %s | %s | %s | %s |" % (
            esc(it["name"], 80), it["catalog"], it["id"], it["catalog"],
            esc("; ".join(REASON_RU.get(k, k) for k, _ in it["reasons"][:3]), 300), it["automatic"] or "—",
            "отложено" if it["state"] == "deferred" else "ждёт"))
    return "\n".join(w) + "\n"


def summary(its):
    s = {"open": sum(1 for x in its if x["state"] == "open"), "deferred": sum(1 for x in its if x["state"] ==
                                                                                 "deferred"),
         "items": [{"catalog": x["catalog"], "id": x["id"], "name": x["name"], "state": x["state"],
                    "reasons": [k for k, _ in x["reasons"]]} for x in its]}
    return s


# ---------------------------------------------------------------- check / show
def check(root=REPO):
    """Every decision file is valid, append-only numbered and in time order."""
    errors, n = [], 0
    base = os.path.join(root, DIR, "decisions")
    for cat in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        for fn in sorted(os.listdir(os.path.join(base, cat))):
            p = "%s/%s: " % (cat, fn)
            iid = fn[:-5] if fn.endswith(".json") else fn
            if cat not in E.CATALOGS or not fn.endswith(".json"):
                errors.append(p + "unexpected file")
                continue
            try:
                with open(os.path.join(base, cat, fn), encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError) as e:
                errors.append(p + "not JSON: %s" % e)
                continue
            decs = data.get("decisions") if isinstance(data, dict) else None
            if not isinstance(decs, list) or not decs:
                errors.append(p + "no decisions list")
                continue
            last = ""
            for i, d in enumerate(decs, 1):
                n += 1
                if not isinstance(d, dict):
                    errors.append(p + "decision %d is not an object" % i)
                    continue
                errors += [p + e for e in validate_decision(d, cat, iid, i)]
                if d.get("seq") != i:
                    errors.append(p + "decision %d: numbering broken (an earlier decision removed?)" % i)
                if str(d.get("at") or "") < last:
                    errors.append(p + "decision %d: earlier than the one before" % i)
                last = str(d.get("at") or "")
    return n, errors


def show(catalog, iid, root=REPO):
    card = next((c for c in cards(catalog, root) if c.get("id") == iid), None)
    rec = E.get_record(catalog, iid, root) if card else None
    if not rec:
        print("no card / evidence record %s/%s" % (catalog, iid))
        return 1
    decs = load_decisions(catalog, iid, root)
    eff = effective(rec, card, decs)
    why, notes = reasons(rec, card)
    print("%s/%s: %s; automatic %s, person %s -> %s%s" % (
        catalog, iid, state(rec, card, decs) or "no review needed", eff["automatic"],
        (eff["human"] or {}).get("decision"), eff["decision"], " (may publish)" if eff["may_publish"] else ""))
    for k, t in why + notes:
        print("  %s: %s" % (k, t))
    for d in decs:
        print("  #%s %s %s by %s: %s%s" % (d.get("seq"), d.get("at"), d.get("decision"), d.get("reviewer"),
                                         d.get("comment"), "" if answers(d, rec, card) else " (older version)"))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=REPO)
    sub = ap.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("queue")
    q.add_argument("--write", action="store_true", help="write quality/review/QUEUE.md and the packets")
    q.add_argument("--json", action="store_true")
    q.add_argument("--body", default="", help="also write the queue PR description here")
    d = sub.add_parser("decide")
    d.add_argument("--catalog", required=True, choices=sorted(E.CATALOGS))
    d.add_argument("--id", required=True)
    d.add_argument("--decision", required=True, type=str.upper, choices=DECISIONS)
    d.add_argument("--reviewer", required=True)
    d.add_argument("--comment", default="")
    d.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE")
    c = sub.add_parser("comment")
    c.add_argument("--body-env", required=True, help="environment variable holding the comment text")
    c.add_argument("--reviewer", required=True)
    c.add_argument("--association", required=True)
    c.add_argument("--source", default="")
    c.add_argument("--out", default="")
    s = sub.add_parser("show")
    s.add_argument("catalog", choices=sorted(E.CATALOGS))
    s.add_argument("item_id")
    sub.add_parser("check")
    a = ap.parse_args(argv)
    on, cfg = load_config(a.root)
    if a.cmd == "check":
        n, errors = check(a.root)
        for e in errors:
            print("ERROR " + e)
        print("Human review: %d decisions, %d errors" % (n, len(errors)))
        return 1 if errors else 0
    if a.cmd == "show":
        return show(a.catalog, a.item_id, a.root)
    if a.cmd == "decide":
        changed = dict(x.split("=", 1) for x in a.set if "=" in x)
        ok, msg = decide(a.catalog, a.id, a.decision, a.reviewer, a.comment, changed, a.root, cfg=cfg)
        print(msg)
        if ok and os.path.isfile(os.path.join(a.root, DIR, "QUEUE.md")):
            write_queue(a.root, cfg)
        return 0 if ok else 1
    if a.cmd == "comment":
        ok, lines = apply_comment(os.environ.get(a.body_env, ""), a.reviewer, a.association, a.source or "github",
                                  a.root)
        write_queue(a.root, cfg)
        text = "\n".join(lines)
        print(text)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                f.write(text + "\n")
        return 0
    # queue
    if not on or not cfg.get("enabled", True):
        print("human review: switched off in core/quality.json")
        print("HR_SUMMARY " + json.dumps({"disabled": True}))
        return 0
    its = write_queue(a.root, cfg) if a.write else items(a.root, cfg)
    s = summary(its)
    if a.body:
        with open(a.body, "w", encoding="utf-8") as f:
            f.write("Очередь ручной проверки (Human Review, этап 8): ждут решения — %d, отложено — %d.\n\n"
                    "Как решить: откройте файл карточки в `quality/review/items/`, затем напишите комментарий "
                    "`/review <каталог> <id> <решение> <комментарий>`. Решения: approve, approve_with_edits, "
                    "request_revision, reject, need_more_evidence, defer. Они вступают в силу после слияния PR.\n\n"
                    % (s["open"], s["deferred"]) + queue_md(its).split("\n", 2)[2])
    if a.json:
        print("HR_SUMMARY " + json.dumps(s, ensure_ascii=False))
    else:
        for it in s["items"]:
            print("%s/%s %s: %s" % (it["catalog"], it["id"], it["state"], ", ".join(it["reasons"])))
        print("Human review: %d waiting, %d deferred" % (s["open"], s["deferred"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
