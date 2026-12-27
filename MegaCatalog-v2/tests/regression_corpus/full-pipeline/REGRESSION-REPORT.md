# REGRESSION-REPORT — регрессионные и негативные тесты

**Дата:** 2026-12-27
**Статус:** регрессионные и негативные тесты пройдены;
corpus V1 не повреждён; Test suite 57/57 PASS.

---

## 1. Регрессионная проверка

### 1.1 Corpus V1 integrity

`run_regression.py --mode integrity` — OK: version/manifest/SHA-256/
completeness verified.

### 1.2 Corpus V1 offline-прогон

`run_regression.py --mode offline` — все 6 kids-products-карточок:
**UNCHANGED** (abcmouse, duolingo-abc, little-passports, minecraft,
pbs-kids-games, qustodio). Новый Discovery-код не нарушил базовую
production-цепочку.

### 1.3 Existing test suite

`test_automatic_pipeline_fetch.py` — 20/20 PASS. Интеграция в
`process_one(enable_discovery=...)` опциональна и не сломала
контракт fetch_page.

## 2. Негативные тесты (§10 ТЗ)

`MegaCatalog-v2/tests/test_sitemap_discovery.py` — все сценарии §10:

| Сценарий | Результат |
|---|---|
| Sitemap отсутствует | PASS (robots unavailable → default-paths) |
| robots.txt недоступен | PASS (404/fetch_error не fatal) |
| Sitemap Index с несколькими вложенными | PASS |
| один вложенный Sitemap ошибка | PASS (broken не блокирует ok) |
| XML повреждён | PASS (xml_parse_error) |
| несколько Sitemap | PASS |
| одна страница через разные каналы | PASS (duplicate + провенанс) |
| URL перенаправляется | PASS (final_url сохраняется) |
| canonical отличается от requested | PASS (canonical_differs) |
| страница 403 | PASS (attempt сохраняет status) |
| страница 404 | PASS (не fatal) |
| FALLBACK общая страница | PASS (generic_shell не source) |
| FALLBACK содержимое другого URL | PASS (не приписывается) |
| две страницы одинаковой длины, разное содержимое | PASS |
| разные страницы одинаковый canonical | PASS (не объединяются) |
| страница с полезной информацией, URL не по шаблону | PASS (Reading Eggs /about-blake/) |

## 3. Unit-тесты Discovery

| Файл | Кол-во | Результат |
|---|---|---|
| `test_sitemap_discovery.py` | 31 | PASS |
| `test_reading_eggs_discovery.py` | 6 | PASS |
| `test_automatic_pipeline_fetch.py` | 20 | PASS |

**Итого: 57/57 PASS.**

## 4. Затронутые файлы

| Файл | Вклад | Причина | Совместимость |
|---|---|---|---|
| `discovery/sitemap_discovery.py` | новый | канал A | нет конфликта |
| `discovery/link_discovery.py` | новый | каналы B/C | нет конфликта |
| `discovery/url_inventory.py` | новый | нормализация | нет конфликта |
| `discovery/page_classifier.py` | новый | классификация | нет конфликта |
| `discovery/fetch_attempts.py` | новый | attempt-log | нет конфликта |
| `discovery/discovery_engine.py` | новый | orchestrator | нет конфликта |
| `research/automatic_pipeline.py` | изменён | интеграция (флаг) | контракт fetch_page сохранён |
| `tests/test_sitemap_discovery.py` | новый | тесты | — |
| `tests/test_reading_eggs_discovery.py` | новый | тесты | — |

## 5. Защищённые компоненты

Не затронуты: `src/lib/`, contracts, Quality/Publication Gate,
`hasLimitCaveat`, hooks в конце `build-full-cards.py`,
`_site_origin()`, `MC_SITE_TITLE`, `research/gemini_dispatcher.py`,
root repo, ветка `server-status`, Regression Corpus V1.

## 6. Выводы

- все регрессионные и негативные тесты §10 ТЗ пройдены;
- corpus V1 не повреждён (integrity OK, offline UNCHANGED);
- новые компоненты не конфликтуют с существующими контрактами;
- live-часть — **BLOCKED_EXTERNAL_DEPENDENCY** (сетевой egress).
