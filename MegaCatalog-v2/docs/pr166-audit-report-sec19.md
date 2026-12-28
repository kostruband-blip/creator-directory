# §19 — Отчёт о реализации AUD-01–AUD-10 (PR #166)

## 1. Git и ветка

| Item | Value |
|---|---|
| Working branch | `fix/megacatalog-v2-pipeline-hardening` |
| Base commit (before implementation) | `5de4e3e` |
| Merge-base with `main` | `7b98569` |
| Head after implementation | `8480c37` |
| Commits added (6) | `d72c76c`, `58f7f6d`, `fd98bdb`, `27acf4d`, `701fd2c`, `8480c37` |
| Push | УСПЕШНО в `origin/fix/megacatalog-v2-pipeline-hardening` |
| Merge / Deploy | **НЕ выполнены** (по требованию) |
| Основная рабочая область `arena/8ef994e3-creator-directory` (HEAD `acc0bf61`) | Не тронута; 19+ пользовательских незакоммиченных изменений сохранены |
| Проверки worktree | `/tmp/mc-impl` |

## 2. Изменённые файлы (всё в `MegaCatalog-v2/`)

**Продакшн-код:**
- `scripts/atomic_io.py` (новый) — atomic_create (bytes-сравнение + `os.link`), append-only JSONL с flock/fsync, reader manifest со статусами.
- `discovery/candidate_queue.py` — quarantine-API, `original_index`, `reconcile_quarantine()`.
- `scripts/pipeline_guards.py` — `ValidationResult`, `require_dict`, `validate_structure_result`, evidence-span validation.
- `research/automatic_pipeline.py` — `make_request_id`, атомарный `write_raw_http`, quarantine в `process_one`.
- `research/gemini_pipeline.py` — `exact_fold`, `_count_occurrences_for_mode`, `_build_canonical_page_index` (коллизии), `_resolve_source_text` (без raw-fallback), new dropped-причины.
- `research/use_case_agent.py` — `_split_step_components`, `_semantic_supports_step`, `_independence_confirmed`, `classify_alternative`, `validate_use_case(verifier=...)`.
- `scripts/schema_version.py` — `validate_artifact_version`, `SUPPORTED_ARTIFACT_TYPES`, `UNKNOWN_ARTIFACT_TYPE`.
- `research/semantic_verifier.py`, `research/editorial_writer.py`, `scripts/build-full-cards.py`, `scripts/publish-run-report.py` — AUD-09 schema-gates.
- `scripts/replay_run_check.py` — AUD-04 сквозной production replay.
- `scripts/compare_test_failures.py` — AUD-10 сравнение с baseline.

**Тесты (новые/обновлённые):**
- `test_atomic_io.py` (13), `test_quarantine_and_queue.py` (8), `test_schema_version_and_structure.py` (+9/+3 AUD-09), `test_quote_matching_and_urls.py` (13), `test_independence_semantic.py` (23), `test_compare_test_failures.py` (12).
- `test_research_engine.py` (UseCaseSemanticWorkflowTests → новый контракт verifier-double), `test_fix_evidence_01.py` (e13 → exact_fold).

## 3. Реализация по AUD

| AUD | Статус | Реализация |
|---|---|---|
| **AUD-01** | ✅ ЗАВЕРШЕНО | `original_index` вычисляется **до** фильтрации; quarantine — единая транзакция под `_lock()` (durable-проверка → удаление из активной очереди); идентичный qid → идемпотентный успех, чужой → конфликт без перезаписи; `reconcile_quarantine()`. |
| **AUD-02** | ✅ ЗАВЕРШЕНО | `validate_structure_result` — единственный структурный вход; `.errors`; evidence-spans validated (source_url/original_quote). All callers проходят через gate. |
| **AUD-03** | ✅ ЗАВЕРШЕНО | `ambiguous_quote`/`offsets_verified`; occurrences считаются в **том же представлении**, по которому вычислены offsets; fuzzy ≠ доказательство (`all()`). |
| **AUD-04** | ✅ ЗАВЕРШЕНО | `NetworkBlocked`-адаптер на каждой сетевой точке: `_collect_pages → _fetch_with_fallback → fetch_page` + `_fetch_page_direct`/`_jina_fallback_raw`; self-check блокирует сетевой вызов. |
| **AUD-05** | ✅ ЗАВЕРШЕНО | `_build_canonical_page_index`: коллизии → оба URL сохранены, `conflict=True`; ключ **не используется** для подтверждения claim; `_resolve_source_text` строгий канонический ключ, **без** fallback на raw-строку. |
| **AUD-06** | ✅ ЗАВЕРШЕНО | `make_request_id(batch_id, candidate_key, slug, index)`; `atomic_create` — байт-сравнение + `os.link`; append-only JSONL с flock/fsync; неполная последняя строка = восстановление. |
| **AUD-07** | ✅ ЗАВЕРШЕНО | `_independence_confirmed` — отрицания/чужой контекст → не подтверждено; без однозначного отношения → `ownership_unverified`; accepted-альтернативы сохраняют URL/цитату/evidence. |
| **AUD-08** | ✅ ЗАВЕРШЕНО | `_semantic_supports_step`: компоненты → доказательство на проверенном `source_url` → production verifier → replay из сохранённых ответов; inconclusive/contradicted/no_response → не supported. |
| **AUD-09** | ✅ ЗАВЕРШЕНО | `validate_artifact_version` в реальных readers: dossier, evidence-store (semantic_verifier, editorial_writer, use_case_agent), approved-dataset (build-full-cards, publish-run-report), run-manifest (status.json). `UNKNOWN_ARTIFACT_TYPE`. |
| **AUD-10** | ✅ ЗАВЕРШЕНО | `compare_test_failures.py`: статусы `PASS`/`BASELINE_FAILURE`/`NEW_FAILURE`/`FIXED`/`INFRA_ERROR`/`NOT_RUN`; реальный прогон каждого suite; baseline без зависимостей → `INFRA_ERROR`. |

## 4. Тесты

- **Python:** 442 tests, **1 failure** = предопределённый baseline-failure `test_r415_item_identity_and_unique_canonical_source_urls`.
- **compileall:** PASS.
- **Node:** 147 tests, 8 failures — все baseline-failures (stage14/build/R7-08).
- Сравнение с baseline (`/tmp/mc-baseline.txt`):
  - `python → BASELINE_FAILURE` (1 failure, matches baseline).
  - `node → BASELINE_FAILURE` (8 failures, all match baseline).
- Новых регрессий **нет**.

## 5. Replay (AUD-04) — реальные production-функции по артефактам kids-6-check-06

Артефакты: `/tmp/kids6-replay/20261224-155238Z/` (6 slugs).

| slug | evidence-matching (matched) | semantic-verification (consistent) |
|---|---|---|
| abcmouse | 18 | 18 |
| duolingo-abc | 18 | 18 |
| little-passports | 32 | 32 |
| minecraft | 15 | 15 |
| pbs-kids-games | 1 | 1 |
| qustodio | 18 | 18 |

- Network-isolation self-check: **PASS** (сетевой вызов заблокирован, 0 сетевых вызовов в replay-стажах).
- `raw-http`: **NOT_REPLAYABLE** (raw bodies отсутствуют в артефактах kids-6).
- `approved-dataset`: **MISSING** (не сохранён в kids-6-check-06).
- `build-full-cards`: **NOT_REPLAYABLE** (зависит от отсутствующего approved dataset).
- `claims` (evidence-store): **ERROR** — денормализованная форма (`evidenceIds`), model-response validator требует `source_url`/`quote`; реальный finding структуры, не искусственный artifact.

## 6. Проверка ограничений

- ✅ Все изменения в `MegaCatalog-v2/` (защищённые зоны не затронуты: `src/lib/`, `hasLimitCaveat`, хуки `build-full-cards.py`, `_site_origin()`, `MC_SITE_TITLE`, `gemini_dispatcher.py`, исторические artifacts).
- ✅ Merge/deploy НЕ выполнены; изменения оставлены в рабочей ветке.
- ✅ Никаких искусственных production-артефактов; отсутствующие данные → MISSING/NOT_REPLAYABLE.
- ✅ Replay — те же production-функции; без новых сетевых/платных Gemini-вызовов; HTTP/Gemini-ответы только из сохранённых артефактов.
- ✅ Три ложные гарантии проверены: (1) quarantine атомарно убирает из очереди; (2) совпадение слов ≠ доказательство (semantic verifier); (3) baseline сравнение — фактический прогон обоих suite.

## 7. Неразрешённые проблемы

1. **`claims` stage replay ERROR** — evidence-store claims используют денормализованную форму (`evidenceIds`, без `source_url`/`quote`), поэтому model-response validator (`validate_response_structure`) их не принимает. Это реальный finding: evidence-store-claims и model-response-claims используют разные форматы. Не искусственный artifact, не регрессия.
2. **`raw-http` NOT_REPLAYABLE** — raw HTTP bodies не сохранились в kids-6-check-06; fetch-этап не воспроизводится без сохранённых исходных байтов.
3. **`approved-dataset` MISSING** — артефакт approved-dataset не сохранён в kids-6-check-06; build-full-cards не воспроизводится.
4. **baseline-failure** `test_r415_item_identity_and_unique_canonical_source_urls` — предопределённый, не регрессия (соответствует baseline).
