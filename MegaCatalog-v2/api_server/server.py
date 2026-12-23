#!/usr/bin/env python3
"""MegaCatalog read-only API server (stdlib only).

Serves the approved dataset and individual cards over HTTP.

Boundaries (see deployment note):
- Listens on 0.0.0.0:8092 (PORT env overridable).
- Only GET/HEAD are allowed; everything else -> 405.
- Read-only: never writes to /opt/megacatalog or /var/lib/megacatalog.
- The dataset is read directly from MC_DATASET (default
  /opt/megacatalog/data/exports/auto-approved-dataset.json) on every request
  so published cards are always fresh — no disk copy, no stale cache.
"""

import gzip
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

HOST = "0.0.0.0"
PORT = int(os.environ.get("MC_PORT", "8092"))
# Read-only dataset path. Env override; default is the live approved export.
DATASET_PATH = os.environ.get(
    "MC_DATASET", "/opt/megacatalog/data/exports/auto-approved-dataset.json"
)
CACHE_CONTROL = "public, max-age=60"


def _load_dataset():
    """Read the dataset file fresh. Returns (payload, error_response)."""
    try:
        with open(DATASET_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh), None
    except FileNotFoundError:
        return None, (503, "dataset not found")
    except (json.JSONDecodeError, OSError) as exc:
        return None, (500, "dataset read error: %s" % exc)


def _items_list(payload):
    """Extract the list of approved items from either shape."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("items", "cards", "approved"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    return []


class Handler(BaseHTTPRequestHandler):
    server_version = "MegaCatalogAPI/1.0"
    protocol_version = "HTTP/1.1"

    # --- helpers -----------------------------------------------------------
    def _send_json(self, status, obj, cache=True):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        # gzip для крупных ответов (/dataset, /items): Vercel Hobby не проксирует
        # весь /dataset при большом объёме (лимит ответа ~4.5 МБ). Сжатие сильно
        # снижает размер. Применяем, если клиент просит gzip и ответ не микро-размер.
        accept_enc = self.headers.get("Accept-Encoding", "")
        gzip_enc = "gzip" in accept_enc and len(raw) > 1024
        body = gzip.compress(raw) if gzip_enc else raw
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if gzip_enc:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        if cache:
            self.send_header("Cache-Control", CACHE_CONTROL)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_empty(self, status, cache=False):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        if cache:
            self.send_header("Cache-Control", CACHE_CONTROL)
        self.end_headers()

    # --- routing -----------------------------------------------------------
    def _handle(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path).rstrip("/") or "/"

        if path == "/health":
            self._send_json(200, {"ok": True, "service": "mega-catalog"}, cache=False)
            return

        if path == "/dataset":
            payload, err = _load_dataset()
            if err is not None:
                self._send_json(err[0], {"error": err[1]}, cache=False)
                return
            self._send_json(200, payload)
            return

        if path.startswith("/items/"):
            slug = path[len("/items/"):]
            if not slug:
                self._send_json(404, {"error": "missing slug"}, cache=False)
                return
            payload, err = _load_dataset()
            if err is not None:
                self._send_json(err[0], {"error": err[1]}, cache=False)
                return
            for item in _items_list(payload):
                if isinstance(item, dict) and str(item.get("slug", "")).strip() == slug:
                    self._send_json(200, item)
                    return
            self._send_json(404, {"error": "item not found", "slug": slug}, cache=False)
            return

        self._send_json(404, {"error": "not found"}, cache=False)

    def do_GET(self):
        self._handle()

    def do_HEAD(self):
        self._handle()

    def _method_not_allowed(self):
        self._send_empty(405)

    do_POST = _method_not_allowed
    do_PUT = _method_not_allowed
    do_PATCH = _method_not_allowed
    do_DELETE = _method_not_allowed
    do_OPTIONS = _method_not_allowed

    def log_message(self, fmt, *args):
        # Keep stdout minimal; one line per request is enough for deploy.log.
        sys.stdout.write("%s - %s\n" % (self.address_string(), fmt % args))
        sys.stdout.flush()


def main():
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    sys.stdout.write("mega-catalog api listening on %s:%d, dataset=%s\n" % (HOST, PORT, DATASET_PATH))
    sys.stdout.flush()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
