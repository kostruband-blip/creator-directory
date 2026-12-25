#!/usr/bin/env python3
"""Evidence Recovery — dry-run переобработка шести six-cards-03 кандидатов.

Сравнивает OLD (исходную six-cards-03) и NEW (Evidence Recovery Fix #1/#6)
логику числовой проверки `_assess_one` по реальным evidence-store-bundle.json
и semantic-assessments.json из server-status (raw/rejected/<slug>/<ts>/).

Классификация claim-ов:
- recovered     — OLD: missing_numbers_in_excerpt → NEW: число найдено
                  (доказательство восстановлено; вердикт от семантики)
- still_missing — и OLD и NEW: число реально отсутствует в excerpt
- new_error     — OLD: было, NEW: пропало (сдаление, должно быть 0/редко)
- unchanged     — и OLD и NEW: число есть

Также для minecraft анализируется dropped-claims.json: bad_category
(`subscription` / `feature`) → Fix #3 маппинг category.

Использование: python3 scripts/dry_run_evidence_recovery.py <dir-with-slugs>
(без сетевых вызовов — работа по скачанным локальным файлам).
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.semantic_verifier import _normalize_numbers

OLD_NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")


def old_missing_numbers(statement: str, excerpt: str) -> set[str]:
    """ORIGINAL six-cards-03 логика (до Fix #1)."""
    ex_nums = {n.replace(",", "") for n in OLD_NUM_RE.findall(excerpt)}
    st_nums = {n.replace(",", ".") for n in OLD_NUM_RE.findall(statement)}
    ex_norm = {n.replace(",", ".") for n in ex_nums}
    return st_nums - ex_norm


def classify_claim(statement: str, excerpt: str) -> str:
    old_miss = old_missing_numbers(statement, excerpt)
    new_miss = _normalize_numbers(statement) - _normalize_numbers(excerpt)
    if old_miss and not new_miss:
        return "recovered"
    if old_miss and new_miss:
        return "still_missing"
    if not old_miss and new_miss:
        return "new_error"
    return "unchanged"


def analyze_slug(slug: str, slug_dir: Path) -> dict:
    bundle_path = slug_dir / "evidence-store-bundle.json"
    ass_path = slug_dir / "semantic-assessments.json"
    result = {
        "slug": slug,
        "claims_total": 0,
        "recovered": [],
        "still_missing": [],
        "new_error": [],
        "unchanged": 0,
        "old_inconclusive_numbers": 0,
        "assessments_verdicts": {},
    }
    if not bundle_path.exists():
        result["error"] = "bundle missing"
        return result
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    claims = bundle.get("claims") or []
    ev_map = {e["id"]: e["excerpt"] for e in bundle.get("evidence") or []}

    assessments = {}
    if ass_path.exists():
        try:
            data = json.loads(ass_path.read_text(encoding="utf-8"))
            assessments = data.get("assessments") or {}
        except json.JSONDecodeError:
            pass

    for c in claims:
        statement = str(c.get("statement") or "")
        excerpt = " ".join(ev_map.get(i, "") for i in c.get("evidenceIds") or [])
        cls = classify_claim(statement, excerpt)
        result["claims_total"] += 1
        rec = assessments.get(c.get("id")) or {}
        verdict = rec.get("verdict")
        result["assessments_verdicts"][str(c.get("id"))] = verdict
        if verdict == "entailed" and cls == "new_error":
            result["new_error"].append({"id": c.get("id"), "statement": statement, "excerpt": excerpt})
        if cls == "recovered":
            result["recovered"].append({
                "id": c.get("id"),
                "category": c.get("category"),
                "statement": statement[:120],
                "old_verdict": verdict,
            })
        elif cls == "still_missing":
            result["still_missing"].append({
                "id": c.get("id"),
                "statement": statement[:120],
                "excerpt": excerpt[:120],
            })
        elif cls == "unchanged":
            result["unchanged"] += 1
        if verdict == "inconclusive" and str(rec.get("reason") or "").startswith("missing_numbers_in_excerpt"):
            result["old_inconclusive_numbers"] += 1
    return result


def analyze_dropped_claims(slug_dir: Path) -> dict:
    """Fix #3: bad_category (subscription/feature) из stage1-drop."""
    dropped_path = slug_dir / "dropped-claims.json"
    if not dropped_path.exists():
        return {}
    data = json.loads(dropped_path.read_text(encoding="utf-8"))
    claims = data if isinstance(data, list) else (data.get("claims") or [])
    bad = [c for c in claims if isinstance(c, dict) and c.get("category") not in
           {"capability", "limit", "pricing", "audience", "alternative", "caveat"}]
    return {
        "total_dropped": len(claims),
        "bad_category": [{"category": c.get("category"), "statement": str(c.get("statement") or "")[:100]} for c in bad],
    }


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: dry_run_evidence_recovery.py <dir-with-slugs>", file=sys.stderr)
        return 2
    base = Path(sys.argv[1])
    slugs = sorted(p.name for p in base.iterdir() if p.is_dir())
    report = []
    for slug in slugs:
        r = analyze_slug(slug, base / slug)
        dropped = analyze_dropped_claims(base / slug)
        if dropped:
            r["dropped_claims"] = dropped
        report.append(r)

    print("=" * 72)
    print("Evidence Recovery dry-run — OLD (six-cards-03) vs NEW (Fix #1/#6)")
    print("=" * 72)
    total_recovered = 0
    total_new_error = 0
    for r in report:
        print(f"\n[{r['slug']}] claims={r['claims_total']} "
              f"old_inconclusive_numbers={r['old_inconclusive_numbers']} "
              f"recovered={len(r['recovered'])} still_missing={len(r['still_missing'])} "
              f"new_error={len(r['new_error'])} unchanged={r['unchanged']}")
        for item in r["recovered"][:8]:
            print(f"  RECOVERED  [{item['category']}] {item['statement']}  (old_verdict={item['old_verdict']})")
        for item in r["still_missing"][:5]:
            print(f"  STILL-MISS {item['statement']}")
        for item in r["new_error"][:5]:
            print(f"  NEW-ERROR  {item['statement']}")
        if r.get("dropped_claims"):
            d = r["dropped_claims"]
            print(f"  dropped-claims: total={d['total_dropped']} bad_category={len(d['bad_category'])}")
            for b in d["bad_category"][:5]:
                print(f"    BAD-CAT  category={b['category']} -> mapping {b['category']} (Fix #3) | {b['statement']}")
        total_recovered += len(r["recovered"])
        total_new_error += len(r["new_error"])

    print("\n" + "=" * 72)
    print(f"TOTAL recovered={total_recovered} new_error={total_new_error}")
    print("=" * 72)
    out_path = ROOT / "docs" / "evidence-recovery-dryrun.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
