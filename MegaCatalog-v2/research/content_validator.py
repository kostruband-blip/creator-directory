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

import re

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
_SOFT_404_TITLE_PATTERNS = (
    re.compile(r"\b404\b", re.I),
    re.compile(r"\bpage not found\b", re.I),
    re.compile(r"страница не найдена", re.I),
    re.compile(r"не удалось найти страницу", re.I),
    re.compile(r"ошибка\s+404", re.I),
    re.compile(r"\bnot found\b", re.I),
    re.compile(r"\b404 error\b", re.I),
    re.compile(r"\b404\s*—\s*not found\b", re.I),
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
)

# Блок A: однозначные сообщения об ошибке ЦЕЛЁВОГО URL в тексте
# (fallback-прокси, r.jina.ai и подобные). Если в тексте есть явное
# сообщение о том, что целевой URL вернул ошибку (404/403/...), страница
# НЕ становится evidence source — прокси-200 не оправдывает ошибку
# целевого адреса. Проверка применяется независимо от длины body.
_TARGET_ERROR_TEXT_PATTERNS = (
    re.compile(r"Target URL returned error\s+\d{3}", re.I),
    re.compile(r"Target URL returned an?\s+error", re.I),
    re.compile(r"Error\s+4\d{2}\s*[—–-]\s*Not Found", re.I),
    re.compile(r"\b404\s*[—–-]\s*not found\b", re.I),
    re.compile(r"Title:\s*4\d{2}\b", re.I),
    re.compile(r"Target URL returned error 404", re.I),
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


def _has_target_error_message(text: str) -> bool:
    """Блок A: явное сообщение об ошибке целевого URL в тексте.

    Fallback-прокси может вернуть HTTP 200, но в тексте содержаться
    прямое сообщение, что целевой URL вернул ошибку (например,
    «Target URL returned error 404: Not Found» или «Error 404—Not Found»).
    В таком случае страница НЕ является доказательным источником —
    прокси-200 не оправдывает ошибку целевого адреса.
    """
    if not text:
        return False
    for pat in _TARGET_ERROR_TEXT_PATTERNS:
        if pat.search(text):
            return True
    return False


def _is_substantive(text: str, html: str = "") -> bool:
    """Проверка, является ли содержимое страницы содержательным."""
    if not text:
        return False
    if len(text) < MIN_USABLE_TEXT:
        return False
    if _has_target_error_message(text):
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
    """Извлечение HTTP-кода из исключения/строки, если он определён."""
    code = getattr(error, "code", None)
    if isinstance(code, int):
        return code
    code = getattr(error, "target_http_status", None)
    if isinstance(code, int):
        return code
    m = re.search(r"\b(4\d{2}|5\d{2})\b", str(error or ""))
    if m:
        return int(m.group(1))
    return None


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
    # Блок A: явное сообщение об ошибке целевого URL в тексте
    # (fallback-прокси вернул 200, но текст сообщает об ошибке целевого
    # URL). Такая страница не может быть evidence source — диагностика
    # должна явно указывать причину.
    if _has_target_error_message(text):
        return {
            "content_status": HTTP_ERROR,
            "target_http_status": target_status,
            "proxy_http_status": proxy_status,
            "usable": False,
            "reason": "target_error_message_in_fallback_text",
        }
    # Блок A: явный 404 целевого URL НЕ оправдывает содержательный текст
    # fallback-прокси. Такой URL не может быть evidence source — даже если
    # прокси вернул 200 и длинный текст (прокси-200 не является доказательством
    # успешной загрузки целевой страницы). 403 обрабатывается отдельно:
    # запрет прямого доступа ≠ отсутствие страницы — если прокси вернул
    # действительно содержательное содержимое целевой страницы, оно
    # используется после проверки содержимого.
    if isinstance(target_status, int) and target_status == 404:
        return {
            "content_status": HTTP_ERROR,
            "target_http_status": target_status,
            "proxy_http_status": proxy_status,
            "usable": False,
            "reason": "target_http_404_explicit",
        }
    if target_error and not (proxy_ok and substantive):
        return {
            "content_status": HTTP_ERROR,
            "target_http_status": target_status,
            "proxy_http_status": proxy_status,
            "usable": False,
            "reason": f"target_http_{target_status}",
        }

    # 2. Пустое содержимое.
    if not text:
        return {
            "content_status": EMPTY_CONTENT,
            "target_http_status": target_status,
            "proxy_http_status": proxy_status,
            "usable": False,
            "reason": "empty_page_text",
        }

    # 3. Soft-404: заголовок/доминирующий error-шаблон (контекстный).
    html = page.get("html") or ""
    title = extract_title(html)
    if _looks_like_soft_404(text, title):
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

    # 5. Короткий текст — не пригоден.
    if len(text) < MIN_USABLE_TEXT:
        return {
            "content_status": EMPTY_CONTENT,
            "target_http_status": target_status,
            "proxy_http_status": proxy_status,
            "usable": False,
            "reason": f"text_too_short_{len(text)}",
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
        "proxy_http_status": None,
        "usable": False,
        "reason": str(error)[:500],
    }
