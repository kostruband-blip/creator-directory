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

    Отсутствие ключа или не-int значение — старый формат (не ошибка).
    """
    if not isinstance(obj, dict):
        return None
    version = obj.get("schema_version")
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
# AUD-09: version gate для production readers артефактов.

# Поддерживаемые типы артефактов и их актуальные версии. Форматы —
# фактические production-форматы (dossier — схема "stage4-dossier-v1",
# evidence-store/approved-dataset/run-manifest — текущий формат без
# явного version-поля = legacy-совместимый).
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


def _read_dossier_version(obj) -> str | None:
    if isinstance(obj, dict):
        v = obj.get("schemaVersion")
        return v if isinstance(v, str) and v else None
    return None


def validate_artifact_version(obj, artifact_type: str):
    """AUD-09: проверка версии артефакта в production reader.

    Возвращает статус: "current" / "legacy" / "unknown_future".
    Неизвестный тип — UNKNOWN_ARTIFACT_TYPE (ArtifactVersionError).
    Неизвестная будущая версия — явная ошибка. Отсутствующая версия —
    legacy (совместимость старого формата, не коррупция).

    dossier: schemaVersion == "stage4-dossier-v1"; другое значение —
    ошибка (некорректная/будущая схема).
    evidence-store / run-manifest / approved-dataset: schema_version
    (int) по политике normalize_schema_version; отсутствие — legacy.
    raw-http-manifest: запись (dict) с schema_version (int).
    """
    if artifact_type not in SUPPORTED_ARTIFACT_TYPES:
        raise ArtifactVersionError(
            f"unknown artifact type: {artifact_type!r}",
            artifact_type=artifact_type)
    if artifact_type == "dossier":
        v = _read_dossier_version(obj)
        if v is None:
            return SCHEMA_STATUS_LEGACY
        if v == DOSSIER_SCHEMA_VERSION:
            return SCHEMA_STATUS_CURRENT
        raise ArtifactVersionError(
            f"unsupported dossier schemaVersion: {v!r}",
            artifact_type=artifact_type, version=v)
    # Int-версия по общей политике (absence — legacy, не ошибка).
    version = read_schema_version(obj)
    if version is None:
        return SCHEMA_STATUS_LEGACY
    if version == CURRENT_SCHEMA_VERSION:
        return SCHEMA_STATUS_CURRENT
    if version > CURRENT_SCHEMA_VERSION:
        raise ArtifactVersionError(
            f"unknown future schema_version {version} for "
            f"{artifact_type}", artifact_type=artifact_type, version=version)
    return SCHEMA_STATUS_LEGACY
