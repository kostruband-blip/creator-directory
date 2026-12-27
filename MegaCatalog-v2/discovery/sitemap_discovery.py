"""A. Sitemap Discovery — обнаружение URL через robots.txt и Sitemap.

Канал A обнаружения URL:
1. Получение robots.txt официального домена.
2. Извлечение всех директив ``Sitemap:``.
3. Если директивы отсутствуют — проверка стандартных адресов Sitemap.
4. Поддержка обычных XML Sitemap, Sitemap Index, вложенных Sitemap,
    нескольких Sitemap для одного домена, сжатых Sitemap (gzip).
5. Извлечение URL из XML, сохранение исходного файла Sitemap.
6. Обработка ошибок XML, недоступных вложенных файлов и циклических
    ссылок.
7. Недоступность одного Sitemap НЕ доказывает отсутствие остальных.

Модуль не выполняет HTTP-запросы напрямую: чтение передаётся через
injectable fetcher (callable), что позволяет offline-прогону и мок-тестам
использовать сохранённые сырые данные без внешних запросов.

Наличие URL в Sitemap само по себе не является Evidence — URL
подлежит дальнейшей проверке (fetch → content validation → classification).
"""

from __future__ import annotations

import gzip
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

# Потенциальные стандартные адреса Sitemap, проверяемые при отсутствии
# директив Sitemap в robots.txt.
DEFAULT_SITEMAP_PATHS = (
    "/sitemap.xml",
    "/sitemap_index.xml",
    "/sitemap-index.xml",
    "/sitemaps.xml",
    "/sitemap_lastmod.xml",
)

# XML-Namespace Sitemap.
_SM_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
_SM_NS_RE = re.compile(
    r"^\s*<\?xml[^>]*\?>\s*<urlset[^>]*xmlns\s*=\s*[\"']"
    r"http://www\.sitemaps\.org/schemas/sitemap/0\.9",
    re.I,
)


@dataclass
class SitemapFile:
    """Один обработанный Sitemap-файл."""

    url: str
    kind: str  # "sitemap" | "sitemap_index"
    status: str  # "ok" | "error"
    error: Optional[str] = None
    url_count: int = 0
    child_count: int = 0
    child_errors: list = field(default_factory=list)
    saved_path: Optional[str] = None  # сохранённый исходный файл Sitemap


@dataclass
class SitemapDiscovery:
    """Результат канала A: Sitemap Discovery."""

    robots_url: str
    robots_status: str  # "ok" | "unavailable"
    robots_error: Optional[str] = None
    sitemap_directives: list = field(default_factory=list)
    checked_default_paths: list = field(default_factory=list)
    files: list = field(default_factory=list)  # SitemapFile
    urls: list = field(default_factory=list)  # URL с источником discovery
    errors: list = field(default_factory=list)

    @property
    def found_sitemaps(self) -> int:
        return len([f for f in self.files if f.kind == "sitemap"])

    @property
    def index_sitemaps(self) -> int:
        return len([f for f in self.files if f.kind == "sitemap_index"])

    @property
    def url_count(self) -> int:
        return len(self.urls)


def normalize_sitemap_url(value: str, base: Optional[str] = None) -> Optional[str]:
    """Привести Sitemap-адрес к абсолютному HTTP(S) URL без фрагмента."""
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    if base:
        value = urljoin(base, value)
    parts = urlsplit(value)
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return None
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path or "/",
         parts.query, "")
    )


def parse_robots_sitemaps(robots_text: str) -> list:
    """Извлечь все директивы ``Sitemap:`` из robots.txt."""
    out: list = []
    for line in (robots_text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("sitemap:"):
            value = line.split(":", 1)[1].strip()
            if value:
                out.append(value)
    return out


def extract_sitemap_urls(xml_text: str) -> tuple:
    """Разобрать XML Sitemap или Sitemap Index.

    Возвращает (kind, urls, child_urls, error):
    - kind: "sitemap" | "sitemap_index"
    - urls: список <loc> (для обычного Sitemap)
    - child_urls: список <loc> (для Index — вложенные Sitemap)
    - error: описание ошибки, если XML повреждён

    Валидность XML проверяется через xml.etree: повреждённый XML
    фиксируется как error, а не как "пустой" Sitemap.
    """
    if not xml_text or not xml_text.strip():
        return "sitemap", [], [], "empty_sitemap_body"

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        # Повреждённый XML: не пытаемся regex-извлечь — это не
        # доказательство содержания, а ошибка разбора.
        return "sitemap", [], [], "xml_parse_error:%s" % exc

    def _local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower()

    root_name = _local(root.tag)
    if root_name == "sitemapindex":
        child_urls = [
            (el.text or "").strip()
            for el in root.iter() if _local(el.tag) == "loc"
        ]
        return "sitemap_index", [], child_urls, None

    urls = [
        (el.text or "").strip()
        for el in root.iter() if _local(el.tag) == "loc"
    ]
    return "sitemap", urls, [], None


def decompress_sitemap(data: bytes, content_encoding: Optional[str] = None,
                       url: str = "") -> tuple:
    """Распаковать сжатый Sitemap (gzip), если он используется.

    Возвращает (text, error). При отсутствии gzip — исходные bytes.
    """
    enc = (content_encoding or "").lower()
    is_gz = enc == "gzip" or url.lower().endswith(".gz")
    # raw_body может приходить как bytes (production) или str
    # (production fetch_page не сохраняет raw bytes — только text).
    if isinstance(data, str):
        return data, None
    if not is_gz:
        try:
            return data.decode("utf-8", errors="replace"), None
        except Exception as exc:  # pragma: no cover - decode не падает на replace
            return "", "decode_error:%s" % exc
    try:
        raw = gzip.decompress(data)
        return raw.decode("utf-8", errors="replace"), None
    except Exception as exc:
        return "", "gzip_error:%s" % exc


def discover_sitemaps(
    homepage_url: str,
    fetch: Callable[[str], dict],
    save_dir: Optional[str] = None,
    max_sitemaps: int = 20,
) -> SitemapDiscovery:
    """Полный цикл Sitemap Discovery для одного домена.

    fetch(url) -> dict: производится вне модуля (production fetch_page
    или offline-mок). Ожидаемый контракт результата — как в
    research/automatic_pipeline.fetch_page:
    {url, final_url, content_type, http_status, text, html,
     target_http_status, proxy_http_status, ...}

    Сохранение исходных файлов Sitemap: если задан save_dir, тело
    Sitemap записывается в файл sitemap-<n>-<host>-<path>.xml.
    """
    host = urlsplit(homepage_url).netloc.lower()
    scheme = urlsplit(homepage_url).scheme.lower() or "https"
    robots_url = "%s://%s/robots.txt" % (scheme, host)

    result = SitemapDiscovery(robots_url=robots_url, robots_status="unavailable")

    robots_text, robots_err = _fetch_text(fetch, robots_url)
    if robots_text is not None:
        result.robots_status = "ok"
        result.sitemap_directives = parse_robots_sitemaps(robots_text)
    else:
        result.robots_error = robots_err or "robots_unavailable"

    # Список Sitemap для обработки: директивы robots.txt приоритетны,
    # затем стандартные адреса, если директив нет.
    sitemap_urls: list = []
    for directive in result.sitemap_directives:
        norm = normalize_sitemap_url(directive, base=homepage_url)
        if norm and norm not in sitemap_urls:
            sitemap_urls.append(norm)
    if not sitemap_urls:
        for path in DEFAULT_SITEMAP_PATHS:
            candidate = "%s://%s%s" % (scheme, host, path)
            result.checked_default_paths.append(candidate)
            sitemap_urls.append(candidate)

    processed: set = set()  # для защиты от циклов
    queue: list = list(sitemap_urls)
    index_file_count = 0

    while queue and len(processed) < max_sitemaps:
        sm_url = queue.pop(0)
        key = normalize_sitemap_url(sm_url)
        if not key or key in processed:
            continue  # цикл: уже обработан или дубликат
        processed.add(key)

        page = _fetch_raw(fetch, sm_url)
        if page is None:
            result.files.append(SitemapFile(
                url=sm_url, kind="sitemap", status="error",
                error="fetch_failed",
            ))
            result.errors.append({"sitemap_url": sm_url, "error": "fetch_failed"})
            continue  # недоступность одного Sitemap не прекращает остальных

        body, body_err = decompress_sitemap(
            page.get("raw_body", page.get("text", "")),
            page.get("content_encoding"), sm_url)
        if body_err:
            result.files.append(SitemapFile(
                url=sm_url, kind="sitemap", status="error", error=body_err,
            ))
            result.errors.append({"sitemap_url": sm_url, "error": body_err})
            continue

        saved_path = None
        if save_dir and body:
            try:
                import os
                os.makedirs(save_dir, exist_ok=True)
                slug = host.replace(".", "-")
                path_part = key.split(host, 1)[1].rstrip("/") or "/"
                safe = re.sub(r"[^a-zA-Z0-9._-]+", "-", path_part)[:80]
                saved_path = os.path.join(
                    save_dir, "sitemap-%d-%s%s.xml" % (len(processed), slug, safe))
                with open(saved_path, "w", encoding="utf-8") as f:
                    f.write(body)
            except OSError as exc:
                saved_path = None
                result.errors.append({"sitemap_url": sm_url,
                                      "error": "save_failed:%s" % exc})

        kind, urls, child_urls, xml_err = extract_sitemap_urls(body)
        if xml_err:
            result.files.append(SitemapFile(
                url=sm_url, kind=kind, status="error", error=xml_err,
                saved_path=saved_path,
            ))
            result.errors.append({"sitemap_url": sm_url, "error": xml_err})
            continue

        if kind == "sitemap_index":
            index_file_count += 1
            result.files.append(SitemapFile(
                url=sm_url, kind="sitemap_index", status="ok",
                child_count=len(child_urls), saved_path=saved_path,
            ))
            for child in child_urls:
                norm_child = normalize_sitemap_url(child, base=sm_url)
                if norm_child and norm_child not in processed:
                    queue.append(norm_child)
            continue

        # Обычный Sitemap: URL записываются с источником discovery.
        result.files.append(SitemapFile(
            url=sm_url, kind="sitemap", status="ok",
            url_count=len(urls), saved_path=saved_path,
        ))
        for u in urls:
            norm = normalize_sitemap_url(u, base=sm_url)
            if norm:
                result.urls.append({
                    "url": norm,
                    "original_url": u,
                    "discovery_source": "sitemap",
                    "sitemap_url": sm_url,
                })

    return result


def _fetch_text(fetch: Callable[[str], dict], url: str) -> tuple:
    """Получить robots.txt как текст. Возвращает (text, error).

    403/404/429/5xx на robots.txt не дают читаемого файла: такой ответ
    фиксируется как unavailable, но не прекращает проверку стандартных
    адресов Sitemap.
    """
    try:
        page = fetch(url)
    except Exception as exc:
        return None, "fetch_error:%s" % exc
    if page is None:
        return None, "fetch_failed"
    status = page.get("http_status")
    if status is None:
        status = page.get("target_http_status")
    if isinstance(status, int) and status >= 400:
        return None, "robots_http_%d" % status
    text = page.get("text") or page.get("raw_body") or ""
    if not str(text).strip():
        return None, "robots_empty"
    return str(text), None


def _fetch_raw(fetch: Callable[[str], dict], url: str) -> Optional[dict]:
    """Получить Sitemap со всеми данными (с raw_body, если есть)."""
    try:
        page = fetch(url)
    except Exception:
        return None
    if page is None:
        return None
    if page.get("raw_body") is None:
        # production fetch_page не возвращает raw_body — используем text.
        page = dict(page)
        page["raw_body"] = page.get("text", "")
    return page
