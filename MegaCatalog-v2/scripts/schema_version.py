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
