"""Блок B: валидация содержимого страницы (soft-404, generic shell).

Разделяет четыре независимых результата:
1. HTTP-статус целевого URL (target_http_status).
2. HTTP-статус fallback/прокси (proxy_http_status).
3. Результат проверки содержимого (content_status).
4. Решение о пригодности страницы для evidence extraction (usable).

Успешный HTTP 200 прокси НЕ считается доказательством успешной загрузки
целевого URL. Статусы:
- valid_content   — страница с содержательным текстом;
- soft_404        — формально HTTP 200, но содержимое — страница ошибки
                    (заголовок 404/«page not found», короткий body,
                     доминирующий error-шаблон);
- generic_shell   — общая оболочка (навигация, cookie-banner, footer,
                    SPA-заглушшка) без содержательного текста;
- http_error      — HTTP-ошибка целевого URL (4xx/5xx);
- empty_content   — пустая страница;
- duplicate_content — дубликат по тексту (отдельный результат,
                    не независимый источник);
- fetch_failed    — сбой получения (исключение, timeout), с сохранением
                    HTTP-кода целевого URL, если он определён.
"""

import hashlib
import json
import os
import re
import uuid
from pathlib import Path

# Статусы содержимого.
VALID_CONTENT = "valid_content"
SOFT_404 = "soft_404"
GENERIC_SHELL = "generic_shell"
HTTP_ERROR = "http_error"
EMPTY_CONTENT = "empty_content"
DUPLICATE_CONTENT = "duplicate_content"
FETCH_FAILED = "fetch_failed"

# Минимальная длина содержательного текста страницы. Primary gate
# (>=1200 chars) сохранён в _fetch_with_fallback; здесь — вторичная
# защита от пустых/коротких страниц и shell'ов.
MIN_USABLE_TEXT = 100

# Максимальная длина body для признания soft-404 по содержимому.
# Более длинный текст не испанивается как soft-404 по упоминанию
# «404»/«not found» — содержательная документация может упоминать
# HTTP 404 в контексте (инструкции, справка).
SOFT_404_BODY_MAX_LEN = 800

# Признаки soft-404 в ЗАГОЛОВКЕ (заголовок страницы ошибки).
# Маркеры 404 из fallback-ответа прокси (Target URL returned error 404,
# Error 404, Title: 404) — безусловный отсев.
_SOFT_404_TITLE_PATTERNS = (
    re.compile(r"\b404\b", re.I),
    re.compile(r"\bpage not found\b", re.I),
    re.compile(r"страница не найдена", re.I),
    re.compile(r"не удалось найти страницу", re.I),
    re.compile(r"ошибка\s+404", re.I),
    re.compile(r"\bnot found\b", re.I),
    re.compile(r"\b404 error\b", re.I),
    re.compile(r"\b404\s*—\s*not found\b", re.I),
    re.compile(r"target url returned error 404", re.I),
    re.compile(r"\berror\s+404\b", re.I),
    re.compile(r"title:\s*404", re.I),
    # ТЗ: явные маркеры страницы ошибки в строке Title:.
    re.compile(r"title:\s*not found\b", re.I),
    re.compile(r"title:\s*file not found\b", re.I),
    re.compile(r"the page you have requested is no longer available", re.I),
    re.compile(r"warning:\s*target url returned error 404", re.I),
)

# Признаки soft-404 в ТЕЛЕ. Применяются ТОЛЬКО на коротких страницах
# (< SOFT_404_BODY_MAX_LEN) и только если error-шаблоны доминируют.
_SOFT_404_BODY_PATTERNS = (
    re.compile(r"\b404\b", re.I),
    re.compile(r"\bpage not found\b", re.I),
    re.compile(r"страница не найдена", re.I),
    re.compile(r"не удалось найти страницу", re.I),
    re.compile(r"ошибка\s+404", re.I),
    re.compile(r"\bnot found\b", re.I),
    re.compile(r"\b404 error\b", re.I),
    re.compile(r"\b404\s*—\s*not found\b", re.I),
    re.compile(r"target url returned error 404", re.I),
    re.compile(r"\berror\s+404\b", re.I),
    re.compile(r"title:\s*404", re.I),
    re.compile(r"title:\s*not found\b", re.I),
    re.compile(r"title:\s*file not found\b", re.I),
    re.compile(r"the page you have requested is no longer available", re.I),
    re.compile(r"warning:\s*target url returned error 404", re.I),
)

# Признаки generic shell: текст состоит из навигации/cookie/footer.
_SHELL_PATTERNS = (
    re.compile(r"\bcookie\b", re.I),
    re.compile(r"принять\s+cookie|accept\s+cookies", re.I),
    re.compile(r"\bcookies?\s+(?:are|banner)", re.I),
)

# Заголовки/навигационные слова, которые сами по себе не содержательный
# контент. Считаются shell, если текст состоит из них.
_NAV_WORDS = re.compile(
    r"\b(home|about|contact|menu|footer|navigation|sign\s*in|sign\s*up|"
    r"login|logout|register|subscribe|newsletter|cookie|privacy|"
    r"terms|help|support|faq|shop|store|search)\b",
    re.I,
)


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


# Расширения статических ассетов, которые не могут быть источниками.
_STATIC_ASSET_EXTENSIONS = (
    ".js", ".css", ".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif",
    ".woff", ".woff2",
)

# Пути статических ассетов.
_STATIC_ASSET_PATHS = ("/raw/upload/", "/_next/static/")


def is_static_asset(url: str) -> bool:
    """Признак статического ассета (не страницы).

    JS-контроллеры, стили, изображения, шрифты и ассеты приложений
    (например, ``/_next/static/`` и ``/raw/upload/``) НЕ могут быть
    источниками: они не содержат читаемого контента для claims.
    Фильтр применяется ДО загрузки и ДО записи в source-materials.json.
    """
    if not url:
        return False
    path_l = url.lower()
    for ext in _STATIC_ASSET_EXTENSIONS:
        if path_l.endswith(ext):
            return True
    for p in _STATIC_ASSET_PATHS:
        if p in path_l:
            return True
    return False


def _looks_like_shell(text: str) -> bool:
    """Проверка на generic shell.

    Страница — shell, если текст состоит из навигационных
    элементов (меню, cookie, footer). Короткий текст без
    навигационных элементов — не shell, а empty_content.
    """
    if not text:
        return False
    words = text.split()
    if not words:
        return True
    nav_hits = sum(1 for w in words if _NAV_WORDS.search(w))
    if len(text) < MIN_USABLE_TEXT:
        # Короткий текст — shell, только если навигационные элементы
        # составляют его основной объём.
        return nav_hits >= max(2, len(words) // 2)
    # Длинный текст: shell, если навигационные слова составляют
    # большинство (навигация + cookie без содержательного контента).
    return nav_hits / len(words) > 0.6


def _looks_like_soft_404(text: str, title: str = "") -> bool:
    """Проверка soft-404: заголовок или доминирующий error-шаблон.

    Контекстуальная проверка:
    - Заголовок-ошибка (404, «page not found») → soft-404 независимо
      от длины body.
    - Весь body содержит error-шаблон → soft-404, если тело КОРОТКО
      (< SOFT_404_BODY_MAX_LEN) и error-совпадения доминируют (>=2 или
      единственное совпадение на очень короткой странице).
    - Содержательный текст (>= SOFT_404_BODY_MAX_LEN), упоминающий
      «404»/«not found» в контексте (инструкции, справка), НЕ является
      soft-404.
    """
    title_norm = _norm_text(title)
    if title_norm:
        if any(p.search(title_norm) for p in _SOFT_404_TITLE_PATTERNS):
            return True
    body_norm = _norm_text(text)
    if not body_norm:
        return False
    if len(body_norm) >= SOFT_404_BODY_MAX_LEN:
        # Содержательная страница — упоминание 404 в контексте не soft-404.
        return False
    words = body_norm.split()
    matches = sum(len(p.findall(body_norm)) for p in _SOFT_404_BODY_PATTERNS)
    if matches >= 2:
        return True
    if matches >= 1 and len(words) <= 40:
        return True
    return False


def _is_substantive(text: str, html: str = "") -> bool:
    """Проверка, является ли содержимое страницы содержательным."""
    if not text:
        return False
    if len(text) < MIN_USABLE_TEXT:
        return False
    if _looks_like_soft_404(text, extract_title(html or "")):
        return False
    if _looks_like_shell(text):
        return False
    return True


def extract_title(html: str) -> str:
    """Извлечение <title> из HTML (если есть)."""
    if not html:
        return ""
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    if m:
        return re.sub(r"\s+", " ", m.group(1)).strip()
    return ""


def extract_http_status(error) -> int | None:
    """Explicit transport code only; a timeout message containing 404 is not HTTP."""
    if hasattr(error, "target_http_status"):
        value = error.target_http_status
    else:
        value = getattr(error, "code", None)
    if type(value) is int and 100 <= value <= 599:
        return value
    # Compatibility with the documented legacy HTTPError string adapter.
    match = re.match(r"^HTTP Error ([1-5][0-9]{2}):", str(error or ""))
    return int(match.group(1)) if match and not hasattr(error, "target_http_status") else None


def proxy_error_404(page: dict) -> bool:
    """Only reader metadata/system preamble, never an arbitrary article mention."""
    raw = str(page.get("raw_text") or page.get("text") or "")
    has_warning_preamble = bool(re.match(
        r"\s*Warning:[ \t]*Target URL returned error 404(?::[ \t]*Not Found)?(?![0-9])",
        raw, re.I,
    ))
    if page.get("proxy_http_status") is None and page.get("via") != "fallback" and not has_warning_preamble:
        return False
    pattern = r"(?:Warning:[ \t]*)?Target URL returned error 404(?::[ \t]*Not Found)?(?![0-9])"
    if "Markdown Content:" in raw:
        return bool(re.search(r"^" + pattern, raw.split("Markdown Content:", 1)[0], re.I | re.M))
    return bool(re.match(r"\s*" + pattern, raw, re.I))


_JS_SHELL_MARKERS = (
    re.compile(r"\bloading\s*(?:\.\.\.|…)", re.I),
    re.compile(r"\benable\s+javascript\b|\bplease\s+enable\s+js\b", re.I),
    re.compile(r"\bjavascript\s+is\s+required\b", re.I),
    re.compile(r"id\s*=\s*[\"'](?:root|app|__next)[\"']", re.I),
    re.compile(r"__next_data__|data-reactroot", re.I),
)


def detect_empty_content(page: dict) -> dict:
    """Multi-signal empty_content detector (case: BrainPOP Jr SPA shell).

    Combines byte length, HTML structure, substantive text length, JS-only
    shell markers, metadata presence, and extraction result.
    """
    raw_bytes = page.get("raw_bytes")
    html = str(page.get("html") or "")
    text = _norm_text(str(page.get("text") or ""))
    byte_len = len(raw_bytes) if isinstance(raw_bytes, (bytes, bytearray)) else len(html.encode("utf-8", errors="ignore"))
    script_count = len(re.findall(r"<script\b", html, re.I))
    noscript_count = len(re.findall(r"<noscript\b", html, re.I))
    title = extract_title(html)
    meta_desc = ""
    m_desc = re.search(
        r'<meta[^>]+(?:name=["\']description["\']|property=["\']og:description["\'])[^>]+content=["\']([^"\']*)["\']',
        html, re.I,
    )
    if m_desc:
        meta_desc = _norm_text(m_desc.group(1))
    js_markers = [p.pattern for p in _JS_SHELL_MARKERS if p.search(text) or p.search(html)]
    html_heavy_empty_text = byte_len >= 10_000 and len(text) < MIN_USABLE_TEXT and script_count >= 1
    is_js_only_shell = bool(js_markers) and len(text) < MIN_USABLE_TEXT
    is_empty = (not text) or (len(text) < MIN_USABLE_TEXT) or html_heavy_empty_text
    if not text:
        reason = "empty_page_text"
    elif html_heavy_empty_text or is_js_only_shell:
        reason = f"js_only_shell_text_too_short_{len(text)}"
    elif len(text) < MIN_USABLE_TEXT:
        reason = f"text_too_short_{len(text)}"
    else:
        reason = None
    return {
        "is_empty": is_empty,
        "reason": reason,
        "byte_length": byte_len,
        "text_length": len(text),
        "script_count": script_count,
        "noscript_count": noscript_count,
        "has_title": bool(title),
        "has_meta_description": bool(meta_desc),
        "js_shell_markers_count": len(js_markers),
        "js_only_shell": is_js_only_shell,
        "html_heavy_empty_text": html_heavy_empty_text,
    }


def classify_page(page: dict) -> dict:
    """Классификация страницы по четырем независимым результатам.

    Возвращает:
    {
        "content_status": valid_content|soft_404|generic_shell|http_error|
                          empty_content|fetch_failed,
        "target_http_status": int|None,
        "proxy_http_status": int|None,
        "usable": bool,           # пригодна для evidence extraction
        "reason": str,
    }
    """
    text = _norm_text(str(page.get("text") or ""))
    target_status = page.get("target_http_status")
    proxy_status = page.get("proxy_http_status")

    # 1. HTTP-статус целевого URL. Если цель вернула 4xx/5xx, содержимое
    # извлекается только тогда, когда прокси (fallback) вернул содержательный
    # текст. Прокси-200 не скрывает ошибку целевого URL — статусы
    # разграничиваются, но пригодное содержимое используется.
    target_error = isinstance(target_status, int) and (target_status >= 400 or target_status == 0)
    proxy_ok = isinstance(proxy_status, int) and proxy_status < 400
    substantive = _is_substantive(text, str(page.get("html") or ""))

    # 1a. target_http_status == 404 — БЕЗУСЛОВНЫЙ отказ.
    # Fallback-прокси (HTTP 200) и длинный содержательный текст НЕ
    # оправдывают 404 целевого URL: прокси-200 не доказывает, что
    # целевая страница существует и пригодна. Маркеры из ответа прокси
    # (Target URL returned error 404, Error 404, Title: 404) также
    # безусловно отсекаются.
    if isinstance(target_status, int) and target_status == 404:
        return {
            "content_status": SOFT_404,
            "target_http_status": target_status,
            "proxy_http_status": proxy_status,
            "usable": False,
            "reason": "target_http_404_explicit",
        }

    if proxy_error_404(page):
        return {"content_status": SOFT_404, "target_http_status": target_status,
                "proxy_http_status": proxy_status, "usable": False,
                "reason": "proxy_target_404_warning"}
    title = extract_title(str(page.get("html") or ""))
    raw = str(page.get("raw_text") or "")
    body_for_check = _norm_text(raw.split("Markdown Content:",1)[1]) if "Markdown Content:" in raw else text
    if page.get("via") == "fallback":
        proxy_title = re.search(r"^Title:[ \t]*(.+)$",raw.split("Markdown Content:",1)[0],re.M)
        if proxy_title:title = proxy_title.group(1)
    block = re.compile(r"(?:verify (?:that )?you are (?:a )?human|just a moment|access denied|captcha|checking your browser)", re.I)
    # Явные фразы проверки (в заголовке или в начале текста) блокируют страницу
    # любой длины. HTML-маркер cf-chl-/challenge-platform встречается и на обычных
    # страницах за Cloudflare, поэтому блокирует только страницу без содержательного текста.
    html_marker = bool(re.search(r"cf-chl-|challenge-platform", str(page.get("html") or ""), re.I))
    if block.search(title) or block.match(body_for_check) or (html_marker and not substantive):
        return {"content_status": HTTP_ERROR, "target_http_status": target_status,
                "proxy_http_status": proxy_status, "usable": False,
                "reason": "challenge_or_access_denied"}
    if page.get("via") == "fallback" and proxy_ok:
        from urllib.parse import urlparse
        requested = urlparse(page.get("requested_url") or page.get("url") or "")
        final = urlparse(page.get("final_url") or "")
        if not final.hostname or final.scheme not in {"http", "https"}:
            return {"content_status": HTTP_ERROR, "target_http_status": target_status,
                    "proxy_http_status": proxy_status, "usable": False,
                    "reason": "proxy_source_unverified"}
        if requested.hostname and requested.hostname.removeprefix("www.") != final.hostname.removeprefix("www."):
            return {"content_status": HTTP_ERROR, "target_http_status": target_status,
                    "proxy_http_status": proxy_status, "usable": False,
                    "reason": "proxy_final_url_mismatch"}

    if target_error and not (proxy_ok and substantive):
        return {
            "content_status": HTTP_ERROR,
            "target_http_status": target_status,
            "proxy_http_status": proxy_status,
            "usable": False,
            "reason": f"target_http_{target_status}",
        }

    # 2. Пустое содержимое (многосигнальная оценка: длина, HTML, текст, JS-оболочка, метаданные).
    empty_signals = detect_empty_content(page)
    if not text:
        return {
            "content_status": EMPTY_CONTENT,
            "target_http_status": target_status,
            "proxy_http_status": proxy_status,
            "usable": False,
            "reason": empty_signals["reason"] or "empty_page_text",
            "empty_content_signals": empty_signals,
        }

    # 3. Soft-404: заголовок/доминирующий error-шаблон (контекстный).
    if _looks_like_soft_404(body_for_check, title):
        return {
            "content_status": SOFT_404,
            "target_http_status": target_status,
            "proxy_http_status": proxy_status,
            "usable": False,
            "reason": "soft_404_content",
        }

    # 4. Generic shell.
    if _looks_like_shell(text):
        return {
            "content_status": GENERIC_SHELL,
            "target_http_status": target_status,
            "proxy_http_status": proxy_status,
            "usable": False,
            "reason": "generic_shell_no_substantive_text",
        }

    # 5. Короткий текст / JS-only оболочка — не пригоден.
    if len(text) < MIN_USABLE_TEXT:
        return {
            "content_status": EMPTY_CONTENT,
            "target_http_status": target_status,
            "proxy_http_status": proxy_status,
            "usable": False,
            "reason": empty_signals["reason"] or f"text_too_short_{len(text)}",
            "empty_content_signals": empty_signals,
        }

    # 6. Успешный ответ целевого URL (или прокси, если цель упала, но
    # прокси вернул содержательный текст — status разграничен).
    return {
        "content_status": VALID_CONTENT,
        "target_http_status": target_status,
        "proxy_http_status": proxy_status,
        "usable": True,
        "reason": "ok",
    }


def classify_fetch_failure(error) -> dict:
    """Классификация сбоя получения страницы с сохранением HTTP-кода.

    Принимает исключение или строку. Извлекает HTTP-статус целевого URL
    из .code / .target_http_status / сообщения (regex). target_http_status
    и proxy_http_status остаются разграниченными (proxy — None, если
    прокси не отвечал). Исходная ошибка сохраняется в reason.
    """
    target_status = extract_http_status(error)
    return {
        "content_status": FETCH_FAILED,
        "target_http_status": target_status,
        "proxy_http_status": getattr(error, "proxy_http_status", None),
        "usable": False,
        "reason": "connection_timeout" if isinstance(error, str) and error.lower().startswith("connection timeout") else type(error).__name__,
    }


# --- Межпроцессный кэш classify_page() в каталоге текущего запуска ---
#
# Кэш лежит в <run_dir>/classify-cache/<key>.json. Ключ — SHA-256 от:
#   (а) канонической JSON-сериализации фактического аргумента page (sort_keys=True,
#       без нормализации текста, без URL/пути/mtime);
#   (б) CLASSIFIER_VERSION;
#   (в) канонической JSON-сериализации параметров, влияющих на классификацию.
# Файл пишется во временный файл в том же каталоге и атомарно заменяется os.replace.
# Повреждённый, неполный или несовместимый файл — промах. Любая ошибка кэша не
# влияет на результат: возвращается обычный classify_page().
#
# Версию CLASSIFIER_VERSION нужно поднимать при любом изменении логики classify_page().

CLASSIFIER_VERSION = "classify_page-v1"
CACHE_FORMAT_VERSION = 1
CACHE_DIR_NAME = "classify-cache"
_CACHE_REQUIRED_KEYS = ("content_status", "target_http_status", "proxy_http_status", "usable", "reason")


def _canonical_sha256(obj) -> str:
    data = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _classify_cache_key(page: dict, params) -> str:
    arg_sha = _canonical_sha256(page)
    params_sha = _canonical_sha256(params if params is not None else {})
    return hashlib.sha256(
        f"{CLASSIFIER_VERSION}\n{arg_sha}\n{params_sha}".encode("utf-8")
    ).hexdigest()


def _valid_cached_result(entry, key: str):
    """Результат из записи кэша, если формат, версия, ключ и поля корректны; иначе None."""
    if not isinstance(entry, dict):
        return None
    if (entry.get("format") != CACHE_FORMAT_VERSION
            or entry.get("classifier_version") != CLASSIFIER_VERSION
            or entry.get("key") != key):
        return None
    result = entry.get("result")
    if not isinstance(result, dict) or any(k not in result for k in _CACHE_REQUIRED_KEYS):
        return None
    if not isinstance(result["usable"], bool) or not isinstance(result["content_status"], str):
        return None
    return result


def _read_classify_cache(path: Path, key: str):
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return _valid_cached_result(entry, key)


def _write_classify_cache(cache_dir: Path, path: Path, key: str, result: dict) -> None:
    tmp = cache_dir / f".{key}.{uuid.uuid4().hex}.tmp"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({
            "format": CACHE_FORMAT_VERSION,
            "classifier_version": CLASSIFIER_VERSION,
            "key": key,
            "result": result,
        }, ensure_ascii=False, sort_keys=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def classify_page_cached(page: dict, run_dir, *, params=None, classify=None) -> dict:
    """classify_page() с межпроцессным кэшем в каталоге запуска run_dir.

    classify — необязательная подмена классификатора (для тестов); по умолчанию
    используется classify_page. Ошибки кэша (чтение, запись, ключ) не прерывают
    классификацию: возвращается результат обычного классификатора.
    """
    classify = classify or classify_page
    if run_dir is None:
        return classify(page)
    try:
        key = _classify_cache_key(page, params)
        cache_dir = Path(run_dir) / CACHE_DIR_NAME
        path = cache_dir / f"{key}.json"
        hit = _read_classify_cache(path, key)
    except Exception:  # кэш не должен ломать исследование
        cache_dir, path, key, hit = None, None, None, None
    if hit is not None:
        return hit
    result = classify(page)
    if key is not None:
        try:
            _write_classify_cache(cache_dir, path, key, result)
        except Exception:  # ошибка записи не меняет результат
            pass
    return result
