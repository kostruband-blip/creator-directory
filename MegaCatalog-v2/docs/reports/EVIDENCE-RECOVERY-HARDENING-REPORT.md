# Evidence Recovery — Hardening  отчёт приёмки

**Ветка:** `arena/8ef994e3-creator-directory` (от `main` @ `cbacae4ff2ca4c36639ede4f3ea8ed348fdb6b99`)
**Дата:** 2026-12-25
**Статус:** **READY_FOR_REVIEW**
**Цель:** исправить 9 findings проверки PR #151 и провести финальную приёмку по 11 этапам, не ослабляя Quality Gate и не превращая неподтверждённые утверждения в проходящие.

---

## 1. Итог приёмки

| Этап | Что сделано | Результат |
|------|-------------|-----------|
| 0 | baseline (SHA, тесты, six-cards-03 data) | ✅ baseline-report.json, 5 slugs фиксированы |
| 1 | нормализация чисел (ambiguous) | ✅ 30/30 тесты |
| 2 | anchor/context в верификатор | ✅ 16/16 |
| 3 | журнал категорий | ✅ 16/16 |
| 4 | P0 redirect/SSRF + Markdown-парсер | ✅ 34/34 |
| 5 | FAQ `typeof string` + журнал | ✅ 16/16 |
| 6 | семантик-матрица | ✅ 11/11 |
| 7 | интеграционные тесты | ✅ 20/20 |
| 8 | повторный dry-run ×6 | ✅ recovered=2, new_error=0 |
| 9 | регрессия | ✅ 149 Python / 141 Node, только pre-existing failures |
| 10 | diff vs cbacae4 | ✅ ограничения соблюдены |
| 11 | отчёт + отдельный PR | ✅ READY_FOR_REVIEW |

## 2. Findings проверки PR #151 — статус исправления

| # | Проблема | Приоритет | Статус |
|---|----------|-----------|--------|
| 1 | Неоднозначные числовые форматы (1,234/1.234) | P1 | ✅ Этап 1 |
| 2 | Context не передаётся верификатору | P1 | ✅ Этап 2 |
| 3 | Журнал категорий не сохраняется | P2 | ✅ Этап 3 |
| 4a | Нет проверки redirect и защиты от SSRF | **P0** | ✅ Этап 4 |
| 4b | Нет Markdown-парсера ссылок | P2 | ✅ Этап 4 |
| 5 | FAQ `String()`-коэрсия | P1 | ✅ Этап 5 |
| 6 | FAQ-санитизация теряет журнал (затенение) | P2 | ✅ Этап 5 |
| 7 | Dry-run покрывает только Fix #1 | P1 | ✅ Этап 8 (расширен до full pipeline) |
| 8 | Несовпадение счётчика тестов | P2 | ✅ Сверено в Этапе 0 |

## 3. Ключевые исправления

### Этап 1 — нормализация чисел (hardening)
- `_strip_thousands` → `(normalized, ambiguous)`; `_normalize_numbers` → `(set, set)`.
- Пробел/NBSP/narrow-NBSP + 3 цифры — однозначно тысячи; запятая/точка + 3 ненулевые — **ambiguous** (не подтверждённое значение); ≠3 цифр — десятичная точка.
- Ambiguous → downgrade в `inconclusive`.
- **Регрессия-фикс (Этап 8):** диапазон «2-8» перестаёт растаскиваться как `-8` (negative lookbehind `(?<!\d)-?`). Это устранило 3 ложных `new_error` в abcmouse.

### Этап 2 — anchor/context
- `_row_for` → `anchor_excerpt` + `context_excerpt` + `verification_scope`.
- Промпт: подтверждение ТОЛЬКО по anchor; context — interpretation_only, не может подтвердить claim, по supply missing number/condition/period/currency/limitation.
- Жёсткая числовая проверка — только по anchor (`_assess_one`, `basis: "anchor_excerpt"`).

### Этап 3 — журнал категорий
- `_category_audit_record` → `{original_category, normalized_category, mapping_applied, mapping_rule}`.
- Сохраняется в accepted/candidate claims; в report `category_audit_journal` + `category_mappings_applied`. Не меняет статус доказательства; не дублирует при повторной обработке.

### Этап 4 — P0 redirect/SSRF
- `_is_forbidden_ip`: localhost, private, link-local, multicast, reserved, unspecified; IPv4+IPv6.
- `_is_url_safe`: HTTP/HTTPS, доменная граница (не подстрока), localhost, проверка DNS-IP.
- `_SafeRedirectHandler`: лимит redirect, проверка домена после **каждого** redirect, повторная проверка итогового URL.
- `_extract_discoverable_links`: HTML `<a href>` + Markdown `[text](url)`, относительные URL, фильтр по ключевым словам, дедупликация. Найденная ссылка — кандидат для fetch, **не доказательство**.
- `_jina_fallback_raw`: проверка target_url + лимит размера (не наследует ограничения прямого загрузчика).

### Этап 5 — FAQ-санитизация
- `typeof entry.q === "string"` / `typeof entry.a === "string"` (не `String()`), устранён ложный PASS через `[object Object]`.
- Устранено затенение `faqSanitized`; журнал удалённых + исходное/оставшееся количество в `draft-report.json`.

### Этап 6 — семантик-матрица
- Промпт проверяет: валюта, период, условия, ограничения, аудитория, единицы, время, отрицание, область применимости.
- Совпадение числа/ключевого слова/названия/фразы ≠ подтверждение. Неоднозначный ответ модели ≠ supported.
- `_assess_one` сохраняет `model_verdict`, `model_reason`, `evidence_ids` для аудита.

### Этап 7 — интеграционные тесты
- 20 тестов по композиции: число в excerpt/только в контексте/соседняя страница, недоступная ссылка, redirect, категория, FAQ, неоднозначный вердикт, противоречивые источники, карантин не публикуется.

## 4. Dry-run six-cards-03 (OLD vs NEW)

| Slug | claims | recovered | still_missing | new_error |
|------|--------|-----------|---------------|-----------|
| abcmouse | 19 | 1 | 0 | 0 |
| duolingo-abc | 14 | 0 | 0 | 0 |
| minecraft | 14 | 0 | 1 | 0 |
| pbs-kids-games | 3 | 0 | 0 | 0 |
| qustodio | 20 | 1 | 0 | 0 |
| **TOTAL** | | **2** | **1** | **0** |

- **minecraft** `still_missing=1`: Новогодняя распродажа — число реально отсутствует в evidence. **Не придумано.**
- **little-passport**: bundle отсутствует в server-status. **Не симулирован**, отмечен как ограничение.

## 5. Регрессия (Этап 9)

**Python:** 149 тестов, 1 failure — pre-existing `test_r415_item_identity_and_unique_canonical_source_urls`.
**Node:** 141 тест (базовый 132 + 9 FAQ), 8 failures — все 8 pre-existing (buildAndWriteStaticSite, buildStaticSiteFromExportDir, R7-08, 5× stage14-site-generator). Новых регрессий нет.
`py_compile` / `node --check` — OK.

## 6. Diff vs cbacae4 (Этап 10) — ограничения

- ✅ `src/lib/` (quality-gate.ts, seo-reviewer.ts, card-composer.ts) не тронуты.
- ✅ MC-хуки, `hasLimitCaveat`, `gemini_dispatcher.py` — не тронуты.
- ✅ Зависимости без изменений.
- ✅ Секретов нет.
- ✅ Сетевые вызовы в unit-тестах только через mock (socket.getaddrinfo).
- ✅ Молчаливых PASS нет.
- ✅ Quality Gate не ослаблён; Human Review/публикация не затронуты.

## 7. Нельзя делать (соблюдено)

Не ослаблять проверки ради прошедших карточек · не переводить insufficient→supported · не считать URL доказательством · не использовать контекст вместо anchor · не принимать неоднозначные числа · не создавать FAQ искусственно · не обходить Quality Gate/Human Review · не запускать массовую публикацию · не менять исходные bundle/assessments · не объединять PR без проверки.

## 8. Заключение

Все 9 findings PR #151 исправлены. Регрессия-фикс диапазона чисел («2-8») устранён в процессе приёмки. Приёмка завершена. **READY_FOR_REVIEW** — отдельный PR, не объединять автоматически.
