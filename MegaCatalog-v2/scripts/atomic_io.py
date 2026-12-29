"""Atomic file primitives для конвейера MegaCatalog-v2 (AUD-06).

- atomic_replace: атомарная замена существующего/нового файла
  (write -> fsync(file) -> os.replace -> fsync(parent dir)).
- atomic_create: атомарное создание без перезаписи; существующий файл
  сравнивается БАЙТОВО (не разобранными JSON-объектами); после link
  выполняется fsync родительской директории.
- flock: кроссплатформенный адаптер (fcntl на POSIX, явно ограниченная
  гарантия на Windows — exclusive-mode + документация, не предположение
  о полноценном межпроцессном flock).
- append_jsonl_line / read_jsonl_manifest: append-only JSONL-manifest
  с блокировкой, flush/fsync и корректной классификацией повреждений.

Гарантии:
- Атомарная видимость: конкурентный процесс видит либо старый, либо
  новый файл целиком (os.replace/os.link).
- Crash-durability (POSIX): файл и родительская директория fsync'ятся,
  чтобы результат survived после сбоя питания. На платформах без
  поддержки fsync-директории (Windows, FAT) гарантия явно ограничена —
  метод _fsync_dir возвращает False, и это фиксируется, не скрывается.
"""
from __future__ import annotations

import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path


class DurabilityError(RuntimeError):
    """Запись не подтверждена durability (fsync каталога не выполнен)."""

try:  # fcntl — Unix-механизм; не импортируем безусловно (Windows).
    import fcntl as _fcntl
except ImportError:  # Windows
    _fcntl = None


class ArtifactConflictError(RuntimeError):
    """Существующий артефакт имеет другое содержимое — перезапись запрещена."""

    def __init__(self, path):
        self.path = Path(path)
        super().__init__(f"artifact exists with different content: {self.path}")


# ---------------------------------------------------------------------------
# flock-адаптер (кроссплатформенный, явные границы гарантий)

@contextmanager
def file_lock(fileobj):
    """Межпроцессная блокировка файла.

    POSIX (fcntl.flock): полноценная exclusive блокировка.
    Windows: msvcrt.locking — сегментная блокировка; это не эквивалент
    flock, поэтому гарантия ограничена (предотвращает простой поток, не
    является дубликатом fs-fsync гарантии). Платформа фиксируется.
    """
    if _fcntl is not None and os.name != "nt":
        _fcntl.flock(fileobj.fileno(), _fcntl.LOCK_EX)
        try:
            yield
        finally:
            _fcntl.flock(fileobj.fileno(), _fcntl.LOCK_UN)
    else:
        # Windows — явно ограниченная гарантия, документированная.
        import msvcrt
        fileobj.seek(0)
        if fileobj.read(1) == b"":
            fileobj.seek(0)
            fileobj.write(b"0")
            fileobj.flush()
        fileobj.seek(0)
        msvcrt.locking(fileobj.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            try:
                fileobj.seek(0)
                msvcrt.locking(fileobj.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass


def _fsync_dir(path: Path) -> bool:
    """fsync родительской директории (POSIX). Возвращает True если
    подтверждение выполнено, False — если не поддерживается."""
    if os.name == "nt":
        return False  # Windows: fsync каталога не предоставляется
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return False
    try:
        os.fsync(fd)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


# ---------------------------------------------------------------------------
# Атомарная запись

def atomic_replace(path: Path, data: bytes) -> bool:
    """Атомарно заменить/создать файл (crash-durable на POSIX).

    write -> fsync(file) -> os.replace -> fsync(parent dir).
    Возвращает True только если выполнены оба подтверждения: fsync файла
    и fsync каталога. Если fsync каталога не выполнен (например, не
    поддерживается или OSError) — возвращает False: durability не
    гарантирована, caller должен об этом знать (AUD-06).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        # AUD-06: результат fsync каталога фиксируется, не игнорируется.
        # Если подтверждение каталога не выполнено — False (durability
        # не гарантирована), caller может реагировать.
        return _fsync_dir(path.parent)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def atomic_create(path: Path, data: bytes) -> bool:
    """Атомарно создать файл, если он отсутствует или имеет идентичные байты.

    - временный файл создаётся в той же директории (тот же filesystem);
    - flush + fsync(file);
    - os.link — атомарное создание без перезаписи;
    - существующий файл сравнивается по BYTES: идентичное содержимое —
      идемпотентный успех, отличающееся — ArtifactConflictError;
    - после link — fsync родительской директории (POSIX).

    Возвращает True при создании или идентичном повторном создании.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() == data:
            # AUD-06: подтверждение каталога — результат фиксируется.
            return _fsync_dir(path.parent)
        raise ArtifactConflictError(path)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path)
        # AUD-06: подтверждение каталога фиксируется.
        return _fsync_dir(path.parent)
    except FileExistsError:
        if path.read_bytes() == data:
            return _fsync_dir(path.parent)
        raise ArtifactConflictError(path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def append_jsonl_line(path: Path, record: dict, *,
                      strict: bool = False) -> bool:
    """Append-only запись одной строки JSONL с flock + flush + fsync.

    Не перезаписывает существующие строки; конкурентная запись
    блокируется flock (адаптер).

    АUD-06: результат fsync каталога фиксируется, не игнорируется.
    Возвращает True, если выполнены оба подтверждения (файл + каталог).
    Если fsync каталога не выполнен:
      - strict=True → raise DurabilityError;
      - strict=False (манифест-диагностика, weak-режим) → False,
        durability слабее (без подтверждения каталога), не скрыто.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with open(path, "a", encoding="utf-8") as f:
        with file_lock(f):
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
    ok = _fsync_dir(path.parent)
    if not ok and strict:
        raise DurabilityError(
            f"append_jsonl_line: fsync каталога не выполнен для {path}")
    return ok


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
                return records, "truncated_tail"
            return records, "manifest_corrupted"
    return records, "ok"
