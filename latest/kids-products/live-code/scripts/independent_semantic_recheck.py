"""AUD-08: независимая семантическая перепроверка claims.

Модуль выполняет повторную проверку цепочки claim → evidence → quote →
source → страница БЕЗ использования сохранённого вердикта как основания.

Независимый (бесплатный, детерминированный) механизм:
1. Разрешение evidence: все evidenceIds существуют в evidence-store.
2. Разрешение source: evidence.sourceId существует в источниках bundle.
3. Разрешение страницы: source.url найден в source-materials прогона;
   конфликтующие версии одной страницы (разный нормализованный текст)
   фиксируются и исключают claim из подтверждения (подход AUD-05).
4. Присутствие цитаты: каждый excerpt найден в тексте страницы через
   производственную нормализацию `_fold_text`.
5. Числовая согласованность: числа statement обязаны присутствовать в
   excerpts (производственные `_normalize_numbers` / `_strip_thousands`).

Сравнение с сохранённым вердиктом — ОТДЕЛЬНЫЙ шаг, выполняемый ТОЛЬКО
после завершения независимого пересчёта. Отсутствие/порча
semantic-assessments.json не влияет на независимые результаты — это
структурное доказательство независимости (см.
tests/test_independent_semantic_recheck.py).

Граница честности (не имитируется): model-semantic суждение («entailed»/
«contradicted» как оценка смысла текста) получено в production платной
моделью и не может быть пересчитано бесплатным механизмом. Детерминированная
перепроверка подтверждает или опровергает опорную структуру вердикта
(цитата реально присутствует в источнике, числа statement выводимы из
excerpts, связи evidence→source→page целостны), но не заменяет модельную
оценку смысла. Сравнение фиксирует только детерминированные противоречия.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research.gemini_pipeline import _fold_text  # noqa: E402
from research.semantic_verifier import _normalize_numbers  # noqa: E402

ALLOWED = {"entailed", "inconclusive", "contradicted"}

# Структурные дефекты: stored verdict не может считаться опорным, если
# цепочка evidence → source → page → quote не восстанавливается.
STRUCTURAL_DEFECTS = {
    "unresolved_evidence",
    "unresolved_source",
    "unresolved_page",
    "conflicting_page_versions",
    "quote_not_in_page",
}


def _norm_url(u) -> str:
    return ((u or "")).strip().lower().rstrip("/")


def build_pages_index(source_materials: list) -> tuple[dict, set]:
    """Индекс страниц по нормализованному URL + конфликтующие версии.

    Возвращает (pages_by_url, conflicting_urls). Конфликт версий: один
    нормализованный URL встречается с разным нормализованным текстом —
    такие страницы исключаются из подтверждения цитат (AUD-05).
    """
    pages: dict[str, list[str]] = {}
    for rec in source_materials or []:
        if not isinstance(rec, dict):
            continue
        url = _norm_url(rec.get("url"))
        if not url:
            continue
        pages.setdefault(url, []).append(str(rec.get("text") or ""))
    conflicting = set()
    for url, texts in pages.items():
        folded = {_fold_text(t) for t in texts if t}
        if len(folded) > 1:
            conflicting.add(url)
    return pages, conflicting


def recheck_claim(claim: dict, ev_map: dict, src_map: dict,
                  pages_by_url: dict, conflicting_urls: set) -> dict:
    """Независимая проверка одного claim. Хранённый verdict НЕ читается.

    Возвращает структуру независимых фактов (resolution + quote presence +
    numeric consistency) и итоговый статус независимой проверки.
    """
    res = {
        "missing_evidence_ids": [],
        "missing_source_ids": [],
        "unresolved_urls": [],
        "conflicting_page_versions": False,
        "quotes_missing_in_page": [],
        "missing_numbers": [],
    }
    eids = [e for e in (claim.get("evidenceIds") or []) if isinstance(e, str)]
    excerpts = []
    for eid in eids:
        ev = ev_map.get(eid)
        if ev is None:
            res["missing_evidence_ids"].append(eid)
            continue
        src = src_map.get(ev.get("sourceId"))
        if src is None:
            res["missing_source_ids"].append(ev.get("sourceId"))
            continue
        url = _norm_url(src.get("url"))
        page_texts = pages_by_url.get(url)
        if not page_texts:
            res["unresolved_urls"].append(src.get("url"))
            continue
        if url in conflicting_urls:
            res["conflicting_page_versions"] = True
            continue
        excerpt = str(ev.get("excerpt") or "")
        excerpts.append(excerpt)
        if len(excerpt) >= 10:
            folded_ex = _fold_text(excerpt)
            if not any(folded_ex and folded_ex in _fold_text(t)
                       for t in page_texts):
                res["quotes_missing_in_page"].append(excerpt[:120])
    # Числовая согласованность: все числа statement должны быть выводимы
    # из excerpts (производственное правило `_assess_one`, но вычисленное
    # здесь независимо — без сохранённого вердикта).
    missing = sorted(
        _normalize_numbers(str(claim.get("statement") or ""))
        - _normalize_numbers(" ".join(excerpts))
    )
    res["missing_numbers"] = missing

    if res["missing_evidence_ids"]:
        status = "unresolved_evidence"
    elif res["missing_source_ids"]:
        status = "unresolved_source"
    elif res["unresolved_urls"]:
        status = "unresolved_page"
    elif res["conflicting_page_versions"]:
        status = "conflicting_page_versions"
    elif res["quotes_missing_in_page"]:
        status = "quote_not_in_page"
    elif res["missing_numbers"]:
        status = "numbers_missing_from_excerpt"
    else:
        status = "ok"
    res["status"] = status
    return res


def independent_pass(bundle: dict, source_materials: list) -> dict:
    """Независимый проход по всем claims. Не читает semantic-assessments."""
    claims = [c for c in (bundle or {}).get("claims") or []
              if isinstance(c, dict) and c.get("id")]
    ev_map = {e.get("id"): e for e in (bundle or {}).get("evidence") or []
              if isinstance(e, dict) and e.get("id")}
    src_map = {s.get("id"): s for s in (bundle or {}).get("sources") or []
               if isinstance(s, dict) and s.get("id")}
    pages_by_url, conflicting_urls = build_pages_index(source_materials)
    results = {}
    for c in claims:
        results[c["id"]] = recheck_claim(c, ev_map, src_map,
                                         pages_by_url, conflicting_urls)
    summary = {
        "claims_total": len(claims),
        "ok": sum(1 for r in results.values() if r["status"] == "ok"),
        "numbers_missing_from_excerpt": sum(
            1 for r in results.values()
            if r["status"] == "numbers_missing_from_excerpt"),
        "structural_defects": sum(
            1 for r in results.values() if r["status"] in STRUCTURAL_DEFECTS),
        "conflicting_pages": len(conflicting_urls),
    }
    return {"results": results, "summary": summary}


def compare_with_stored(independent: dict, assessments_map: dict) -> dict:
    """Сравнение независимых результатов с сохранёнными вердиктами.

    Выполняется ТОЛЬКО после независимого прохода; хранённый вердикт
    используется исключительно как объект сравнения, не как основание.
    """
    comparison = {}
    counts = {
        "no_stored_verdict": 0,
        "invalid_stored_verdict": 0,
        "contradicted_by_structure": 0,
        "downgrade_required_missing_numbers": 0,
        "not_recomputable_free": 0,
        "consistent_deterministic": 0,
    }
    for cid, ind in independent["results"].items():
        stored = (assessments_map or {}).get(cid)
        if not isinstance(stored, dict) or not stored:
            cat = "no_stored_verdict"
        else:
            verdict = stored.get("verdict")
            if verdict not in ALLOWED:
                cat = "invalid_stored_verdict"
            elif ind["status"] in STRUCTURAL_DEFECTS:
                cat = "contradicted_by_structure"
            elif verdict == "entailed" and ind["missing_numbers"]:
                # Производственный numeric gate понизил бы entailed ->
                # inconclusive (missing_numbers_in_excerpt).
                cat = "downgrade_required_missing_numbers"
            elif verdict == "contradicted":
                # Противоречие смысла — model-суждение; бесплатный
                # механизм его не воспроизводит (не имитируем).
                cat = "not_recomputable_free"
            else:
                cat = "consistent_deterministic"
        comparison[cid] = cat
        counts[cat] = counts.get(cat, 0) + 1
    return {"categories": comparison, "counts": counts}


def recheck_run_dir(run_dir: Path, out_path: Path | None = None) -> dict:
    """Полная перепроверка run-директории: независимый проход + сравнение."""
    run_dir = Path(run_dir)
    bundle = json.loads(
        (run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    from scripts.schema_version import validate_artifact_version
    validate_artifact_version(bundle, "evidence-store")
    sm = json.loads(
        (run_dir / "source-materials.json").read_text(encoding="utf-8"))
    # Сравнительный шаг читается ПОСЛЕ независимых данных ниже — порядок
    # фиксирует независимость (в результатах independent нет вердиктов).
    assessments_path = run_dir / "semantic-assessments.json"
    assessments_map = {}
    stored_meta = None
    if assessments_path.exists():
        try:
            data = json.loads(assessments_path.read_text(encoding="utf-8"))
            assessments_map = data.get("assessments") or {}
            stored_meta = {"model": data.get("model"),
                           "counts": data.get("counts")}
        except (json.JSONDecodeError, OSError):
            assessments_map = {}
            stored_meta = {"error": "unreadable"}

    independent = independent_pass(bundle, sm)
    comparison = compare_with_stored(independent, assessments_map)
    report = {
        "run_dir": str(run_dir),
        "mechanism": "deterministic-free (quote presence, numeric "
                     "consistency, link integrity); model-semantic NOT "
                     "recomputed — paid model in production, not imitated",
        "stored_assessments_meta": stored_meta,
        "independent": independent,
        "comparison": comparison,
    }
    if out_path is None:
        out_path = run_dir / "independent-semantic-recheck.json"
    out_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    return report


def main() -> int:
    argv = sys.argv[1:]
    out_dir = None
    if "--out-dir" in argv:
        i = argv.index("--out-dir")
        out_dir = Path(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
    if not argv:
        print("usage: independent_semantic_recheck.py <run_dir>... [--out-dir DIR]")
        return 2
    rc = 0
    for d in argv:
        report = recheck_run_dir(Path(d),
                                 out_path=(out_dir / f"{Path(d).name}.json")
                                 if out_dir else None)
        s = report["independent"]["summary"]
        c = report["comparison"]["counts"]
        print(f"{d}: independent ok={s['ok']} nums_missing="
              f"{s['numbers_missing_from_excerpt']} structural="
              f"{s['structural_defects']} | comparison "
              f"consistent={c.get('consistent_deterministic', 0)} "
              f"downgrade={c.get('downgrade_required_missing_numbers', 0)} "
              f"contradicted={c.get('contradicted_by_structure', 0)} "
              f"no_stored={c.get('no_stored_verdict', 0)}")
        if s["structural_defects"] or c.get("contradicted_by_structure"):
            rc = 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
