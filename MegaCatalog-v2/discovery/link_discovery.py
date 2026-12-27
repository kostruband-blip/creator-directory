"""B. Internal Link Discovery и C. Official Resource Discovery.

B. Internal Link Discovery:
1. Извлекать ссылки из успешно полученных официальных страниц.
2. Обнаруживать вложенные разделы и страницы, отсутствующие в Sitemap.
3. Сохранять страницу-источник, из которой обнаружена ссылка.
4. Учитывать относительные URL, редиректы и canonical.
5. Не переходить автоматически на сторонние домены без отдельного
   правила доверия.

C. Official Resource Discovery:
Обнаруживать ссылки на официальные документы, базы знаний, FAQ и
страницы поддержки, если они связаны с исследуемым продуктом.
Сохранять домен, исходную страницу, URL и способ обнаружения.

Модуль не выполняет HTTP-запросы: чтение передаётся через injectable
fetcher, что позволяет offline-прогону использовать сохранённые сырые
данные.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

from discovery.url_inventory import normalize_url

# Регулярное выражение для href-ссылок.
_HREF_RE = re.compile(
    r'href\s*=\s*(?:"([^"]+)"|\'([^\']+)\'|([^>\s]+))', re.I)
_LINK_REL_RE = re.compile(r'rel\s*=\s*["\']?([^"\'>\s]+)', re.I)

# Признаки официальных ресурсов в URL: документы, базы знаний, FAQ,
# страницы поддержки. (Категории страниц — company/product/pricing/... —
# здесь НЕ используются: они определяются по содержимому на этапе
# классификации.)
_OFFICIAL_RESOURCE_PATTERNS = (
    re.compile(r"/(docs?|help|kb|support|faq|manual|guide|learn)", re.I),
    re.compile(r"\.(pdf|docx?|xlsx?|pptx?)(\?|$)", re.I),
    re.compile(r"/(api|developer|developers)", re.I),
)

# Прозвища canonical/alternate.
_CANONICAL_RE = re.compile(
    r'<link[^>]+rel\s*=\s*["\']canonical["\'][^>]*>', re.I)
_CANONICAL_HREF_RE = re.compile(r'href\s*=\s*["\']([^"\']+)["\']', re.I)


@dataclass
class LinkDiscovery:
    """Результат каналов B и C."""

    internal_links: list = field(default_factory=list)  # {url, source_page, ...}
    official_resources: list = field(default_factory=list)
    cross_domain_skipped: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    canonical: str = ""
    canonical_differs: bool = False


def extract_links_from_html(html: str, base_url: str) -> list:
    """Извлечь href-ссылки из HTML. Возвращает [{url, rel}]."""
    out: list = []
    if not html:
        return out
    seen: set = set()
    for m in _HREF_RE.finditer(html):
        href = m.group(1) or m.group(2) or m.group(3)
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        if href.startswith("//"):
            href = "https:" + href
        abs_url = urljoin(base_url, href.strip())
        parts = urlsplit(abs_url)
        if parts.scheme.lower() not in {"http", "https"}:
            continue
        if abs_url in seen:
            continue
        seen.add(abs_url)
        out.append({"url": abs_url, "raw": href})
    return out


def extract_canonical(html: str, base_url: str):
    """Извлечь canonical URL из <link rel=canonical>."""
    if not html:
        return None
    m = _CANONICAL_RE.search(html)
    if not m:
        return None
    href_m = _CANONICAL_HREF_RE.search(m.group(0))
    if not href_m:
        return None
    abs_url = urljoin(base_url, href_m.group(1).strip())
    parts = urlsplit(abs_url)
    if parts.scheme.lower() not in {"http", "https"}:
        return None
    return abs_url


def is_official_resource(url: str) -> bool:
    """Признак официального ресурса по URL (документ/FAQ/поддержка)."""
    return any(p.search(url) for p in _OFFICIAL_RESOURCE_PATTERNS)


def same_domain(url: str, base_url: str) -> bool:
    """Проверка на один домен (с учётом subdomain-правила доверия)."""
    a = urlsplit(url).netloc.lower().split(":")[0]
    b = urlsplit(base_url).netloc.lower().split(":")[0]
    if a == b:
        return True
    # Поддомены доверенного домена допускаются, если явно настроены.
    return a.endswith("." + b)


def discover_from_page(
    page: dict,
    fetch: callable,
    inventory: object,
    *,
    trust_subdomains: bool = True,
    max_links_per_page: int = 50,
) -> LinkDiscovery:
    """Обнаружить внутренние ссылки и официальные ресурсы со страницы.

    page: результат fetch_page (url/final_url/text/html).
    fetch: callable для догрузки обнаруженных страниц (не запрашивается
    автоматически — используется для рекурсии при вызове ресёрвером).
    inventory: UrlInventory для записи найденных URL.
    """
    result = LinkDiscovery()
    source_url = page.get("final_url") or page.get("url") or ""
    html = page.get("html") or ""
    text = page.get("text") or ""

    canonical = extract_canonical(html, source_url)
    links = extract_links_from_html(html, source_url)
    if not links and text:
        # Fallback: текстовая выдержка не даёт href, только для
        # полноты сохраняем canonical.
        links = []

    # canonical отличается от requested URL — фиксируется как связь
    # исходного и конечного URL (не дублируется в internal_links:
    # canonical уже учитывается при определении final_url).
    result.canonical = canonical if canonical else None
    result.canonical_differs = bool(
        canonical and normalize_url(canonical)[0]
        != normalize_url(source_url)[0])

    for link in links[:max_links_per_page]:
        url = link["url"]
        if not same_domain(url, source_url):
            result.cross_domain_skipped.append({
                "url": url, "source_page": source_url,
                "reason": "cross_domain_without_trust",
            })
            continue
        normalized = normalize_url(url)[0]
        entry = inventory.get(normalized)
        # Не перезаписываем уже известный источник, но записываем
        # канал обнаружения.
        inventory.add(url, discovery_source="internal_link",
                      source_ref=source_url)
        if is_official_resource(url):
            result.official_resources.append({
                "url": url,
                "domain": urlsplit(url).netloc.lower(),
                "source_page": source_url,
                "discovery_method": "link_from_page",
            })
            result.internal_links.append({
                "url": url,
                "source_page": source_url,
                "discovery_source": "internal_link",
            })
        else:
            result.internal_links.append({
                "url": url,
                "source_page": source_url,
                "discovery_source": "internal_link",
            })
    return result
