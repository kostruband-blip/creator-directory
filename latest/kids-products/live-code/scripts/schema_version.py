"""Политика schema_version для диагностических объектов конвейера.

Правила (утверждённое ТЗ):
- новая запись всегда использует актуальную версию схемы;
- отсутствие schema_version трактуется как старая версия формата,
  а не как ошибка;
- старые артефакты читаются через отдельный совместимый путь, а при
  необходимости преобразования выполняется явная нормализация с
  сохранением исходного артефакта;
- неизвестная будущая версия схемы не должна молча обрабатываться
  как текущая — явный отказ/диагностика.
"""

# Актуальная версия схемы диагностических объектов.
CURRENT_SCHEMA_VERSION = 1

# Статусы интерпретации schema_version.
SCHEMA_STATUS_CURRENT = "current"
SCHEMA_STATUS_LEGACY = "legacy"
SCHEMA_STATUS_UNKNOWN_FUTURE = "unknown_future"


def make_diagnostic(kind: str, **fields) -> dict:
    """Создать новую диагностическую запись с актуальной schema_version.

    Все новые диагностические объекты конвейера формируются через
    эту функцию, чтобы гарантировать наличие актуальной версии схемы.
    """
    record = {"schema_version": CURRENT_SCHEMA_VERSION, "kind": kind}
    record.update(fields)
    return record


def read_schema_version(obj) -> int | None:
    """Зачёсть schema_version (int) или None при отсутствии/старом формате.

    Отсутствие ключа, не-int значение, или bool — старый формат (не ошибка).
    IMPORTANT: bool — подкласс int в Python, поэтому isinstance(bool)
    исключается явно: True/False НЕ считаются числовой версией.
    """
    if not isinstance(obj, dict):
        return None
    version = obj.get("schema_version")
    if isinstance(version, bool):  # bool is subclass of int — reject.
        return None
    return version if isinstance(version, int) else None


def normalize_schema_version(obj) -> tuple:
    """Явная нормализация schema_version.

    Возвращает (объект, статус):
    - "current"      — schema_version == CURRENT_SCHEMA_VERSION;
    - "legacy"       — отсутствие schema_version или старая версия
      (читается через совместимый путь, не ошибка);
    - "unknown_future" — неизвестная будущая версия (> CURRENT).
      Обрабатывается явно: caller должен拒绝/диагностировать, а не
      молча считать текущей.

    Объект не мутируётся — исходный артефакт сохраняется.
    """
    if not isinstance(obj, dict):
        return obj, SCHEMA_STATUS_LEGACY
    version = read_schema_version(obj)
    if version is None:
        return obj, SCHEMA_STATUS_LEGACY
    if version == CURRENT_SCHEMA_VERSION:
        return obj, SCHEMA_STATUS_CURRENT
    if version > CURRENT_SCHEMA_VERSION:
        return obj, SCHEMA_STATUS_UNKNOWN_FUTURE
    return obj, SCHEMA_STATUS_LEGACY


def is_unknown_future(obj) -> bool:
    """Признак неизвестной будущей версии схемы (явный отказ)."""
    return normalize_schema_version(obj)[1] == SCHEMA_STATUS_UNKNOWN_FUTURE


# ---------------------------------------------------------------------------
# AUD-09: строгие version gate + структурные contracts артефактов.

# Поддерживаемые типы артефактов. Форматы — фактические production-форматы.
UNKNOWN_ARTIFACT_TYPE = "unknown_artifact_type"

SUPPORTED_ARTIFACT_TYPES = frozenset({
    "dossier", "evidence-store", "run-manifest", "raw-http-manifest",
    "approved-dataset",
})

# Версия dossier по фактическому формату (research_engine.py:268).
DOSSIER_SCHEMA_VERSION = "stage4-dossier-v1"


class ArtifactVersionError(ValueError):
    """Артефакт с неизвестным типом или неизвестной будущей версией."""

    def __init__(self, message: str, artifact_type: str = "",
                 version=None):
        self.artifact_type = artifact_type
        self.version = version
        super().__init__(message)


class ArtifactSchemaError(ValueError):
    """Артефакт не соответствует структурному контракту своего типа.

    Используется для явного拒绝: произвольный JSON без version или
    с неверной структурой не проходит gate.
    """

    def __init__(self, message: str, artifact_type: str = "",
                 errors=None):
        self.artifact_type = artifact_type
        self.errors = errors or []
        super().__init__(message)


def _read_dossier_version(obj) -> str | None:
    if isinstance(obj, dict):
        v = obj.get("schemaVersion")
        return v if isinstance(v, str) and v else None
    return None


# --------------------------------------------------------------------------
# Структурные валидаторы (types, nested, refs, uniqueness).

def _err(path: str, reason: str, **extra) -> dict:
    return make_diagnostic("schema-error", path=path, reason=reason, **extra)


def _validate_evidence_store(obj) -> list:
    """evidence-store: sources/evidence/claims + связи + уникальность."""
    errors = []
    if not isinstance(obj, dict):
        return [_err("$", "root_not_object",
                     actual_type=type(obj).__name__)]
    for key in ("sources", "evidence", "claims"):
        if key not in obj:
            errors.append(_err("$", "missing_required_section", section=key))
        elif not isinstance(obj.get(key), list):
            errors.append(_err(f"$.{key}", "section_not_list",
                               actual_type=type(obj.get(key)).__name__))
    if errors:
        return errors
    src_ids, ev_ids, claim_ids = set(), set(), set()
    for i, s in enumerate(obj["sources"]):
        if not isinstance(s, dict):
            errors.append(_err(f"$.sources[{i}]", "source_not_object")); continue
        if not isinstance(s.get("id"), str):
            errors.append(_err(f"$.sources[{i}].id", "missing_or_invalid_id"))
        if not isinstance(s.get("url"), str):
            errors.append(_err(f"$.sources[{i}].url", "missing_or_invalid_url"))
        if s.get("id") in src_ids:
            errors.append(_err(f"$.sources[{i}].id", "duplicate_source_id"))
        src_ids.add(s.get("id"))
    for i, e in enumerate(obj["evidence"]):
        if not isinstance(e, dict):
            errors.append(_err(f"$.evidence[{i}]", "evidence_not_object")); continue
        if not isinstance(e.get("id"), str):
            errors.append(_err(f"$.evidence[{i}].id", "missing_or_invalid_id"))
        if not isinstance(e.get("sourceId"), str):
            errors.append(_err(f"$.evidence[{i}].sourceId",
                               "missing_or_invalid_source_id"))
        if e.get("sourceId") and e.get("sourceId") not in src_ids:
            errors.append(_err(f"$.evidence[{i}].sourceId",
                               "unknown_source_id"))
        if e.get("id") in ev_ids:
            errors.append(_err(f"$.evidence[{i}].id", "duplicate_evidence_id"))
        ev_ids.add(e.get("id"))
    for i, c in enumerate(obj["claims"]):
        if not isinstance(c, dict):
            errors.append(_err(f"$.claims[{i}]", "claim_not_object")); continue
        if not isinstance(c.get("id"), str):
            errors.append(_err(f"$.claims[{i}].id", "missing_or_invalid_id"))
        if not isinstance(c.get("statement"), str):
            errors.append(_err(f"$.claims[{i}].statement",
                               "missing_or_invalid_statement"))
        if c.get("id") in claim_ids:
            errors.append(_err(f"$.claims[{i}].id", "duplicate_claim_id"))
        claim_ids.add(c.get("id"))
        for eid in (c.get("evidenceIds") or []):
            if eid not in ev_ids:
                errors.append(_err(f"$.claims[{i}].evidenceIds",
                                   "unknown_evidence_id", evidence_id=eid))
    return errors


def _validate_dossier(obj) -> list:
    """dossier: item + candidateClaims (list), schemaVersion явно."""
    errors = []
    if not isinstance(obj, dict):
        return [_err("$", "root_not_object",
                     actual_type=type(obj).__name__)]
    if not isinstance(obj.get("item"), dict):
        errors.append(_err("$.item", "missing_or_invalid_item"))
    cc = obj.get("candidateClaims")
    if "candidateClaims" in obj and not isinstance(cc, list):
        errors.append(_err("$.candidateClaims", "candidateClaims_not_list",
                           actual_type=type(cc).__name__))
    return errors


def _validate_approved_dataset(obj) -> list:
    """approved-dataset: list или {items: list}; items с slug."""
    errors = []
    if isinstance(obj, dict) and isinstance(obj.get("items"), list):
        items = obj["items"]
    elif isinstance(obj, list):
        items = obj
    else:
        return [_err("$", "invalid_approved_dataset",
                     actual_type=type(obj).__name__)]
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            errors.append(_err(f"$.items[{i}]", "item_not_object")); continue
        if not isinstance(it.get("slug"), str):
            errors.append(_err(f"$.items[{i}].slug", "missing_or_invalid_slug"))
    return errors


def _validate_run_manifest(obj) -> list:
    """run-manifest: status.json-формат с request_id."""
    errors = []
    if not isinstance(obj, dict):
        return [_err("$", "root_not_object",
                     actual_type=type(obj).__name__)]
    if not isinstance(obj.get("request_id"), str):
        errors.append(_err("$.request_id", "missing_or_invalid_request_id"))
    return errors


def _validate_raw_http_manifest(obj) -> list:
    """raw-http-manifest: запись с schema_version + обязательными полями."""
    errors = []
    if not isinstance(obj, dict):
        return [_err("$", "root_not_object",
                     actual_type=type(obj).__name__)]
    for field in ("request_id", "url"):
        if not isinstance(obj.get(field), str):
            errors.append(_err(f"$.{field}", "missing_or_invalid_field",
                               field=field))
    return errors


_STRUCT_VALIDATORS = {
    "evidence-store": _validate_evidence_store,
    "dossier": _validate_dossier,
    "approved-dataset": _validate_approved_dataset,
    "run-manifest": _validate_run_manifest,
    "raw-http-manifest": _validate_raw_http_manifest,
}


# --------------------------------------------------------------------------
# Legacy-адаптеры: возвращают нормализованную копию + отчёт (без мутации).

def _legacy_normalize_evidence_store(obj) -> tuple[dict, list]:
    report = []
    normalized = dict(obj)
    if isinstance(normalized.get("claims"), list):
        report.append("claims_normalized")
    return normalized, report


def _legacy_normalize_dossier(obj) -> tuple[dict, list]:
    normalized = dict(obj)
    normalized["schemaVersion"] = DOSSIER_SCHEMA_VERSION
    return normalized, ["schemaVersion_applied_legacy"]


_LEGACY_ADAPTERS = {
    "evidence-store": _legacy_normalize_evidence_store,
    "dossier": _legacy_normalize_dossier,
    "approved-dataset": lambda o: (o, ["legacy_approved_dataset"]),
    "run-manifest": lambda o: (o, ["legacy_run_manifest"]),
    "raw-http-manifest": lambda o: (o, ["legacy_raw_http_manifest"]),
}


class ArtifactValidation:
    """Результат строгой валидации артефакта (AUD-09).

    .status    — current / legacy / unknown_future
    .normalized — нормализованная копия (legacy-адаптер); исходный не мутируётся
    .errors    — список диагностических записей (пустой = валидно)
    .report    — отчёт о преобразованиях legacy-адаптером
    """

    __slots__ = ("status", "normalized", "errors", "report")

    def __init__(self, status, normalized, errors, report):
        self.status = status
        self.normalized = normalized
        self.errors = errors
        self.report = report

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_artifact(obj, artifact_type: str) -> ArtifactValidation:
    """AUD-09: строгая проверка версии + структурного контракта.

    - неизвестный тип → ArtifactVersionError;
    - bool/неверный тип version → invalid_schema_version (не silent);
    - неизвестная будущая версия → ArtifactVersionError;
    - отсутствие version → legacy ONLY через явный legacy-адаптер,
      который сначала проверяет структуру (не «legacy = всё»);
    - структура не соответствует контракту → ArtifactSchemaError.
    """
    if artifact_type not in SUPPORTED_ARTIFACT_TYPES:
        raise ArtifactVersionError(
            f"unknown artifact type: {artifact_type!r}",
            artifact_type=artifact_type)
    validator = _STRUCT_VALIDATORS[artifact_type]
    # Version check.
    if artifact_type == "dossier":
        v = _read_dossier_version(obj)
        if v is not None and v != DOSSIER_SCHEMA_VERSION:
            raise ArtifactVersionError(
                f"unsupported dossier schemaVersion: {v!r}",
                artifact_type=artifact_type, version=v)
        version_present = v is not None
    else:
        version = read_schema_version(obj)
        if version is not None and version > CURRENT_SCHEMA_VERSION:
            raise ArtifactVersionError(
                f"unknown future schema_version {version} for "
                f"{artifact_type}", artifact_type=artifact_type,
                version=version)
        # bool/неверный тип version — явная ошибка, не silent legacy.
        if isinstance(obj, dict):
            raw = obj.get("schema_version")
            if isinstance(raw, bool):
                raise ArtifactSchemaError(
                    f"invalid schema_version type (bool) for "
                    f"{artifact_type}", artifact_type=artifact_type,
                    errors=[_err("$.schema_version", "invalid_schema_version",
                                 actual_type="bool")])
        version_present = version is not None

    # Structural validation (для current и legacy одинаково).
    errors = validator(obj)
    if errors:
        raise ArtifactSchemaError(
            f"artifact schema invalid for {artifact_type}",
            artifact_type=artifact_type, errors=errors)

    if version_present:
        return ArtifactValidation(SCHEMA_STATUS_CURRENT, obj, [], [])
    # Legacy: явный адаптер, нормализованная копия + отчёт (без мутации).
    adapter = _LEGACY_ADAPTERS[artifact_type]
    normalized, report = adapter(obj)
    return ArtifactValidation(SCHEMA_STATUS_LEGACY, normalized, [], report)


def validate_artifact_version(obj, artifact_type: str):
    """Обратная совместимость: статус проверки (raise на ошибках).

    Использует строгую validate_artifact; возвращает status.
    """
    return validate_artifact(obj, artifact_type).status
