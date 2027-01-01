from __future__ import annotations
import re as _re_slug
def _clean_item_slug(slug: str, item_name: str) -> str:
    if _re_slug.fullmatch(r'[0-9a-f]{20}', str(slug or '')):
        s = _re_slug.sub(r'[^a-z0-9]+', '-', str(item_name or '').lower()).strip('-')
        if s:
            return s
    return slug


import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

from research.discovery_safety import unsafe_error_detail, safe_error_message, UnsafeURL

from discovery.candidate_queue import CandidateQueue
from research.research_engine import (
    build_dossier, canonicalize_url, export_store_bundle, write_dossier,
)
from scripts.schema_version import make_diagnostic

MAX_BYTES = 1_500_000
TIMEOUT = 20
USER_AGENT = "MegaCatalog-v2-ResearchCollector/1.0"


def _set_failed(queue, cid: str, payload: dict) -> None:
    """Перевод элемента в failed с сохранением причины (AUD-01).

    Ошибка set_status (не KeyError) НЕ маскирует первоначальный сбой:
    KeyError (элемент уже удалён) — нормально, любая другая ошибка
    фиксируется в stderr рядом с исходной диагностикой.
    """
    try:
        queue.set_status(cid, "failed",
                         error=json.dumps(payload, ensure_ascii=False))
    except KeyError:
        pass  # элемент уже удалён из очереди — сбой не теряется в логе
    except Exception as status_err:
        print(f"ELEMENT_FAILED (status_write_error: {status_err!r}): "
              + json.dumps(payload, ensure_ascii=False), file=sys.stderr)
    else:
        print("ELEMENT_FAILED: " + json.dumps(payload, ensure_ascii=False),
              file=sys.stderr)


def make_request_id(batch_id: str, candidate_key: str, slug: str,
                    index: int) -> str:
    """Единый request_id логического запроса (AUD-06).

    Записывается в run.log, fetch_results и raw-http — один и тот же
    идентификатор для одного логического запроса по всем трём местам.

    candidate_key однозначно связывает запрос с кандидатом (canonical
    URL / candidate_id): request_id не может быть переиспользован для
    другого кандидата, и повторный логический запрос сохраняет тот
    же request_id.
    """
    batch = (batch_id or "run").strip() or "run"
    key = (candidate_key or "").strip() or "unknown"
    return f"{batch}:{key}:{slug}:{index}"


def _batch_request_id() -> str:
    """Batch-request_id из env (MC_BATCH_REQUEST_ID), иначе "run"."""
    return (os.environ.get("MC_BATCH_REQUEST_ID") or "").strip() or "run"


def filtered_headers(headers) -> dict:
    """Allowlisted response metadata only; never cookies/auth/custom API headers or tokens."""
    allowed = {"content-type", "content-length", "content-encoding", "content-language",
               "last-modified", "etag", "date"}
    forbidden_key = re.compile(r"cookie|authorization|token|api[-_]?key|secret", re.I)
    forbidden_val = re.compile(
        r"bearer\s|api[_-]?key|(?:access|refresh)[_-]?token|authorization|set-cookie|cookie\s*=|sessionid=",
        re.I,
    )
    return {str(k): str(v) for k, v in (headers or {}).items()
            if str(k).lower() in allowed
            and not forbidden_key.search(str(k))
            and not forbidden_val.search(str(v))}


def _default_daily_http_dir(ts: str | None = None) -> Path:
    """Resolve daily raw-http archive directory without relying on optional env.

    Uses MC_RAW_HTTP_DAILY_DIR when explicitly configured; otherwise writes to
    the standard production layout: <mc_data()>/raw-http/<YYYY-MM-DD>.
    """
    env_dir = (os.environ.get("MC_RAW_HTTP_DAILY_DIR") or "").strip()
    if env_dir:
        return Path(env_dir)
    date_str = str(ts or utc_now())[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str):
        date_str = utc_now()[:10]
    from scripts.paths_cfg import mc_data
    return mc_data() / "raw-http" / date_str


def append_daily_http_index(daily_dir: Path, record: dict) -> dict:
    """Append a single full-audit record to raw-http/<YYYY-MM-DD>/index.jsonl.

    Never rewrites historical lines. Guarantees full 64-char sha256, request_id,
    parent_request_id, root_request_id, run_id, target_http_status,
    proxy_http_status, content_status, and filtered headers (without
    Set-Cookie, Cookie, Authorization, or tokens).
    """
    from scripts.atomic_io import append_jsonl_line
    daily_path = Path(daily_dir)
    daily_path.mkdir(parents=True, exist_ok=True)
    digest = str(record.get("sha256") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError(f"daily index requires full 64-char sha256, got length {len(digest)}")
    row = {
        "ts": record.get("received_at") or record.get("ts") or utc_now(),
        "request_id": record.get("request_id"),
        "parent_request_id": record.get("parent_request_id"),
        "root_request_id": record.get("root_request_id") or record.get("parent_request_id") or record.get("request_id"),
        "attempt_request_id": record.get("attempt_request_id") or record.get("request_id"),
        "run_id": record.get("run_id"),
        "requested_url": record.get("requested_url") or record.get("url"),
        "final_url": record.get("final_url"),
        "via": record.get("via"),
        "status": record.get("http_status"),
        "target_http_status": record.get("target_http_status"),
        "proxy_http_status": record.get("proxy_http_status"),
        "content_status": record.get("content_status"),
        "bytes": record.get("bytes"),
        "sha256": digest,
        "file": Path(str(record.get("body_file") or "")).name if record.get("body_file") else record.get("file"),
        "content_type": record.get("content_type"),
        "headers": filtered_headers(record.get("headers") or record.get("response_headers")),
        "error": record.get("error"),
    }
    if record.get("error_detail"):
        row["error_detail"] = record["error_detail"]
    append_jsonl_line(daily_path / "index.jsonl", row, strict=True)
    return row


class HTTPText(str):
    """Backwards-compatible text result carrying the actual proxy response bytes."""
    def __new__(cls, text, data, status, headers):
        obj = str.__new__(cls, text)
        obj.raw_bytes, obj.http_status = data, status
        obj.response_headers = filtered_headers(headers)
        return obj


class CollectionResponseError(ValueError):
    """A response was received but cannot be used; retain its transport facts."""
    def __init__(self, reason, response_page):
        super().__init__(reason)
        self.response_page = response_page
        self.code = response_page.get("http_status")


def _write_raw_http(root: Path, request_id: str, page: dict,
                   outcome: str, run_id: str = "") -> dict:
    """Append every attempt; body SHA is over exactly the stored bytes.

    index.jsonl is the public index, raw-http-manifest.jsonl is the existing
    replay-compatible alias. Old archives are never migrated in place.
    """
    from scripts.atomic_io import atomic_create, append_jsonl_line, DurabilityError
    run_id = run_id or os.environ.get("MC_RUN_ID") or None
    http_dir = Path(root) / "raw-http"
    http_dir.mkdir(parents=True, exist_ok=True)
    records = []
    attempt_pages = page.get("_attempt_pages") or [page]
    for index, attempt in enumerate(attempt_pages):
        body = attempt.get("raw_bytes")
        exact_bytes = isinstance(body, bytes)
        if not exact_bytes:
            body = str(attempt.get("raw_text") or attempt.get("html") or attempt.get("text") or "").encode("utf-8")
        digest = hashlib.sha256(body).hexdigest()
        rid_hash = hashlib.sha256(request_id.encode()).hexdigest()[:16]
        path = http_dir / (f"{safe_filename(request_id)}-{rid_hash}-{index}.body"
                           if page.get("_attempt_pages") else f"{safe_filename(request_id)}.body")
        if not atomic_create(path, body):
            raise DurabilityError("raw-http body directory fsync failed")
        headers = filtered_headers(attempt.get("response_headers") or attempt.get("headers"))
        root_rid = attempt.get("root_request_id") or attempt.get("parent_request_id") or request_id
        attempt_rid = attempt.get("request_id") or attempt.get("attempt_request_id")
        if not attempt_rid:
            if attempt.get("via") == "redirect":
                attempt_rid = f"{root_rid}:redirect:{index}"
            elif index == 0:
                attempt_rid = root_rid
            else:
                attempt_rid = f"{root_rid}:{attempt.get('via') or 'attempt'}:{index}"
        parent_rid = attempt.get("parent_request_id")
        if parent_rid is None and attempt_rid != root_rid:
            parent_rid = root_rid
        record = make_diagnostic("raw-http", request_id=attempt_rid, run_id=run_id,
            attempt_id=f"{root_rid}:{index}", attempt_index=index,
            attempt_request_id=attempt_rid,
            parent_request_id=parent_rid,
            root_request_id=root_rid,
            url=page.get("requested_url") or page.get("url", ""),
            requested_url=page.get("requested_url") or page.get("url", ""),
            final_url=attempt.get("final_url"), via=attempt.get("via", page.get("via")),
            transport_url=attempt.get("transport_url") or (("https://r.jina.ai/" if attempt.get("via",page.get("via"))=="fallback" else "")
                           + str(page.get("requested_url") or page.get("url") or "")),
            fallback_reason=page.get("fallback_reason"),
            http_status=attempt.get("http_status"),
            target_http_status=page.get("target_http_status"),
            proxy_http_status=page.get("proxy_http_status"),
            content_type=attempt.get("content_type"), charset=attempt.get("charset", "utf-8"), headers=headers, response_headers=(headers if attempt.get("response_headers") is not None else None),
            body_truncated=attempt.get("body_truncated",False),
            bytes=len(body), sha256=digest, body_file=str(path.resolve()),
            body_representation="response_bytes" if exact_bytes else "legacy_utf8_text",
            received_at=attempt.get("received_at") or utc_now(),
            **({"error_detail": attempt["error_detail"]} if attempt.get("error_detail") else {}),
            elapsed_ms=attempt.get("elapsed_ms"), error=attempt.get("error"),
            outcome=attempt.get("outcome") or outcome,
            url_id=page.get("url_id"), discovery_method=page.get("discovery_method"),
            source_sitemap_url=page.get("source_sitemap_url"),
            content_status=page.get("content_status"), usable=page.get("usable"),
            reason=page.get("reason"))
        for filename in ("index.jsonl", "raw-http-manifest.jsonl"):
            append_jsonl_line(http_dir / filename, record, strict=True)
        # Mandatory full-schema daily index in standard production path
        # (<MC_RAW_HTTP_DAILY_DIR> or <mc_data()>/raw-http/<YYYY-MM-DD>/index.jsonl).
        # Errors MUST propagate as archive save failures (never silently skipped).
        daily_dir = _default_daily_http_dir(record.get("received_at"))
        append_daily_http_index(daily_dir, record)
        record["daily_index_path"] = str((daily_dir / "index.jsonl").resolve())
        record["daily_index_saved"] = True
        records.append(record)
    return {**records[-1], "attempt_records": records}


def write_raw_http(root: Path, request_id: str, page: dict,
                   outcome: str, run_id: str = "") -> dict:
    try:
        return _write_raw_http(root, request_id, page, outcome, run_id)
    except (OSError, ValueError) as exc:
        return make_diagnostic("raw-http", request_id=request_id,
            root_request_id=request_id,
            parent_request_id=page.get("parent_request_id"),
            run_id=run_id or os.environ.get("MC_RUN_ID") or None,
            url=page.get("requested_url") or page.get("url", ""),
            requested_url=page.get("requested_url") or page.get("url", ""),
            final_url=page.get("final_url"), outcome=outcome,
            daily_index_saved=False,
            save_error="filesystem_error" if isinstance(exc, OSError) else f"archive_write_error:{type(exc).__name__}")


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "svg"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            value = re.sub(r"\s+", " ", data).strip()
            if value:
                self.parts.append(value)


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def safe_filename(value):
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-.")[:80] or "candidate"


def _fetch_page_direct(url, request_id: str = "", *, resource_kind="page",
                       network_policy=None, max_bytes=None, timeout_seconds=None):
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Only absolute HTTP(S) URLs are allowed: " + url)
    limit = min(max_bytes or MAX_BYTES, 8_000_000)
    accept = "text/html,application/xhtml+xml" if resource_kind == "page" else "application/xml,text/xml,text/plain,application/gzip"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    timeout = max(1, min(45, timeout_seconds or TIMEOUT))
    if network_policy is not None:
        from research.discovery_safety import guarded_open
        response_context = guarded_open(request, network_policy, timeout)
    else:
        response_context = urllib.request.urlopen(request, timeout=timeout)
    with response_context as response:
        final_url = response.geturl()
        content_type = response.headers.get_content_type()
        data = response.read(limit + 1)
        charset = response.headers.get_content_charset() or "utf-8"
        redirect_pages = getattr(response, "redirect_attempts", [])
        if (resource_kind == "page" and content_type not in {"text/html", "application/xhtml+xml", "text/plain"}) or len(data)>limit:
            raise CollectionResponseError("unsupported_content_type" if len(data)<=limit else "body_limit_exceeded",
                {"raw_bytes":data,"http_status":response.status,"final_url":final_url,
                 "content_type":content_type,"charset":charset,"received_at":utc_now(),
                 "body_truncated":len(data)>limit,"response_headers":filtered_headers(response.headers),
                 "_redirect_pages":redirect_pages})
        try:
            body = data.decode(charset, errors="replace")
        except LookupError:
            charset = "utf-8"
            body = data.decode(charset, errors="replace")
        # Block B (приёмка PR #166): необходимые response headers
        # сохраняются для raw-http артефакта (воспроизводимость и
        # диагностика). Ограниченный набор — без cookies/authorization.
        response_headers = {
            h: response.headers.get(h)
            for h in ("Content-Type", "Content-Length", "Content-Encoding",
                      "Content-Language", "Last-Modified", "ETag", "Date")
            if response.headers.get(h) is not None
        }
    if resource_kind != "page":
        text = body
    elif content_type == "text/plain":
        text = re.sub(r"\s+", " ", body).strip()
    else:
        parser = TextExtractor()
        parser.feed(body)
        text = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    return {
        "url": final_url,
        "_redirect_pages": redirect_pages,
        "transport_url": final_url if network_policy is not None else url,
        "content_type": content_type,
        "http_status": response.status,
        "target_http_status": response.status,
        "raw_bytes": data,
        "charset": charset,
        "received_at": utc_now(),
        "text": text[:12000],
        "text_length": len(text),
        "html": body if content_type != "text/plain" else "",
        # Единый request_id логического запроса (run.log / fetch_results /
        # raw-http).
        "request_id": request_id,
        # Сетевое событие редиректа: final_url отличается от requested_url.
        # Записывается отдельным событием, не перезаписывает первичный
        # HTTP-статус.
        "redirected": bool(final_url and final_url != url),
        "requested_url": url,
        "final_url": final_url,
        # Block B: необходимые response headers для raw-http артефакта.
        "response_headers": response_headers,
    }



def _unwrap_proxy_prefix(url: str) -> str:
    """Guard against double-wrapping r.jina.ai/https://r.jina.ai/... URLs."""
    prefix = "https://" + "r" + "." + "jina" + "." + "ai" + "/"
    cleaned = str(url or "").strip()
    while cleaned.lower().startswith(prefix):
        cleaned = cleaned[len(prefix):].strip()
    return cleaned


def _jina_fallback_raw(target_url: str, request_id: str = "") -> str:
    clean_target = _unwrap_proxy_prefix(target_url)
    proxy_url = ("https://" + "r" + "." + "jina" + "." + "ai" + "/") + clean_target
    req = urllib.request.Request(
        proxy_url,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = resp.read(MAX_BYTES + 1)
        charset = resp.headers.get_content_charset() or "utf-8"
        if len(data) > MAX_BYTES:
            raise CollectionResponseError("body_limit_exceeded",{
                "raw_bytes":data,"http_status":resp.status,"received_at":utc_now(),
                "body_truncated":True,"content_type":resp.headers.get_content_type(),
                "charset":charset,"response_headers":filtered_headers(resp.headers)})
        raw = HTTPText(data.decode(charset, errors="replace"), data, resp.status, resp.headers)
        raw.charset = charset
    # Сетевое событие прокси-обращения привязывается к исходному
    # request_id — отдельный событие, не перезапись первичного статуса.
    print(f"[NET] proxy_call request_id={request_id or '-'} target={clean_target}", flush=True)
    return raw

def _jina_fallback(target_url: str, request_id: str = "") -> str:
    return re.sub(r"\s+", " ", _jina_fallback_raw(target_url, request_id=request_id)).strip()


# Коды причин остановки сбора, которые видны в существующем поле reason строк fetch_results.
STOP_REASON_CODES = ("blocked_by_unknown_robots", "host_not_allowed")


def host_not_allowed_diagnostics(requested_url, page) -> dict | None:
    """Диагностика отказа host_not_allowed в полях строки Discovery.

    Источник — page["attempts"] (существующий формат попыток): переходы outcome == "redirect"
    в порядке выполнения и запись отказа с error_detail «host_not_allowed: <URL>».
    redirect_chain содержит только фактически наблюдавшиеся переходы; при их отсутствии [].
    Отказанная цель добавляется в конец цепочки только если переход был выполнен.
    Если какой-либо элемент цепочки нельзя безопасно санитизировать, ключ redirect_chain
    не добавляется, а отказ остаётся в error_detail без подстановки адреса.
    Возвращает None, если отказа host_not_allowed нет.
    """
    from research.discovery_safety import safe_target
    attempts = (page or {}).get("attempts") or []
    failing_index = next(
        (i for i, a in enumerate(attempts)
         if isinstance(a, dict) and str(a.get("error_detail") or "").startswith("host_not_allowed:")),
        None,
    )
    if failing_index is None:
        return None
    failing = attempts[failing_index]
    detail = failing["error_detail"]
    source = safe_target(requested_url or "") or "<url>"
    diag = {"reason": "host_not_allowed", "requested_url": source, "url": source,
            "final_url": None, "error_detail": detail}
    hops = [a.get("final_url") for a in attempts[:failing_index]
            if isinstance(a, dict) and a.get("outcome") == "redirect"]
    refused = re.findall(r"https?://\S+", detail)
    raw_chain = hops + refused[:1] if hops and refused else []
    chain = []
    for raw in raw_chain:
        clean = safe_target(raw) if isinstance(raw, str) else ""
        if not clean:
            return diag  # безопасная цепочка не формируется: без выдуманного адреса
        chain.append(clean)
    diag["redirect_chain"] = chain
    diag["final_url"] = chain[-1] if chain else source
    return diag


def stop_reason_code(fetch_results) -> str | None:
    """Первая структурированная причина остановки из поля reason строк fetch_results.

    None означает общий случай без пригодных страниц (прежнее поведение).
    """
    for row in fetch_results or []:
        if row.get("reason") in STOP_REASON_CODES:
            return row["reason"]
    return None


def fetch_failure_fields(error) -> dict:
    """Безопасные поля диагностики сбоя для строки fetch_results (PR 7).

    error_type    — тип исходного исключения. Для обёртки fetch_page (RuntimeError) — тип причины.
    error_detail  — короткое безопасное сообщение причины (для UnsafeURL — санитизированный отказ).
                    Пусто, если сообщения нет: текст не выдумывается.
    failure_stage — транспортный этап последней неуспешной попытки: direct / fallback;
                    fetch — исключение вне fetch_page.
    Неизвестные исключения остаются под своим именем и не относятся к сети.
    """
    page = getattr(error, "page", None)
    attempts = [a for a in (page.get("attempts") or []) if isinstance(a, dict)] if isinstance(page, dict) else []
    failing = [a for a in attempts if a.get("error")]
    last = failing[-1] if failing else {}
    if hasattr(error, "cause_error_type"):
        cause_type, cause_message = error.cause_error_type, getattr(error, "cause_message", "") or ""
    else:
        cause_type = last.get("error") or type(error).__name__
        cause_message = safe_error_message(error) if not last else ""
    if isinstance(error, UnsafeURL):
        cause_type = "UnsafeURL"
        cause_message = unsafe_error_detail(error) or cause_message
    out = {"error_type": cause_type, "failure_stage": last.get("via") or "fetch"}
    if cause_message:
        out["error_detail"] = cause_message
    return out


def fetch_page(url: str, *args, **kwargs):
    """The sole direct/proxy retry owner. Never infer HTTP status from digits."""
    import time
    import uuid
    from research.content_validator import extract_http_status
    request_id = kwargs.pop("request_id", "") or uuid.uuid4().hex
    direct_only = kwargs.pop("direct_only", False) or kwargs.get("network_policy") is not None or kwargs.get("resource_kind", "page") != "page"
    attempts, attempt_pages = [], []
    target_status = None
    started = time.monotonic()
    try:
        result = _fetch_page_direct(url, request_id=request_id, *args, **kwargs)
        if not isinstance(result, dict):
            result = {"text": str(result), "http_status": 200}
        target_status = result.get("target_http_status", result.get("http_status"))
        result.update(via="direct", requested_url=url, request_id=request_id,
                      root_request_id=request_id, parent_request_id=None,
                      target_http_status=target_status, proxy_http_status=None)
        result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        result["outcome"] = "received"
        result["attempt_request_id"] = request_id
        redirects = result.pop("_redirect_pages", [])
        attempt_pages.extend(redirects)
        attempts.extend({k:r.get(k) for k in ("via","http_status","final_url","outcome")} for r in redirects)
        attempt_pages.append(dict(result))
        attempts.append({k: result.get(k) for k in ("via", "http_status", "final_url", "elapsed_ms", "outcome", "request_id", "root_request_id", "attempt_request_id", "parent_request_id")})
        # direct_only: результат detect_empty_content не используется (решение о fallback
        # не принимается). Вызов выполняется только когда он влияет на решение, поэтому
        # классификация страницы (content_validator.classify_page) делает его ровно один раз.
        if direct_only:
            result.update(attempts=attempts, _attempt_pages=attempt_pages)
            return result
        from research.content_validator import detect_empty_content
        empty_check = detect_empty_content(result)
        if len(result.get("text", "")) >= 1200 and not empty_check["is_empty"]:
            result.update(attempts=attempts, _attempt_pages=attempt_pages)
            return result
        fallback_reason = empty_check["reason"] if empty_check["is_empty"] else "direct_text_too_short"
    except Exception as error:
        target_status = extract_http_status(error)
        fallback_reason = type(error).__name__
        cause_type, cause_message = type(error).__name__, safe_error_message(error)
        body = b""
        if isinstance(error, urllib.error.HTTPError):
            try:
                body = error.read(MAX_BYTES + 1)
            except (OSError, ValueError, AttributeError):
                pass
        response_page = getattr(error,"response_page",{})
        redirects = getattr(error,"redirect_attempts",[]) or response_page.pop("_redirect_pages", [])
        attempt_pages.extend(redirects)
        attempts.extend({k:r.get(k) for k in ("via","http_status","final_url","outcome")} for r in redirects)
        error_headers = filtered_headers(getattr(error,"headers",None))
        attempt_pages.append({**response_page,"via": "direct", "http_status": target_status,
            "request_id": request_id, "root_request_id": request_id,
            "attempt_request_id": request_id, "parent_request_id": None,
            "raw_bytes": response_page.get("raw_bytes",body),
            "body_truncated":response_page.get("body_truncated",len(body)>MAX_BYTES),
            "response_headers":response_page.get("response_headers",error_headers),
            "content_type":response_page.get("content_type",next((v for k,v in error_headers.items() if k.lower()=="content-type"),None)),
            "final_url":response_page.get("final_url",getattr(error, "url", None)) if target_status is not None else None,
            "received_at": utc_now(), "elapsed_ms": round((time.monotonic()-started)*1000),
            "error": type(error).__name__, "outcome": "response_rejected" if response_page else ("http_error" if target_status else "connection_error"),
            **({"error_detail": unsafe_error_detail(error)} if unsafe_error_detail(error) else {})})
        attempts.append({k:v for k,v in attempt_pages[-1].items() if k not in ("raw_bytes", "response_headers")})
    if direct_only:
        failed = RuntimeError("direct_fetch_failed")
        failed.target_http_status = target_status
        failed.proxy_http_status = None
        failed.code = target_status
        failed.request_id = request_id
        failed.cause_error_type, failed.cause_message = cause_type, cause_message
        failed.page = {"request_id":request_id,"requested_url":url,"final_url":None,
            "target_http_status":target_status,"proxy_http_status":None,
            "attempts":attempts,"_attempt_pages":attempt_pages}
        raise failed
    started = time.monotonic()
    fallback_attempt_rid = f"{request_id}:fallback:{len(attempt_pages)}"
    try:
        raw = _jina_fallback_raw(url, request_id=fallback_attempt_rid)
    except Exception as error:
        proxy_status = extract_http_status(error)
        body = b""
        if isinstance(error, urllib.error.HTTPError):
            try:
                body = error.read(MAX_BYTES + 1)
            except (OSError, ValueError, AttributeError):
                pass
        response_page = getattr(error,"response_page",{})
        attempt_pages.append({**response_page,"via":"fallback",
            "request_id": fallback_attempt_rid, "root_request_id": request_id,
            "attempt_request_id": fallback_attempt_rid, "parent_request_id": request_id,
            "raw_bytes":response_page.get("raw_bytes",body), "http_status":proxy_status,
            "body_truncated":response_page.get("body_truncated",len(body)>MAX_BYTES),
            "response_headers":response_page.get("response_headers",filtered_headers(getattr(error,"headers",None))),
            "error":type(error).__name__, "elapsed_ms":round((time.monotonic()-started)*1000),
            "outcome":"http_error" if proxy_status else "connection_error",
            **({"error_detail": unsafe_error_detail(error)} if unsafe_error_detail(error) else {})})
        attempts.append({k:v for k,v in attempt_pages[-1].items() if k not in ("raw_bytes", "response_headers")})
        failed = RuntimeError("fetch failed: " + type(error).__name__ + "; target_http_status=" + str(target_status))
        failed.code = target_status
        failed.target_http_status = target_status
        failed.proxy_http_status = proxy_status
        failed.request_id = fallback_attempt_rid
        failed.cause_error_type, failed.cause_message = type(error).__name__, safe_error_message(error)
        failed.parent_request_id = request_id
        failed.root_request_id = request_id
        failed.page = {"request_id":fallback_attempt_rid,"parent_request_id":request_id,"root_request_id":request_id,
            "requested_url":url,"final_url":None,
            "target_http_status":target_status,"proxy_http_status":proxy_status,
            "attempts":attempts,"_attempt_pages":attempt_pages}
        raise failed from error
    # Plain strings remain supported for existing fetch adapters; the real
    # transport returns HTTPText with bytes/status/headers from urllib.
    proxy_status = getattr(raw, "http_status", 200)
    result = {"url":url, "requested_url":url, "request_id":fallback_attempt_rid,
        "root_request_id": request_id,
        "attempt_request_id": fallback_attempt_rid, "parent_request_id": request_id,
        "final_url":_extract_proxy_final_url(raw, None),
        "http_status":proxy_status, "status":proxy_status,
        "target_http_status":target_status, "proxy_http_status":proxy_status,
        "content_type":next((v for k,v in getattr(raw,"response_headers",{}).items() if k.lower()=="content-type"),"text/plain; charset=utf-8"),
        "charset":getattr(raw,"charset","utf-8"), "via":"fallback",
        "raw_text":str(raw), "text":re.sub(r"\s+", " ", raw).strip(),
        "text_length":len(raw), "response_headers":getattr(raw,"response_headers",{}),
        "received_at":utc_now(), "elapsed_ms":round((time.monotonic()-started)*1000),
        "fallback_reason":fallback_reason, "outcome":"received"}
    if hasattr(raw, "raw_bytes"):
        result["raw_bytes"] = raw.raw_bytes
    attempt_pages.append(dict(result))
    attempts.append({k:result.get(k) for k in ("via","http_status","final_url","elapsed_ms","outcome","request_id","root_request_id","attempt_request_id","parent_request_id")})
    result.update(attempts=attempts, _attempt_pages=attempt_pages)
    return result


def _extract_proxy_final_url(raw_text: str, fallback_url: str) -> str:
    """Извлечь реальный конечный URL из ответа fallback-прокси.

    В теле r.jina.ai заголовки метаданных прокси содержат строки
    ``Final URL: ...`` / ``URL Source: ...``. Without metadata the final
    URL is unknown (callers pass None), never inferred from requested_url.
    """
    if not raw_text:
        return fallback_url
    raw_text = str(raw_text).split("Markdown Content:", 1)[0]
    for pattern in (r"^Final URL:[ \t]*(\S+)", r"^URL Source:[ \t]*(\S+)"):
        m = re.search(pattern, raw_text, re.I | re.M)
        if m and m.group(1).lower().startswith(("http://", "https://")):
            return m.group(1).rstrip(".,;)]}")
    return fallback_url

def app_data_root():
    if os.environ.get("MC_DATA"):
        return Path(os.environ["MC_DATA"]) / "research"
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        raise RuntimeError("LOCALAPPDATA is not set; refusing to write into the repository")
    return Path(base) / "MegaCatalog-v2" / "research"


def discover(source_path, candidate_id):
    from discovery.discovery_collector import collect_one
    result = collect_one(source_path, candidate_id)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


def process_one():
    queue = CandidateQueue()
    item = queue.claim_next()
    if item is None:
        print("QUEUE_EMPTY")
        return 0
    cid = item.get("candidate_id")
    if not isinstance(cid, str) or not cid.strip():
        # AUD-01: запись без candidate_id — атомарный quarantine
        # (не пропуск, не выдуманный ID), запись не остаётся processing.
        queue.quarantine_item(item, reason="no_candidate_id")
        print("QUARANTINED: no_candidate_id", file=sys.stderr)
        return 1
    try:
        # AUD-02: строгая проверка входа — некорректные типы не
        # превращаются молча в {} (кейс Starfall: discovered_data как
        # list должен давать диагностику, а не обходить конвейер).
        from scripts.pipeline_guards import require_dict
        discovered = require_dict(item.get("discovered_data"),
                                  "queue.item.discovered_data")
        record = require_dict(discovered.get("source_record"),
                              "queue.item.discovered_data.source_record")
        item_id = record.get("id") or safe_filename(cid)
        item_name = item.get("name") or record.get("name") or item_id
        urls = [item.get("url")]
        tg = record.get("tg")
        if tg and tg not in urls:
            urls.append(tg)

        fetched_at = utc_now()
        raw_sources = []
        fetch_results = []
        raw_http_records = []
        run_id = (os.environ.get("MC_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f"))
        archive_root = app_data_root()/safe_filename(item_id)/"automatic-runs"/safe_filename(run_id)
        response_metadata = {}
        versions = {}
        source_versions = {}
        # Дедупликация по каноническому final_url: одна canonical
        # страница не должна считаться независимым источником даже
        # при разных requested_url (кейс Khan Academy Kids: 21 запись
        # с одним final_url).
        seen_final_urls = set()

        for index, url in enumerate(urls):
            if not url:
                continue
            # Единый request_id логического запроса — записывается в
            # run.log (сетевые события), fetch_results и raw-http.
            request_id = make_request_id(
                _batch_request_id(), item.get("canonical_url") or cid,
                item_id, index)
            # Дефект 1.2: статические ассеты фильтруются ДО загрузки —
            # JS-контроллеры, стили, изображения не могут стать
            # источниками.
            from research.content_validator import is_static_asset
            if is_static_asset(url):
                fetch_results.append({
                    "request_id": request_id,
                    "requested_url": url,
                    "final_url": None,
                    "content_status": "static_asset",
                    "status": "static_asset",
                    "reason": "static_asset_filtered_before_fetch",
                })
                continue
            try:
                page = fetch_page(url, request_id=request_id)
                from research.content_validator import classify_page
                validation = classify_page(page)
                if is_static_asset(page.get("final_url") or ""):
                    validation.update(usable=False,content_status="static_asset",reason="static_asset_after_redirect")
                page.update(validation)
                archive = write_raw_http(archive_root,request_id,page,validation["content_status"],run_id)
                raw_http_records.append(archive)
                if archive.get("save_error"):
                    validation.update(usable=False,content_status="fetch_failed",reason="raw_archive_unavailable")
                    page.update(validation)
                response_metadata[request_id] = {"run_id":run_id,"final_url":page.get("final_url"),
                    "attempts":page.get("attempts",[]),"fallback_reason":page.get("fallback_reason"),
                    "target_http_status":page.get("target_http_status"),"proxy_http_status":page.get("proxy_http_status"),
                    "content_type":page.get("content_type"),"usable":validation["usable"],
                    "raw_http":archive,"content_status":validation["content_status"]}
                # Фильтр статических ассетов ПОСЛЕ редиректа: целевой
                # документ может редиректить на статический ресурс
                # (.js/.css/...), который не может быть источником.
                final_url_after = page.get("final_url") or page.get("url") or url
                if is_static_asset(final_url_after):
                    fetch_results.append({
                        "request_id": request_id,
                        "requested_url": url,
                        "final_url": final_url_after,
                        "content_status": "static_asset",
                        "status": "static_asset",
                        "target_http_status": page.get("target_http_status"),
                        "proxy_http_status": page.get("proxy_http_status"),
                        "reason": "static_asset_after_redirect",
                    })
                    continue
                # Блок B: валидация содержимого страницы перед формированием
                # источников. soft-404 и generic shell НЕ добавляются в
                # raw_sources и snippets — цитаты из них не могут быть
                # доказательствами. Решение о пригодности принимается по
                # результату classify_page(), а не только по HTTP-статусу:
                # proxy_http_status=200 (fallback) не доказывает, что
                # исходная страница существует и пригодна. Статусы цели и
                # прокси сохраняются раздельно.
                if not validation["usable"]:
                    # Непригодная страница отбрасывается ДО формирования
                    # raw_sources и snippets. Диагностика сохраняется с
                    # request_id, requested_url, final_url, обоими статусами,
                    # маркером и причиной — отклонённый ответ не удаляется.
                    fetch_results.append({
                        "request_id": request_id,
                        "requested_url": url,
                        "final_url": page.get("final_url") or page.get("url") or url,
                        "content_status": validation["content_status"],
                        "status": validation["content_status"],
                        "target_http_status": validation["target_http_status"],
                        "proxy_http_status": validation["proxy_http_status"],
                        "text_length": page.get("text_length", 0),
                        "reason": validation["reason"],
                    })
                    # Отклонённый ответ сохраняется в диагностике raw-http
                    # с request_id, requested_url, final_url, обоими
                    # статусами, маркером и причиной.
                    continue
                excerpt = page["text"][:1200].strip()
                snippets = []
                if len(excerpt) >= 10:
                    snippets.append({
                        "excerpt": excerpt,
                        "locator": "HTML text extraction; beginning of visible page text",
                    })

                # Дедупликация по каноническому final_url и
                # хешу содержимого без заголовков метаданных прокси.
                # Одна canonical страница — один источник, даже если
                # пришли разные requested_url.
                final_url = page.get("final_url") or page.get("url") or url
                content_for_hash = re.sub(
                    r"^\s*URL Source:\s*\S+\s*", "", page.get("text", ""),
                    flags=re.I | re.M)
                content_for_hash = re.sub(
                    r"^\s*Final URL:\s*\S+\s*", "", content_for_hash,
                    flags=re.I | re.M)
                content_for_hash = re.sub(
                    r"^\s*Markdown Content:[^\S\n]*\r?\n", "",
                    content_for_hash, flags=re.I | re.M)
                content_for_hash = re.sub(r"^\s+", "", content_for_hash)
                content_hash = hashlib.sha256(
                    content_for_hash.encode("utf-8", errors="replace")
                ).hexdigest()
                canon_final = canonicalize_url(final_url)
                dedup_key = (canon_final, content_hash)
                versions[request_id] = dedup_key
                source_versions[page["url"]] = canon_final
                if dedup_key in seen_final_urls:
                    fetch_results.append({
                        "request_id": request_id,
                        "requested_url": url,
                        "final_url": final_url,
                        "content_status": "duplicate_content",
                        "status": "duplicate_url",
                        "reason": "duplicate_canonical_final_url",
                    })
                    continue
                seen_final_urls.add(dedup_key)

                host = urlparse(page["url"]).netloc.lower()
                raw_sources.append({
                    "url": page["url"],
                    "type": "official",
                    "publisher": host,
                    "publishedAt": None,
                    "context": "Public webpage fetched by the local MegaCatalog discovery runner.",
                    "snippets": snippets,
                })
                fetch_results.append({
                    "request_id": request_id,
                    "requested_url": url,
                    "final_url": page["url"],
                    # Контракт результата fetch_page: единая структура для
                    # direct/fallback. http_status — статус соединения,
                    # через которое получен контент; target/proxy — статусы
                    # исходного сайта и fallback-сервиса (разграничены).
                    "via": page.get("via", "direct"),
                    "http_status": page.get("http_status"),
                    "target_http_status": page.get("target_http_status"),
                    "proxy_http_status": page.get("proxy_http_status"),
                    "content_type": page["content_type"],
                    "text_length": page["text_length"],
                    "excerpt_captured": bool(snippets),
                    "content_status": validation["content_status"],
                })
            except Exception as exc:
                from scripts.atomic_io import DurabilityError, ArtifactConflictError
                if isinstance(exc,(DurabilityError,ArtifactConflictError)):
                    raise
                from research.content_validator import classify_fetch_failure
                info = classify_fetch_failure(exc)
                failed = getattr(exc,"page",{})
                archive = write_raw_http(archive_root,request_id,{**failed,**info,"requested_url":url},"fetch_failed",run_id)
                raw_http_records.append(archive)
                fetch_results.append({"request_id":request_id,"run_id":run_id,
                    "requested_url":url,"final_url":None,"attempts":failed.get("attempts",[]),
                    "raw_http":archive,**info,"error":type(exc).__name__})

        hashes_by_url = {}
        for canonical,digest in versions.values():
            hashes_by_url.setdefault(canonical,set()).add(digest)
        conflicts = {url for url,hashes in hashes_by_url.items() if len(hashes)>1}
        raw_sources = [source for source in raw_sources if source_versions.get(source["url"]) not in conflicts]
        for result in fetch_results:
            if versions.get(result["request_id"],(None,None))[0] in conflicts:
                result.update(content_status="source_conflict",status="source_conflict",
                    reason="conflicting_canonical_url_versions",excerpt_captured=False)
            metadata=response_metadata.get(result["request_id"],{})
            # final_url is actual transport metadata only, including explicit null.
            result.update({k:v for k,v in metadata.items() if k not in ("content_status","usable")})
            result.setdefault("run_id",run_id)
            result.setdefault("final_url",None)
            result.setdefault("target_http_status",None)
            result.setdefault("proxy_http_status",None)
            result.setdefault("content_status",metadata.get("content_status","fetch_failed"))
            result["usable"] = metadata.get("usable",False) and result["content_status"]=="valid_content"

        dossier = build_dossier(
            item_id=item_id,
            item_name=item_name,
            item_kind="ai_service",
            raw_sources=raw_sources,
            candidate_claims=[],
            fetched_at=fetched_at,
            review_after=(datetime.now(timezone.utc).date() + timedelta(days=30)).isoformat(),
            ai_quota=0,
            ai_requested=False,
        )
        bundle = export_store_bundle(dossier)
        root = app_data_root() / safe_filename(item_id)
        root.mkdir(parents=True, exist_ok=True)
        dossier_path = root / "stage4-dossier.json"
        bundle_path = root / "evidence-store-bundle.json"
        report_path = root / "collection-report.json"
        if dossier_path.exists() or bundle_path.exists() or report_path.exists():
            raise FileExistsError("Output already exists; refusing to overwrite: " + str(root))
        write_dossier(dossier_path, dossier)
        bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # Пункт 1: диагностические объекты с актуальной schema_version.
        # Политика: новые записи — с актуальной версией; отсутствие
        # schema_version в старых артефактах трактуется как старый формат.
        schema_normalized_fetch = []
        for fr in fetch_results:
            if isinstance(fr, dict) and "schema_version" not in fr:
                schema_normalized_fetch.append(make_diagnostic("fetch-result", **fr))
            else:
                schema_normalized_fetch.append(fr)
        report = {
            "candidate_id": cid,
            "item_id": item_id,
            "fetched_at": fetched_at,
            "fetch_results": schema_normalized_fetch,
            "raw_http": raw_http_records,
            "dossier_path": str(dossier_path),
            "bundle_path": str(bundle_path),
            "claim_count": len(dossier["candidateClaims"]),
            "evidence_count": len(dossier["evidence"]),
            "missing_sections": dossier["evidenceCoverage"]["missingSections"],
            "publishable": dossier["publishable"],
            "verification": "pending_only",
        }
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        status = "needs_review"
        queue.set_status(cid, status, error=None)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        # AUD-01: _set_failed сохраняет причину и не маскирует сбой
        # при ошибке set_status.
        _set_failed(queue, cid, {"stage": "collect", "error": repr(exc)})
        print("PROCESSING_FAILED: " + repr(exc), file=sys.stderr)
        return 1


def main():
    parser = argparse.ArgumentParser(description="MegaCatalog local discovery and Stage 4 runner")
    sub = parser.add_subparsers(dest="command", required=True)
    discover_parser = sub.add_parser("discover", help="Read one record from the legacy source and enqueue it")
    discover_parser.add_argument("--source", required=True)
    discover_parser.add_argument("--id", required=True)
    sub.add_parser("process-one", help="Fetch queued candidate sources and create a pending Stage 4 dossier")
    sub.add_parser("stats", help="Show local candidate queue statistics")
    args = parser.parse_args()

    if args.command == "discover":
        discover(args.source, args.id)
        return 0
    if args.command == "process-one":
        # AUD-01: реконсилирация quarantine перед обработкой — запись,
        # уже выведенная в quarantine, не остаётся в активной очереди.
        CandidateQueue().reconcile_quarantine()
        return process_one()
    if args.command == "stats":
        print(json.dumps(CandidateQueue().stats(), ensure_ascii=False, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
