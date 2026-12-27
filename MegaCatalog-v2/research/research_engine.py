from __future__ import annotations
from datetime import date, datetime
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ALLOWED_SOURCE_TYPES = {"official", "docs", "pricing", "independent", "community"}
ALLOWED_CATEGORIES = {"capability", "pricing", "limit", "audience", "alternative", "caveat"}
ALLOWED_ITEM_KINDS = {"ai_service", "tool", "automation_platform"}
DEFAULT_TARGET_KIND = "ai_service"
REQUIRED_SECTIONS = ("capability", "limit", "pricing", "alternative")
TRACKING_EXACT = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref_src", "igshid"}
ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,79}$")
DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,3})?(Z|[+-]\d{2}:\d{2})$")


def _require_str(val: Any, name: str, min_len: int = 1) -> str:
    if not isinstance(val, str):
        raise ValueError(f"{name} must be a string")
    stripped = val.strip()
    if len(stripped) < min_len:
        raise ValueError(f"{name} must have length >= {min_len}")
    return stripped


def _require_id(val: Any, name: str) -> str:
    s = _require_str(val, name, 2)
    if not ID_RE.match(s):
        raise ValueError(f"{name} has invalid identifier format: {s}")
    return s


def _is_calendar_date(val: Any) -> bool:
    if not isinstance(val, str):
        return False
    m = DATE_RE.match(val)
    if not m:
        return False
    try:
        date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return True
    except ValueError:
        return False


def _is_iso_timestamp(val: Any) -> bool:
    if not isinstance(val, str):
        return False
    m = ISO_RE.match(val)
    if not m or not _is_calendar_date(f"{m.group(1)}-{m.group(2)}-{m.group(3)}"):
        return False
    if int(m.group(4)) > 23 or int(m.group(5)) > 59 or int(m.group(6)) > 59:
        return False
    try:
        datetime.fromisoformat(val[:-1] + "+00:00" if val.endswith("Z") else val)
        return True
    except ValueError:
        return False


def _is_tracking_param(key: str) -> bool:
    low = key.lower()
    return low.startswith("utm_") or low in TRACKING_EXACT


def _validate_ascii_hostname(ascii_host: str) -> None:
    if not ascii_host or len(ascii_host) > 253:
        raise ValueError(f"Invalid hostname length: {ascii_host}")
    if any(ch.isspace() or ord(ch) <= 32 or ord(ch) >= 127 for ch in ascii_host):
        raise ValueError(f"Invalid characters in hostname: {ascii_host}")
    labels = ascii_host.split(".")
    if labels[-1].isdigit():
        raise ValueError(f"Numeric TLD or malformed IPv4-like hostname rejected: {ascii_host}")
    if len(labels) == 4 and all(lbl.isdigit() for lbl in labels):
        raise ValueError(f"Invalid IPv4-like hostname rejected: {ascii_host}")
    for label in labels:
        if not label or len(label) > 63:
            raise ValueError(f"Empty or overlong DNS label in hostname: {ascii_host}")
        if label.startswith("-") or label.endswith("-"):
            raise ValueError(f"Invalid hyphen position in DNS label: {ascii_host}")
        if not all(c.isalnum() or c == "-" for c in label):
            raise ValueError(f"Unsupported character in DNS label: {ascii_host}")

def canonicalize_url(raw_url: Any) -> str:
    text = _require_str(raw_url, "url", 8)
    parts = urlsplit(text)
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or parts.hostname is None or not parts.hostname:
        raise ValueError(f"Invalid http(s) URL: {raw_url}")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ValueError("URLs containing userinfo are rejected")
    if parts.netloc.endswith(":"):
        raise ValueError(f"Empty port in URL is rejected: {raw_url}")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"Invalid port in URL: {raw_url}") from exc
    if port is not None and (port < 1 or port > 65535):
        raise ValueError(f"Port out of range: {port}")
    raw_host = parts.hostname.lower()
    if any(ch.isspace() or ord(ch) < 32 for ch in raw_host):
        raise ValueError(f"Invalid control/whitespace character in hostname: {raw_url}")
    is_ip = False
    try:
        ip_obj = ipaddress.ip_address(raw_host)
        ascii_host = str(ip_obj)
        is_ip = True
    except ValueError:
        pass
    if not is_ip:
        if raw_host.startswith(".") or raw_host.endswith(".") or ".." in raw_host:
            raise ValueError(f"Trailing, leading, or empty DNS label rejected: {raw_url}")
        try:
            ascii_host = raw_host.encode("idna").decode("ascii").lower()
        except UnicodeError as exc:
            raise ValueError(f"Invalid IDN hostname: {raw_url}") from exc
        _validate_ascii_hostname(ascii_host)
    netloc = f"[{ascii_host}]" if ":" in ascii_host else ascii_host
    if port is not None and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{netloc}:{port}"
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _is_tracking_param(k)]
    kept.sort(key=lambda pair: pair[0])
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((scheme, netloc, path, urlencode(kept, doseq=True), ""))

# Версия алгоритма нормализации полного текста: при изменении правил
# нормализации хеши не смешиваются (Блок C).
_CONTENT_HASH_VERSION = "v1"


def _content_sha256(text: str) -> str:
    """SHA-256 от нормализованного полного текста источника (Блок C)."""
    import hashlib
    return "sha256:" + _CONTENT_HASH_VERSION + ":" + hashlib.sha256(
        _normalize_text(text).encode("utf-8")
    ).hexdigest()


def build_source_record(url: str, full_text) -> dict:
    """Создать запись источника с хешем полного доступного текста.

    verified означает, что хеш рассчитан от полного доступного текста
    — не что достоверность содержания страницы подтверждена.
    """
    if not full_text:
        return {
            "content_hash": None,
            "content_hash_status": "unknown",
            "content_hash_version": _CONTENT_HASH_VERSION,
            "source_version_id": None,
        }
    return {
        "content_hash": _content_sha256(str(full_text)),
        "content_hash_status": "verified",
        "content_hash_version": _CONTENT_HASH_VERSION,
        "source_version_id": _source_version_id(url, str(full_text)),
    }


def _source_version_id(url: str, full_text: str) -> str:
    """Номер версии содержимого источника: один URL + один hash — одна
    версия; при смене hash — новая версия (Блок C, ТЗ H)."""
    h = _content_sha256(str(full_text)).split(":")[-1][:12]
    return f"{_stable_id('src', str(url))}-v{h}"


def _normalize_text(text: str) -> str:
    import re
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def _stable_id(prefix: str, seed: str) -> str:
    return f"{prefix}-{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:12]}"

# Блок C: модель конфликтов между источниками (ТЗ §5).
_CURRENCY_PAT = re.compile(r"(\$|€|£|¥|\bUSD\b|\bEUR\b|\bGBP\b|\bJPY\b|\bCNY\b|руб(?:лей)?)\b", re.I)
_PERIOD_PAT = re.compile(
    r"\b(month|monthly|per month|mes(?:яц|яца|ев)?|year|yearly|per year|год(?:а|ы|а)?|"
    r"day|daily|день|неделя(?:и|й)?|week|one-time|одноразово|в момент)\b", re.I,
)
_AGE_RANGE_PAT = re.compile(r"(\d{1,2})\s*[–—-]\s*(\d{1,2})\+?\s*(?:лет|года|год|years|year)?\b", re.I)
_AVAILABILITY_PAT = re.compile(
    r"subscription currently unavailable|not (?:currently )?available|недоступен(?:а|о)?|"
    r"suspended|paused|временно недоступно", re.I,
)
# Блок C: контекст различий — не считать конфликтом различия тарифов,
# регионов, платформ и продуктов (ТЗ §5.5).
_PLAN_NAME_PAT = re.compile(
    r"\b(basic|pro|premium|standard|free|team|business|enterprise|"
    r"детск|школьн|учебн|файл|скачива|веб|mobile|ios|android)\b", re.I,
)
_REGION_PAT = re.compile(
    r"\b(US|USA|EU|Europe|European|Russia|RU|UK|Canada|CA|Америк|США|Европ|Росс|Россия)\b", re.I,
)
_PLATFORM_PAT = re.compile(
    r"\b(iOS|Android|Web|Windows|macOS|Mac|Linux|iPad|iPhone)\b", re.I,
)
_DATE_PAT = re.compile(
    r"\b(20\d{2}[-/.]\d{1,2}(?:[-/.]\d{1,2})?|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+20\d{2}|"
    r"\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+20\d{2})\b", re.I,
)

def _claim_price_triples(statement: str) -> list[tuple[str, str, str]]:
    """Извлечь (валюта, период, значение) из claim о ценах."""
    out: list[tuple[str, str, str]] = []
    for m in re.finditer(r"\d+(?:[.,]\d+)?", statement):
        val = m.group(0)
        window = statement[max(0, m.start() - 40): min(len(statement), m.end() + 40)]
        currency = ""
        for cm in _CURRENCY_PAT.finditer(window):
            currency = cm.group(1).lower()
            break
        period = ""
        for pm in _PERIOD_PAT.finditer(window):
            period = pm.group(1).lower()
            break
        if currency or period:
            out.append((currency, period, val))
    return out

def _claim_age_ranges(statement: str) -> list[tuple[int, int]]:
    """Извлечь возрастные диапазоны (min, max) из claim об аудитории."""
    out: list[tuple[int, int]] = []
    for m in _AGE_RANGE_PAT.finditer(statement):
        try:
            out.append((int(m.group(1)), int(m.group(2))))
        except ValueError:
            continue
    return out

def _claim_is_availability(statement: str) -> bool:
    return bool(_AVAILABILITY_PAT.search(statement or ""))

def _claim_plan_names(statement: str) -> set[str]:
    """Название тарифа/плана в claim (для различия тарифов §5.5)."""
    return {m.group(1).lower() for m in _PLAN_NAME_PAT.finditer(statement or "") if m.group(1).lower() not in ("ios", "android")}


def _normalize_numbers(text: str) -> set[str]:
    """Набор числовых токены текста (для сравнения значений)."""
    return {m.group(0) for m in re.finditer(r"\d+(?:[.,]\d+)?", text or "")}


# Единицы измерения лимита с нормализации синонимов. generation/generations
# — одна единица; экспорты/запросы/выводы — отдельные единицы.
# Единицы измерения лимита с нормализации синонимов. Семантически
# корректные группы: «генератор» не входит в группу generation
# (это инструмент, а не единица лимита). Все русские падежные
# формы (экспорты/экспортов, запросы/запросов и т.д.) — единая
# единица. Набор форм согласован с JavaScript editorial-lint.mjs
# (ТЗ H.4: единый словарь обеих реализаций).
_LIMIT_UNIT_SYNONYMS = {
    "generation": re.compile(
        r"\b(generations?|generation|генерация|генераций|генерации)\b", re.I),
    "export": re.compile(
        r"\b(exports?|export|экспорт|экспорты|экспортов|экспорта|"
        r"выводы?|вывода|выводов|выводе|вывод)\b", re.I),
    "action": re.compile(
        r"\b(actions?|action|действие|действий|действия|действию|"
        r"действиях)\b", re.I),
    "minute": re.compile(
        r"\b(minutes?|minute|минута|минут|минуте|минутам|минутах)\b", re.I),
    "request": re.compile(
        r"\b(requests?|request|запрос|запроса|запросов|запросам|"
        r"запросах)\b", re.I),
    "result": re.compile(
        r"\b(results?|result|результат|результата|результатов|"
        r"результатом|результатах)\b", re.I),
    "image": re.compile(
        r"\b(images?|image|изображение|изображения|изображений|"
        r"изображению|изображениях|картинка|картинки|картинок)\b", re.I),
    "video": re.compile(
        r"\b(videos?|video|видео|видеозапись|видеозаписей)\b", re.I),
}

# Период действия лимита с нормализации синонимов: день/неделя/месяц/год.
_LIMIT_PERIOD_SYNONYMS = {
    "day": re.compile(
        r"\b(?:per\s+day|daily|every\s+day|в\s+день|каждый\s+день|сутки|"
        r"в\s+сутки|каждые\s+сутки)\b", re.I),
    "week": re.compile(
        r"\b(?:per\s+week|weekly|every\s+week|в\s+неделю|каждый\s+неделю|"
        r"в\s+неделе|каждые\s+недели)\b", re.I),
    "month": re.compile(
        r"\b(?:per\s+month|monthly|every\s+month|в\s+месяц|каждый\s+месяц|"
        r"в\s+месяце|каждые\s+месяцы)\b", re.I),
    "year": re.compile(
        r"\b(?:per\s+year|yearly|every\s+year|в\s+год|каждый\s+год|"
        r"в\s+году|каждый\s+год)\b", re.I),
    "subscription": re.compile(
        r"\b(?:per\s+subscription|for\s+the\s+subscription|за\s+весь\s+"
        r"срок\s+подписки|на\s+весь\s+срок|subscription\s+(?:term|period)|"
        r"на\s+срок\s+подписки)\b", re.I),
}


def _claim_limit_parts(statement: str) -> tuple[str, str, str]:
    """Извлечь (значение, единица, период) лимита из claim.

    Значение — первое число; единица — generations/minutes/actions;
    период — day/month. Пустые значения означают неизвестность:
    неизвестное НЕ считается совпадением (ТЗ H.1).
    """
    st = str(statement or "")
    m = re.search(r"\d+(?:[.,]\d+)?", st)
    value = m.group(0) if m else ""
    units = {
        key for key, pat in _LIMIT_UNIT_SYNONYMS.items()
        if pat.search(st)
    }
    periods = {
        key for key, pat in _LIMIT_PERIOD_SYNONYMS.items()
        if pat.search(st)
    }
    unit = sorted(units)[0] if units else ""
    period = sorted(periods)[0] if periods else ""
    return value, unit, period


def _claim_regions(statement: str) -> set[str]:
    return {m.group(1).lower() for m in _REGION_PAT.finditer(statement or "")}


def _claim_platforms(statement: str) -> set[str]:
    return {m.group(1).lower() for m in _PLATFORM_PAT.finditer(statement or "")}


def _claim_dates(statement: str) -> set[str]:
    return {m.group(1) for m in _DATE_PAT.finditer(statement or "")}


def _claim_currencies(statement: str) -> set[str]:
    """Валюта из утверждения: символ ($, €, ₽, £, ¥) или код."""
    st = str(statement or "")
    out: set[str] = set()
    for m in re.finditer(r"\$|€|₽|£|¥", st):
        out.add(m.group(0))
    for m in re.finditer(r"\b(usd|eur|rub|gbp|cny|руб|доллар|евро)\b", st, re.I):
        out.add(m.group(1).lower())
    return out


def _claim_billing_periods(statement: str) -> set[str]:
    """Период оплаты/действия цены.

    Набор периодов согласован с JavaScript editorial-lint.mjs
    (_PERIOD_SYNONYMS): day/week/month/year/one-time. Неизвестный
    период не считается совпадением (ТЗ H.4: единые правила в
    обеих реализациях).
    """
    st = str(statement or "")
    out: set[str] = set()
    pats = {
        "day": r"\b(?:per\s+day|daily|every\s+day|in\s+a\s+day|"
               r"день|сутки|в\s+день|каждый\s+день)\b",
        "week": r"\b(?:per\s+week|weekly|every\s+week|in\s+a\s+week|"
                r"неделя|неделю|в\s+неделю|каждый\s+неделю)\b",
        "month": r"\b(?:per\s+month|monthly|every\s+month|in\s+a\s+month|"
                 r"месяц|месяца|в\s+месяц|каждый\s+месяц)\b",
        "year": r"\b(?:per\s+year|yearly|annually|every\s+year|in\s+a\s+year|"
                r"год|года|в\s+год|каждый\s+год)\b",
        "one-time": r"\b(?:one-time|одноразово|единоразово)\b",
    }
    for key, pat in pats.items():
        if re.search(pat, st, re.I):
            out.add(key)
    return out


def _claim_units(statement: str) -> set[str]:
    """Единицы измерения лимита — через единый нормализованный словарь
    _LIMIT_UNIT_SYNONYMS (ТЗ H.4: единые правила в обеих реализациях)."""
    st = str(statement or "")
    return {
        key for key, pat in _LIMIT_UNIT_SYNONYMS.items()
        if pat.search(st)
    }


def _claim_valid_froms(statement: str) -> set[str]:
    """Даты начала действия из утверждения — только при явном указании.

    Обычная дата в тексте (упомянутая в шапке, дате составления, библиографии)
    не является датой начала действия цены/ограничения: требуется конструкция
    "as of", "from", "starting", "действует с", "от" и т.п. (B.3).
    """
    st = str(statement or "")
    out: set[str] = set()
    inner = _DATE_PAT.pattern[2:]  # без ведущего \b( и закрывающей )
    pats = (
        r"(?:as of|from|starting|effective (?:from|on)|since)\s*(" + inner + r")",
        r"(?:действует\s+с|с\s+(?:которого|...))\s*(" + inner + r")",
    )
    for pat in pats:
        for m in re.finditer(pat, st, re.I):
            if m.group(1):
                out.add(m.group(1))
    return out


# Блок C: расширяемый классификатор типов конфликтов (ТЗ доработки PR #162).
# Перечень категорий для классификатора — не утверждение, что каждый
# случай автоматически является настоящим конфликтом.
CONFLICT_TYPES = {
    "pricing_value_mismatch",
    "pricing_currency_mismatch",
    "pricing_plan_mismatch",
    "availability_vs_pricing",
    "limit_value_mismatch",
    "audience_range_mismatch",
    "platform_availability_mismatch",
    "feature_availability_mismatch",
    "date_validity_mismatch",
    "product_identity_mismatch",
}

_NEGATION_PAT = re.compile(
    r"\b(not available|unavailable|does not support|doesn't support|"
    r"lacks|without|no longer|not supported|isn't|is not)\b", re.I,
)


def _claim_context(c: dict, source_meta: dict) -> dict:
    """Контекст утверждения: объект и условия (ТЗ доработки PR #162, B).

    Значения извлекаются из утверждения и метаданных источника.
    ВАЖНО (B.3/B.4): дата публикации (publishedAt) и дата загрузки
    (fetchedAt) — отдельные поля, НЕ merged в valid_from: дата загрузки
    страницы не доказывает, что цена действовала именно в этот день.
    valid_from/valid_until — только из утверждения (прямое доказательство
    в тексте: «as of», «valid until»). Неизвестный контекст остаётся
    пустым и НЕ считается совпадающим (B.1).
    """
    st = c.get("statement") or ""
    ctx = {
        "category": c.get("category") or "",
        "region": sorted(_claim_regions(st)),
        "plan": sorted(_claim_plan_names(st)),
        "platform": sorted(_claim_platforms(st)),
        # Валюта, период оплаты и единица измерения — самостоятельные
        # измерения контекста (не совпадение по числу alone).
        "currency": sorted(_claim_currencies(st)),
        "billing_period": sorted(_claim_billing_periods(st)),
        "unit": sorted(_claim_units(st)),
        "valid_from": sorted(_claim_valid_froms(st)),
        "valid_until": sorted(_claim_valid_untils(st)),
        "audience": [],
        # Отдельные даты источника (не доказательство действия цены).
        "published_at": [],
        "fetched_at": [],
    }
    for u in c.get("sourceUrls") or []:
        meta = source_meta.get(u) or {}
        pa = meta.get("publishedAt")
        if pa:
            ctx["published_at"] = sorted(set(ctx["published_at"]) | {str(pa)})
        fa = meta.get("fetchedAt")
        if fa:
            ctx["fetched_at"] = sorted(set(ctx["fetched_at"]) | {str(fa)})
    # возрастной контекст аудитории
    if c.get("category") == "audience":
        ctx["audience"] = sorted(
            {f"{a}-{b}" for a, b in _claim_age_ranges(st)}
        )
    return ctx


def _claim_valid_untils(statement: str) -> set[str]:
    """Даты конца действия из утверждения («valid until», «through»)."""
    out: set[str] = set()
    inner = _DATE_PAT.pattern[2:]  # без ведущего \b( и закрывающей )
    for m in re.finditer(r"(?:valid until|valid through|through|до\s+)\s*(" + inner + r")", statement or "", re.I):
        d = m.group(1)
        if d:
            out.add(d)
    return out


# Состояния сравнения контекстов (B.5):
#   "compatible"   — все известные значения совпадают (нет противоречий);
#   "incompatible" — известные значения различаются (несовместимый контекст,
#                    не конфликт — разные условия);
#   "unknown"      — нет известных значений ни по одному измерению
#                    (недостаток информации: неизвестное НЕ считается
#                    совпадающим, но и не блокирует сравнение значений —
#                    конфликт по значениям остаётся, но с пометкой
#                    недостатка информации о контексте).
_CONTEXT_COMPATIBLE = "compatible"
_CONTEXT_INCOMPATIBLE = "incompatible"
_CONTEXT_UNKNOWN = "unknown"


def compare_context_value(v1, v2) -> str:
    """Независимая оценка одного измерения контекста.

    unknown / incompatible / compatible. Неизвестность НЕ подменяется
    несовместимостью и НЕ считается совпадением.
    """
    a, b = set(v1 or []), set(v2 or [])
    if not a or not b:
        return _CONTEXT_UNKNOWN
    if a != b:
        return _CONTEXT_INCOMPATIBLE
    return _CONTEXT_COMPATIBLE


def aggregate_context_status(statuses) -> str:
    """Агрегация состояний измерений: независима от порядка.

    1. incompatible — есть доказанное различие;
    2. unknown — различий нет, но есть недостаток информации;
    3. compatible — все измерения известны и совпадают.
    """
    if _CONTEXT_INCOMPATIBLE in statuses:
        return _CONTEXT_INCOMPATIBLE
    if _CONTEXT_UNKNOWN in statuses:
        return _CONTEXT_UNKNOWN
    return _CONTEXT_COMPATIBLE


# Измерения контекста, обязательные для сравнения по категории claim.
# Цена: тариф, регион, валюта, период. Возраст: возраст, тип ограничения.
# Доступность функции: платформа, тариф, регион (если применим).
# Лимит: тариф, период действия, единица измерения.
# Измерения, которые БЛОКИРУЮТ сравнение значений: разные условия
# (region/plan/platform — разные тарифы/регионы/платформы — не конфликт,
# а разные условия).
_CONTEXT_BLOCKING_BY_CATEGORY = {
    "pricing": ("region", "plan", "platform"),
    "audience": ("region", "platform"),
    "capability": ("region", "plan", "platform"),
    "limit": ("plan", "platform"),
}

# Измерения, которые УЧАСТВУЮТ в метке контекста конфликта, но НЕ
# блокируют сравнение значений: валюта/период/единица именно проверяются
# на уровне значений (currency/period conflict types). Неизвестные
# значения остаются unknown в контекстной пометке.
_CONTEXT_INFORMATIVE_BY_CATEGORY = {
    "pricing": ("currency", "billing_period"),
    "limit": ("billing_period", "unit"),
}


def required_context_fields(category: str) -> tuple:
    """Измерения контекста, необходимые для сравнения claims категории."""
    blocking = _CONTEXT_BLOCKING_BY_CATEGORY.get(
        category, ("region", "plan", "platform"))
    informing = _CONTEXT_INFORMATIVE_BY_CATEGORY.get(category, ())
    return blocking + informing


def _contexts_comparable(ctx1: dict, ctx2: dict) -> str:
    """Сравнение контекстов двух утверждений (B.1/B.5).

    Возвращает состояние: compatible / incompatible / unknown.

    Неизвестные значения НЕ считаются совпадающими, но и НЕ подменяют
    несовместимостью:
    - известно в одном, неизвестно в другом → unknown (недостаток
      информации — нельзя утверждать, что это разные условия);
    - разные известные значения → incompatible;
    - оба неизвестны по всем измерениям → unknown (недостаток информации,
      а не автоматическое совпадение).
    Даты (valid_from/valid_until) НЕ входят в блокировку сравнимости:
    разные даты с разными значениями — это conflict_type
    date_validity_mismatch, а не различие условий (B.3).
    """
    cat = ctx1.get("category") or ctx2.get("category") or ""
    blocking = _CONTEXT_BLOCKING_BY_CATEGORY.get(
        cat, ("region", "plan", "platform"))
    informing = _CONTEXT_INFORMATIVE_BY_CATEGORY.get(cat, ())
    statuses = [
        compare_context_value(ctx1.get(key), ctx2.get(key))
        for key in blocking
    ]
    # Информационные измерения (валюта/период/единица): участвуют в
    # метке контекста только если у сторон есть значения. Отсутствие в
    # обоих — не недостаток информации (не unknown).
    for key in informing:
        v1, v2 = ctx1.get(key), ctx2.get(key)
        if v1 or v2:
            statuses.append(compare_context_value(v1, v2))
    return aggregate_context_status(statuses)


def _detect_claim_conflicts(
    claims: list[dict], item_name: str, source_meta: dict | None = None
) -> tuple[list[dict], dict[str, list[str]]]:
    """Блок C: обнаружение противоречий между claims (два этапа).

    1. Определение, относятся ли два утверждения к одному объекту и
       одинаковым условиям (контекст: region/plan/platform/dates).
    2. Определение, противоречат ли утверждения друг другу.

    Возвращает (конфликты, аннотация claims: claim_id -> conflicting ids).
    Конфликты формируются по модели ТЗ §5.4. Конфликтные claims
    сохраняются; блокировка применяется только к соответствующему
    утверждению (claim-gate на этапе publication).
    """
    source_meta = source_meta or {}
    conflicts: list[dict] = []
    marked: dict[str, list[str]] = {}

    def _add(c1: dict, c2: dict, conflict_type: str, severity: str,
             subject: str, explanation: str, context_status: str = _CONTEXT_COMPATIBLE):
        assert conflict_type in CONFLICT_TYPES, conflict_type
        cf_id = _stable_id("cf", f"{c1['id']}|{c2['id']}")
        conflicts.append({
            "conflict_id": cf_id,
            "category": c1["category"],
            "subject": subject,
            "claim_a": c1["id"], "claim_b": c2["id"],
            "source_a": c1.get("sourceUrls") or [], "source_b": c2.get("sourceUrls") or [],
            "conflict_type": conflict_type,
            "severity": severity,
            "status": "detected",
            "context_status": context_status,
            "explanation": explanation,
            "resolution": None,
        })
        marked.setdefault(c1["id"], []).append(c2["id"])
        marked.setdefault(c2["id"], []).append(c1["id"])

    def _different_sources(c1: dict, c2: dict) -> bool:
        s1, s2 = set(c1.get("sourceUrls") or []), set(c2.get("sourceUrls") or [])
        return bool(s1) and bool(s2) and s1 != s2

    def _source_note(urls: list[str]) -> str:
        notes = []
        for u in urls:
            meta = source_meta.get(u) or {}
            stype = meta.get("type") or "?"
            date = meta.get("publishedAt") or meta.get("fetchedAt") or ""
            notes.append(f"{u} ({stype}, {date})" if date else f"{u} ({stype})")
        return "; ".join(notes)

    ctxs = {c["id"]: _claim_context(c, source_meta) for c in claims}

    def _context_state(c1: dict, c2: dict) -> str:
        return _contexts_comparable(ctxs[c1["id"]], ctxs[c2["id"]])

    def _blocking_state(c1: dict, c2: dict) -> str:
        """Состояние по блокирующим измерениям (region/plan/platform).

        Валюта/период/единица не блокируют сравнение значений — они
        проверяются на уровне значений (currency/period conflict types).
        """
        cat = (ctxs[c1["id"]].get("category")
               or ctxs[c2["id"]].get("category") or "")
        fields = _CONTEXT_BLOCKING_BY_CATEGORY.get(
            cat, ("region", "plan", "platform"))
        statuses = [
            compare_context_value(ctxs[c1["id"]].get(key),
                                  ctxs[c2["id"]].get(key))
            for key in fields
        ]
        return aggregate_context_status(statuses)

    def _comparable(c1: dict, c2: dict) -> bool:
        # Несовместимый контекст — не конфликт (разные условия). Неизвестный
        # контекст — недостаток информации: сравнение значений продолжается,
        # но конфликт помечается полем context_status (B.5).
        return _blocking_state(c1, c2) != _CONTEXT_INCOMPATIBLE

    pricing = [c for c in claims if c["category"] == "pricing"]
    limit = [c for c in claims if c["category"] == "limit"]
    audience = [c for c in claims if c["category"] == "audience"]
    capability = [c for c in claims if c["category"] == "capability"]

    # --- Цены: значение, валюта, даты ---
    for i in range(len(pricing)):
        for j in range(i + 1, len(pricing)):
            c1, c2 = pricing[i], pricing[j]
            if not _different_sources(c1, c2) or not _comparable(c1, c2):
                continue
            t1 = _claim_price_triples(c1["statement"])
            t2 = _claim_price_triples(c2["statement"])
            note = (
                f"Источники: {_source_note(c1.get('sourceUrls') or [])} "
                f"vs {_source_note(c2.get('sourceUrls') or [])}"
            )
            for (cur1, per1, v1) in t1:
                for (cur2, per2, v2) in t2:
                    if cur1 == cur2 and per1 == per2 and v1 != v2:
                        # разные значения при одинаковой валюте+периоде
                        cstate = _context_state(c1, c2)
                        if ctxs[c1["id"]]["valid_from"] and ctxs[c2["id"]]["valid_from"]:
                            _add(c1, c2, "date_validity_mismatch", "medium",
                                 "monthly_price",
                                 f"Разные цены для одинаковых условий с разными "
                                 f"датами: {v1} vs {v2}. {note}",
                                 context_status=cstate)
                        else:
                            _add(c1, c2, "pricing_value_mismatch", "high",
                                 "monthly_price",
                                 f"Разные цены для одинаковых условий: {v1} vs {v2} "
                                 f"(валюта: {cur1 or '—'}, период: {per1 or '—'}). {note}",
                                 context_status=cstate)
                    elif cur1 != cur2 and per1 == per2:
                        # одинаковые условия, разные валюты
                        _add(c1, c2, "pricing_currency_mismatch", "medium",
                             "monthly_price_currency",
                             f"Разные валюты для одинаковых условий: {cur1} vs {cur2}. {note}",
                             context_status=_context_state(c1, c2))
    # --- Ограничения: сравнение по (значение, единица, период, тариф, платформа) ---
    # ТЗ H.1: 100/day vs 200/day — потенциальное противоречие;
    # 100/day vs 200/month — разные условия (период), не конфликт;
    # 100 generations vs 100 minutes — разные единицы, не конфликт.
    # Отсутствие единицы или периода хотя бы в одном claim — unknown:
    # не эквивалент и не конфликт (неизвестное не считается совпадением).
    for i in range(len(limit)):
        for j in range(i + 1, len(limit)):
            c1, c2 = limit[i], limit[j]
            if not _different_sources(c1, c2) or not _comparable(c1, c2):
                continue
            v1, u1, p1 = _claim_limit_parts(c1["statement"])
            v2, u2, p2 = _claim_limit_parts(c2["statement"])
            # Неизвестная единица/период хотя бы в одном claim —
            # контекст остаётся unknown: не объявляем эквивалентными
            # или конфликтующими.
            if not u1 or not u2 or not p1 or not p2:
                continue
            # Разные единицы или периоды — разные условия, не конфликт
            if u1 != u2 or p1 != p2:
                continue
            if v1 and v2 and v1 != v2:
                _add(c1, c2, "limit_value_mismatch", "medium", "limit_value",
                     f"Разные значения ограничений при одных условиях: "
                     f"{v1} vs {v2} (единица: {u1}, период: {p1}).",
                     context_status=_context_state(c1, c2))
    # --- Возраст: разные диапазоны одной аудитории ---
    for i in range(len(audience)):
        for j in range(i + 1, len(audience)):
            c1, c2 = audience[i], audience[j]
            if not _different_sources(c1, c2) or not _comparable(c1, c2):
                continue
            for (a1, b1) in _claim_age_ranges(c1["statement"]):
                for (a2, b2) in _claim_age_ranges(c2["statement"]):
                    if (a1, b1) != (a2, b2):
                        _add(c1, c2, "audience_range_mismatch", "medium",
                             "audience_range",
                             f"Разные возрастные диапазоны: {a1}–{b1} vs {a2}–{b2}.",
                             context_status=_context_state(c1, c2))
    # --- Доступность подписки: цена есть, оформление временно недоступно ---
    availability = [c for c in claims if _claim_is_availability(c["statement"])]
    for avail in availability:
        for price in pricing:
            if not _different_sources(avail, price) or not _comparable(avail, price):
                continue
            _add(price, avail, "availability_vs_pricing", "high",
                 "subscription_availability",
                 "Присутствует цена подписки, но оформление временно недоступно.",
                 context_status=_context_state(price, avail))
    # --- Возможности: функция есть vs функции нет (при одних условиях) ---
    for i in range(len(capability)):
        for j in range(i + 1, len(capability)):
            c1, c2 = capability[i], capability[j]
            if not _different_sources(c1, c2) or not _comparable(c1, c2):
                continue
            s1, s2 = c1["statement"] or "", c2["statement"] or ""
            neg1, neg2 = bool(_NEGATION_PAT.search(s1)), bool(_NEGATION_PAT.search(s2))
            if neg1 == neg2:
                continue  # оба подтверждают или оба отрицают — не конфликт
            toks1 = {t for t in re.findall(r"[a-z0-9а-яё]{4,}", s1.lower())}
            toks2 = {t for t in re.findall(r"[a-z0-9а-яё]{4,}", s2.lower())}
            shared = toks1 & toks2
            if len(shared) >= 2:
                _add(c1, c2, "feature_availability_mismatch", "high",
                     "feature_availability",
                     f"Один источник подтверждает наличие функции, другой — "
                     f"отрицает (общие токены: {sorted(shared)}).",
                     context_status=_context_state(c1, c2))
    return conflicts, marked

def build_dossier(
    *,
    item_id: Any,
    item_name: Any,
    item_kind: Any,
    raw_sources: Any,
    candidate_claims: Any,
    fetched_at: Any,
    review_after: Any,
    ai_quota: Any = 0,
    ai_requested: Any = False,
) -> dict[str, Any]:
    cid = _require_id(item_id, "item_id")
    cname = _require_str(item_name, "item_name", 2)
    ckind = _require_str(item_kind, "item_kind", 2)
    if ckind not in ALLOWED_ITEM_KINDS:
        raise ValueError(f"Stage 4 v1 is scoped to '{DEFAULT_TARGET_KIND}' (allowed: {sorted(ALLOWED_ITEM_KINDS)})")
    if not _is_iso_timestamp(fetched_at):
        raise ValueError("fetched_at must be a valid ISO timestamp")
    if not _is_calendar_date(review_after):
        raise ValueError("review_after must be a valid YYYY-MM-DD calendar date")
    if not isinstance(raw_sources, list):
        raise ValueError("raw_sources must be a list")
    if not isinstance(candidate_claims, list):
        raise ValueError("candidate_claims must be a list")
    if isinstance(ai_quota, bool) or not isinstance(ai_quota, int) or ai_quota < 0:
        raise ValueError("ai_quota must be a non-negative integer")
    if not isinstance(ai_requested, bool):
        raise ValueError("ai_requested must be a boolean")
    if ai_requested and ai_quota <= 0:
        raise RuntimeError("Free AI quota exhausted (quota=0); stopping without paid fallback")

    sources_by_url: dict[str, dict[str, Any]] = {}
    source_conflicts: list[dict[str, Any]] = []
    conflicted_source_ids: set[str] = set()
    evidence_by_key: dict[str, dict[str, Any]] = {}
    gaps: list[str] = []
    for idx, entry in enumerate(raw_sources):
        if not isinstance(entry, dict):
            raise ValueError(f"raw_sources[{idx}] must be a dict")
        canon_url = canonicalize_url(entry.get("url"))
        src_type = _require_str(entry.get("type"), f"raw_sources[{idx}].type", 2)
        if src_type not in ALLOWED_SOURCE_TYPES:
            raise ValueError(f"Unsupported source type: {src_type}")
        publisher = _require_str(entry.get("publisher"), f"raw_sources[{idx}].publisher", 2)
        context = _require_str(entry.get("context"), f"raw_sources[{idx}].context", 5)
        published_at = entry.get("publishedAt")
        if published_at is not None and not (_is_calendar_date(published_at) or _is_iso_timestamp(published_at)):
            raise ValueError(f"raw_sources[{idx}].publishedAt must be null, YYYY-MM-DD, or ISO timestamp")
        snippets = entry.get("snippets")
        if not isinstance(snippets, list):
            raise ValueError(f"raw_sources[{idx}].snippets must be a list")
        candidate_src = {
            "id": _stable_id("src", canon_url), "url": canon_url,
            "publisher": publisher, "type": src_type, "publishedAt": published_at,
            "fetchedAt": fetched_at, "checkedAt": fetched_at, "context": context,
        }
        # Блок C: хеш полного доступного текста ИСТОЧНИКА на уровне
        # source record (не от совокупности excerpt). Если полного текста
        # нет — явный статус unknown, не хеш фрагментов.
        candidate_src.update(build_source_record(canon_url, entry.get("full_text")))
        # Полный текст источника в source record: quote_validation и
        # dedup работают по полному тексту, а не по цитатам (Блок C).
        if entry.get("full_text"):
            candidate_src["full_text"] = str(entry.get("full_text"))
        if canon_url not in sources_by_url:
            candidate_src["versions"] = [{
                "source_version_id": candidate_src.get("source_version_id"),
                "url": canon_url,
                "content_hash": candidate_src.get("content_hash"),
                "content_hash_status": candidate_src.get("content_hash_status"),
                "content_hash_version": candidate_src.get("content_hash_version"),
                # Полный текст версии — неизменяемое содержимое версии
                # (ТЗ H.1, блок C.1: восстановление evidence по версии).
                "full_text": str(entry.get("full_text") or ""),
                "fetched_at": fetched_at,
            }]
            sources_by_url[canon_url] = candidate_src
        else:
            existing = sources_by_url[canon_url]
            # Блок C (ТЗ H): повторный URL с изменённым full_text —
            # новая версия содержимого. Старая версия не перезаписывается.
            _existing_hashes = {
                v.get("content_hash") for v in existing.get("versions", [])
                if v.get("content_hash")
            }
            new_hash = candidate_src.get("content_hash")
            if new_hash and new_hash not in _existing_hashes:
                existing.setdefault("versions", []).append({
                    "source_version_id": candidate_src.get("source_version_id"),
                    "url": canon_url,
                    "content_hash": candidate_src.get("content_hash"),
                    "content_hash_status": candidate_src.get("content_hash_status"),
                    "content_hash_version": candidate_src.get("content_hash_version"),
                    # Полный текст версии — неизменяемое содержимое версии.
                    "full_text": str(entry.get("full_text") or ""),
                    "fetched_at": fetched_at,
                })
            diff_fields = [f for f in ("publisher", "type", "publishedAt", "context") if existing[f] != candidate_src[f]]
            if diff_fields:
                conflicted_source_ids.add(existing["id"])
                source_conflicts.append({
                    "sourceId": existing["id"], "url": canon_url,
                    "fields": diff_fields, "variants": [existing, candidate_src],
                    "resolution": "unresolved",
                    # Блок C: модель конфликтов с явным status и severity.
                    "status": "open", "severity": "high",
                    "type": "source_metadata_mismatch",
                })
        source_id = sources_by_url[canon_url]["id"]
        for s_idx, snippet in enumerate(snippets):
            if not isinstance(snippet, dict):
                raise ValueError(f"raw_sources[{idx}].snippets[{s_idx}] must be a dict")
            excerpt = _require_str(snippet.get("excerpt"), f"snippets[{s_idx}].excerpt", 10)
            locator = _require_str(snippet.get("locator"), f"snippets[{s_idx}].locator", 1)
            # Цитата привязана к конкретной версии содержимого источника
            # (Блок C, ТЗ H): source_version_id — версия, в которой
            # contained этот snippet.
            src_version_id = (
                candidate_src.get("source_version_id")
                or sources_by_url[canon_url].get("source_version_id")
                or ""
            )
            ev_key = f"{source_id}|{src_version_id}|{locator}|{excerpt}"
            if ev_key not in evidence_by_key:
                evidence_by_key[ev_key] = {
                    "id": _stable_id("ev", ev_key), "sourceId": source_id,
                    "sourceVersionId": src_version_id,
                    "excerpt": excerpt, "locator": locator, "capturedAt": fetched_at,
                }
    valid_ev_ids = {ev["id"] for ev in evidence_by_key.values()}
    # Блок C: связи для контекста claims.
    source_id_to_url = {s["id"]: s["url"] for s in sources_by_url.values()}
    ev_id_to_source = {ev["id"]: ev["sourceId"] for ev in evidence_by_key.values()}
    claims: list[dict[str, Any]] = []
    seen_claim_keys: set[str] = set()
    linked_categories: set[str] = set()
    for c_idx, raw_claim in enumerate(candidate_claims):
        if not isinstance(raw_claim, dict):
            raise ValueError(f"candidate_claims[{c_idx}] must be a dict")
        category = _require_str(raw_claim.get("category"), f"candidate_claims[{c_idx}].category", 2)
        if category not in ALLOWED_CATEGORIES:
            raise ValueError(f"Unsupported claim category: {category}")
        statement = _require_str(raw_claim.get("statement"), f"candidate_claims[{c_idx}].statement", 1)
        raw_ev_ids = raw_claim.get("evidenceIds")
        if not isinstance(raw_ev_ids, list):
            raise ValueError(f"candidate_claims[{c_idx}].evidenceIds must be a list")
        ev_ids: list[str] = []
        seen_ev: set[str] = set()
        for eid in raw_ev_ids:
            checked = _require_id(eid, f"candidate_claims[{c_idx}].evidenceIds[]")
            if checked in seen_ev:
                raise ValueError(f"Duplicate evidenceId '{checked}' in candidate claim '{statement}'")
            if checked not in valid_ev_ids:
                raise ValueError(f"Unknown evidenceId '{checked}' in candidate claim '{statement}'")
            seen_ev.add(checked)
            ev_ids.append(checked)
        volatile_val = raw_claim.get("volatile", category in {"pricing", "limit"})
        if not isinstance(volatile_val, bool):
            raise ValueError(f"candidate_claims[{c_idx}].volatile must be a boolean")
        evidence_class = raw_claim.get("evidenceClass")
        if evidence_class is not None and evidence_class not in {"fact", "experience", "inference"}:
            raise ValueError(f"candidate_claims[{c_idx}].evidenceClass invalid: {evidence_class!r}")
        claim_key = f"{cid}|{category}|{statement.lower()}"
        if claim_key in seen_claim_keys:
            continue
        seen_claim_keys.add(claim_key)
        claim = {
            "id": _stable_id("clm", claim_key), "itemId": cid, "category": category,
            "statement": statement, "volatile": volatile_val,
            "reviewAfter": review_after if volatile_val else None,
            "status": "pending", "evidenceIds": ev_ids, "contradictingEvidenceIds": [],
            "sourceUrls": sorted({
                source_id_to_url.get(ev_id_to_source.get(eid, ""), "")
                for eid in ev_ids
            } - {""}),
        }
        if evidence_class is not None:
            claim["evidenceClass"] = evidence_class
        claims.append(claim)
        if ev_ids:
            linked_categories.add(category)
        else:
            gaps.append(f"Candidate claim lacks linked Evidence: {statement}")
    for section in REQUIRED_SECTIONS:
        if section not in linked_categories:
            gaps.append(f"Missing sourced coverage for section: {section}")
    # Блок C: обнаружение противоречий между claims (цена/возраст/доступность).
    source_meta = {u: s for u, s in sources_by_url.items()}
    claim_conflicts, conflicting_marks = _detect_claim_conflicts(claims, cname, source_meta)
    for claim in claims:
        claim["conflictingClaimIds"] = conflicting_marks.get(claim["id"], [])
    source_conflicts.extend(claim_conflicts)
    return {
        "schemaVersion": "stage4-dossier-v1", "publishable": False,
        "item": {"id": cid, "name": cname, "kind": ckind},
        "sources": list(sources_by_url.values()), "sourceConflicts": source_conflicts,
        "conflictedSourceIds": sorted(conflicted_source_ids), "evidence": list(evidence_by_key.values()),
        "candidateClaims": claims,
        "evidenceCoverage": {"evidenceCount": len(evidence_by_key), "linkedCategories": sorted(linked_categories), "missingSections": [s for s in REQUIRED_SECTIONS if s not in linked_categories]},
        "claimVerification": {"allPending": True, "verifiedCount": 0, "note": "Research Engine collects pending candidates only; Fact Checker verifies Claims."},
        "gaps": gaps, "aiUsed": False,
    }

def export_store_bundle(dossier: Any) -> dict[str, list[dict[str, Any]]]:
    if not isinstance(dossier, dict):
        raise ValueError("Dossier payload must be a dict")
    required_keys = ("schemaVersion", "publishable", "item", "sources", "sourceConflicts", "evidence", "candidateClaims")
    for req in required_keys:
        if req not in dossier:
            raise ValueError(f"Dossier missing required field: {req}")
    if dossier["schemaVersion"] != "stage4-dossier-v1":
        raise ValueError("Unsupported dossier schemaVersion for Stage 2/3 adapter")
    if dossier["publishable"] is not False:
        raise ValueError("Research dossier publishable must be strictly False")
    item = dossier["item"]
    if not isinstance(item, dict):
        raise ValueError("Dossier item must be a dict")
    item_id = _require_id(item.get("id"), "item.id")
    _require_str(item.get("name"), "item.name", 2)
    item_kind = _require_str(item.get("kind"), "item.kind", 2)
    if item_kind not in ALLOWED_ITEM_KINDS:
        raise ValueError(f"Dossier item.kind must be '{DEFAULT_TARGET_KIND}'")
    conflicts = dossier["sourceConflicts"]
    if not isinstance(conflicts, list):
        raise ValueError("Dossier sourceConflicts must be a list")
    # Блок C: metadata-конфликты (тип source_metadata_mismatch) блокируют
    # экспорт; claim-конфликты (price/age/availability) — редакторская
    # диагностика и не блокируют экспорт напрямую (блокировка применяется
    # к соответствующему утверждению на этапе publication).
    blocking = [
        c for c in conflicts
        if isinstance(c, dict)
        and (
            c.get("type") == "source_metadata_mismatch"
            or (
                c.get("type") is None
                and c.get("conflict_type") is None
                and c.get("severity") == "high"
            )
        )
    ]
    if blocking:
        raise ValueError("Cannot export dossier with unresolved source metadata conflicts")
    sources = dossier["sources"]
    evidence = dossier["evidence"]
    claims = dossier["candidateClaims"]
    if not isinstance(sources, list) or not isinstance(evidence, list) or not isinstance(claims, list):
        raise ValueError("Dossier sources, evidence, and candidateClaims must be lists")

    source_ids: set[str] = set()
    source_urls: set[str] = set()
    for idx, src in enumerate(sources):
        if not isinstance(src, dict):
            raise ValueError(f"sources[{idx}] must be a dict")
        sid = _require_id(src.get("id"), f"sources[{idx}].id")
        if sid in source_ids:
            raise ValueError(f"Duplicate Source id: {sid}")
        canon_url = canonicalize_url(src.get("url"))
        if canon_url in source_urls:
            raise ValueError(f"Duplicate canonical Source URL: {canon_url}")
        source_ids.add(sid)
        source_urls.add(canon_url)

    evidence_ids: set[str] = set()
    for idx, ev in enumerate(evidence):
        if not isinstance(ev, dict):
            raise ValueError(f"evidence[{idx}] must be a dict")
        eid = _require_id(ev.get("id"), f"evidence[{idx}].id")
        if eid in evidence_ids:
            raise ValueError(f"Duplicate Evidence id: {eid}")
        ref_sid = _require_id(ev.get("sourceId"), f"evidence[{idx}].sourceId")
        if ref_sid not in source_ids:
            raise ValueError(f"Evidence {eid} references unknown Source id: {ref_sid}")
        evidence_ids.add(eid)

    claim_ids: set[str] = set()
    for idx, clm in enumerate(claims):
        if not isinstance(clm, dict):
            raise ValueError(f"candidateClaims[{idx}] must be a dict")
        cid = _require_id(clm.get("id"), f"candidateClaims[{idx}].id")
        if cid in claim_ids:
            raise ValueError(f"Duplicate Claim id: {cid}")
        clm_item_id = _require_id(clm.get("itemId"), f"candidateClaims[{idx}].itemId")
        if clm_item_id != item_id:
            raise ValueError(f"Claim {cid} itemId '{clm_item_id}' does not match item.id '{item_id}'")
        if clm.get("status") != "pending":
            raise ValueError(f"Claim {cid} must have status 'pending'")
        ev_refs = clm.get("evidenceIds")
        if not isinstance(ev_refs, list):
            raise ValueError(f"Claim {cid} evidenceIds must be a list")
        seen_ev: set[str] = set()
        for ref_eid in ev_refs:
            checked_eid = _require_id(ref_eid, f"candidateClaims[{idx}].evidenceIds[]")
            if checked_eid in seen_ev:
                raise ValueError(f"Duplicate evidenceId {checked_eid} in Claim {cid}")
            if checked_eid not in evidence_ids:
                raise ValueError(f"Claim {cid} references unknown Evidence id: {checked_eid}")
            seen_ev.add(checked_eid)
        claim_ids.add(cid)

    return {"sources": list(sources), "evidence": list(evidence), "claims": list(claims)}

def write_dossier(path: Path, dossier: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    token = f"{os.getpid()}.{secrets.token_hex(6)}"
    tmp = path.parent / f".{path.name}.{token}.tmp"
    fd: int | None = None
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        payload = (json.dumps(dossier, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        with os.fdopen(fd, "wb") as handle:
            fd = None
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(tmp), str(path))
    except Exception:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
