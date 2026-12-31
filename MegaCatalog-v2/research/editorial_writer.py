import json
import os
import re
import sys
from pathlib import Path
from research.gemini_dispatcher import generate_content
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


def retry_preflight(run_dir: Path, run_id: str) -> dict:
    """Проверки до генерации Editorial. Возвращает подтверждённый набор claim id или бросает EditorialRetryError.

    Только чтение. Не запускает discovery, collection, research и semantic verifier.
    Подтверждённый claim: доверенный (trusted_claim_ids) и вердикт semantic verifier == entailed.
    assessment_failed, pending, inconclusive, insufficient и contradicted подтверждёнными не считаются.
    """
    from scripts.schema_version import validate_artifact, ArtifactVersionError, ArtifactSchemaError
    from research.source_materials import trusted_claim_ids

    if not run_dir.is_dir():
        raise EditorialRetryError("ARTIFACT_MISSING", f"каталог запуска не найден: {run_id}")
    if run_dir.name != run_id:
        raise EditorialRetryError("RUN_ID_MISMATCH", f"каталог {run_dir.name} != run_id {run_id}")
    dossier = _read_json_checked(run_dir / "stage4-dossier.json", "stage4-dossier.json")
    bundle = _read_json_checked(run_dir / "evidence-store-bundle.json", "evidence-store-bundle.json")
    sem = _read_json_checked(run_dir / "semantic-assessments.json", "semantic-assessments.json")
    try:
        validate_artifact(dossier, "dossier")
        validate_artifact(bundle, "evidence-store")
    except (ArtifactVersionError, ArtifactSchemaError) as exc:
        raise EditorialRetryError("SCHEMA_INCOMPATIBLE", str(exc)[:200])
    claims = bundle.get("claims")
    if not isinstance(claims, list) or not all(isinstance(c, dict) and isinstance(c.get("id"), str) for c in claims):
        raise EditorialRetryError("SCHEMA_INCOMPATIBLE", "claims повреждены или имеют неверный тип")
    assessments = sem.get("assessments")
    if not isinstance(assessments, dict):
        raise EditorialRetryError("SCHEMA_INCOMPATIBLE", "semantic-assessments: нет объекта assessments")
    # Смешение запусков: чужой run_id в артефактах этого каталога.
    for label, payload in (("evidence-store-bundle", bundle), ("semantic-assessments", sem)):
        rid = payload.get("run_id")
        if rid is not None and rid != run_id:
            raise EditorialRetryError("MIXED_RUNS", f"{label} принадлежит run_id {rid}")
    rep_fp = run_dir / "draft-report.json"
    if rep_fp.exists():
        rep = _read_json_checked(rep_fp, "draft-report.json")
        if rep.get("runId") not in (None, run_id):
            raise EditorialRetryError("MIXED_RUNS", f"draft-report принадлежит run_id {rep.get('runId')}")
    trusted, _ = trusted_claim_ids(bundle, run_dir)
    confirmed = [c["id"] for c in claims
                 if c["id"] in trusted
                 and isinstance(assessments.get(c["id"]), dict)
                 and assessments[c["id"]].get("verdict") == "entailed"]
    if not confirmed:
        raise EditorialRetryError("NO_CONFIRMED_CLAIMS", "нет подтверждённых claims текущего run_id")
    return {"confirmed_claim_ids": confirmed}


class EditorialParseError(Exception):
    """Ответ модели не разобран как JSON-объект после всех попыток (технический сбой)."""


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

def read_supported_claim_allowlist(stream=None) -> set[str] | None:
    """Allowlist supported_claim_ids из stdin (JSON {"supported_claim_ids": [...]}).

    Пустой stdin → None (ручной запуск без allowlist). Некорректный payload
    отклоняется жёстко: молча игнорировать allowlist нельзя.
    """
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
    ids = payload.get("supported_claim_ids") if isinstance(payload, dict) else None
    if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
        raise SystemExit("editorial_writer: allowlist must be {\"supported_claim_ids\": [str, ...]}")
    return set(ids)

if __name__ == "__main__":
    slug = sys.argv[1]
    base = Path(os.environ.get("MC_DATA") or (Path(os.environ["LOCALAPPDATA"]) / "MegaCatalog-v2")) / "research" / slug / "gemini-runs"
    # Вариант B: run_id можно передать явно (второй аргумент), иначе — последний.
    # run_id обязателен: чужой (последний) запуск не используется.
    if len(sys.argv) < 3 or not sys.argv[2].strip():
        raise SystemExit("editorial_writer: explicit run_id required (usage: editorial_writer <slug> <run_id> [--preflight])")
    run_dir = base / sys.argv[2].strip()
    if not run_dir.is_dir():
        raise SystemExit(f"editorial_writer: run_id not found: {sys.argv[2]}")
    if "--preflight" in sys.argv[3:]:
        # Только проверка (ТЗ4, Editorial Retry): генерация не запускается.
        try:
            retry_preflight(run_dir, sys.argv[2].strip())
        except EditorialRetryError as exc:
            print(f"EDITORIAL_RETRY_PREFLIGHT_FAILED {exc.code}: {exc.detail}", file=sys.stderr, flush=True)
            raise SystemExit(EDITORIAL_PREFLIGHT_FAILED_EXIT)
        print("EDITORIAL_RETRY_PREFLIGHT_OK", flush=True)
        raise SystemExit(0)
    # Прямо из dossier (stage4-dossier.json) — он создаётся до вызова этого
    # скрипта pipeline'ом. draft-report.json записывается ПОСЛЕ генерации
    # editorial, поэтому для новой карточки его может ещё не быть.
    item_name, checked_date = None, ""
    dossier_fp = run_dir / "stage4-dossier.json"
    if dossier_fp.exists():
        ds = json.loads(dossier_fp.read_text(encoding="utf-8"))
        # AUD-09: schema gate до использования содержимого.
        from scripts.schema_version import validate_artifact_version
        validate_artifact_version(ds, "dossier")
        item_name = (ds.get("item") or {}).get("name")
    dr_fp = run_dir / "draft-report.json"
    if not item_name and dr_fp.exists():
        rep = json.loads(dr_fp.read_text(encoding="utf-8"))
        item_name = rep.get("itemName")
    # Дата проверки: evaluatedAt из draft-report, иначе дату из имени
    # run-директории (timestamp в формате YYYYMMDD-HHMMSS-...).
    if not checked_date and dr_fp.exists():
        rep = json.loads(dr_fp.read_text(encoding="utf-8"))
        checked_date = str(rep.get("evaluatedAt") or "")[:10]
    if not checked_date:
        m = re.search(r"(\d{8})", run_dir.name)
        if m:
            checked_date = f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:8]}"
    if not item_name:
        raise SystemExit(0)
    bundle = json.loads((run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    # AUD-09: schema gate до использования содержимого.
    from scripts.schema_version import validate_artifact_version as _avv
    _avv(bundle, "evidence-store")
    sem = json.loads((run_dir / "semantic-assessments.json").read_text(encoding="utf-8"))
    from research.source_materials import trusted_claim_ids
    trusted, _ = trusted_claim_ids(bundle, run_dir)
    sup = [c for c in bundle["claims"] if c["id"] in trusted and sem.get("assessments", {}).get(c["id"], {}).get("verdict") == "entailed"]
    # Allowlist от пайплайна (stdin): в текст попадают только claims, которые
    # run-draft-pipeline.mjs уже принял как supported и доверенные. Без stdin
    # (ручной запуск) используется вычисленный выше набор.
    allow = read_supported_claim_allowlist()
    if allow is not None:
        sup = [c for c in sup if c["id"] in allow]
        print(f"EDITORIAL_ALLOWLIST: {len(allow)} ids, used {len(sup)}", flush=True)
    uc_payload = load_optional_use_cases(run_dir / "use-cases.json")
    try:
        write_editorial(run_dir, sup, item_name, len(bundle["sources"]), checked_date, use_cases_payload=uc_payload)
    except EditorialParseError as exc:
        print(f"EDITORIAL_PARSE_FAILED: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(EDITORIAL_PARSE_FAILED_EXIT)
    except EditorialWriteError as exc:
        print(f"EDITORIAL_WRITE_FAILED: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(EDITORIAL_WRITE_FAILED_EXIT)
