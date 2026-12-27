"""URL Inventory — нормализация, дедупликация и провенанс URL.

Для каждого URL сохраняется:
- исходный URL;
- нормализованный URL;
- домен;
- путь;
- параметры запроса;
- источник обнаружения;
- дата обнаружения;
- идентификатор Sitemap или страницы-источника.

Правила:
- удалять только доказанные точные дубликаты;
- не объединять разные страницы только из-за похожих URL;
- не считать разные URL одной страницей без проверки редиректов и
  canonical;
- сохранять связь между исходным и конечным URL;
- не удалять параметры запроса, если они могут менять содержимое
  страницы.

Нормализация не опирается на шаблоны URL — URL из Sitemap, внутренних
ссылок и официальных ресурсов обрабатываются единым путём.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Параметры, которые безопасно опускать при нормализации: только
# явно отслеживаемые tracking-ключи. Параметры, потенциально
# влияющие на содержимое (етоты, фильтры, pg, language и т.п.),
# сохраняются.
_TRACKING_KEYS = {"utm_source", "utm_medium", "utm_campaign", "utm_term",
                  "utm_content", "fbclid", "gclid", "mc_eid", "mc_cid"}


def normalize_url(url: str) -> tuple:
    """Нормализовать URL. Возвращает (normalized, domain, path, query).

    - lower-case scheme/host;
    - опускаем фрагмент;
    - опускаем только доказанные tracking-параметры;
    - сохранённые параметры сортируются для стабильной дедупликации;
    - не объединяем разные страницы по похожим URL.
    """
    parts = urlsplit((url or "").strip())
    scheme = parts.scheme.lower()
    domain = parts.netloc.lower()
    path = parts.path or "/"
    if not path.startswith("/"):
        path = "/" + path

    kept = []
    for k, v in parse_qsl(parts.query, keep_blank_values=True):
        if k.lower() not in _TRACKING_KEYS:
            kept.append((k, v))
    kept.sort(key=lambda p: (p[0].lower(), p[1]))
    query = urlencode(kept, doseq=True)

    normalized = urlunsplit((scheme, domain, path, query, ""))
    return normalized, domain, path, query


def same_page(normalized_a: str, normalized_b: str) -> bool:
    """Точное совпадение нормализованных URL — доказанный дубликат."""
    return normalized_a == normalized_b


def url_fingerprint(normalized: str) -> str:
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


@dataclass
class UrlEntry:
    """Запись инвентаря URL с полным провенансом."""

    original_url: str
    normalized_url: str
    domain: str
    path: str
    query: str
    discovery_source: str  # sitemap | internal_link | official_resource
    discovered_at: str
    source_ref: str  # sitemap_url или страница-источник
    source_ids: list = field(default_factory=list)  # все каналы, по которым найдено

    @property
    def fingerprint(self) -> str:
        return url_fingerprint(self.normalized_url)


class UrlInventory:
    """Инвентарь URL: нормализация + дедупликация с провенансом."""

    def __init__(self):
        self.entries: dict = {}  # normalized_url -> UrlEntry
        self.duplicates: list = []

    def add(self, url: str, *, discovery_source: str, source_ref: str,
            source_id: str = "") -> UrlEntry:
        normalized, domain, path, query = normalize_url(url)
        key = normalized
        existing = self.entries.get(key)
        if existing is not None:
            # Доказанный дубликат: не объединяем разные страницы,
            # но сохраняем, через какие каналы найдена страница.
            if source_id and source_id not in existing.source_ids:
                existing.source_ids.append(source_id)
            if source_ref and source_ref not in existing.source_ids:
                existing.source_ids.append(source_ref)
            self.duplicates.append({
                "url": url,
                "normalized_url": normalized,
                "discovery_source": discovery_source,
                "source_ref": source_ref,
            })
            return existing

        entry = UrlEntry(
            original_url=url,
            normalized_url=normalized,
            domain=domain,
            path=path,
            query=query,
            discovery_source=discovery_source,
            discovered_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            source_ref=source_ref,
            source_ids=[source_ref] if source_ref else [],
        )
        if source_id and source_id not in entry.source_ids:
            entry.source_ids.append(source_id)
        self.entries[key] = entry
        return entry

    def add_batch(self, items: list) -> list:
        """Добавить список URL с провенансом.

        items: [{url, discovery_source, source_ref, source_id?}, ...]
        """
        return [self.add(
            item["url"],
            discovery_source=item.get("discovery_source", "unknown"),
            source_ref=item.get("source_ref", ""),
            source_id=item.get("source_id", ""),
        ) for item in items]

    def get(self, url: str):
        normalized = normalize_url(url)[0]
        return self.entries.get(normalized)

    def unique_urls(self) -> list:
        return [e.normalized_url for e in self.entries.values()]

    def by_domain(self) -> dict:
        out: dict = {}
        for e in self.entries.values():
            out.setdefault(e.domain, []).append(e.normalized_url)
        return out

    def stats(self) -> dict:
        return {
            "unique_urls": len(self.entries),
            "duplicates": len(self.duplicates),
            "domains": len(self.by_domain()),
            "by_source": {
                src: sum(1 for e in self.entries.values()
                         if e.discovery_source == src)
                for src in ("sitemap", "internal_link", "official_resource")
            },
        }
