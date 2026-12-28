# Audit summary — приёмка PR #166 (run 20261228-pr166)

Code HEAD: `67cd2e3cfcac4deddaf29abe8f2f173e23b906fe` (ветка `feat/pr166-full-acceptance`,
последовательные коммиты от `701dba4` — HEAD PR #166 на момент начала).
Corpus: Regression Corpus V1 `kids-6-raw.tar.gz` SHA-256 `eaf2da6a…`.

## Статусы по критериям §11

| Критерий | Статус | Доказательство |
|---|---|---|
| 1. AUD-08 — независимая семантическая проверка | **PARTIAL** | Независимый детерминированный механизм реализован и проверен: `scripts/independent_semantic_recheck.py` (цитата в странице через production `_fold_text`, числовая согласованность через `_normalize_numbers`, целостность evidence→source→page, конфликт версий страниц). Stored verdict — НЕ основание (структурные тесты: без/с испорченным semantic-assessments.json результаты идентичны). Реальные данные: 102/102 claims (6 slugs) — 0 структурных дефектов, 0 противоречий с stored; little-passports: 10 numbers_missing ↔ 12 stored inconclusive (согласовано с numeric gate). Поведение при 8 дефектах входов — тесты. **Граница честности:** model-semantic (entailed/contradicted как оценка смысла) получен платной моделью, бесплатно не воспроизводится — не имитируется (категория `not_recomputable_free`). Полное доказательство правильности model-вердиктов невозможно → не PASS. |
| 2. raw-http сохранены + replay без сети | **PARTIAL** | Контракт усилен и покрыт тестами (13): full body + SHA-256 + run_id + response_headers + `url` (schema-fix) + атомарная запись + append-only JSONL. Replay: network_calls=0, socket-block PASS. **Но:** в корпусе нет bodies (kids-6 предшествует write_raw_http) → replay от HTTP-уровня невозможен; живое до-поглощение заблокировано средой (TLS к content-сайтам). kids-6 НЕ объявляется воспроизводимым. |
| 3. approved-dataset сохранён + build-full-cards воспроизводится | **PARTIAL** | Реальный production-экспорт на корпусе: `approved=0, quarantined=6` (реальные причины pricing/seo — искусственные APPROVE не добавлялись). Manifest: commit SHA, SHA-256, параметры, валидатор. build-full-cards ×2 → **byte-identical** site trees. Непустой AUTO_APPROVED dataset недоступен без платного Gemini — не имитируется. |
| 4. Полный production-flow на реальных данных | **PARTIAL** | Сквозной replay реального корпуса: source-materials → claims → evidence → (независимая) семантика → use-cases → price → gates; dataset → карточки ×2. Разрыв цепочки: acquisition от HTTP-байтов (п.2) — в этой среде не восполняем. |
| 5. Quality/Publication Gate без обхода | **PASS** | Gates реально работают: 6/6 items QUARANTINED по реальным причинам; карточки не строятся (publication gate enforced — lineage-report.json); schema gate отклоняет битые dataset (негативный тест); обходов нет. |
| 6. Нет новых блокирующих регрессий | **PASS** | Python 523/1 (baseline, подтверждён на чистом 701dba4); Node 147/8 (sets identical base vs head); production comparator (изолированные worktrees): BASELINE_FAILURE ×2 = новых нет; compileall PASS. |
| 7. Доказательства привязаны к commit SHA | **PASS** | Все артефакты содержат `code_head_sha`; corpus + checksums; replay fingerprint (M-1) детерминирован. |

## Итог

**Полная приёмка НЕ объявляется** (§11: требуется одновременное выполнение всех
условий; пп.1–4 PARTIAL). Что закрыто реально: независимая детерминированная
опора семантики (AUD-08 детерминированная часть), усиленный raw-http контракт
с тестами, реальный approved-dataset + воспроизводимый build-full-cards,
work-гейты без обхода, отсутствие регрессий.

Что осталось открытым (с причинами, без имитаций): model-semantic перепроверка
(платная модель), raw bodies для воспроизводимого acquisition (среда блокирует
TLS к content-сайтам), непустой AUTO_APPROVED dataset (платная модель).

## Независимый аудит (Block G)

- Исправленный контрактный дефект: schema `raw-http-manifest` требовал `url`,
  producer писал только `requested_url` (findings F1) — устранён + контрактный тест.
- Процесс-дефект (собственный): первые версии тестов recheck мутировали корпус —
  исправлено, добавлен тест-страж неизменности (findings F2).
- Все PASS проверены по коду/артефактам, не по заявлениям; fault injection
  (fsync, os.link, corrupted assessments, конфликт request_id, битые dataset) — в тестах.
