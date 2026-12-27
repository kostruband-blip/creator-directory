# SOURCE-PROVENANCE-REPORT — происхождение источников

**Дата:** 2026-12-27
**Статус:** Source Registry с полным провенансом; сквозная связь
URL → fetch attempt → content hash → source; live — BLOCKED.

---

## 1. Модель провенанса

Source Registry (`MegaCatalog-v2/discovery/discovery_engine.py`)
сохраняет для каждого источника:

| Поле | Назначение |
|---|---|
| source_id | идентификатор источника (src-NNNN) |
| url | найденный URL |
| final_url | конечный URL после редиректов |
| domain / path | домен и путь |
| discovery_source | канал обнаружения (sitemap / internal_link) |
| discovery_ref | Sitemap-адрес или страница-источник |
| category | категория страницы (company/pricing/...) |
| content_hash | SHA-256 хеш полученного текста (v1) |
| source_version_id | версия содержимого (URL + hash) |
| text_length | длина полученного текста |
| fetch_attempt_id | ссылка на attempt-log |
| usable | пригодность для evidence (по classify_page) |

## 2. Сквозная связь

```
URL (inventory) → fetch attempt (attempt log) → page
    → content validation (classify_page) → page classification
    → Source Registry (provenance) → Evidence
```

Каждое утверждение (claim) должно иметь проверяемую связь с фактическим
источником и конкретным полученным содержимым. Наличие URL в Sitemap
само по себе **не является Evidence** — URL становится source только
после fetch + content validation.

## 3. Провенанс по каналам обнаружения

| Канал | Провенанс |
|---|---|
| Sitemap Discovery | URL + sitemap_url (Sitemap, из которого найден URL) |
| Internal Link Discovery | URL + source_page (страница, на которой найдена ссылка) |
| Official Resource Discovery | URL + source_page + discovery_method |

## 4. Кompatibility с контрактами

- Source наследует контракт `research.research_engine.build_source_record`
  (content_hash / source_version_id);
- Evidence-связь не нарушена: discovery не создаёт claim без
  проверки содержимого;
- Quality/Publication Gate не затронуты.

## 5. Offline-проверка

- Corpus V1: attempt-log + content_hash + классификация для 29
  сохранённых страниц — провенанс восстановлен;
- Reading Eggs fixture: 11 URL с sitemap_url, internal-link URL с
  source_page — провенанс восстановлен;
- unit-тесты: провенанс source_ids (все каналы обнаружения) — PASS.

## 6. Live-провенанс

**BLOCKED_EXTERNAL_DEPENDENCY** — внешние домены недоступны из
sandbox (egress). Live-провенанс на readingeggs.co.uk не сформирован —
вместо подмены synthetic-fixtureами указан BLOCKED.

## 7. Выводы

- провенанс сохраняется на всех этапах: URL → fetch → content →
  source;
- каждый source имеет проверяемую связь с полученным содержимым
  (content_hash) и способ обнаружения;
- наличие URL в Sitemap не рассматривается как Evidence;
- live-провенанс — **BLOCKED_EXTERNAL_DEPENDENCY**.
