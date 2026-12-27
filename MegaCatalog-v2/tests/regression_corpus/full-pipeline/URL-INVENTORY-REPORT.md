# URL-INVENTORY-REPORT — полный инвентарь URL

**Дата:** 2026-12-27
**Статус:** инвентарь сформирован по трём каналам обнаружения
(Sitemap, Internal Link, Official Resource) с нормализацией и
дедупликацией.

---

## 1. Методы

Инвентарь строится в `MegaCatalog-v2/discovery/url_inventory.py`:

- нормализация: lower-case scheme/host, опускание фрагмента,
  опускание только доказанных tracking-параметров
  (utm_*, fbclid, gclid, mc_eid, mc_cid);
- параметры, потенциально влияющие на содержимое (фильтры, язык,
  пагинацией), сохраняются;
- дедупликация: точное совпадение нормализованных URL;
- разные страницы не объединяются по похожим URL;
- провенанс: источник обнаружения, страница-источник/Sitemap,
  все каналы, по которым URL найден (source_ids).

## 2. Inventory структура

Каждая запись инвентаря содержит:

| Поле | Назначение |
|---|---|
| original_url | исходный URL |
| normalized_url | нормализованный URL |
| domain | домен |
| path | путь |
| query | параметры запроса |
| discovery_source | sitemap / internal_link / official_resource |
| discovered_at | дата обнаружения |
| source_ref | Sitemap-адрес или страница-источник |
| source_ids | все каналы обнаружения |
| fingerprint | SHA-256 хеш нормализованного URL |

## 3. Результаты offline-прогона на Corpus V1

`run_discovery_offline.py` (replay saved raw, без новых HTTP-запросов):

| Карточка | unique URLs | duplicates | classified | каналы A/B/C |
|---|---|---|---|---|
| abcmouse | 0 | 0 | 5 | BLOCKED_MISSING_RAW_DATA |
| duolingo-abc | 0 | 0 | 3 | BLOCKED_MISSING_RAW_DATA |
| minecraft | 0 | 0 | 7 | BLOCKED_MISSING_RAW_DATA |
| little-passports | 0 | 0 | 4 | BLOCKED_MISSING_RAW_DATA |
| pbs-kids-games | 0 | 0 | 2 | BLOCKED_MISSING_RAW_DATA |
| qustodio | 0 | 0 | 8 | BLOCKED_MISSING_RAW_DATA |

**Причина BLOCKED_MISSING_RAW_DATA:** corpus V1 содержит только text
страниц — robots.txt, sitemap.xml и HTML не сохранены, поэтому каналы
обнаружения (A/B/C) не могут сформировать инвентарь offline. По ТЗ §9
нельзя подменять сохранённые данные искусственными успешными
результатами — явно указано `BLOCKED_MISSING_RAW_DATA`.

## 4. Offline-инвентарь на synthetic-harness (алгоритмическая проверка)

Для подтверждения работы инвентаря использован offline-harness
(test-fixture), проверяющий нормализацию/дедупликацию/провенанс —
это unit-тест алгоритма, не production-результат:

| Проверка | Результат |
|---|---|
| tracking-параметры удалены, content-параметры сохранены | PASS |
| точные дубликаты удалены (utm_source=1 vs пустой) | PASS |
| похожие URL не объединяются (`/about` vs `/about-blake`) | PASS |
| параметры запроса сохраняют страницы разными | PASS |
| провенанс: все каналы обнаружения записаны | PASS |

## 5. Inventory для Reading Eggs (§8, offline fixture)

Из sitemap-fixture Reading Eggs получен инвентарь 11 URL
(10 целевых + `/about-us/`):

- `/about-blake/` — company (discovery_source: sitemap)
- `/about-3p-learning/` — company
- `/about/products/` — product
- `/pricing/` — pricing
- `/info/faqs/` — faq
- `/about/research/` — research
- `/about/lesson-overview/` — methodology
- `/schools/pricing/` — pricing
- `/schools/fastphonics/scope-sequence/` — methodology
- `/refund/` — refund
- `/about-us/` — company

Internal Link Discovery дополнил инвентарь `/about-blake/`, `/pricing/`,
`/about-3p-learning/` (страницы, не входящие в стандартные шаблоны
URL). Сторонний домен `https://other.com/x` пропущен
(cross_domain_skipped).

## 6. Выводы

- инвентарь корректно обрабатывает три канала обнаружения;
- дедупликация удаляет только доказанные точные дубликаты;
- провенанс сохраняет связь URL с Sitemap/страницей-источником;
- реальный инвентарь на live-данных Reading Eggs —
  **BLOCKED_EXTERNAL_DEPENDENCY** (сетевой egress sandbox);
- инвентарь на corpus V1 — **BLOCKED_MISSING_RAW_DATA** (в corpus нет
  robots.txt/sitemap/HTML); алгоритмическая проверка пройдена.
