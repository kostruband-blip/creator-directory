# FETCH-FALLBACK-REPORT — результаты получения страниц и ошибок

**Дата:** 2026-12-27
**Статус:** логирование попыток fetch выполнено; offline-проверка
пройдена; live-fetch BLOCKED_EXTERNAL_DEPENDENCY.

---

## 1. Контракт попытки fetch

**Файл:** `MegaCatalog-v2/discovery/fetch_attempts.py`

Каждая попытка фиксирует:

| Поле | Назначение |
|---|---|
| request_id | идентификатор исходного запроса |
| requested_url | запрашиваемый URL |
| final_url | конечный URL (после редиректов) |
| http_status | HTTP status (целевой URL) |
| method | метод HTTP (GET) |
| timestamp | время попытки |
| redirect_chain | цепочка редиректов |
| canonical_url | canonical URL |
| headers | заголовки ответа |
| error_type / error_message | тип и текст ошибки |
| fallback_attempted | attempted / не attempted |
| fallback_result | ok / error / not_attempted |
| fetched_text | полученный текст |
| content_hash | SHA-256 хеш полученного текста |

## 2. Правила интерпретации (§5 ТЗ)

- HTTP 403 **не означает**, что страница не существует;
- HTTP 404 **не означает**, что информация отсутствует на сайте;
- FALLBACK OK **не означает**, что получен правильный контент;
- содержимое FALLBACK не приписывается исходному URL без проверки
  фактического конечного адреса и содержания;
- общая страница, страница блокировки или нерелевантный материал не
  используются как доказательство;
- не обходятся авторизация, CAPTCHA и защитные механизмы.

## 3. Offline-проверка (Corpus V1 replay)

`run_discovery_offline.py` — attempt-log формируется для каждой
сохранённой страницы corpus V1:

| Карточка | страниц | attempt-log |
|---|---|---|
| abcmouse | 5 | OK |
| duolingo-abc | 3 | OK |
| minecraft | 7 | OK |
| little-passports | 4 | OK |
| pbs-kids-games | 2 | OK |
| qustodio | 8 | OK |

Для каждой страницы записан request_id, requested_url, final_url,
http_status, timestamp, content_hash. Content-hash посчитан от
нормализованного текста (схема v1).

## 4. Negative-тесты (§10 ТЗ)

`MegaCatalog-v2/tests/test_sitemap_discovery.py`:

| Сценарий | Результат |
|---|---|
| 403 на robots.txt → unavailable, default-paths проверяются | PASS |
| 404 на robots.txt → не fatal, обработка продолжается | PASS |
| повреждённый XML → error, не «пустой» sitemap | PASS |
| две страницы одинаковой длины, разное содержимое | PASS (разные URL) |

## 5. Live-fetch

**BLOCKED_EXTERNAL_DEPENDENCY** — внешний HTTP (readingeggs.co.uk и
другие официальные домены) недоступен из sandbox на уровне egress
(SSL_connect обрывается). Получено разрешение пользователя на
HTTP-запросы, но сетевой уровень sandbox не пропускает.

**Ограничение:** без live-fetch невозможен полный сквозной прогон на
реальных данных вне corpus. Недоступность обозначена явно —
не подменяется synthetic-fixtureами.

## 6. Выводы

- логирование попыток fetch реализовано и offline-проверено;
- 403/404/429/5xx и сетевые ошибки остаются различимыми;
- fallback-логика наследуется production `fetch_page` (разграничение
  target/proxy status) и не нарушает контракт;
- live-fetch — **BLOCKED_EXTERNAL_DEPENDENCY**.
