import hashlib
import json
import os
import pathlib
import re
import threading
import time
import urllib.error
import urllib.request

_LOCK = threading.Lock()
_ORIG_OPEN = urllib.request.urlopen
_SKIP_HOSTS = ("https://googleapis.com", "https://vercel.com", "github.com", "https://githubusercontent.com")

def _dump_dir():
    base = os.environ.get("MC_RAW_HTTP_DIR")
    if not base:
        mc_data = os.environ.get("MC_DATA") or "/var/lib/megacatalog"
        day = time.strftime("%Y-%m-%d", time.gmtime())
        base = str(pathlib.Path(mc_data) / "raw-http" / day)
    p = pathlib.Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p

def _safe_slug(url):
    s = re.sub(r"^https?://", "", url)
    s = re.sub(r"[^a-zA-Z0-9._-]+", "_", s).strip("_")
    return s[:80] or "page"

def _record(req_url, final_url, status, headers, body_bytes, err=None):
    try:
        if any(h in (req_url or "") for h in _SKIP_HOSTS):
            return
        d = _dump_dir()
        ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        h = hashlib.sha256(body_bytes or b"").hexdigest()[:12]
        fname = f"{ts}_{_safe_slug(req_url)}_{h}.body"
        with _LOCK:
            fpath = d / fname
            if not fpath.exists():
                fpath.write_bytes(body_bytes or b"")
                try:
                    os.chmod(fpath, 0o644)
                except OSError:
                    pass
            meta = {
                "ts": ts,
                "requested_url": req_url,
                "final_url": final_url,
                "status": status,
                "bytes": len(body_bytes or b""),
                "sha256": h,
                "file": fname,
                "content_type": (headers or {}).get("Content-Type", ""),
                "error": err,
            }
            idx = d / "index.jsonl"
            with idx.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(meta, ensure_ascii=False) + "\n")
            try:
                os.chmod(idx, 0o644)
            except OSError:
                pass
    except Exception:
        pass

class _CachedResponse:
    def __init__(self, orig, data):
        self._orig = orig
        self._data = data
        self._pos = 0
        self.status = getattr(orig, "status", None)
        self.headers = getattr(orig, "headers", {})
        self.url = getattr(orig, "url", "")

    def read(self, amt=-1):
        if amt is None or amt < 0:
            chunk = self._data[self._pos:]
            self._pos = len(self._data)
            return chunk
        chunk = self._data[self._pos:self._pos + amt]
        self._pos += len(chunk)
        return chunk

    def readline(self, limit=-1):
        nl = self._data.find(b"\n", self._pos)
        end = len(self._data) if nl < 0 else nl + 1
        if limit is not None and limit >= 0:
            end = min(end, self._pos + limit)
        chunk = self._data[self._pos:end]
        self._pos = end
        return chunk

    def geturl(self):
        return self._orig.geturl()

    def getcode(self):
        return self._orig.getcode()

    def info(self):
        return self._orig.info()

    def close(self):
        return self._orig.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def __getattr__(self, name):
        return getattr(self._orig, name)

def _wrapped_urlopen(url, *args, **kwargs):
    req_url = url.full_url if hasattr(url, "full_url") else str(url)
    try:
        resp = _ORIG_OPEN(url, *args, **kwargs)
    except urllib.error.HTTPError as he:
        try:
            err_body = he.read()
        except Exception:
            err_body = b""
        _record(req_url, getattr(he, "url", req_url), he.code, dict(he.headers or {}), err_body, err=str(he))
        try:
            import io
            he.fp = io.BytesIO(err_body)
        except Exception:
            pass
        raise
    except Exception as exc:
        _record(req_url, req_url, None, {}, b"", err=f"{type(exc).__name__}: {exc}")
        raise

    if any(h in (req_url or "") for h in _SKIP_HOSTS):
        return resp
    data = resp.read()
    hdrs = dict(resp.headers.items()) if getattr(resp, "headers", None) else {}
    _record(req_url, getattr(resp, "url", req_url), getattr(resp, "status", None), hdrs, data)
    return _CachedResponse(resp, data)

if os.environ.get("MC_DISABLE_RAW_HTTP") != "1":
    urllib.request.urlopen = _wrapped_urlopen
