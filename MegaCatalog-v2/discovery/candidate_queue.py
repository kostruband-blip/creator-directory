from __future__ import annotations
import re as _re
def _slugify_name(name: str, fallback: str = '') -> str:
    s = _re.sub(r'[^a-z0-9]+', '-', str(name or '').lower()).strip('-')
    return s or fallback

"""Persistent local candidate queue; discovery is not verification."""
import hashlib, json, os, tempfile, time, re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from contextlib import contextmanager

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

class CandidateQueue:
    def __init__(self, path=None):
        self.path = Path(path) if path else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.path.with_suffix(self.path.suffix + ".lock")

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
        fd, name = tempfile.mkstemp(prefix=self.path.name + ".", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(name, self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)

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

    def claim_next(self):
        with self._lock():
            data = self._read()
            for item in data["items"]:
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
