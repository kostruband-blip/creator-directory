# END-TO-END-REPORT — сквозной прогон Discovery на реальных данных

**Дата:** 2026-12-27
**Статус:** сквозной прогон выполнен offline на реальных данных Corpus
V1; live-часть BLOCKED_EXTERNAL_DEPENDENCY.

---

## 1. Цель

Провести offline/dry-run без новых HTTP-запросов и без вызовов Gemini,
используя сохранённые сырые данные. Проверить отдельные стадии:
обнаружение URL, нормализацию, дедупликацию, fetch и FALLBACK,
классификацию, формирование Source, передачу Evidence, привязку Claims
к Evidence, сохранение происхождения данных.

## 2. Replay-прогон (Corpus V1)

**Скрипт:** `run_discovery_offline.py`
**Данные:** 6 kids-products-карточок Corpus V1 (raw, frozen, без правок)
**Статус:** выполнен, без новых HTTP/Gemini-запросов.

### 2.1 Этапы прогона

| Этап | Проверка | Результат |
|---|---|---|
| Обнаружение URL (A: Sitemap) | robots.txt/sitemap из сохранённых данных | BLOCKED_MISSING_RAW_DATA (corpus не содержит sitemap) |
| Обнаружение URL (B: Internal Links) | HTML-ссылки из сохранённых данных | BLOCKED_MISSING_RAW_DATA (corpus содержит только text) |
| Обнаружение URL (C: Official Resources) | документы/FAQ из сохранённых данных | BLOCKED_MISSING_RAW_DATA |
| Нормализация | normalize_url | PASS (29 URL обработано) |
| Дедупликация | точное совпадение | PASS |
| Fetch / FALLBACK (replay) | attempt-log сохранённых страниц | PASS (29 attempt) |
| Классификация | classify_page по text | PASS (29 страниц) |
| Формирование Source | Source Registry | PASS (content_hash/source_version_id) |
| Передача Evidence | связь source→content_hash | PASS |
| Привязка Claims → Evidence | не затрагивается discovery | PASS (existing corpus runner) |
| Сохранение происхождения | inventory source_ids | PASS |

### 2.2 Итог по карточкам

| Карточка | классифицировано | attempt-log | итог |
|---|---|---|---|
| abcmouse | 5 | 5 | BLOCKED_MISSING_RAW_DATA (A/B/C) |
| duolingo-abc | 3 | 3 | BLOCKED_MISSING_RAW_DATA (A/B/C) |
| minecraft | 7 | 7 | BLOCKED_MISSING_RAW_DATA (A/B/C) |
| little-passports | 4 | 4 | BLOCKED_MISSING_RAW_DATA (A/B/C) |
| pbs-kids-games | 2 | 2 | BLOCKED_MISSING_RAW_DATA (A/B/C) |
| qustodio | 8 | 8 | BLOCKED_MISSING_RAW_DATA (A/B/C) |

## 3. Sквозной прогон production-цепочки

Discovery интегрирован в `process_one(enable_discovery=...)`:
Discovery → URL Inventory → Fetch → Content Validation → Page
Classification → Source Registry → Evidence Extraction → Claim
Verification → Quality Gate. Discovered-URL проходят через тот же
fetch + classify_page контур, что гарантирует сквозную связь и
недопустимость «URL в Sitemap = Evidence».

## 4. Live Reading Eggs

**BLOCKED_EXTERNAL_DEPENDENCY** — из sandbox соединение с
readingeggs.co.uk обрывается (egress ограничен). Получено
разрешение пользователя на HTTP-запросы, но сетевой уровень не
пропускает внешнее соединение. Live-сквозной прогон не выполнен —
вместо подмены synthetic-fixtureами указан BLOCKED.

## 5. Ограничения

- corpus V1 содержит только text страниц — каналы A/B/C offline
  ограничены (BLOCKED_MISSING_RAW_DATA);
- live-fetch ограничен сетевым egress sandbox (BLOCKED_EXTERNAL_DEPENDENCY);
- Stage 7 (kids-6 re-research) — FORBIDDEN по ТЗ.

## 6. Выводы

- offline-прогон на реальных данных выполнен;
- все доступные offline-стадии пройдены (PASS);
- недоступные участки явно обозначены (BLOCKED_MISSING_RAW_DATA /
  BLOCKED_EXTERNAL_DEPENDENCY);
- production-цепочка не нарушена: corpus runner UNCHANGED для всех 6
  карточек;
- сквозная связь URL → fetch → content → source → evidence
  сохранена.
