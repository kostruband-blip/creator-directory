"""Чтение exports/auto-approved-dataset.json для enqueue_batch и batch_waves.

Единственный нормализатор slug — штатный normalize_slug() из pipeline_guards.
Нестроковые и пустые значения отбрасываются; исходные записи не переписываются.
"""
from __future__ import annotations

import json
import pathlib

from scripts.pipeline_guards import normalize_slug


class ApprovedDatasetError(ValueError):
    """Датасет существует, но не читается или структура верхнего уровня неверна."""


def canon_slug(value) -> str:
    """Канонический slug через штатный normalize_slug; нестроки и пустое -> ''."""
    if not isinstance(value, str):
        return ""
    return normalize_slug(value)


def load_approved_slugs(path) -> frozenset:
    """Канонические slug из датасета.

    Файла нет -> пустой набор (прежнее поведение). Битый JSON или верхний уровень не объект со списком `items` -> ApprovedDatasetError (пустым набором не подменяем).
    Запись без непустого строкового slug пропускается, фиктивный ключ не создаётся.
    """
    p = pathlib.Path(path)
    if not p.exists():
        return frozenset()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ApprovedDatasetError(f"dataset unreadable or invalid JSON ({type(exc).__name__}): {p}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        raise ApprovedDatasetError(f"dataset top level must be an object with list field 'items': {p}")
    slugs = set()
    for rec in raw["items"]:
        if not isinstance(rec, dict):
            continue
        s = canon_slug(rec.get("slug"))
        if s:
            slugs.add(s)
    return frozenset(slugs)


def is_strict_update(item) -> bool:
    """Повторное добавление существующего slug разрешено только при строгом operation == "update"."""
    return isinstance(item, dict) and isinstance(item.get("operation"), str) and item.get("operation") == "update"
