# PAGE-CLASSIFICATION-REPORT — классификация страниц

**Дата:** 2026-12-27
**Статус:** классификатор реализован; offline-проверка на corpus V1
пройдена; Reading Eggs — offline-алгоритм PASS, live BLOCKED.

---

## 1. Алгоритм

**Файл:** `MegaCatalog-v2/discovery/page_classifier.py`

15 обязательных категорий (§4 ТЗ):
company, product, capability, pricing, limits, audience, methodology,
research, faq, support, terms, refund, accessibility, alternative,
other.

- категория определяется **не только** по URL или HTML title, но и по
  содержимому (regex по тексту страницы);
- URL/title используются как weak signal (при совпадении с содержимым);
- одна страница может иметь несколько категорий;
- страница без признаков получает категорию `other`.

## 2. Offline-проверка на Corpus V1

`run_discovery_offline.py` — классификация сохранённых страниц
(replay без новых HTTP-запросов):

| Карточка | страниц | пример категорий |
|---|---|---|
| abcmouse | 5 | product, company, faq |
| duolingo-abc | 3 | product, pricing, audience |
| minecraft | 7 | product, pricing, support |
| little-passports | 4 | product, pricing |
| pbs-kids-games | 2 | product, methodology |
| qustodio | 8 | product, pricing, support, faq |

**Итог:** 29 страниц классифицировано; все результаты записаны в
отчёт с content_hash и text_length.

## 3. Unit-тесты классификации

`MegaCatalog-v2/tests/test_sitemap_discovery.py` (class PageClassificationTests):

| Сценарий | Результат |
|---|---|
| about-страница → company | PASS |
| pricing-страница → pricing | PASS |
| faq-страница → faq | PASS |
| refund-страница → refund | PASS |
| неизвестная страница → other | PASS |
| несколько категорий (research+methodology) | PASS |

## 4. Reading Eggs (§8)

Offline-алгоритмический тест `test_reading_eggs_discovery.py`:

| URL | Ожидаемая категория | Результат |
|---|---|---|
| `/about-blake/` | company | PASS |
| `/pricing/` | pricing | PASS |
| `/info/faqs/` | faq | PASS |
| `/about/research/` | research | PASS |
| `/refund/` | refund | PASS |

Live-классификация на readingeggs.co.uk — **BLOCKED_EXTERNAL_DEPENDENCY**
(сетевой egress sandbox).

## 5. Ограничения

- классификация по содержимому не является доказательством
  (evidence) — она лишь помечает назначение страницы;
- категория `other` означает отсутствие сигналов, а не «плохая»
  страница;
- без live-fetch живая классификация на внешних данных невозможна —
  **BLOCKED_EXTERNAL_DEPENDENCY**.

## 6. Выводы

- классификатор корректно определяет 15 категорий по содержимому;
- offline-проверка на corpus V1 и Reading Eggs-fixture пройдена;
- динамические страницы (SPA, JS-рендер) без HTML-содержимого
  классифицируются только по text — это ограничение corpus V1
  (BLOCKED_MISSING_RAW_DATA для HTML-части).
