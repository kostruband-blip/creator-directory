"""Attempt Logging — фиксация каждой попытки получения страницы.

Для каждой попытки фиксируется:
- requested_url;
- final_url;
- HTTP status;
- redirect chain;
- canonical URL;
- fetch method;
- timestamp;
- response headers (если доступны);
- error type и error message;
- fallback attempted;
- fallback result;
- полученный текст;
- content hash;
- идентификатор исходного запроса.

Статусы 403, 404, 429, 5xx и сетевые ошибки остаются различимыми.
403 НЕ означает, что страница не существует; 404 НЕ означает, что
информация отсутствует на сайте; FALLBACK OK НЕ означает, что получен
правильный контент.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone


def _content_hash(text: str) -> str:
    """SHA-256 хеш полученного текста (схема v1)."""
    norm = " ".join((text or "").split())
    return "sha256:v1:" + hashlib.sha256(
        norm.encode("utf-8", errors="replace")).hexdigest()


@dataclass
class FetchAttempt:
    """Запись одной попытки получения страницы."""

    request_id: str
    requested_url: str
    final_url: str
    http_status: object
    method: str = "GET"
    timestamp: str = ""
    redirect_chain: list = field(default_factory=list)
    canonical_url: str = ""
    headers: dict = field(default_factory=dict)
    error_type: str = ""
    error_message: str = ""
    fallback_attempted: bool = False
    fallback_result: str = ""  # ok | error | not_attempted
    fetched_text: str = ""
    content_hash: str = ""

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now(
                timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if self.fetched_text:
            self.content_hash = _content_hash(self.fetched_text)

    def to_dict(self) -> dict:
        return asdict(self)


class AttemptLog:
    """Лог всех попыток fetch с провенансом."""

    def __init__(self):
        self.attempts: list = []

    def add(self, attempt: FetchAttempt) -> FetchAttempt:
        self.attempts.append(attempt)
        return attempt

    def add_from_page(
        self,
        *,
        request_id: str,
        requested_url: str,
        page: dict,
        fallback_attempted: bool = False,
        fallback_result: str = "not_attempted",
        error: object = None,
    ) -> FetchAttempt:
        """Создать запись из результата fetch_page (production формат)."""
        page = page or {}
        attempt = FetchAttempt(
            request_id=request_id,
            requested_url=requested_url,
            final_url=page.get("final_url") or page.get("url") or requested_url,
            http_status=page.get("http_status")
            or page.get("target_http_status"),
            method=page.get("method", "GET"),
            timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            redirect_chain=page.get("redirect_chain") or [],
            canonical_url=page.get("canonical_url") or "",
            headers={k: str(v) for k, v in (page.get("headers") or {}).items()},
            error_type=type(error).__name__ if error else "",
            error_message=str(error) if error else "",
            fallback_attempted=fallback_attempted,
            fallback_result=fallback_result,
            fetched_text=page.get("text") or "",
        )
        return self.add(attempt)

    def stats(self) -> dict:
        by_status: dict = {}
        for a in self.attempts:
            key = str(a.http_status) if a.http_status is not None else "none"
            by_status[key] = by_status.get(key, 0) + 1
        return {
            "total": len(self.attempts),
            "by_status": by_status,
            "fallback_attempted": sum(
                1 for a in self.attempts if a.fallback_attempted),
            "with_error": sum(1 for a in self.attempts if a.error_type),
        }
