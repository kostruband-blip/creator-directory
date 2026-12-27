# SITEMAP-DISCOVERY-AUDIT — архитектура и результаты обнаружения

**Дата:** 2026-12-27
**Статус:** реализован в production-цепочке; offline-проверка пройдена;
live-тест Reading Eggs BLOCKED_EXTERNAL_DEPENDENCY (сетевой egress sandbox).

---

## 1. Архитектура

Discovery расширен с трёх независимых каналов, все входят в
production-цепочку (не параллельный конвейер):

```
Discovery → URL Inventory → Fetch → Content Validation →
Page Classification → Source Registry → Evidence Extraction →
Claim Verification → Quality Gate
```

### 1.1 Канал A: Sitemap Discovery
**Файл:** `MegaCatalog-v2/discovery/sitemap_discovery.py`

1. Получение `robots.txt` официального домена.
2. Извлечение всех директив `Sitemap:`.
3. Если директивы отсутствуют — проверка стандартных адресов
   (`/sitemap.xml`, `/sitemap_index.xml`, `/sitemap-index.xml`,
   `/sitemaps.xml`, `/sitemap_lastmod.xml`).
4. Поддержка: обычные XML Sitemap, Sitemap Index, вложенные Sitemap,
   несколько Sitemap для одного домена, сжатые Sitemap (gzip).
5. Извлечение URL из XML через `xml.etree` (валидация well-formedness);
   исходный файл Sitemap сохраняется при наличии save_dir.
6. Обработка ошибок XML, недоступных вложенных файлов и циклических
   ссылок.
7. Недоступность одного Sitemap не прекращает обработку остальных.

### 1.2 Канал B: Internal Link Discovery
**Файл:** `MegaCatalog-v2/discovery/link_discovery.py`

1. Извлечение href-ссылок из успешно полученных официальных страниц.
2. Обнаружение вложенных разделов, отсутствующих в Sitemap.
3. Сохранение страницы-источника (source_page) для каждой ссылки.
4. Относительные URL, редиректы (final_url), canonical.
5. Сторонние домены пропускаются без явного правила доверия
   (cross_domain_skipped фиксируется).

### 1.3 Канал C: Official Resource Discovery
**Файл:** `MegaCatalog-v2/discovery/link_discovery.py`

Обнаружение ссылок на документы, базы знаний, FAQ и поддержку по
URL-признакам (`/docs`, `/help`, `/kb`, `/support`, `/faq`, `*.pdf` и
т.п.). Сохраняется домен, исходная страница, URL и способ обнаружения
(`link_from_page`).

### 1.4 URL Inventory
**Файл:** `MegaCatalog-v2/discovery/url_inventory.py`

- исходный URL, нормализованный URL, домен, путь, параметры запроса;
- источник обнаружения (sitemap / internal_link / official_resource);
- дата обнаружения;
- идентификатор Sitemap или страницы-источника (source_ref, source_ids).

Правила: удалаются только доказанные точные дубликаты (по
нормализованному URL); разные страницы не объединяются по
похожим URL; параметры запроса сохраняются, если могут менять
содержимое; tracking-параметры (utm_*, fbclid, gclid) опускаются.

### 1.5 Page Classification
**Файл:** `MegaCatalog-v2/discovery/page_classifier.py`

15 категорий по фактическому содержимому (company, product,
capability, pricing, limits, audience, methodology, research, faq,
support, terms, refund, accessibility, alternative, other).
Категория определяется содержимым; URL/title — weak signal.
Одна страница может иметь несколько категорий.

### 1.6 Fetch Attempt Logging
**Файл:** `MegaCatalog-v2/discovery/fetch_attempts.py`

Каждая попытка fetch фиксирует: requested_url, final_url, HTTP status,
redirect chain, canonical, fetch method, timestamp, headers, error type/
message, fallback attempted/result, fetched text, content hash,
request_id. 403/404/429/5xx и сетевые ошибки остаются различимыми.

### 1.7 Orchestrator
**Файл:** `MegaCatalog-v2/discovery/discovery_engine.py`

Сквозной прогон: Sitemap → URL Inventory → Fetch → Content Validation →
Page Classification → Source Registry.

### 1.8 Интеграция в production-цепочку
**Файл:** `MegaCatalog-v2/research/automatic_pipeline.py`

`process_one(enable_discovery=False)`: при флаге `--discovery` запускает
DiscoveryEngine после базового fetch; discovered URL добавляются в
тот же fetch → classify_page → raw_sources контур. Наличие URL в
Sitemap само по себе не является Evidence.

## 2. Результаты обнаружения

### 2.1 Unit-тесты (offline)

`MegaCatalog-v2/tests/test_sitemap_discovery.py` — 31 тест:

| Сценарий | Результат |
|---|---|
| robots.txt директивы | PASS |
| default-paths при отсутствии директив | PASS (5 адресов) |
| обычный Sitemap | PASS |
| Sitemap Index + вложенные | PASS |
| повреждённый вложенный Sitemap | PASS (не прекращает других) |
| повреждённый XML | PASS (error, не пустой) |
| цикл в Index | PASS |
| gzip Sitemap | PASS |
| несколько Sitemap одного домена | PASS |
| robots.txt unavailable → default-paths | PASS |
| нормализация/дедупликация | PASS |
| cross-domain skip | PASS |
| официальные ресурсы | PASS |
| классификация 15 категорий | PASS |
| негативные (403, 404, пустые) | PASS |

**Итог:** 31/31 PASS.

### 2.2 Reading Eggs (§8 ТЗ)

**Live-тест:** **BLOCKED_EXTERNAL_DEPENDENCY** — из sandbox соединение
с `readingeggs.co.uk` обрывается на SSL_connect (egress ограничен
github.com, registry.npmjs.org, pypi.org, files.pythonhosted.org).
Получено разрешение пользователя на HTTP-запросы, но сетевой уровень
sandbox не пропускает внешнее соединение.

**Offline алгоритмический тест:**
`MegaCatalog-v2/tests/test_reading_eggs_discovery.py` — 6 тестов, все
PASS:

- все 10 целевых URL из ТЗ обнаружены через Sitemap;
- discovery не зависит от `/about-us/`;
- страница без `/about-us/` — `/about-blake/` всё равно обнаружена;
- internal link discovery находит `/about-blake/`;
- сравнение Sitemap vs Internal-Link discovery (Sitemap объёмнее,
  internal links фильтруют сторонние домены);
- классификация страниц Reading Eggs (company/pricing/faq/research/refund).

**Вывод:** алгоритм Discovery корректно обнаруживает реальные страницы
(в том числе `/about-blake/`) без зависимости от заранее заданных
шаблонов URL. Live-подтверждение на реальных данных
BLOCKED_EXTERNAL_DEPENDENCY.

### 2.3 Corpus V1 offline-replay

`run_discovery_offline.py` — для 6 kids-products-карточек:

- channels A/B/C: **BLOCKED_MISSING_RAW_DATA** — в corpus сохранён
  только text страниц, без robots.txt/sitemap.xml/HTML;
- реальная offline-проверка: классификация сохранённых страниц
  (29 страниц) и attempt-log — выполнена и прошла.

## 3. Затронутые файлы

| Файл | Вклад |
|---|---|
| `MegaCatalog-v2/discovery/sitemap_discovery.py` | нов. — канал A |
| `MegaCatalog-v2/discovery/link_discovery.py` | нов. — каналы B/C |
| `MegaCatalog-v2/discovery/url_inventory.py` | нов. — нормализация/дедупликация |
| `MegaCatalog-v2/discovery/page_classifier.py` | нов. — классификация |
| `MegaCatalog-v2/discovery/fetch_attempts.py` | нов. — attempt logging |
| `MegaCatalog-v2/discovery/discovery_engine.py` | нов. — orchestrator |
| `MegaCatalog-v2/research/automatic_pipeline.py` | изменён — интеграция (флаг) |
| `MegaCatalog-v2/tests/test_sitemap_discovery.py` | нов. — тесты |
| `MegaCatalog-v2/tests/test_reading_eggs_discovery.py` | нов. — тесты |

## 4. Совместимость с контрактами

- **Source:** raw_sources идентичны контракту
  `research.research_engine.build_dossier` (url/type/publisher/context/
  snippets); discovery-URL добавляются только после прохождения
  fetch + classify_page.
- **Evidence:** content_hash/source_version_id наследуются от
  `build_source_record` логики; наличие URL в Sitemap не является
  Evidence.
- **Claim:** claim→evidence связь не затрагивается (discovery не
  создаёт claims).
- **Quality/Publication Gate:** не затронуты.
- **Regression Corpus V1:** integrity OK, offline-прогон
  UNCHANGED для всех 6 карточек.

## 5. Невыполненные/заблокированные участки

| Этап | Статус | Причина |
|---|---|---|
| Live Reading Eggs Discovery | **BLOCKED_EXTERNAL_DEPENDENCY** | egress sandbox не пропускает readingeggs.co.uk |
| Каналы A/B/C на corpus V1 offline | **BLOCKED_MISSING_RAW_DATA** | corpus содержит только text страниц |
| Stage 7 (kids-6 re-research) | **FORBIDDEN** | по условиям ТЗ |
