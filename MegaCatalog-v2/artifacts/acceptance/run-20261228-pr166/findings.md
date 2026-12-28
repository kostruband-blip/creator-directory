# Findings — run 20261228-pr166 (code HEAD 67cd2e3)

## F1. Контрактный разрыв producer↔validator raw-http (найден и ИСПРАВЛЕН)
- **Дефект:** `_validate_raw_http_manifest` (schema_version.py) требует строковое
  поле `url`; production `write_raw_http` писало только `requested_url`. Валидация
  production-записи падала бы (`missing_or_invalid_field`).
- **Исправление:** commit `5209f3a` — запись содержит `url` (success и error),
  контрактный тест `test_record_passes_schema_validator` / `test_error_record_passes_schema_validator`.
- **Статус:** FIXED.

## F2. Мутация корпуса тестами recheck (собственный процесс-дефект, ИСПРАВЛЕН)
- **Дефект:** `RealCorpusTests` вызывали `recheck_run_dir(rd)` без `out_path` →
  `independent-semantic-recheck.json` записывался ВНУТРЬ run-директорий корпуса
  (нарушение «корпус read-only»). Обнаружено по инвентарю (54 файла вместо 52).
- **Исправление:** `out_path` в temp во всех corpus-тестах + тест-страж
  `test_corpus_immutable_after_rechecks` (53 контрольные суммы).
- **Статус:** FIXED; корпус верифицирован `verify_corpus.py` (52/52).

## F3. use-case-research = ERROR на всех slugs (baseline, вне scope)
- В replay все 6 slugs дают use-case ERROR (supported=0, partial/insufficient из
  сохранённых verifier-ответов). Воспроизводится на базовом коде; не связано с
  изменениями приёмки. Требует отдельного изучения (критерии статуса этапа).
- **Статус:** NOT_FIXED (baseline; отдельная задача).

## F4. Exporter не пишет schema_version в dataset (некритично)
- `export-approved-dataset.mjs` сохраняет dataset без `schema_version` →
  валидатор даёт статус `legacy` (структурная проверка пройдена, но версия схемы
  не фиксируется в артефакте).
- **Статус:** NOT_FIXED (не блокирует; предложение: добавить
  `schema_version: CURRENT_SCHEMA_VERSION` в exporter — отдельное согласование).

## F5. request_id (§8 / Block F) — НЕ подтверждено как дефект
- Утверждение: «error-запись генерирует новый request_id → разные id для одного
  fetch». Проверка кода (automatic_pipeline.py: pre-loop ~ст.429 vs error ~ст.559):
  оба вызова `make_request_id(_batch_request_id(), item.get("canonical_url") or cid,
  item_id, index)` — **текстово идентичные входы, тот же iteration index** → та же
  строка (эмпирически: EQUAL=True, включая fallback на cid).
- **Вывод:** корреляция success↔error↔run.log↔raw-http не нарушена. Фрагильность:
  выражение дублируется; будущий рефакторинг одной из точек молча разорвал бы
  корреляцию. **Предложение (НЕ применено — требуется отдельное согласование):**
  переиспользовать вычисленный в цикле `request_id` в error-записи + тест равенства.
- **Статус:** NOT_A_DEFECT (fragility задокументирована).

## F6. Среда приёмки блокирует TLS к content-сайтам (ограничение, не дефект кода)
- Ранняя проверка «content sites reachable» была TCP-уровнем. Фактически:
  TLS-handshake к example.com/abcmouse.com/pbskids.org/r.jina.ai → EOF
  (allowlist-фильтр окружения; github/pypi/npm работают).
- Следствие: live acquisition с сохранением bodies в этой среде невозможен —
  причина честно зафиксирована (raw-http-manifest.json), не обходилась.
- **Статус:** ENV_LIMITATION.

## F7. Позитивный результат независимой перепроверки на реальных данных
- 102/102 claims (6 slugs): цитаты находятся в страницах (production `_fold_text`),
  связи evidence→source→page целостны, 0 структурных дефектов, 0 противоречий с
  stored verdicts; little-passports: 10 claims с числами вне excerpts ↔ stored
  `inconclusive` (numeric gate production сработал согласованно).
- **Статус:** PASS (детерминированное измерение AUD-08).
