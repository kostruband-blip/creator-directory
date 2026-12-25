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
    """Строка проверки для верификатора. Evidence Recovery Fix #2 (hardening):
    верификатор получает anchor_excerpt (единственная основа подтверждения)
    и context_excerpt (интерпретация, не доказательство) раздельно, с явным
    verification_scope. Контекст не может подтвердить claim сам по себе."""
    anchor = " | ".join(ev_map.get(i, {}).get("excerpt", "") for i in c["evidenceIds"])
    context = " | ".join(ev_map.get(i, {}).get("context_excerpt", "") for i in c["evidenceIds"])
    return {
        "id": c["id"],
        "cat": c["category"],
        "statement": c["statement"],
        "anchor_excerpt": anchor,
        "context_excerpt": context,
        "evidence_ids": list(c.get("evidenceIds") or []),
        "verification_scope": {"anchor": "evidence", "context": "interpretation_only"},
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


# --- Evidence Recovery Fix #1 (hardening): симметричная нормализация чисел ---
# Раньше statement «13 000» (пробел-разделитель) и excerpt «13,000»
# (запятая-разделитель) сравнивались как разные числа: regex ловил из
# «13 000» два токена {"13", "000"}, а из «13,000» один {"13000"} -> ложное
# missing_numbers_in_excerpt (abcmouse / qustodio, six-cards-03).
# `_strip_thousands` нормализует один числовой токен симметрично и возвращает
# (normalized, ambiguous). Правила:
# - разделитель тысяч/пробел + группа «000» (все нули) — однозначно 13000;
# - разделитель + группа из 3 цифр с ненулевыми цифрами — НЕОДНОЗНАЧНО
#   без локали (1,234 — может быть 1234 или 1.234; 1.234 — аналогично);
# - разделитель + группа != 3 цифр — десятичная точка (1,5 -> 1.5);
# - точка + 3 цифры — НЕОДНОЗНАЧНО (EN: тысячи, RU: десятичная);
# - два самостоятельных числа, разделённые «, » (запятая+пробел), НЕ склеиваются
#   в один токен (9, 28 -> 9 и 28).
# Неоднозначное число НЕ превращается в подтверждённое значение: в
# `_assess_one` оно даёт состояние неопределённости (downgrade).
# Разделители тысяч: пробел, NBSP U+00A0, узкий NBSP U+202F, запятая.
_THOUSANDS_SEPS = (",", " ", "\u00a0", "\u202f")


def _strip_thousands(token: str) -> tuple[str, bool]:
    """Нормализовать числовой токен. Возвращает (normalized, ambiguous).
    ambiguous=True, если значение неоднозначно без локали — такой токен
    не может быть основанием автоматического подтверждения.

    Правила:
    - разделитель тысяч/пробел + группа «000» — однозначно 13000;
    - разделитель + группа из 3 цифр с ненулевыми цифрами — неоднозначно
      (1,234 / 1.234: тысячи или десятичная);
    - разделитель + группа != 3 цифр — десятичная точка (1,5 -> 1.5);
    - знак «-»/«+» сохраняется (отрицательные значения)."""
    sign = ""
    body = token or ""
    if body.startswith("-"):
        sign = "-"
        body = body[1:]
    elif body.startswith("+"):
        body = body[1:]
    m = re.match(r"^(\d+)((?:[.,\s\u00a0\u202f]\d+)+)$", body)
    if not m:
        return (sign + body, False)
    out = m.group(1)
    decimal = None
    ambiguous = False
    for sep, grp in re.findall(r"([.,\s\u00a0\u202f])(\d+)", m.group(2)):
        is_space_sep = sep in (" ", "\u00a0", "\u202f")
        is_comma = sep == ","
        if decimal is None and len(grp) == 3:
            # Пробел (включая NBSP / узкий NBSP) никогда не десятичный —
            # 3-цифровая группа однозначно тысячи. Запятая/точка + 3 цифры
            # — неоднозначно без локали, кроме «000» (явный разделитель тысяч).
            if is_space_sep or (is_comma and grp == "000"):
                out += grp
            else:
                ambiguous = True
                out += grp
        elif decimal is None:
            decimal = "." + grp
        else:
            decimal += grp
    return (sign + out + (decimal or ""), ambiguous)


def _normalize_numbers(text: str) -> tuple[set[str], set[str]]:
    """Набор нормализованных числовых токене текста.
    Возвращает (normalized_tokens, ambiguous_tokens)."""
    norm: set[str] = set()
    amb: set[str] = set()
    # `(?<!\\d)-?`: знак минус считается знаком числа только если он НЕ стоит
    # после цифры. Иначе диапазон «2-8» растаскивался как «-8» (отрицательное),
    # генерируя ложные missing/new_error (abcmouse six-cards-03: Ages 2-8).
    for t in re.findall(r"(?<!\d)-?\d+(?:[.,\s\u00a0\u202f]\d+)*", text or ""):
        n, a = _strip_thousands(t)
        norm.add(n)
        if a:
            amb.add(n)
    return norm, amb


def _assess_one(c, rec, ev_map):
    cid = c["id"]
    # Evidence Recovery Fix #6 (hardening): сохраняем исходный ответ модели и
    # его объяснение в assessment — для аудита и чтобы нетерять обоснование
    # при пересчёте. Невалидный / неоднозначный ответ модели нормируется в
    # inconclusive — неопределённость модели НЕ равна supported.
    raw_verdict = rec.get("verdict") if isinstance(rec.get("verdict"), str) else ""
    model_reason = str(rec.get("reason") or "")
    verdict = raw_verdict if raw_verdict in ALLOWED else "inconclusive"
    reason = model_reason
    # Жёсткая числовая проверка — только по anchor (evidence). Контекст
    # в числовую проверку не попадает (Fix #2 hardening).
    ex_text = " ".join(ev_map.get(i, "") for i in c["evidenceIds"])
    ex_norm, ex_amb = _normalize_numbers(ex_text)
    st_norm, st_amb = _normalize_numbers(c["statement"])
    missing_nums = sorted(st_norm - ex_norm)
    ambiguous_claim_nums = sorted(st_amb)
    # Evidence itself may contain locale-ambiguous numeric tokens (for example,
    # claim "1234 users" vs anchor "1,234 users"). A normalized token match is
    # not sufficient: never let an ambiguous anchor number support a claim.
    ambiguous_evidence_nums = sorted(st_norm & ex_amb)
    if verdict == "entailed" and (missing_nums or ambiguous_claim_nums or ambiguous_evidence_nums):
        verdict = "inconclusive"
        parts = []
        if missing_nums:
            parts.append(f"missing_numbers_in_excerpt:{','.join(missing_nums)}")
        if ambiguous_claim_nums:
            parts.append(f"ambiguous_numbers_in_claim:{','.join(ambiguous_claim_nums)}")
        if ambiguous_evidence_nums:
            parts.append(f"ambiguous_numbers_in_evidence:{','.join(ambiguous_evidence_nums)}")
        reason = ";".join(parts)
    return {
        "verdict": verdict,
        "reason": reason,
        "model_verdict": raw_verdict,
        "model_reason": model_reason,
        "evidence_ids": list(c.get("evidenceIds") or []),
        "basis": "anchor_excerpt",
    }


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
    """Промпт семантического верификатора (Evidence Recovery Fix #6, hardening).

    Матрица проверок: проверяется весь смысл Claim по измерениям — валюта,
    период, условия, ограничения, аудитория, единицы измерения, время,
    отрицание, область применимости. Совпадение числа, ключевого слова,
    названия или фразы НЕ является подтверждением. Неоднозначный ответ
    модели НЕ равен supported (неопределённость → inconclusive).

    Fix #2 (hardening): anchor_excerpt — единственная основа подтверждения;
    context_excerpt — только для понимания окружения, НЕ доказательство.
    Подтверждение по контексту alone невозможно.
    Жёсткая кодовая проверка чисел (`_assess_one`) сохраняется."""
    return (
        "You are a strict semantic verifier. For each item, decide if the statement "
        "is strictly entailed by the evidence.\n"
        "The ONLY basis for confirmation is anchor_excerpt (evidence). "
        "context_excerpt is interpretation_only: it may help you understand the "
        "surrounding text, but it can NEVER confirm a claim, supply a missing number, "
        "condition, period, currency or limitation, or override the anchor.\n"
        "Verify the FULL MEANING of the statement against these dimensions: currency, "
        "period, conditions, limitations, audience, units of measure, timing, negation, "
        "and applicability scope. All dimensions stated by the statement must be present "
        "and consistent in the anchor.\n"
        "A matching number alone, or a matching keyword, product name or phrase, is NOT "
        "confirmation. If the anchor matches the number but not the condition, period, "
        "currency, limitation, audience, unit, timing, negation or scope the statement "
        "asserts, mark inconclusive. Do not infer support from partial or surface matches.\n"
        "An ambiguous or equivocal reading is NOT support: if the anchor is silent, "
        "unclear, or could be read in more than one way about the asserted dimension, "
        "mark inconclusive.\n"
        "Mark inconclusive if the statement adds any number, currency amount, UI menu "
        "path, condition, period, limitation, audience or scope absent from the anchor, "
        "or if a single user review complaint is generalized as a universal fact about "
        "the product without attribution to a reviewer.\n"
        "Verdicts: entailed only when the anchor strictly entails the FULL statement; "
        "contradicted when the anchor clearly contradicts it; otherwise inconclusive. "
        'Return JSON only: {"results":[{"id":"...","verdict":"entailed|inconclusive|contradicted","reason":"short Russian note"}]}\n'
        + json.dumps(rows, ensure_ascii=False)
    )


def verify_run_dir(run_dir: Path, force: bool = False) -> Path:
    bundle = json.loads((run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    claims = bundle.get("claims") or []
    # Fix #2 (hardening): full map для строк проверки (anchor + context),
    # excerpt-map для жёсткой числовой проверки (только anchor — evidence).
    ev_full_map = {
        e["id"]: {
            "excerpt": e.get("excerpt", ""),
            "context_excerpt": e.get("context_excerpt", ""),
        }
        for e in bundle["evidence"]
    }
    ev_excerpt_map = {e["id"]: e.get("excerpt", "") for e in bundle["evidence"]}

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
        rows = [_row_for(c, ev_full_map) for c in chunk]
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
            assessments[c["id"]] = _assess_one(c, rec, ev_excerpt_map)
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
