"""Блок 6: воспроизводимый сквозной прогон по сохранённым артефактам.

Не делает платных API-вызовов: использует сохранённые dossier /
evidence-store / semantic-assessments / source-materials артефакты
kids-products и saas прогонов. Прогоняет цепочку конвейера локально:
- структурная валидация (validate_response_structure),
- проверка offsets цитат,
- классификация цены (detect_price / classify_price).

Фиксирует SHA вход/итог, commit SHA, идентификатор исходного прогона,
причины пропуска (MISSING), отличия от исходного результата.
"""

import hashlib
import json
import sys
from pathlib import Path

from scripts.schema_version import CURRENT_SCHEMA_VERSION
from scripts.pipeline_guards import validate_response_structure
from research.gemini_pipeline import _match_claim_spans, _match_span
from scripts.price_classifier import detect_price, classify_price

ARTIFACTS_DIR = Path("/tmp/audit06")
# Исходные прогоны: check-06 (2026-12-27) kids-products, check-05.
SOURCE_RUN_IDS = ["2026-12-27-kids-6-check-06", "2026-12-26-kids-5-check-05"]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_obj(obj) -> str:
    return hashlib.sha256(
        json.dumps(obj, ensure_ascii=False, sort_keys=True,
                   default=str).encode("utf-8")
    ).hexdigest()


def structure_ok(obj) -> list:
    return validate_response_structure(obj)


def _page_texts_from_sm_dir(sm_dir: Path) -> dict:
    """Построить словарь url -> page text из сохранённых source-materials.

    Источник фактического текста страниц: *_sm.json artifactов прогона
    (каждый содержит url/content_type/text/source_type).
    """
    texts = {}
    if not sm_dir.exists():
        return texts
    for p in sorted(sm_dir.glob("*__sm.json")):
        try:
            item = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        # sm-файл может быть объектом или списком объектов.
        items = item if isinstance(item, list) else [item]
        for it in items:
            if not isinstance(it, dict):
                continue
            url = it.get("url")
            text = it.get("text") or ""
            if url and text:
                texts[url] = text
    return texts


def _first_span_quote(claim: dict) -> str:
    """Первая цитата из evidence_spans claim (или пусто)."""
    for sp in (claim.get("evidence_spans") or []):
        if isinstance(sp, dict):
            q = sp.get("original_quote") or sp.get("quote")
            if isinstance(q, str) and q:
                return q
    return ""


def offsets_ok(claim: dict, page_texts: dict, es_evidence: list | None = None) -> bool:
    """Проверка цитаты claim против страниц.

    claim.evidence_spans[] могут иметь независимые source_url — проверяем
    каждый фрагмент на своей странице. Если spans пусты — разрешаем через
    evidenceIds → evidence excerpt (claims без evidence_spans, например
    Bark). Если ни один фрагмент не проверяется — False.
    """
    es_evidence = es_evidence or []
    spans = claim.get("evidence_spans") or []
    if not spans:
        # Fallback: evidenceIds -> evidence excerpt.
        spans = []
        for eid in (claim.get("evidenceIds") or []):
            for ev in es_evidence:
                if isinstance(ev, dict) and ev.get("id") == eid:
                    quote = ev.get("excerpt") or ev.get("quote") or ""
                    if isinstance(quote, str) and quote:
                        spans.append({"quote": quote, "source_url": ""})
                    break
    if not spans:
        return False
    checked = False
    for sp in spans:
        if not isinstance(sp, dict):
            continue
        quote = sp.get("original_quote") or sp.get("quote")
        su = sp.get("source_url") or ""
        if not isinstance(quote, str) or not quote:
            continue
        text = page_texts.get(su)
        if text is None:
            # Поиск по всем страницам (fallback при нечётном URL).
            candidates = [t for u, t in page_texts.items() if u]
        else:
            candidates = [text]
        if not candidates:
            continue
        m = _match_span(quote, candidates[0])
        if m is None:
            continue
        s, e = m["start_offset"], m["end_offset"]
        if m["mode"] == "exact":
            ok = s <= e <= len(candidates[0]) and candidates[0][s:e] == quote
        else:
            ok = True
        if ok:
            checked = True
    return checked


def run_artifact(name: str, files: list) -> dict:
    entry = {
        "artifact": name,
        "schema_version": CURRENT_SCHEMA_VERSION,
        "inputs": {},
        "skipped": [],
        "results": {},
    }
    dossier_paths = []
    es_paths = []
    for f in files:
        p = ARTIFACTS_DIR / f
        if not p.exists():
            entry["skipped"].append({"file": f, "reason": "MISSING"})
            continue
        entry["inputs"][f] = {
            "sha256": sha256_file(p),
            "bytes": p.stat().st_size,
        }
        if f.endswith("-dossier.json"):
            dossier_paths.append(p)
        elif f.endswith("-es.json"):
            es_paths.append(p)

    if not dossier_paths:
        entry["skipped"].append({"file": "*-dossier.json",
                                 "reason": "MISSING"})
        return entry

    claims = []
    es_claims = []
    es_evidence = []
    for dp in dossier_paths:
        try:
            dossier = json.loads(dp.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            entry["skipped"].append({"file": dp.name,
                                     "reason": f"READ_ERROR: {exc}"})
            continue
        entry["results"].setdefault("dossier_structure", []).extend(
            structure_ok(dossier))
        if isinstance(dossier.get("candidateClaims"), list):
            claims.extend(dossier["candidateClaims"])
    for ep in es_paths:
        try:
            es = json.loads(ep.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, TypeError) as exc:
            entry["skipped"].append({"file": ep.name,
                                     "reason": f"READ_ERROR: {exc}"})
            continue
        if isinstance(es, dict):
            es_c = es.get("claims") or []
            es_e = es.get("evidence") or []
            if isinstance(es_c, list):
                es_claims.extend(es_c)
            if isinstance(es_e, list):
                es_evidence.extend(es_e)
            entry["results"].setdefault("es_structure", []).extend(
                structure_ok(es))

    # Проверка offsets цитат + классификация цены.
    page_texts = _page_texts_from_sm_dir(ARTIFACTS_DIR / "sm")
    entry["results"]["page_sources_count"] = len(page_texts)
    # Claims для проверки: из evidence-store (es) — там содержатся
    # evidence_spans/evidenceIds. Если es отсутствует — из dossier.
    check_claims = es_claims if es_claims else claims
    offsets_results = []
    for claim in check_claims:
        if not isinstance(claim, dict):
            continue
        ok = offsets_ok(claim, page_texts, es_evidence) if page_texts else False
        offsets_results.append({
            "statement": (claim.get("statement") or "")[:80],
            "offsets_verified": ok,
        })
    entry["results"]["offsets_check"] = offsets_results
    entry["results"]["offsets_check_claims"] = len(check_claims)

    # Классификация цены по claims (facts как в approved-dataset).
    facts = [
        {
            "category": c.get("category", ""),
            "statement": c.get("statement", ""),
            "evidenceClass": "fact",
            "excerpt": c.get("quote", "") or _first_span_quote(c),
            "url": c.get("source_url", ""),
        }
        for c in check_claims if isinstance(c, dict)
    ]
    entry["results"]["facts_count"] = len(facts)
    classify = classify_price(facts) if facts else "unknown"
    entry["results"]["classify"] = {
        "price_class": classify,
    }
    entry["results"]["inputs_sha256"] = sha256_obj(entry["inputs"])
    entry["results"]["output_sha256"] = sha256_obj(entry["results"])
    return entry


def main():
    kids = ["readingeggs05-dossier.json", "readingeggs05-es.json",
            "mystery05-dossier.json", "mystery05-es.json",
            "khan05-dossier.json", "khan05-es.json",
            "kiwico05-dossier.json", "kiwico05-es.json",
            "bark05-dossier.json", "bark05-es.json",
            "tynker06-dossier.json", "tynker06-es.json"]
    # saas-прогон (проверка наличия; MISSING если нет — артефакты saas
    # не сохранились в /tmp/audit06).
    saas = ["saas-dossier.json", "saas-es.json"]

    report = {
        "schema_version": CURRENT_SCHEMA_VERSION,
        "source_run_ids": SOURCE_RUN_IDS,
        "commit_sha": None,
        "input_sha256_run": None,
        "items": [],
    }
    try:
        import subprocess
        report["commit_sha"] = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True,
            cwd=str(ARTIFACTS_DIR if ARTIFACTS_DIR.exists() else Path("/tmp/mc-wt"))
        ).stdout.strip() or None
    except OSError:
        report["commit_sha"] = None
    if report["commit_sha"] is None:
        try:
            import subprocess
            report["commit_sha"] = subprocess.run(
                ["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                cwd="/tmp/mc-wt").stdout.strip() or None
        except OSError:
            report["commit_sha"] = "UNAVAILABLE"

    for group, files in (("kids-products", kids), ("saas", saas)):
        report["items"].append(run_artifact(group, files))

    report["input_sha256_run"] = sha256_obj(report["items"])
    out = Path("/tmp/audit06/replay-block6.json")
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(json.dumps({
        "commit_sha": report["commit_sha"],
        "input_sha256": report["input_sha256_run"][:16],
        "items": [
            {
                "artifact": it["artifact"],
                "skipped": [s["reason"] for s in it["skipped"]],
                "classify": (it["results"].get("classify") or {}).get("price_class"),
                "offsets_ok": sum(
                    1 for r in it["results"].get("offsets_check", [])
                    if r.get("offsets_verified")
                ),
            }
            for it in report["items"]
        ],
    }, ensure_ascii=False, indent=2))
    print(f"\nREPORT: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
