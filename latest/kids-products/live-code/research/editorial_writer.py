import json
import os
import re
import sys
from pathlib import Path
from research.gemini_dispatcher import generate_content
from research.semantic_verdict_contract import normalize_verdict
from scripts.pipeline_guards import parse_json_resilient

# Явный код выхода: ответ редактора не разобран как JSON-объект после всех попыток.
# Отличается от сбоя транспорта (generate_content), который по-прежнему даёт код 1.
EDITORIAL_PARSE_FAILED_EXIT = 3


# Код выхода: сбой безопасной записи editorial.json (прежний файл не тронут).
EDITORIAL_WRITE_FAILED_EXIT = 4
# Код выхода: предварительная проверка Editorial Retry не пройдена (генерация не запускалась).
EDITORIAL_PREFLIGHT_FAILED_EXIT = 5


class EditorialWriteError(Exception):
    """Безопасная запись editorial.json не выполнена."""


class EditorialRetryError(Exception):
    """Предварительная проверка повторного Editorial не пройдена. code — стабильный код ошибки."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def _read_json_checked(path: Path, label: str) -> dict:
    if not path.exists():
        raise EditorialRetryError("ARTIFACT_MISSING", f"{label} отсутствует")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise EditorialRetryError("ARTIFACT_UNREADABLE", f"{label}: {type(exc).__name__}")
    if not isinstance(data, dict):
        raise EditorialRetryError("SCHEMA_INCOMPATIBLE", f"{label}: верхний уровень не объект")
    return data


class EditorialParseError(Exception):
    """Ответ модели не разобран как JSON-объект после всех попыток (технический сбой)."""


# Причины из research/source_materials.py, означающие повреждение или непринадлежность материала
# (подмена тела, чужой запуск, нарушение происхождения). Любая такая причина запрещает повтор.
INTEGRITY_REASONS = frozenset({
    "invalid_material", "invalid_raw_reference", "raw_index_invalid_record", "raw_index_missing_or_invalid",
    "source_materials_missing_or_invalid", "source_materials_not_list", "conflicting_canonical_url_versions",
    "rejected_materials_invalid", "raw_origin_missing_or_ambiguous", "body_outside_run", "body_integrity_failed",
    "http_provenance_fields_missing", "source_provenance_missing", "cross_run_material",
    "material_text_does_not_match_archived_body", "historical_response_bytes_unverified",
    "attempt_not_successful_material", "body_truncated", "raw_record_explicitly_unusable",
    "material_explicitly_unusable",
})
INTEGRITY_REASON_PREFIXES = ("material_metadata_mismatch:",)


def _is_integrity_reason(reason) -> bool:
    return isinstance(reason, str) and (reason in INTEGRITY_REASONS or reason.startswith(INTEGRITY_REASON_PREFIXES))
# Коды ошибок генерации, при которых допустим повтор (переходные сбои, основание для новой попытки).
RETRYABLE_GENERATION_CODES = frozenset({"EDITORIAL_JSON_DECODE_ERROR", "EDITORIAL_WRITER_FAILED", "EDITORIAL_WRITE_FAILED"})


def _check_identity(run_dir: Path, run_id: str, candidate_id: str) -> None:
    """Пара candidate_id + run_id должна подтверждаться report.json каталога запуска."""
    if not candidate_id or not candidate_id.strip():
        raise EditorialRetryError("MISSING_CANDIDATE_ID", "обязательный candidate_id не указан")
    fp = run_dir / "report.json"
    if not fp.exists():
        raise EditorialRetryError("IDENTITY_UNVERIFIED", "report.json отсутствует: пара не подтверждена")
    rep = _read_json_checked(fp, "report.json")
    if rep.get("run_id") != run_id:
        raise EditorialRetryError("RUN_ID_MISMATCH", f"report.json.run_id={rep.get('run_id')!r}")
    cid = rep.get("candidate_id")
    if not cid:
        raise EditorialRetryError("IDENTITY_UNVERIFIED", "report.json без candidate_id")
    if cid != candidate_id:
        raise EditorialRetryError("IDENTITY_MISMATCH", f"candidate_id {candidate_id!r} != {cid!r}")


def _load_draft_report_for(run_dir: Path, run_id: str):
    """draft-report текущего запуска или None (отсутствует, битый или чужой — решение см. retry_decision)."""
    fp = run_dir / "draft-report.json"
    if not fp.exists():
        return None
    try:
        rep = json.loads(fp.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(rep, dict) or rep.get("runId") != run_id:
        return None
    return rep


def retry_decision(run_dir: Path, run_id: str, candidate_id: str) -> str:
    """Решение без записи: not_required | finalize | regenerate. Основание повтора — только явное.

    not_required — editorial.json текущего run_id есть, отчёт уже показывает успешный Editorial.
    finalize     — editorial.json текущего run_id есть, а отчёт не обновлён (прерывание после записи
                   editorial): пересчитываются проверки без новой генерации.
    regenerate   — отчёт текущего run_id показывает переходный сбой генерации: нужна новая попытка.
    Иначе — NO_RETRY_BASIS: повтор без основания запрещён.
    """
    _check_identity(run_dir, run_id, candidate_id)
    rep_fp = run_dir / "draft-report.json"
    if rep_fp.exists():
        try:
            raw = json.loads(rep_fp.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            raise EditorialRetryError("ARTIFACT_UNREADABLE", "draft-report.json не читается")
        if not isinstance(raw, dict):
            raise EditorialRetryError("SCHEMA_INCOMPATIBLE", "draft-report.json: верхний уровень не объект")
        if raw.get("runId") != run_id:
            raise EditorialRetryError("MIXED_RUNS", f"draft-report принадлежит run_id {raw.get('runId')!r}")
    ed_fp = run_dir / "editorial.json"
    ed_ok = False
    if ed_fp.exists():
        try:
            ed = json.loads(ed_fp.read_text(encoding="utf-8"))
            ed_ok = isinstance(ed, dict) and ed.get("run_id") == run_id
        except (OSError, ValueError, UnicodeDecodeError):
            ed_ok = False
    rep = _load_draft_report_for(run_dir, run_id)
    if ed_ok and rep is not None and rep.get("editorial_status") == "ok":
        return "not_required"
    if ed_ok:
        return "finalize"
    if rep is not None and rep.get("editorial_status") == "generation_failed" \
            and rep.get("editorial_error_code") in RETRYABLE_GENERATION_CODES:
        return "regenerate"
    raise EditorialRetryError("NO_RETRY_BASIS", "нет основания для повторной генерации Editorial")


def retry_preflight(run_dir: Path, run_id: str, candidate_id: str) -> dict:
    """Полная цепочка доказательств до генерации. Только чтение (trusted_claim_ids пишет кэш — допустимо
    только в повторе, который уже прошёл решение regenerate под блокировкой).

    Для каждого подтверждённого claim: claim входит в bundle текущего run_id; вердикт semantic verifier
    entailed для этого же claim; доказательства claim существуют в bundle; доверие (SHA-256 тел
    материалов через trusted_claim_ids). Если entailed claim не доверен из-за повреждения
    материалов — EVIDENCE_INTEGRITY_FAILED (повтор запрещён, подмены нет).
    """
    from scripts.schema_version import validate_artifact, ArtifactVersionError, ArtifactSchemaError
    from research.source_materials import trusted_claim_ids

    _check_identity(run_dir, run_id, candidate_id)
    if not run_dir.is_dir() or run_dir.name != run_id:
        raise EditorialRetryError("RUN_ID_MISMATCH", "каталог запуска не совпадает с run_id")
    dossier = _read_json_checked(run_dir / "stage4-dossier.json", "stage4-dossier.json")
    bundle = _read_json_checked(run_dir / "evidence-store-bundle.json", "evidence-store-bundle.json")
    sem = _read_json_checked(run_dir / "semantic-assessments.json", "semantic-assessments.json")
    try:
        validate_artifact(dossier, "dossier")
        validate_artifact(bundle, "evidence-store")
    except (ArtifactVersionError, ArtifactSchemaError) as exc:
        raise EditorialRetryError("SCHEMA_INCOMPATIBLE", str(exc)[:200])
    claims = bundle.get("claims")
    evidence = bundle.get("evidence")
    if not isinstance(claims, list) or not all(isinstance(c, dict) and isinstance(c.get("id"), str) for c in claims):
        raise EditorialRetryError("SCHEMA_INCOMPATIBLE", "claims повреждены или имеют неверный тип")
    if not isinstance(evidence, list) or not all(isinstance(e, dict) and isinstance(e.get("id"), str) for e in evidence):
        raise EditorialRetryError("SCHEMA_INCOMPATIBLE", "evidence повреждён или имеет неверный тип")
    assessments = sem.get("assessments")
    if not isinstance(assessments, dict):
        raise EditorialRetryError("SCHEMA_INCOMPATIBLE", "semantic-assessments: нет объекта assessments")
    for label, payload in (("evidence-store-bundle", bundle), ("semantic-assessments", sem)):
        rid = payload.get("run_id")
        if rid is not None and rid != run_id:
            raise EditorialRetryError("MIXED_RUNS", f"{label} принадлежит run_id {rid}")

    try:
        trusted, diagnostics = trusted_claim_ids(bundle, run_dir)
    except Exception as exc:  # noqa: BLE001 — любая ошибка проверки доверия = повтор запрещён
        raise EditorialRetryError("EVIDENCE_INTEGRITY_FAILED", f"проверка доказательств: {type(exc).__name__}")
    integrity_broken = any(isinstance(d, dict) and _is_integrity_reason(d.get("reason")) for d in (diagnostics or []))
    entailed = [c for c in claims if isinstance(assessments.get(c["id"]), dict)
                and normalize_verdict(assessments[c["id"]].get("verdict")) == "entailed"]
    untrusted_entailed = [c["id"] for c in entailed if c["id"] not in trusted]
    if untrusted_entailed and integrity_broken:
        raise EditorialRetryError("EVIDENCE_INTEGRITY_FAILED", f"повреждены материалы для: {', '.join(untrusted_entailed)}")
    confirmed = [c for c in entailed if c["id"] in trusted]
    if not confirmed:
        raise EditorialRetryError("NO_CONFIRMED_CLAIMS", "нет подтверждённых claims текущего run_id")
    evidence_ids = {e["id"] for e in evidence}
    for c in confirmed:
        refs = c.get("evidenceIds")
        if not isinstance(refs, list) or not refs or any(r not in evidence_ids for r in refs):
            raise EditorialRetryError("EVIDENCE_MISSING", f"доказательство claim {c['id']} отсутствует в сохранённых артефактах")
    return {"confirmed_claim_ids": [c["id"] for c in confirmed], "confirmed_claims": confirmed,
            "bundle": bundle, "dossier": dossier}


def verified_workflow_steps(use_cases_payload: dict | None, run_id: str) -> list[dict]:
    """Только подтверждённые шаги текущего run_id (вариант B).

    Сценарий допускается, если evidence_status == supported и в missing_evidence
    нет маркеров partial_workflow_*_of_N / step_not_supported. Payload другого
    run_id игнорируется целиком.
    """
    if not isinstance(use_cases_payload, dict) or use_cases_payload.get("run_id") != run_id:
        return []
    out = []
    for uc in use_cases_payload.get("use_cases") or []:
        if uc.get("evidence_status") != "supported":
            continue
        if any("_of_" in str(m) or "step_not_supported" in str(m) for m in (uc.get("missing_evidence") or [])):
            continue
        steps = [str(x).strip() for x in (uc.get("workflow") or []) if str(x).strip()]
        if steps:
            out.append({"problem": uc.get("problem") or "", "steps": steps})
    return out


def load_optional_use_cases(path: Path) -> dict | None:
    """Необязательный use-cases.json. Ошибка чтения или неверный тип верхнего уровня —
    короткое предупреждение в stderr и пустой список сценариев (None). Обязательные
    artifacts (dossier, evidence) этой функцией не читаются и их ошибки не скрываются.
    """
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(f"EDITORIAL_WARN use-cases.json unreadable ({type(exc).__name__}); scenarios skipped", file=sys.stderr, flush=True)
        return None
    if not isinstance(payload, dict):
        print(f"EDITORIAL_WARN use-cases.json top-level is {type(payload).__name__}, expected object; scenarios skipped", file=sys.stderr, flush=True)
        return None
    return payload


def write_editorial(run_dir: Path, supported_claims: list[dict], item_name: str, sources_count: int, checked_date: str, use_cases_payload: dict | None = None) -> dict:
    facts = [{"cat": c["category"], "text": c["statement"]} for c in supported_claims]
    verified = verified_workflow_steps(use_cases_payload, run_dir.name)
    verified_step_count = sum(len(v["steps"]) for v in verified)
    if verified:
        scenario_rule = ("СЦЕНАРИИ (подтверждены первоисточниками, можно пересказать своими словами): "
                         + json.dumps(verified, ensure_ascii=False) + " ")
    else:
        scenario_rule = "Подтверждённых пошаговых сценариев нет: не описывай шаги использования. "
    prompt = (
        f"Ты опытный редактор каталога family-friendly продуктов. Напиши для '{item_name}' "
        "естественный, тёплый, практичный текст для родителей — будто объясняешь сервис "
        "знакомому человеку. Используй ТОЛЬКО факты ниже: не придумывай числа, цены, функции "
        "и утверждения. Избегай маркетинговых шаблонов и механичных слов («позиция каталога», "
        "«представляет собой», «обеспечивает», «предназначен»). Каждая мысль — своя, конкретная, "
        "разговорная; не повторяй один факт в lead, tradeoffs, verdict и faq.\n"
        "TRADEOFFS: каждое ограничение опиши так, как это понимает родитель в практическом "
        "смысле — что это значит для семьи в быту, строго по факту (не добавляй оценок и "
        "не выдумывай последствий, которых в фактах нет).\n"
        "FAQ: вопросы должны быть живыми, как их реально задают родители — по разным аспектам: "
        "цена/оплата, возраст и лимиты, настройка или начало использования. Ответ — прямой и "
        "простой, строго по факту из списка.\n"
        + scenario_rule +
        'Оформи JSON: {"lead":"2 естественных предложения — что это и для кого",'
        '"pros":["до 3 коротких разговорных пунктов"],"tradeoffs":["до 3 конкретных нюансов или ограничений, с практической расшифровкой"],'
        '"verdict":"1-2 практичных предложения — кому подойдёт и кому стоит подумать"],'
        '"faq":[{"q":"живой вопрос родителя (цена, возраст/лимиты, настройка)","a":"простой ответ по факту"}]} — faq обязательно 2-3 вопроса по разным аспектам, каждый по отдельному факту из списка.\n'
        + json.dumps(facts, ensure_ascii=False)
    )
    data, res = None, {}
    last_error = "no attempts"
    for _att in range(2):
        res = generate_content(
            prompt,
            temperature=0.3,
            max_output_tokens=4096,
            system_instruction="Return valid JSON only, in natural warm Russian, no template phrases.",
        )
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", res["text"].strip())
        try:
            parsed = parse_json_resilient(raw)
            data = parsed[0] if isinstance(parsed, list) and parsed else parsed
            if isinstance(data, dict):
                break
            last_error = f"not a JSON object ({type(data).__name__})"
        except json.JSONDecodeError as exc:
            last_error = f"JSONDecodeError: {exc.msg}"
    if not isinstance(data, dict):
        raise EditorialParseError(f"editorial response not parseable after 2 attempts: {last_error}")
    # D.6: очистка зачинов в начале lead. Модель часто начинает lead с
    # разговорных вводных «Слушай, / Смотри, / Знаешь, / Понимаешь,» — они
    # нарушают лаконичность каталога. Удаляем их с начала lead (с запятой
    # или без), не трогая остальный текст.
    _lead = str(data.get("lead") or "")
    _cleaned = re.sub(
        r"^\s*(?:Слушай[,.]?|Смотри[,.]?|Знаешь[,.]?|Понимаешь[,.]?|Так[,.]?|Итак[,.]?)\s*",
        "",
        _lead,
    )
    if _cleaned != _lead:
        data["lead"] = _cleaned.strip()

    # Disclosure формируется только из фактических счётчиков проверки.
    # Подтверждение одного workflow не означает сверку всех сведений карточки,
    # поэтому фраза «сверены» не используется вовсе.
    _claims_n = len(supported_claims)
    _parts = [f"Подтверждено первоисточниками утверждений: {_claims_n}."]
    if verified_step_count > 0:
        _parts.append(f"Подтверждено шагов сценариев: {verified_step_count}.")
    else:
        _parts.append("Подтверждённых шагов сценариев нет.")
    _parts.append(f"Источников загружено: {sources_count}; проверено {checked_date}.")
    data["disclosure"] = " ".join(_parts)
    data["claim_verification"] = {"supported_claims": _claims_n}
    data["run_id"] = run_dir.name
    data["verified_workflow_steps"] = verified_step_count
    # Статусы (humanization, editorial quality) вычисляет только scripts/card-status.mjs.
    data["model"] = res.get("model")
    out = run_dir / "editorial.json"
    # Атомарная запись: временный файл рядом, затем os.replace. Частичный JSON
    # не остаётся под именем editorial.json даже при сбое.
    tmp = run_dir / "editorial.json.tmp"
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, out)
    except OSError as exc:
        # Сбой записи: прежний editorial.json не трогается (os.replace не выполнен).
        raise EditorialWriteError(f"safe write failed: {type(exc).__name__}")
    print(f"EDITORIAL_OK {item_name}: model={res.get('model')} -> {out.name}", flush=True)
    return data

SEMANTIC_INTEGRITY_FAILED_EXIT = 7
# Прямое сопоставление действующих значений semantic_status (scripts/semantic-state.mjs) с контрактом writer.
# Новые значения статуса не вводятся; draft-report.json не меняется.
SEMANTIC_STATUS_TO_WRITER = {
    "not_required": "not_required",
    "verified": "completed",
    "verified_zero_entailed": "completed",
    # partial: часть claim без пригодного вердикта; в Editorial идут только итоговые entailed
    # (allowlist из verifyClaim). Статус НЕ превращается в verified.
    "partial": "completed",
    "verifier_technical_failure": "failed",
    "all_rejected_pre_verifier": "failed",
}
# Статусы, для которых обязан выполняться счётчик неоценённых claim (файл нового формата).
_STATUS_UNASSESSED_RULE = {"verified": "zero", "verified_zero_entailed": "zero", "partial": "positive"}
SEMANTIC_VERDICTS = frozenset({"entailed", "inconclusive", "contradicted"})


class SemanticContractError(Exception):
    """Нарушение целостности semantic-состояния: Editorial не запускается как успешный."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _is_nonneg_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def load_semantic_assessments(run_dir: Path, run_id: str, bundle: dict, payload: dict | None) -> dict:
    """Единая точка чтения semantic-assessments.json для основного пути writer.

    Порядок шагов: (1) авторитетный semantic_status и claims_total из контракта stdin;
    (2) допустимость комбинации; (3) наличие/отсутствие файла; (4) чтение, схема, run_id;
    (5) только после этого оценки передаются в генерацию. Пустой набор возвращается только для
    not_required при claims_total == 0 и отсутствующем файле. Старый запуск без контракта
    (semantic_status отсутствует) читается по прежней схеме. Файл никогда не создаётся пустым.
    """
    path = run_dir / "semantic-assessments.json"
    status_raw = payload.get("semantic_status") if isinstance(payload, dict) else None
    claims_total = payload.get("claims_total") if isinstance(payload, dict) else None

    def fail(code: str, reason: str):
        raise SemanticContractError(
            code, f"run_id={run_id} semantic_status={status_raw!r} reason={reason} path={path}")

    claims = bundle.get("claims") if isinstance(bundle, dict) else None
    if not isinstance(claims, list):
        fail("BUNDLE_INVALID", "claims отсутствует или не список")
    # (1)-(2) контракт
    if status_raw is None:
        if claims_total is not None:
            fail("CONTRACT_INCOMPLETE", "claims_total передан без semantic_status")
    else:
        if not isinstance(status_raw, str) or status_raw not in SEMANTIC_STATUS_TO_WRITER:
            fail("STATUS_UNKNOWN", "semantic_status не входит в действующий набор")
        if not _is_nonneg_int(claims_total):
            fail("CLAIMS_TOTAL_INVALID", "claims_total должен быть целым неотрицательным числом")
        if claims_total != len(claims):
            fail("CLAIMS_TOTAL_MISMATCH", f"claims_total={claims_total}, в bundle {len(claims)}")
        mapped = SEMANTIC_STATUS_TO_WRITER[status_raw]
        if mapped == "failed":
            fail("SEMANTIC_FAILED", "смысловая проверка не завершена; зависимый Editorial не запускается")
        if mapped == "not_required":
            if claims_total != 0:
                fail("NOT_REQUIRED_WITH_CLAIMS", "not_required допустим только при claims_total == 0")
            if path.exists() or path.is_symlink():
                fail("UNEXPECTED_ASSESSMENTS", "файл оценок присутствует, хотя проверка не требуется")
            return {}
        if claims_total == 0:
            fail("COMPLETED_WITHOUT_CLAIMS", "completed невозможен при claims_total == 0")
    # (3)-(4) файл обязателен
    if not path.is_file():
        fail("ASSESSMENTS_MISSING", "файл оценок отсутствует")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        fail("ASSESSMENTS_UNREADABLE", f"JSON не читается: {type(exc).__name__}")
    if not isinstance(data, dict):
        fail("ASSESSMENTS_SCHEMA", "верхний уровень файла не объект")
    rid = data.get("run_id")
    if rid is not None and rid != run_id:
        fail("MIXED_RUNS", f"файл принадлежит run_id {rid}")
    assessments = data.get("assessments")
    if not isinstance(assessments, dict):
        fail("ASSESSMENTS_SCHEMA", "нет объекта assessments")
    for cid, item in assessments.items():
        if not isinstance(item, dict) or normalize_verdict(item.get("verdict")) is None:
            fail("ASSESSMENTS_SCHEMA", f"некорректная оценка для claim {cid!r}")
    # Счётчики проверяются только у файлов нового формата (есть claim_count); старые читаются как прежде.
    if "claim_count" in data and status_raw is not None:
        from research.semantic_summary import summarize_assessments
        summary = summarize_assessments([c["id"] for c in claims if isinstance(c, dict) and isinstance(c.get("id"), str)], data)
        if summary["inconsistent"]:
            fail("COUNTS_MISMATCH", f"счётчики файла расходятся с содержимым: {summary['inconsistent_reason']}")
        rule = _STATUS_UNASSESSED_RULE.get(status_raw)
        if rule == "zero" and summary["unassessed_count"] != 0:
            fail("STATUS_COUNTS_MISMATCH", f"{status_raw} при неоценённых claim: {summary['unassessed_count']}")
        if rule == "positive" and summary["unassessed_count"] == 0:
            fail("STATUS_COUNTS_MISMATCH", "partial без неоценённых claim")
    return assessments


def read_writer_payload(stream=None) -> dict | None:
    """JSON-объект из stdin writer (передаёт run-draft-pipeline.mjs). Пустой stdin → None (ручной запуск)."""
    src = stream if stream is not None else sys.stdin
    if src is None or getattr(src, "isatty", lambda: False)():
        return None
    raw = src.read()
    if not raw or not raw.strip():
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"editorial_writer: invalid allowlist payload: {exc}")
    if not isinstance(payload, dict):
        raise SystemExit("editorial_writer: allowlist must be {\"supported_claim_ids\": [str, ...]}")
    return payload


def allowlist_from_payload(payload: dict | None) -> set[str] | None:
    """Allowlist supported_claim_ids; некорректный payload отклоняется жёстко."""
    if payload is None:
        return None
    ids = payload.get("supported_claim_ids")
    if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
        raise SystemExit("editorial_writer: allowlist must be {\"supported_claim_ids\": [str, ...]}")
    return set(ids)


def read_supported_claim_allowlist(stream=None) -> set[str] | None:
    """Allowlist из stdin для повтора (retry_main)."""
    return allowlist_from_payload(read_writer_payload(stream))

def _item_meta(run_dir: Path):
    """Название и дата проверки из dossier / draft-report текущего запуска (как в основном пути)."""
    item_name, checked_date = None, ""
    dossier_fp = run_dir / "stage4-dossier.json"
    if dossier_fp.exists():
        ds = json.loads(dossier_fp.read_text(encoding="utf-8"))
        from scripts.schema_version import validate_artifact_version
        validate_artifact_version(ds, "dossier")
        item_name = (ds.get("item") or {}).get("name")
    dr_fp = run_dir / "draft-report.json"
    if dr_fp.exists():
        rep = json.loads(dr_fp.read_text(encoding="utf-8"))
        if not item_name:
            item_name = rep.get("itemName")
        checked_date = str(rep.get("evaluatedAt") or "")[:10]
    if not checked_date:
        m = re.search(r"(\d{8})", run_dir.name)
        if m:
            checked_date = f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:8]}"
    return item_name, checked_date


def _flag_value(flags: list, name: str):
    if name not in flags:
        return None
    i = flags.index(name)
    return flags[i + 1] if i + 1 < len(flags) else ""


def retry_main(run_dir: Path, run_id: str, flags: list) -> int:
    """Точка входа Editorial Retry: --preflight (решение без записи) или --retry (под блокировкой пары)."""
    from scripts.atomic_io import file_lock
    candidate_id = _flag_value(flags, "--candidate-id")
    try:
        if candidate_id is None or not candidate_id.strip():
            raise EditorialRetryError("MISSING_CANDIDATE_ID", "обязательный --candidate-id не указан")
        if "--preflight" in flags:
            decision = retry_decision(run_dir, run_id, candidate_id)
            if decision == "regenerate":
                retry_preflight(run_dir, run_id, candidate_id)
            print(f"EDITORIAL_RETRY_DECISION={decision}", flush=True)
            return 0
        # --retry: решение и генерация под блокировкой пары candidate_id + run_id (один каталог = одна пара).
        with open(run_dir / ".editorial-retry.lock", "a", encoding="utf-8") as lock_fp, file_lock(lock_fp):
            decision = retry_decision(run_dir, run_id, candidate_id)
            if decision != "regenerate":
                print(f"EDITORIAL_RETRY_DECISION={decision}", flush=True)
                return 0
            info = retry_preflight(run_dir, run_id, candidate_id)
            item_name, checked_date = _item_meta(run_dir)
            if not item_name:
                raise EditorialRetryError("ARTIFACT_MISSING", "название карточки не найдено в dossier/draft-report")
            # Allowlist из stdin только сужает набор: claims, не подтверждённые preflight, не попадают в текст.
            allow = read_supported_claim_allowlist()
            sup = info["confirmed_claims"]
            if allow is not None:
                sup = [c for c in sup if c["id"] in allow]
            bundle = info["bundle"]
            uc_payload = load_optional_use_cases(run_dir / "use-cases.json")
            write_editorial(run_dir, sup, item_name, len(bundle.get("sources") or []), checked_date,
                            use_cases_payload=uc_payload)
            print("EDITORIAL_RETRY_DECISION=regenerate", flush=True)
            return 0
    except EditorialRetryError as exc:
        print(f"EDITORIAL_RETRY_PREFLIGHT_FAILED {exc.code}: {exc.detail}", file=sys.stderr, flush=True)
        return EDITORIAL_PREFLIGHT_FAILED_EXIT
    except EditorialParseError as exc:
        print(f"EDITORIAL_PARSE_FAILED: {exc}", file=sys.stderr, flush=True)
        return EDITORIAL_PARSE_FAILED_EXIT
    except EditorialWriteError as exc:
        print(f"EDITORIAL_WRITE_FAILED: {exc}", file=sys.stderr, flush=True)
        return EDITORIAL_WRITE_FAILED_EXIT


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or not argv[1].strip():
        raise SystemExit("editorial_writer: explicit run_id required (usage: editorial_writer <slug> <run_id> [--candidate-id <id> --preflight|--retry])")
    slug = argv[0]
    base = Path(os.environ.get("MC_DATA") or (Path(os.environ["LOCALAPPDATA"]) / "MegaCatalog-v2")) / "research" / slug / "gemini-runs"
    run_id = argv[1].strip()
    run_dir = base / run_id
    if not run_dir.is_dir():
        raise SystemExit(f"editorial_writer: run_id not found: {argv[1]}")
    flags = argv[2:]
    if "--preflight" in flags or "--retry" in flags:
        return retry_main(run_dir, run_id, flags)
    # Основной путь конвейера (без повтора): поведение не меняется.
    item_name, checked_date = _item_meta(run_dir)
    if not item_name:
        raise SystemExit(0)
    payload = read_writer_payload()
    allow = allowlist_from_payload(payload)
    bundle = json.loads((run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    from scripts.schema_version import validate_artifact_version as _avv
    _avv(bundle, "evidence-store")
    try:
        assessments = load_semantic_assessments(run_dir, run_id, bundle, payload)
    except SemanticContractError as exc:
        print(f"EDITORIAL_SEMANTIC_INTEGRITY_FAILED {slug} run_id={run_id}: {exc.code}: {exc.detail}",
              file=sys.stderr, flush=True)
        return SEMANTIC_INTEGRITY_FAILED_EXIT
    from research.source_materials import trusted_claim_ids
    trusted, _ = trusted_claim_ids(bundle, run_dir)
    sup = [c for c in bundle["claims"] if c["id"] in trusted and normalize_verdict(assessments.get(c["id"], {}).get("verdict")) == "entailed"]
    if allow is not None:
        sup = [c for c in sup if c["id"] in allow]
        print(f"EDITORIAL_ALLOWLIST: {len(allow)} ids, used {len(sup)}", flush=True)
    uc_payload = load_optional_use_cases(run_dir / "use-cases.json")
    try:
        write_editorial(run_dir, sup, item_name, len(bundle["sources"]), checked_date, use_cases_payload=uc_payload)
    except EditorialParseError as exc:
        print(f"EDITORIAL_PARSE_FAILED: {exc}", file=sys.stderr, flush=True)
        return EDITORIAL_PARSE_FAILED_EXIT
    except EditorialWriteError as exc:
        print(f"EDITORIAL_WRITE_FAILED: {exc}", file=sys.stderr, flush=True)
        return EDITORIAL_WRITE_FAILED_EXIT
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
