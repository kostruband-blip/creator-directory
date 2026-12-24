import json
import os
import re
import sys
from pathlib import Path
from research.gemini_dispatcher import generate_content

ALLOWED = {"entailed", "inconclusive", "contradicted"}

# Чанк размер для одного вызова generate_content. 8-10 claim на вызов keeps
# ответ в пределах max_output_tokens и предотвращает обрыв JSON для карточек
# с большим числом утверждений (25-40, как rask-ai).
CHUNK_SIZE = 9


def _row_for(c, ev_map):
    return {
        "id": c["id"],
        "cat": c["category"],
        "statement": c["statement"],
        "excerpt": " | ".join(ev_map.get(i, "") for i in c["evidenceIds"]),
    }


def _parse_results(raw_text):
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw_text or "").strip())
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    items = parsed if isinstance(parsed, list) else (parsed.get("results") or [] if isinstance(parsed, dict) else [])
    by_id = {r["id"]: r for r in items if isinstance(r, dict) and r.get("id")}
    return by_id


# --- Evidence Recovery Fix #1: симметричная нормализация чисел ---
# Раньше statement «13 000» (пробел-разделитель) и excerpt «13,000»
# (запятая-разделитель) сравнивались как разные числа: regex ловил из
# «13 000» два токена {"13", "000"}, а из «13,000» один {"13000"} -> ложное
# missing_numbers_in_excerpt (abcmouse / qustodio, six-cards-03).
# `_strip_thousands` нормализует один числовой токен симметрично для обеих
# сторон. Разделитель + группа из 3 цифр — разделитель тысяч (удаляется);
# любое другое разделение — десятичная точка (не склеиваются цифры,
# «1,5» не становится «15»). Неизвестные/неоднозначные форматы —
# детерминированное значение (пробел + 3 цифры = тысячи по правилу RU).
_THOUSANDS_SEPS = (",", " ", "\u00a0")


def _strip_thousands(token: str) -> str:
    """Нормализовать числовой токен: разделители тысяч убраны, десятичные
    разделители приведены к точке. Пример: 13 000 / 13,000 / 13\u00a0000 ->
    13000; 1,5 / 1.5 / 1 5 -> 1.5; 13 000,50 -> 13000.50."""
    m = re.match(r"^(\d+)((?:[.,\s\u00a0]\d+)+)$", token)
    if not m:
        return token
    out = m.group(1)
    decimal = None
    for sep, grp in re.findall(r"([.,\s\u00a0])(\d+)", m.group(2)):
        if decimal is None and len(grp) == 3 and sep in _THOUSANDS_SEPS:
            # Разделитель тысяч: цифры идут к integer-части
            out += grp
        else:
            if decimal is None:
                decimal = "." + grp
            else:
                decimal += grp
    return out + (decimal or "")


def _normalize_numbers(text: str) -> set[str]:
    """Набор нормализованных числовых токены текста (statement/excerpt)."""
    return {_strip_thousands(t) for t in re.findall(r"\d+(?:[.,\s\u00a0]\d+)*", text or "")}


def _assess_one(c, rec, ev_map):
    cid = c["id"]
    verdict = rec.get("verdict") if rec.get("verdict") in ALLOWED else "inconclusive"
    reason = str(rec.get("reason") or "")
    ex_text = " ".join(ev_map.get(i, "") for i in c["evidenceIds"])
    ex_norm = _normalize_numbers(ex_text)
    st_norm = _normalize_numbers(c["statement"])
    missing_nums = sorted(st_norm - ex_norm)
    if verdict == "entailed" and missing_nums:
        verdict = "inconclusive"
        reason = f"missing_numbers_in_excerpt:{','.join(missing_nums)}"
    return {"verdict": verdict, "reason": reason}


def _read_existing(run_dir: Path) -> dict:
    out_path = run_dir / "semantic-assessments.json"
    if not out_path.exists():
        return {"model": None, "counts": {}, "assessments": {}}
    try:
        data = json.loads(out_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("assessments"), dict):
            return {
                "model": data.get("model"),
                "counts": data.get("counts") or {},
                "assessments": data["assessments"],
            }
    except (json.JSONDecodeError, OSError):
        pass
    return {"model": None, "counts": {}, "assessments": {}}


def _save(out_path: Path, model, counts, assessments):
    out_path.write_text(
        json.dumps(
            {"model": model, "counts": counts, "assessments": assessments},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def build_verify_prompt(rows: list) -> str:
    """Промпт семантического верификатора (Evidence Recovery Fix #6).

    Уточнённое правило чисел: совпадение числового значения НЕ является
    подтверждением — проверяется весь смысл Claim (валюта, период, условия,
    ограничения). Жёсткая кодовая проверка чисел (`_assess_one`) сохраняется.
    Доказательная часть — excerpt (anchor), контекст в строку не попадает."""
    return (
        "For each item, check if statement is strictly entailed by the excerpt alone. "
        "Verify the FULL MEANING of the statement - currency, period, conditions and "
        "limitations - not just its numbers. A matching number alone is NOT confirmation: "
        "if the excerpt confirms the number but does not confirm the condition, period, "
        "currency or limitation that the statement claims, mark it inconclusive. "
        "Mark as inconclusive if statement adds any number, currency amount, UI menu path, "
        "or condition absent from excerpt, or if a single user review complaint is "
        "generalized as a universal fact about the product without attribution to a reviewer. "
        'Return JSON only: {"results":[{"id":"...","verdict":"entailed|inconclusive|contradicted","reason":"short Russian note"}]}\n'
        + json.dumps(rows, ensure_ascii=False)
    )


def verify_run_dir(run_dir: Path, force: bool = False) -> Path:
    bundle = json.loads((run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    claims = bundle.get("claims") or []
    ev_map = {e["id"]: e["excerpt"] for e in bundle["evidence"]}

    out_path = run_dir / "semantic-assessments.json"
    if force:
        # Принудительный пересчёт: не читать старые вердикты.
        state = {"model": None, "counts": {}, "assessments": {}}
    else:
        state = _read_existing(run_dir)

    assessments = state["assessments"]
    counts = dict(state["counts"])
    pending = [c for c in claims if c["id"] not in assessments]
    model_used = state["model"]

    if not pending:
        print(
            f"{run_dir.parent.parent.name} ({run_dir.name}): all claims already assessed "
            f"({len(assessments)}) -> {out_path.name}",
            flush=True,
        )
        return out_path

    # Разбиваем на чанки, вызываем generate_content и сохраняем после
    # каждого успешного чанка. Частичный сбой чанка не роняет весь прогон:
    # уже оцененные claim остаются, добираются только отсутствующие.
    for start in range(0, len(pending), CHUNK_SIZE):
        chunk = pending[start : start + CHUNK_SIZE]
        rows = [_row_for(c, ev_map) for c in chunk]
        prompt = build_verify_prompt(rows)
        res = generate_content(
            prompt,
            temperature=0.0,
            max_output_tokens=4096,
            system_instruction="Return valid JSON only.",
        )
        model_used = res.get("model") or model_used
        by_id = _parse_results(res.get("text", ""))

        chunk_ok = 0
        for c in chunk:
            rec = by_id.get(c["id"])
            if rec is None:
                # В этом чанке этот claim не вернулся — пропускаем (остаётся pending
                # для следующего запуска / попытки). Не ставим fabricated verdict.
                continue
            assessments[c["id"]] = _assess_one(c, rec, ev_map)
            verdict = assessments[c["id"]]["verdict"]
            counts[verdict] = counts.get(verdict, 0) + 1
            chunk_ok += 1

        # Сохраняем после каждого успешного чанка (добор при повторе).
        _save(out_path, model_used, counts, assessments)
        print(
            f"{run_dir.parent.parent.name} ({run_dir.name}): chunk "
            f"{start // CHUNK_SIZE + 1} ({len(chunk)} claims, {chunk_ok} assessed) "
            f"-> {out_path.name}",
            flush=True,
        )

    print(
        f"{run_dir.parent.parent.name} ({run_dir.name}): model={model_used} "
        f"counts={counts} assessed={len(assessments)} -> {out_path.name}",
        flush=True,
    )
    return out_path


def main() -> None:
    argv = sys.argv[1:]
    force = "--reverify" in argv
    slugs = [a for a in argv if a != "--reverify"] or ["rev", "shotcut", "veed-io"]
    base = Path(os.environ.get("MC_DATA") or (Path(os.environ["LOCALAPPDATA"]) / "MegaCatalog-v2")) / "research"
    for slug in slugs:
        runs = sorted((base / slug / "gemini-runs").iterdir())
        if runs:
            verify_run_dir(runs[-1], force=force)


if __name__ == "__main__":
    main()
