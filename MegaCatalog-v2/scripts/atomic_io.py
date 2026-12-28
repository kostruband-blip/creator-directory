"""Atomic file primitives для конвейера MegaCatalog-v2 (AUD-06).

- atomic_create: атомарное создание без перезаписи; существующий файл
  сравнивается БАЙТОВО (не разобранными JSON-объектами).
- append_jsonl_line / read_jsonl_manifest: append-only JSONL-manifest с
  блокировкой, flush/fsync и корректной классификацией повреждений.
"""
from __future__ import annotations

import fcntl
import json
import os
import tempfile
from pathlib import Path


class ArtifactConflictError(RuntimeError):
    """Существующий артефакт имеет другое содержимое — перезапись запрещена."""

    def __init__(self, path):
        self.path = Path(path)
        super().__init__(f"artifact exists with different content: {self.path}")


def atomic_create(path: Path, data: bytes) -> bool:
    """Атомарно создать файл, если он отсутствует или имеет идентичные байты.

    - временный файл создаётся в той же директории (тот же filesystem);
    - flush + fsync;
    - os.link — атомарное создание без перезаписи;
    - существующий файл сравнивается по BYTES: идентичное содержимое —
      идемпотентный успех, отличающееся — ArtifactConflictError.

    Возвращает True при создании или идентичном повторном создании.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() == data:
            return True
        raise ArtifactConflictError(path)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path)
        return True
    except FileExistsError:
        if path.read_bytes() == data:
            return True
        raise ArtifactConflictError(path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def append_jsonl_line(path: Path, record: dict) -> None:
    """Append-only запись одной строки JSONL с flock + flush + fsync.

    Не перезаписывает существующие строки; конкурентная запись
    блокируется flock.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with open(path, "a", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def read_jsonl_manifest(path: Path) -> tuple[list, str]:
    """Чтение JSONL-manifest с корректной классификацией повреждений.

    Статусы:
    - "empty"            — файла нет или пуст;
    - "ok"               — все строки валидны;
    - "truncated_tail"   — только последняя строка не завершена символом \\n;
    - "manifest_corrupted" — полностью записанная невалидная последняя строка
      или любая повреждённая промежуточная строка;
    - "legacy_json_list" — старый формат JSON-массива (обратная совместимость).

    Информация о завершающем \\n сохраняется (splitlines(keepends=True)) —
    не удаляется до классификации.
    """
    path = Path(path)
    if not path.exists():
        return [], "empty"
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        return [], "empty"
    # Старый формат — JSON-массив (обратная совместимость).
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return data, "legacy_json_list"
    except json.JSONDecodeError:
        pass
    lines = raw.splitlines(keepends=True)
    records = []
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            is_last = i == len(lines) - 1
            has_nl = line.endswith("\n")
            if is_last and not has_nl:
                # Незавершённая (оборванная) последняя запись — restore.
                return records, "truncated_tail"
            # Полностью записанная, но невалидная последняя строка или
            # повреждённая промежуточная строка — явная коррупция.
            return records, "manifest_corrupted"
    return records, "ok"
