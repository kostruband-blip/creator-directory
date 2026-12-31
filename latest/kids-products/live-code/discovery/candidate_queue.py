from __future__ import annotations
import re as _re
def _slugify_name(name: str, fallback: str = '') -> str:
    s = _re.sub(r'[^a-z0-9]+', '-', str(name or '').lower()).strip('-')
    return s or fallback

"""Persistent local candidate queue; discovery is not verification."""
import hashlib, json, os, time, re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from contextlib import contextmanager

try:
    from scripts.atomic_io import (atomic_create, atomic_replace,
                     ArtifactConflictError, DurabilityError)
except ImportError:  # прямые запуски из discovery/
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.atomic_io import (atomic_create, atomic_replace,
                                   ArtifactConflictError, DurabilityError)


# DurabilityError импортируется из scripts.atomic_io (один источник).

# AUD-06: явная поддержка fsync каталога (POSIX). На Windows не
# поддерживается — зафиксировано в флаге, не через os.name в pathlib.
_SUPPORTS_DIR_FSYNC = os.name != "nt"


class QuarantineConflictError(RuntimeError):
    """quarantine-файл с тем же ID, но другим содержимым — без перезаписи."""

    def __init__(self, qid: str, path):
        self.qid = qid
        self.path = Path(path)
        super().__init__(f"quarantine conflict for {qid}: {self.path}")


class QuarantineIntegrityError(RuntimeError):
    """Повреждённая/некорректная quarantine-запись — восстановление отменено.

    Кандидат не удаляется из активной очереди, чтобы не потерять данные.
    """

    def __init__(self, path, reason: str):
        self.path = Path(path)
        self.reason = reason
        super().__init__(f"quarantine integrity error at {self.path}: {reason}")

STATUSES = {"queued", "processing", "dossier_created", "blocked", "failed", "needs_review"}

def canonicalize_url(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("URL is required")
    p = urlsplit(value.strip())
    if p.scheme.lower() not in {"http", "https"} or not p.hostname:
        raise ValueError("Expected absolute HTTP(S) URL")
    host = p.hostname.lower()
    if p.port:
        host += ":" + str(p.port)
    path = re.sub(r"/+", "/", p.path or "/")
    if path != "/":
        path = path.rstrip("/")
    return urlunsplit((p.scheme.lower(), host, path, "", ""))

def default_path() -> Path:
    if os.environ.get("MC_DATA"):
        return Path(os.environ["MC_DATA"]) / "discovery" / "queue.json"
    root = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(root) / "MegaCatalog-v2" / "discovery" / "queue.json"

def _is_same_item(x, item) -> bool:
    """Проверить, что элемент x — это item (по candidate_id либо содержимому)."""
    if not isinstance(x, dict) or not isinstance(item, dict):
        return x is item
    x_cid = x.get("candidate_id")
    i_cid = item.get("candidate_id")
    if isinstance(x_cid, str) and isinstance(i_cid, str) and x_cid and i_cid:
        return x_cid == i_cid
    if x_cid or i_cid:
        return False
    return x.get("canonical_url") == item.get("canonical_url") and json.dumps(
        x, sort_keys=True, default=str) == json.dumps(item, sort_keys=True,
                                                     default=str)


def _items_identical(x, item) -> bool:
    """Полное равенство двух записей (для идемпотентности quarantine)."""
    if not isinstance(x, dict) or not isinstance(item, dict):
        return x == item
    return json.dumps(x, sort_keys=True, default=str) == json.dumps(
        item, sort_keys=True, default=str)


def _original_index(items: list, item) -> int | None:
    """Исходная позиция элемента в списке ДО фильтрации."""
    for i, x in enumerate(items):
        if _is_same_item(x, item):
            return i
    return None


class CandidateQueue:
    def __init__(self, path=None, *, require_dir_fsync: bool = True):
        """Инициализация очереди с явной политикой durability (AUD-06).

        - require_dir_fsync=True (по умолчанию): crash-durability требует
          fsync каталога. На Windows (os.name == "nt") fsync каталога
          не предоставляется — при construction выдаётся понятная ошибка,
          если строгая политика не отключена явно.
        - require_dir_fsync=False: weak-режим с документированной
          более слабой гарантией durability (без fsync каталога). Это
          не скрытая ошибка — режим явно зафиксирован.
        """
        self.path = Path(path) if path else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        self.require_dir_fsync = require_dir_fsync
        if require_dir_fsync and not _SUPPORTS_DIR_FSYNC:
            # fsync каталога на Windows не поддерживается — явный отказ
            # при запуске, не скрытое неподтверждение на каждой записи.
            raise DurabilityError(
                "CandidateQueue: строгая crash-durability требует fsync "
                "каталога, который не поддерживается на Windows. "
                "Используйте require_dir_fsync=False для documented "
                "weak-режима либо запуск на POSIX.")

    @contextmanager
    def _lock(self):
        f = open(self.lock_path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                if f.read(1) == b"":
                    f.seek(0); f.write(b"0"); f.flush()
                f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            yield
        finally:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            finally:
                f.close()

    def _read(self):
        if not self.path.exists():
            return {"schema": "candidate-queue-v1", "items": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError("Queue file is unreadable") from exc
        if not isinstance(data, dict) or data.get("schema") != "candidate-queue-v1" or not isinstance(data.get("items"), list):
            raise RuntimeError("Invalid queue schema")
        return data

    def _write(self, data):
        # AUD-06: crash-durable запись очереди через atomic_replace
        # (write -> fsync(file) -> os.replace -> fsync(dir)).
        data_bytes = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        ok = atomic_replace(self.path, data_bytes)
        # AUD-06: если fsync каталога не подтверждён (atomic_replace
        # вернул False), durability не гарантирована. При строгой
        # политике — исключение; в weak-режиме — явное неподтверждение,
        # не прячем результат.
        if not ok and self.require_dir_fsync:
            raise DurabilityError(
                f"atomic_replace: fsync каталога не выполнен для {self.path}"
                " — запись не crash-durable")

    def enqueue(self, *, url, name, origin, discovered_data=None):
        canonical = canonicalize_url(url)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Candidate name is required")
        if not isinstance(origin, str) or not origin.strip():
            raise ValueError("Origin is required")
        if discovered_data is not None and not isinstance(discovered_data, dict):
            raise ValueError("discovered_data must be an object")
        cid = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]
        with self._lock():
            data = self._read()
            for item in data["items"]:
                if item.get("canonical_url") == canonical:
                    return {"created": False, "candidate": item}
            now = int(time.time())
            item = {"candidate_id": cid, "name": name.strip(), "url": url.strip(),
                    "canonical_url": canonical, "origin": origin.strip(),
                    "slug": _slugify_name(name), "discovered_data": discovered_data or {}, "status": "queued",
                    "attempts": 0, "created_at": now, "updated_at": now, "last_error": None}
            data["items"].append(item); self._write(data)
            return {"created": True, "candidate": item}

    def list_items(self, status=None):
        if status is not None and status not in STATUSES:
            raise ValueError("Unknown status")
        with self._lock():
            items = self._read()["items"]
            return [x for x in items if status is None or x.get("status") == status]

    def claim_next(self, candidate_id=None):
        """Claim the first queued item, or exactly ``candidate_id`` when given."""
        with self._lock():
            # AUD-01: восстановление карантина до выбора кандидата.
            self._reconcile_quarantine_locked()
            data = self._read()
            for item in data["items"]:
                if candidate_id is not None and item.get("candidate_id") != candidate_id:
                    continue
                if item.get("status") == "queued":
                    item["status"] = "processing"
                    item["attempts"] = int(item.get("attempts", 0)) + 1
                    item["updated_at"] = int(time.time())
                    self._write(data)
                    return item
            return None

    def set_status(self, candidate_id, status, error=None):
        if status not in STATUSES:
            raise ValueError("Unknown status")
        with self._lock():
            data = self._read()
            for item in data["items"]:
                if item.get("candidate_id") == candidate_id:
                    item.update(status=status, last_error=error, updated_at=int(time.time()))
                    self._write(data)
                    return item
            raise KeyError("Candidate not found: " + candidate_id)

    def stats(self):
        with self._lock():
            items = self._read()["items"]
            result = {s: 0 for s in sorted(STATUSES)}
            for item in items:
                if item.get("status") in result:
                    result[item["status"]] += 1
            result["total"] = len(items)
            return result

    def quarantine_dir(self) -> Path:
        """Путь к quarantine-записям (сразу рядом с очередью)."""
        return self.path.parent / "quarantine"

    def quarantine_item(self, item, reason: str) -> dict:
        """Атомарно переместить повреждённую запись в quarantine.

        Одна транзакция под одной блокировкой очереди:
        1. исходный список и индекс — ДО фильтрации;
        2. полная запись quarantine (исходная запись, позиция, причина);
        3. durable-запись quarantine (atomic_create, bytes-сравнение);
        4. удаление элемента из активной очереди и сохранение очереди.

        Повторный qid: идентичное содержимое — идемпотентный успех;
        другое содержимое — QuarantineConflictError (без перезаписи).
        """
        cid = item.get("candidate_id") if isinstance(item, dict) else None
        qid = (
            cid
            or hashlib.sha256(
                json.dumps(item, sort_keys=True, default=str).encode()
            ).hexdigest()[:20]
        )
        with self._lock():
            data = self._read()
            original_items = data["items"]
            original_index = _original_index(original_items, item)
            record = {
                "quarantine_id": qid,
                "candidate_id": cid,
                "reason": reason,
                "detected_at": int(time.time()),
                "original_index": original_index,
                "item": item,
            }
            qroot = self.quarantine_dir()
            qpath = qroot / f"{qid}.json"
            data_bytes = (json.dumps(record, ensure_ascii=False,
                                     sort_keys=True) + "\n").encode("utf-8")
            # 3. quarantine — durable; конфликт содержимого — явная ошибка.
            # Идентичность — по исходной записи (item), а не по метаданным
            # quarantine (reason/detected_at меняются между запусками).
            existing = None
            if qpath.exists():
                try:
                    existing = json.loads(qpath.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    existing = None
                if (isinstance(existing, dict)
                        and not _items_identical(existing.get("item"), item)):
                    raise QuarantineConflictError(qid, qpath)
            # IMPORTANT (AUD-01): наличие quarantine-файла НЕ означает, что
            # операция завершена. Завершение подтверждается только после
            # того, как кандидат исключён из активной очереди. Поэтому
            # даже при идентичном qid мы ПРОДОЛЖАЕМ: исключаем из очереди.
            # atomic_create — только если карантин-файла ещё нет (record
            # содержит reason/detected_at, меняющиеся между вызовами, поэтому
            # повторное создание идентичного item совпадет по bytes).
            if existing is None:
                try:
                    ok = atomic_create(qpath, data_bytes)
                except ArtifactConflictError as exc:
                    raise QuarantineConflictError(qid, qpath) from exc
                if not ok and self.require_dir_fsync:
                    # AUD-06: подтверждение каталога не выполнено —
                    # карантин не crash-durable (при строгой политике).
                    raise DurabilityError(
                        f"atomic_create: fsync каталога не выполнен для {qpath}")
            # 4. удаление из активной очереди — ключевой шаг идемпотентности.
            data["items"] = [
                x for x in original_items
                if not _is_same_item(x, item)
            ]
            self._write(data)
        return existing if isinstance(existing, dict) else record

    def _load_quarantine_record(self, path: Path) -> dict:
        """Загрузить quarantine-запись с проверкой целостности.

        Повреждённый/некорректный карантин-файл — явная ошибка
        (QuarantineIntegrityError), candidate не удаляется из очереди.
        """
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise QuarantineIntegrityError(path, str(exc)) from exc
        if not isinstance(rec, dict):
            raise QuarantineIntegrityError(path, "quarantine record not object")
        if not isinstance(rec.get("quarantine_id"), str) or not rec["quarantine_id"]:
            raise QuarantineIntegrityError(path, "missing quarantine_id")
        if not isinstance(rec.get("item"), dict):
            raise QuarantineIntegrityError(path, "missing item")
        return rec

    def _reconcile_quarantine_locked(self) -> int:
        """Восстановить согласованность при УЖЕ удерживаемой блокировке.

        Проверяет целостность каждой quarantine-записи, её идентификатор
        и соответствие кандидату в очереди. Повреждённая запись —
        ошибка восстановления, кандидат не удаляется.

        Возвращает количество карантин-записей, прошедших проверку
        целостности (идемпотентно — даже если кандидат уже исключён).
        """
        qroot = self.quarantine_dir()
        data = self._read()
        items = list(data["items"])
        removed_ids = set()
        checked = 0
        for qpath in sorted(qroot.glob("*.json")):
            rec = self._load_quarantine_record(qpath)  # damaged -> error
            checked += 1
            rec_cid = rec.get("candidate_id")
            if not isinstance(rec_cid, str):
                continue
            # Найти совпадающий кандидат в очереди и убрать его.
            for i, x in enumerate(items):
                if not isinstance(x, dict):
                    continue
                x_cid = x.get("candidate_id")
                if x_cid != rec_cid:
                    continue
                if not _items_identical(rec.get("item"), x):
                    raise QuarantineIntegrityError(
                        qpath, "quarantine item differs from queue item")
                del items[i]
                removed_ids.add(rec_cid)
                break
        if removed_ids:
            data["items"] = items
            self._write(data)
        return checked

    def reconcile_quarantine(self) -> int:
        """Восстановить согласованность quarantine и активной очереди.

        Получает блокировку самостоятельно (не взаимную с уже
        удерживаемой). Идемпотентна; проверяет целостность карантинных
        записей. Повреждённый карантин — QuarantineIntegrityError,
        кандидат не удаляется.
        """
        with self._lock():
            return self._reconcile_quarantine_locked()

    def bootstrap(self) -> int:
        """Bootstrap: восстановление до разрешения обработки очереди.

        Вызывает восстановительную синхронизацию карантина до любого
        использования очереди.
        """
        with self._lock():
            return self._reconcile_quarantine_locked()
