# Evidence Recovery — Этап 1: шесть фиксов (TDD) + dry-run проверка

Дата: 2026-12-24. Ветка: `arena/8ef994e3-creator-directory`.
Цель: **восстановить доказательства, которые извлекатель потерял**, а не сделать
неподтверждённые утверждения проходящими.

## Реализованные фиксы (TDD: failing-тест → минимальное исправление → passing-тест)

| # | Фикс | Файл / точка | Результат |
|---|------|--------------|-----------|
| 1 | Симметричная нормализация разделителей тысяч (пробел/NBSP/запятая, 3+ разряда; десятичные не искажаются: `1,5` ≠ `15`) | `research/semantic_verifier.py` — `_strip_thousands`, `_normalize_numbers`, `_assess_one` | 15/15 PASS |
| 2 | `anchor_excerpt` / `context_excerpt`: исходная цитата не заменяется; контекст ~140 символов по сторонам только для семантики, не для доказательства | `research/gemini_pipeline.py` — `_snippet_context`, `_build_raw_sources`; claim-loop | 9/9 PASS |
| 3 | Ограниченный словарь синонимов категорий (`subscription/plan/plans/cost/fee → pricing`, `feature/features → capability`), логирование маппинга, неизвестные категории отклоняются, статус доказательства не меняется | `research/gemini_pipeline.py` — `CATEGORY_SYNONYMS`, `_normalize_category` | 9/9 PASS |
| 4 | Автообнаружение ссылок: `<a href>` с главной, HTTP/HTTPS только, относительные ссылки, защита от чужих доменов, лимит URL (8) и fetch (16), дедупликация, fetch-статус; найденная ссылка ≠ доказательство доступности | `research/gemini_pipeline.py` — `_extract_discoverable_links`, fetch-loop | 10/10 PASS |
| 5 | Санитизация `editorial.faq` после чтения editorial.json, до lint/indexability; <2 корректных FAQ → карантин; editorial.json не перезаписывается | `scripts/faq-sanitize.mjs` (новый модуль) + `scripts/run-draft-pipeline.mjs` | 7/7 PASS |
| 6 | Промпт верификатора: совпадение числа ≠ подтверждение; проверка всего смысла (валюта, период, условия, ограничения); жёсткая кодовая проверка чисел сохраняется | `research/semantic_verifier.py` — `build_verify_prompt` | 6/6 PASS |

## Общие негативные тесты (ложный PASS)
- чужой тариф / соседний блок — `test_evidence_excerpts.py::VerifierUsesAnchorOnlyTests`
- совпадающее число при неподтверждённом условии — `test_number_normalization.py::test_mismatched_number_still_rejected`, `test_verify_prompt.py`
- найденная ссылка с заглушкой — `test_auto_links.py` (лимит/дедупликация/домены; claim только из fetched-страницы)
- некорректный FAQ — `tests/faq-sanitize.test.mjs`

## Регрессионный набор
- Python: **65 тестов** (59 новых + 16 research_engine; 1 предсуществующий failure `test_r415_item_identity_and_unique_canonical_source_urls` — падает и без правок).
- Node: **132 теста, 124 PASS**; 8 failures — все предсуществующие (site-generator / R7-08 / buildStaticSiteFromExportDir, подтверждено на чистом состоянии).
- `py_compile` × 2, `node --check` × 2 — OK.

## Dry-run переобработка six-cards-03 (реальные данные из server-status)
Сравнивана OLD (six-cards-03) vs NEW (Fix #1/#6) логика числовой проверки по
`evidence-store-bundle.json` + `semantic-assessments.json` (raw/rejected/<ts>/).

| slug | claims | old_inconclusive_numbers | recovered | still_missing | new_error |
|------|--------|-------------------------|-----------|---------------|-----------|
| abcmouse | 19 | 1 | **1** (limit, «более 13 000 активностей») | 0 | 0 |
| duolingo-abc | 14 | 0 | 0 | 0 | 0 |
| minecraft | 14 | 1 | 0 | 1 (даты распродажи 17 декабря–12 января — реально отсутствуют в excerpt) | 0 |
| pbs-kids-games | 3 | 0 | 0 | 0 | 0 |
| qustodio | 20 | 1 | **1** (audience, «более 26 000») | 0 | 0 |
| **итого** | 70 | 3 | **2** | **1** | **0** |

- **Восстановленные Claims**: abcmouse (limit, 13 000 — баг разбиения `13,000`
  на `000,13` исправлен); qustodio (audience, 26 000 — аналогично).
- **Оставшиеся неподтверждённые**: minecraft (распродажа, даты отсутствуют в
  excerpt — не становится проходящим, как и должно).
- **Новые ошибки**: 0. Число ложных PASS на негативных тестах не увеличилось.
- duolingo-abc (текущий ts): все 14 claims уже entailed — числовой отказ
  из более раннего прогона не воспроизводится; его фикс покрыт тестами
  с фиктами 9 weeks/28%.
- little-passports: raw-данные отсутствуют в server-status (нет rejected-пути);
  случай (заголовки `Ages 3-5` перед карточкой тарифа) покрыт Fix #2
  (anchor/context) тестами.
- minecraft bad_category (`subscription`/`category`): в текущем ts dropped-claims
  содержит quote_not_in_page / url_not_fetched; маппинг Fix #3 покрыт тестами.
- pbs-kids-games: отказ был по FAQ (две голые строки); Fix #5 фильтрует их и
  карантинит карточку (<2 корректных FAQ).

## Acceptance
1. Массовая публикация не запускалась — ✔ (только код + тесты + dry-run по скачанным данным).
2. Переборка шести кандидатов в dry-run — ✔ (5 из server-status, 1 — фикстурный анализ).
3. Сравнение с исходными rejected-run — ✔ (dry-run script, `scripts/dry_run_evidence_recovery.py`).
4. Восстановленные / неподтверждённые / новые ошибки — ✔ (см. таблицу выше).
5. Ложных PASS не увеличилось — ✔ (new_error = 0, все негативные тесты PASS).

## Артефакты
- `scripts/dry_run_evidence_recovery.py` — сравнительный dry-run чекпер.
- `docs/evidence-recovery-dryrun.json` — машиночитаемый отчёт.
- Тесты: `tests/test_number_normalization.py`, `tests/test_evidence_excerpts.py`,
  `tests/test_category_synonyms.py`, `tests/test_auto_links.py`,
  `tests/test_verify_prompt.py`, `tests/faq-sanitize.test.mjs`.
