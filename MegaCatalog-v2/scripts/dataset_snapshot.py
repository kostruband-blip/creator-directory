"""Побайтовая копия auto-approved-dataset.json для снимка статуса (publish-run-report.py).

Контракт:
- исходный файл читается один раз в буфер байтов; SHA-256 считается по этим байтам;
- синтаксис JSON и структура проверяются штатным validate_artifact (approved-dataset);
- пустой файл, отсутствующий файл, битый JSON и неверная структура — явная ошибка
  DatasetSnapshotError; подмены на [] / {} нет;
- копия пишется байт-в-байт (без повторной сериализации), закрывается, перечитывается
  и сверяется с SHA-256 исходного буфера; при расхождении неполная копия удаляется;
- исходный файл экспорта не изменяется и не удаляется.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib

from scripts.schema_version import ArtifactSchemaError, ArtifactVersionError, validate_artifact

DATASET_NAME = "auto-approved-dataset.json"
SNAPSHOT_REL_PATH = "exports/" + DATASET_NAME


class DatasetSnapshotError(RuntimeError):
    """Датасет не может быть включён в снимок. reason — машинный код, detail — пояснение."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


def resolve_exports_dir(env, mc_root, mc_catalog: str) -> pathlib.Path:
    """Каталог экспорта с тем же fallback, что в export-approved-dataset.mjs.

    Пустая или пробельная MC_EXPORTS_DIR считается не заданной (не Path("") == "."):
    при заданном catalog — /var/lib/megacatalog-<catalog>/exports, иначе MC_ROOT/data/exports.
    """
    raw = (env.get("MC_EXPORTS_DIR") or "").strip()
    if raw:
        return pathlib.Path(raw)
    if mc_catalog:
        return pathlib.Path(f"/var/lib/megacatalog-{mc_catalog}/exports")
    return pathlib.Path(mc_root) / "data" / "exports"


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_dataset_once(path) -> tuple[bytes, str, object]:
    """Один проход: (исходные байты, полный sha256, разобранный объект после проверки)."""
    p = pathlib.Path(path)
    if not p.is_file():
        raise DatasetSnapshotError("dataset_missing", str(p))
    data = p.read_bytes()
    if len(data) == 0:
        raise DatasetSnapshotError("dataset_empty", str(p))
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise DatasetSnapshotError("dataset_invalid_json", f"{type(exc).__name__}: {p}") from exc
    try:
        validate_artifact(obj, "approved-dataset")
    except (ArtifactSchemaError, ArtifactVersionError) as exc:
        raise DatasetSnapshotError("dataset_invalid_schema", f"{type(exc).__name__}: {p}") from exc
    return data, sha256_hex(data), obj


def dataset_items(obj) -> list:
    """items из проверенного объекта (поддерживаются list и {items: list} по контракту)."""
    return obj if isinstance(obj, list) else obj.get("items")


def write_snapshot_copy(data: bytes, expected_sha256: str, dst) -> None:
    """Побайтовая копия в dst с fsync и сверкой. При ошибке неполная копия удаляется."""
    d = pathlib.Path(dst)
    d.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(d, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        with open(d, "rb") as f:
            copy = f.read()
        if len(copy) != len(data) or sha256_hex(copy) != expected_sha256:
            raise DatasetSnapshotError("copy_mismatch", f"expected={expected_sha256} path={d}")
    except BaseException:
        try:
            d.unlink()
        except FileNotFoundError:
            pass
        raise


def snapshot_metadata(size_bytes: int, sha256: str) -> dict:
    """Запись метаданных копии для status.json. Старые снимки без поля читаются как раньше."""
    return {"path": SNAPSHOT_REL_PATH, "sha256": sha256, "size_bytes": size_bytes}
