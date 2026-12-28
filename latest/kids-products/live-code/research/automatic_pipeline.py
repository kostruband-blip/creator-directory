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


def write_raw_http(root: Path, request_id: str, page: dict,
                   outcome: str, run_id: str = "") -> dict:
    """Запись сырого HTTP-ответа в raw-http с единым request_id.

    request_id записывается в имя файла и в manifest — один и тот же
    идентификатор логического запроса во всех трёх местах
    (run.log, fetch_results, raw-http). Неизвестные статус/final_url —
     null, без догадок.

    Block B (приёмка PR #166): manifest-запись привязывает артефакт к
    запуску и к содержимому body:
    - `url` — канонический URL запроса (обязательное поле схемы
      raw-http-manifest; дублирует requested_url для валидатора);
    - `sha256` — SHA-256 полного body (bytes), контроль целостности при
      повторном чтении (replay проверяет body_file против sha256);
    - `run_id` — идентификатор запуска (параметр, иначе env MC_RUN_ID);
    - `response_headers` — необходимые заголовки ответа, если fetch их
      сохранил (page["response_headers"]).
    """
    _run_id = (run_id or os.environ.get("MC_RUN_ID") or "").strip()
    try:
        from scripts.atomic_io import (atomic_create, append_jsonl_line,
                          DurabilityError)
        http_dir = root / "raw-http"
        http_dir.mkdir(parents=True, exist_ok=True)
        safe_rid = safe_filename(request_id or "req")
        body = page.get("raw_text") or page.get("html") or page.get("text") or ""
        body_bytes = (body or "").encode("utf-8")
        # AUD-06: body — атомарное создание, bytes-сравнение, без перезаписи.
        path = http_dir / f"{safe_rid}.body"
        # M-2: результат atomic_create (fsync каталога) проверяется.
        # Если подтверждение каталога не выполнено — DurabilityError
        # (не успешный статус с неподтверждённым артефактом).
        ok = atomic_create(path, body_bytes)
        if not ok:
            raise DurabilityError(
                f"raw-http body: fsync каталога не выполнен для {path}")
        requested_url = page.get("requested_url") or page.get("url", "")
        record = make_diagnostic("raw-http",
            request_id=request_id,
            # Схема raw-http-manifest требует строковое `url`.
            url=requested_url,
            requested_url=requested_url,
            final_url=page.get("final_url") or None,
            target_http_status=page.get("target_http_status"),
            proxy_http_status=page.get("proxy_http_status"),
            via=page.get("via"),
            outcome=outcome,
            bytes=len(body_bytes),
            sha256=hashlib.sha256(body_bytes).hexdigest(),
            run_id=_run_id or None,
            response_headers=page.get("response_headers"),
            body_file=str(path),
        )
        # AUD-06: manifest — append-only JSONL с flock + fsync (не
        # read-all-write-all JSON, не атомарная перезапись всего файла).
        manifest_path = http_dir / "raw-http-manifest.jsonl"
        # AUD-06: manifest — append-only JSONL с flock + fsync.
        # Результат fsync каталога фиксируется (weak-режим для
        # диагностического манифеста: непрерывная запись, но
        # неподтверждённая durability фиксируется в record).
        append_jsonl_line(manifest_path, record, strict=True)
        return record
    except OSError:
        requested_url_err = page.get("requested_url") or page.get("url", "")
        return make_diagnostic("raw-http",
            request_id=request_id,
            # Схема raw-http-manifest требует строковое `url` (в т.ч. в
            # error-записи — для валидации и корреляции).
            url=requested_url_err,
            requested_url=requested_url_err,
            final_url=page.get("final_url") or None,
            target_http_status=page.get("target_http_status"),
            proxy_http_status=page.get("proxy_http_status"),
            outcome=outcome,
            run_id=_run_id or None,
            response_headers=page.get("response_headers"),
            save_error="filesystem_error",
        )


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


def _fetch_page_direct(url, request_id: str = ""):
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Only absolute HTTP(S) URLs are allowed: " + url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        final_url = response.geturl()
        content_type = response.headers.get_content_type()
        if content_type not in {"text/html", "application/xhtml+xml", "text/plain"}:
            raise ValueError("Unsupported content type for " + url + ": " + content_type)
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Page exceeds collection limit: " + url)
        charset = response.headers.get_content_charset() or "utf-8"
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
    if content_type == "text/plain":
        text = re.sub(r"\s+", " ", body).strip()
    else:
        parser = TextExtractor()
        parser.feed(body)
        text = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    return {
        "url": final_url,
        "content_type": content_type,
        "http_status": 200,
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



def _jina_fallback_raw(target_url: str, request_id: str = "") -> str:
    req = urllib.request.Request(
        ("https://" + "r" + "." + "jina" + "." + "ai" + "/") + target_url,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    # Сетевое событие прокси-обращения привязывается к исходному
    # request_id — отдельный событие, не перезапись первичного статуса.
    print(f"[NET] proxy_call request_id={request_id or '-'} target={target_url}", flush=True)
    return raw

def _jina_fallback(target_url: str, request_id: str = "") -> str:
    return re.sub(r"\s+", " ", _jina_fallback_raw(target_url, request_id=request_id)).strip()


def fetch_page(url: str, *args, **kwargs):
    """Получение страницы с разграничением целевого и прокси-статуса.

    Блок B: результат фиксирует, через какой путь получена страница
    (direct / fallback), HTTP-статус целевого URL и HTTP-статус прокси.
    Успешный ответ прокси НЕ маскирует ошибку целевого URL — статусы
    записываются независимо.

    target_status инициализируется ДО try: короткий успешный прямой
    ответ (<1200 chars, без исключения) также переходит к fallback, и
    в этом случае target_status берётся из прямого результата
    (http_status / target_http_status). Иначе — UnboundLocalError.

    request_id — единый идентификатор логического запроса, записывается
    в результат (fetch_results / raw-http) и в сетевые события (redireck,
    proxy_call) в run.log. Неизвестные статус/final_url — null, без
    догадок.
    """
    request_id = kwargs.pop("request_id", "") or ""
    target_status = None
    try:
        res = _fetch_page_direct(url, request_id=request_id, *args, **kwargs)
        txt = res.get("text", "") if isinstance(res, dict) else (res if isinstance(res, str) else "")
        if len(txt) >= 1200:
            res.setdefault("via", "direct")
            res.setdefault("target_http_status", 200)
            res.setdefault("proxy_http_status", None)
            return res
        # Короткий успешный прямой ответ — сохраняем реальный HTTP-статус
        # целевого URL перед переходом к fallback.
        if isinstance(res, dict):
            direct_status = res.get("http_status")
            if not isinstance(direct_status, int):
                direct_status = res.get("target_http_status")
            if isinstance(direct_status, int):
                target_status = direct_status
        else:
            # Строковый прямой ответ — HTTP 200.
            target_status = 200
    except Exception as first_err:
        # Запоминаем цель-статус из исключения (HTTPError носит code).
        code = getattr(first_err, "code", None)
        if isinstance(code, int):
            target_status = code
        elif first_err is not None:
            import re as _re
            _m = _re.search(r"\b(4\d{2}|5\d{2})\b", str(first_err))
            if _m:
                target_status = int(_m.group(1))
    raw_text = _jina_fallback_raw(url, request_id=request_id)
    text = re.sub(r"\s+", " ", raw_text).strip()
    # Дефект 1.3: не записываем final_url: url вслепую. Извлекаем
    # реальный конечный адрес из ответа прокси (Final URL: ... /
    # URL Source: ... в теле r.jina.ai) — иначе все страницы одного
    # домена считаются разными по requested_url, а на самом деле
    # это одна canonical страница (кейс Khan Academy Kids).
    real_final = _extract_proxy_final_url(raw_text, url)
    # Сетевое событие редиректа: привязано к исходному request_id,
    # записывается отдельным событием в run.log.
    if real_final and real_final != url:
        print(
            f"[NET] redirect request_id={request_id or '-'} "
            f"requested={url} final={real_final}",
            flush=True,
        )
    return {
        "url": url,
        "final_url": real_final,
        # Контракт результата fetch_page (Block B): direct и fallback
        # возвращают одинаковую структуру. http_status — HTTP-статус
        # соединения, через которое получен контент (fallback — 200 от
        # прокси). target_http_status — HTTP-статус исходного сайта,
        # proxy_http_status — HTTP-статус fallback-сервиса. Статусы
        # разграничены: успешный ответ прокси не маскирует ошибку
        # целевого URL.
        "status": 200,
        "http_status": 200,
        "content_type": "text/plain; charset=utf-8",
        "text": text,
        "raw_text": raw_text,
        "text_length": len(text),
        # Блок B: разграничение статусов.
        "via": "fallback",
        "target_http_status": target_status,
        "proxy_http_status": 200,
        # Единый request_id логического запроса.
        "request_id": request_id,
        "requested_url": url,
        "final_url": real_final,
    }


def _extract_proxy_final_url(raw_text: str, fallback_url: str) -> str:
    """Извлечь реальный конечный URL из ответа fallback-прокси.

    В теле r.jina.ai заголовки метаданных прокси содержат строки
    ``Final URL: ...`` / ``URL Source: ...``. Если они есть —
    сохраняем именно этот адрес; иначе — исходный requested_url.
    """
    if not raw_text:
        return fallback_url
    for pattern in (r"Final URL:\s*(\S+)", r"URL Source:\s*(\S+)"):
        m = re.search(pattern, raw_text, re.I)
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
                    "final_url": url,
                    "content_status": "static_asset",
                    "status": "static_asset",
                    "reason": "static_asset_filtered_before_fetch",
                })
                continue
            try:
                page = fetch_page(url, request_id=request_id)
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
                from research.content_validator import classify_page
                validation = classify_page(page)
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
                    raw_http_records.append(
                        write_raw_http(app_data_root(), request_id, page,
                                       outcome=validation["content_status"]))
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
                })
                raw_http_records.append(
                    write_raw_http(app_data_root(), request_id, page,
                                   outcome="collected"))
            except Exception as exc:
                fetch_results.append({
                    "request_id": make_request_id(
                        _batch_request_id(), item.get("canonical_url") or cid,
                        item_id, index),
                    "requested_url": url,
                    "error": str(exc),
                })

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
