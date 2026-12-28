# §19 — Отчёт о реализации AUD-01–AUD-10 (PR #166)

## 1. Git и ветка

| Item | Value |
|---|---|
| Working branch | `fix/megacatalog-v2-pipeline-hardening` |
| Base commit (before implementation) | `5de4e3e` |
| Merge-base with `main` | `7b98569` |
| Head after implementation | `f0c78f61` (implementation incl. round 2/3/5/6 audit-fixes: AUD-10, replay, AUD-06, AUD-05, M-1, M-2) |
| Doc-sync HEAD (round 6, M-1/M-2 contracts) | ^ (отдельный doc-sync commit: уточнение контракта fingerprint M-1 и Windows-контракта M-2 в §19-2; алгоритм и production-код не менялись) |
| Commits added | `d72c76c`…`f0c78f61` (implementation) + doc-sync commits | (включая AUD-01/06/07/08/09/10, replay, §19-2) |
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
- `test_atomic_io.py` (13), `test_quarantine_and_queue.py` (8), `test_schema_version_and_structure.py` (+9/+3 AUD-09), `test_quote_matching_and_urls.py` (13), `test_independence_semantic.py` (23), `test_compare_test_failures.py` (26: +returncode guard, venv/deps, pip_install_args, интеграционная установка).
- `test_research_engine.py` (UseCaseSemanticWorkflowTests → новый контракт verifier-double), `test_fix_evidence_01.py` (e13 → exact_fold).

## 3. Реализация по AUD

| AUD | Статус | Реализация |
|---|---|---|
| **AUD-01** | ✅ ЗАВЕРШЕНО | `original_index` вычисляется **до** фильтрации; quarantine — единая транзакция под `_lock()` (durable-проверка → удаление из активной очереди); идентичный qid → идемпотентный успех, чужой → конфликт без перезаписи; `reconcile_quarantine()`. |
| **AUD-02** | ✅ ЗАВЕРШЕНО | `validate_structure_result` — единственный структурный вход; `.errors`; evidence-spans validated (source_url/original_quote). All callers проходят через gate. |
| **AUD-03** | ✅ ЗАВЕРШЕНО | `ambiguous_quote`/`offsets_verified`; occurrences считаются в **том же представлении**, по которому вычислены offsets; fuzzy ≠ доказательство (`all()`). |
| **AUD-04** | ✅ ЗАВЕРШЕНО | `NetworkBlocked`-адаптер на каждой сетевой точке: `_collect_pages → _fetch_with_fallback → fetch_page` + `_fetch_page_direct`/`_jina_fallback_raw`; self-check блокирует сетевой вызов. |
| **AUD-05** | ✅ ЗАВЕРШЕНО (по 2-му аудиту усилено) | `_build_canonical_page_index`: коллизии → оба URL сохранены, `conflict=True`; ключ **не используется** для подтверждения claim; строгий канонический ключ, без fallback на raw-строку. **replay: `source-materials` — реестр страниц** сохраняет ВСЕ версии для одного URL; конфликт → ERROR; **полный реестр (URL → список версий с sha256/len) сохраняется в диагностический артефакт stage**, конфликтующий URL исключается из подтверждения claims. |
| **AUD-06** | ✅ ЗАВЕРШЕНО (по 2-му аудиту уточнено) | `make_request_id(...)`; `atomic_create` — байт-сравнение + `os.link`; append-only JSONL с flock/fsync; неполная последняя строка = восстановление. **`atomic_replace`/`atomic_create` фиксируют результат `_fsync_dir`** (`False` при недоступности). **Доведено до consumers:** `CandidateQueue._write` и quarantine-запись проверяют результат. **Windows-контракт:** `CandidateQueue(require_dir_fsync=True)` явно отказывается на Windows при construction (fsync каталога не поддерживается); `require_dir_fsync=False` — documented weak-режим. **`append_jsonl_line`** фиксирует результат `_fsync_dir` (strict → `DurabilityError`, weak → `False`). Тесты на принудительный отказ `_fsync_dir` + Windows-контракт. |
| **AUD-07** | ✅ ЗАВЕРШЕНО | `_independence_confirmed` — отрицания/чужой контекст → не подтверждено; без однозначного отношения → `ownership_unverified`; accepted-альтернативы сохраняют URL/цитату/evidence. **Усилено:** `_brand_ownership_confirmed` требует ЯВНОго ownership-отношения (product of/by/owned by/бренд …), упоминание brand/company без утверждения принадлежности не подтверждает. |
| **AUD-08** | ✅ ЗАВЕРШЕНО | `_semantic_supports_step`: компоненты → доказательство на проверенном `source_url` → production verifier → replay из сохранённых ответов; inconclusive/contradicted/no_response → не supported. |
| **AUD-09** | ✅ ЗАВЕРШЕНО | `validate_artifact_version` в реальных readers: dossier, evidence-store (semantic_verifier, editorial_writer, use_case_agent), approved-dataset (build-full-cards, publish-run-report), run-manifest (status.json). `UNKNOWN_ARTIFACT_TYPE`. |
| **AUD-10** | ✅ ЗАВЕРШЕНО (по 2-му аудиту усилено) | `compare_test_failures.py`: **возвращает returncode в _classify** — ненулевой returncode без распознанных FAIL-строк → `INCONCLUSIVE` (не ложный PASS); **изолированные Python-окружения** (venv per worktree, корректный путь `bin`/`Scripts\python.exe`); **Python-зависимости устанавливаются из реального manifest** — **requirements-семейство** (glob `requirements*.txt`, приоритет requirements.txt); разделение: requirements → `pip install -r`, pyproject → `pip install -e`; фиксируются фактические версии (pip freeze hash) или `stdlib-only`; **неудачный `pip freeze` → INFRA_ERROR** (не условный хеш); если зависимость установить нельзя — INFRA_ERROR; **полные результаты baseline/head** (log, failures с module::class::test, returncode, versions, env, hash) сохраняются; negative-тест `test_nonzero_returncode_without_failures_is_inconclusive`. |

## 4. Тесты

- **Python:** 490 tests, **1 failure** = предопределённый baseline-failure `test_r415_item_identity_and_unique_canonical_source_urls`.
- **compileall:** PASS.
- **Node:** 147 tests, 8 failures — все baseline-failures (stage14/build/R7-08).
- Сравнение с baseline (`/tmp/mc-baseline.txt`):
  - `python → BASELINE_FAILURE` (1 failure, matches baseline).
  - `node → BASELINE_FAILURE` (8 failures, all match baseline).
- Новых регрессий **нет**.

## 5. Replay (AUD-04) — реальные production-функции по артефактам kids-6-check-06

Артефакты: `/tmp/kids6-replay/20261224-155238Z/` (6 slugs), инвентарь `artifact-inventory.json` (52 файла, path/size/SHA-256/mtime).

| slug | evidence-matching (matched) | semantic-verification (consistent) |
|---|---|---|
| abcmouse | 18 | 18 |
| duolingo-abc | 18 | 18 |
| little-passports | 32 | 32 |
| minecraft | 15 | 15 |
| pbs-kids-games | 1 | 1 |
| qustodio | 18 | 18 |

- **Network-isolation:** PASS — многоуровневая защита (adapter на fetch_page/direct/fallback + socket-level блок + счётчики + **отрицательный socket-тест** `network_socket_blocked=True`). `network_isolation_self_check=True`, `network_calls_total=0`.
- `claims` (evidence-store): **PASS** — через `scripts.schema_version.validate_artifact` (artifact contract); отсутствующий/некорректный evidence-store → **MISSING/ERROR**, не ложный PASS (P1-3).
- **Replay-статус честно ограничен (P1-3, по 2-му аудиту):**
  - `source-materials`: URL-конфликты (одинаковый URL, разное содержимое) → **ERROR**, не молча перезапись (AUD-05);
  - `use-case-research`: **PASS только при supported>0 и без insufficient**; все insufficient/partial → ERROR/PARTIAL, не ложный PASS (P1-3);
  - `semantic-verification`: claim без assessment → `claims_missing_assessment` (не молча игнорируется);
  - **AUD-08 ограничение:** replay проверяет связь step→claim→quote→URL и согласованность сохранённого вердикта; **независимая семантическая оценка и проверка правильности исходного verdict не выполнены** (требует live платных Gemini-вызовов, запрещено).
- **Статус replay честно разделён** (P1-3):
  - artifact integrity / deterministic replay / stored-verdict consistency — **PASS** на сохранённых артефактах;
  - `raw-http`: **NOT_REPLAYABLE** (raw bodies отсутствуют в kids-6-check-06; fetch-этап не воспроизводится без сохранённых байтов).
  - `approved-dataset`: **MISSING** (не сохранён в kids-6-check-06; build-full-cards не воспроизводится).
  - `build-full-cards`: **NOT_REPLAYABLE** (зависит от отсутствующего approved dataset).
- **Replay — не independent verification.** Semantic-stage status подтверждает **согласованность сохранённого вердикта** (stored-verdict consistency); independent semantic verification требует live production-verifier и реальных платных Gemini-вызовов, что запрещено и не проводится.

## 6. Проверка ограничений

- ✅ Все изменения в `MegaCatalog-v2/` (защищённые зоны не затронуты: `src/lib/`, `hasLimitCaveat`, хуки `build-full-cards.py`, `_site_origin()`, `MC_SITE_TITLE`, `gemini_dispatcher.py`, исторические artifacts).
- ✅ Merge/deploy НЕ выполнены; изменения оставлены в рабочей ветке.
- ✅ Никаких искусственных production-артефактов; отсутствующие данные → MISSING/NOT_REPLAYABLE.
- ✅ Replay — те же production-функции; без новых сетевых/платных Gemini-вызовов; HTTP/Gemini-ответы только из сохранённых артефактов.
- ✅ Три ложные гарантии проверены: (1) quarantine атомарно убирает из очереди; (2) совпадение слов ≠ доказательство (semantic verifier); (3) baseline сравнение — фактический прогон обоих suite.

## 7. Неразрешённые проблемы

1. **`raw-http` NOT_REPLAYABLE** — raw HTTP bodies не сохранились в kids-6-check-06; fetch-этап не воспроизводится без сохранённых исходных байтов. **Это ограничение: полный путь от исходного HTTP до итоговой карточки НЕ доказан.**
2. **`approved-dataset` MISSING** — артефакт approved-dataset не сохранён в kids-6-check-06; build-full-cards не воспроизводится.
3. **baseline-failure** `test_r415_item_identity_and_unique_canonical_source_urls` — предопределённый, не регрессия (соответствует baseline).
4. **AUD-08 replay-ограничение** — независимая семантическая оценка сохранённого verdict не доказана (требует live платных вызовов, запрещено). Связь step→claim→quote→URL исправлена.
5. **M-2 Windows-контракт — распространение ошибки (проверено, документировано, не исправлялось):** при `write_raw_http()` на Windows `_fsync_dir()` → `False` → `atomic_create()` → `False` → `DurabilityError`. Вызвающий участок `automatic_pipeline.py` (`except Exception as exc`) перехватывает исключение и записывает `{"error": ...}` в `fetch_results`; raw-http body не сохраняется. Проверка распространения от `fetch_results` до итогового результата кандидата (до изменения документации):
   - **Запись об ошибке не теряется** — `fetch_results` нормализуется через `make_diagnostic("fetch-result", **fr)`, `error` сохраняется; итоговый `report["fetch_results"]` содержит запись с ошибкой.
   - **Ошибка не преобразуется в успешный статус** — success-запись (fetch-успех, с `via`/`http_status`) и error-запись (с `error`) семантически различны; обе сохраняются. Ошибка не выдаётся за успех.
   - **Отсутствующий raw-http body не используется как полноценный источник** — `build_dossier()` строится из `raw_sources`, собранных в памяти из `page["text"]` (excerpt/snippets), **не из raw body-файла**. raw-http body — дублирующий диагностический артефакт, не источник claims/dossier.
   - **Claims не подтверждаются без необходимых материалов** — evidence-store gate (`_validate_evidence_store`) требует `sources`/`evidence`/`claims` и связи `sourceId`→`source`; dossier `publishable` строго `False`; отсутствие raw body не обходит валидаторы.
   - **Валидаторы не обходятся** — schema-gate (`validate_artifact`/`validate_artifact_version`) действует на dossier, evidence-store, raw-http-manifest; отсутствие raw body не ослабляет gate.
   - **Замечание (не дефект, корреляция):** success-запись использует `request_id` из fetch, error-запись генерирует новый через `make_request_id(...)` — в одном `fetch_results` могут быть записи с разными request_id для одного URL, что затрудняет корреляцию success↔error. Это не функциональный дефект и не исправлено в рамках этого doc-sync раунда (без разрешения).

**Решены по шестому аудиту (round 6) — M-1/M-2:**
- **M-1 (deterministic fingerprint) — контракт fingerprint:** `input_sha256_run` вычисляется через `_fingerprint_stages()` по **полному содержимому структуры stages**, включая `inputs`, `outputs`, `status`, `notes`, `accepted`/`rejected`/`skipped` и `run_dir` (а также вложенные `stages`), **исключая только поле `duration_s`** (и в внешней, и во вложенной записи этапа). Это **fingerprint содержимого этапов (входа + результата)**, а не исключительно исходных входных данных: хеш зависит не только от входов, но и от результатов, статусов и путей запуска. `duration_s` остаётся в отчёте как отдельная метрика запуска и не участвует в fingerprint. В `_stage()` других timing-метрик (`started_at`, `elapsed_ms` и т.п.) на данном commit не создаётся; если впоследствии появятся временные метрики, их потребуется явно исключать в `_fingerprint_stages()`. Идентичные входы дают одинаковый SHA-256 (проверено: два запуска → `bfe8a23957fc50b8`); изменение реального содержимого меняет хеш. Алгоритм и существующие артефакты не менялись.
- **M-2 (atomic_create consumer) — Windows-контракт:** `write_raw_http` проверяет результат `atomic_create` (fsync каталога) — при неподтверждённой durability → `DurabilityError` (не успешный статус); `append_jsonl_line` для манифеста → strict. Регрессионные тесты (30 в test_atomic_io: fingerprint + write_raw_http success/failure). **Windows-ограничение (явно, не скрывается):** `_fsync_dir()` возвращает `False` на Windows (`os.name == "nt"` — fsync каталога не предоставляется); следовательно `atomic_create()` при неподтверждённой durability возвращает `False`; `write_raw_http()` преобразует этот результат в `DurabilityError` (внутренний `except OSError` не поглощает её, так как `DurabilityError` наследуется от `RuntimeError`). Вызвающий участок `automatic_pipeline.py` (`except Exception as exc`) перехватывает это исключение и записывает ошибку в `fetch_results` (`{"error": ...}`); **raw-http body на Windows не сохраняется**. В текущей реализации raw-http body **не поддерживается на Windows**; это строгий durability-контракт, а не кроссплатформенное сохранение. POSIX-сценарий (заявленный) подтверждён PASS; Windows-ограничение фиксируется как документированное ограничение, не как PASS.

**Решены по пятому аудиту (round 5):**
- **AUD-06 (Windows-контракт):** `CandidateQueue(require_dir_fsync=True)` явно отказывается при construction на Windows (fsync каталога не поддерживается); `require_dir_fsync=False` — documented weak-режим. `append_jsonl_line` фиксирует `_fsync_dir` (strict → `DurabilityError`, weak → `False`).
- **AUD-10 (pip freeze):** неудачный `pip freeze` → `INFRA_ERROR` (не условный хеш). Dependency-детектор — requirements-семейство (glob `requirements*.txt`, приоритет requirements.txt).
- **AUD-05 (diagnostics):** полный реестр страниц (URL → список версий с sha256/len) сохраняется в диагностический артефакт stage replay.

**Решены по третьему аудиту (round 3):**
- **AUD-05 (replay):** реестр страниц сохраняет ВСЕ версии для одного URL; конфликт — обе записи доступны для диагностики; конфликтующий URL исключается из подтверждения claims (matching + canonical index).
- **AUD-06 (consumers):** `CandidateQueue._write` и quarantine-запись проверяют результат `atomic_replace`/`atomic_create`; при неподтверждённой durability → `DurabilityError`. `atomic_create` фиксирует `_fsync_dir`-результат. Тесты на принудительный отказ `_fsync_dir`.
- **AUD-10 (deps isolation):** изолированные Python-окружения + установка зависимостей из реального manifest (requirements-семейство / pyproject), фиксация версий (pip freeze hash, failure → INFRA_ERROR) или `stdlib-only`; корректный кроссплатформенный путь к interpreter; INFRA_ERROR при невозможности установки.
- **§19-2 документ:** заголовок и таблицы приведены к фактическому head.

**Решены по второму аудиту (round 2):**
- **AUD-10**: returncode в `_classify` (ненулевой без FAIL → INCONCLUSIVE), изолированные Python-окружения (venv per worktree), полные результаты baseline/head в JSON, full failure-идентификация (module::class::test), negative-тест.
- **Replay false-PASS (P1-3)**: claims (отсутствующий bundle → MISSING/ERROR), semantic (claim без assessment ≠ игнорируется), use-case (PASS только при supported>0 и без insufficient).
- **AUD-06**: `atomic_replace` фиксирует результат `_fsync_dir` (False при недоступности fsync каталога).
- **AUD-05 replay**: URL-конфликты в source-materials → ERROR, не молча перезапись.
- **§19-2 документ:** заголовок и таблицы приведены к фактическому head (round 2: `67c666b`, round 3: актуальный).

## 8. §19-2 — Финальный вердикт с разделением статусов

Приёмка по каждому дефекту разделена на три подтверждения: (1) регрессионный тест воспроизводит прежний дефект и доказывает исправление; (2) production-код корректно обрабатывает реальные сохранённые данные; (3) сквозной replay подтверждает результат или честно фиксирует невоспроизводимость.

| AUD | Статус §19-2 | Тест (1) | Production-данные (2) | Replay (3) |
|---|---|---|---|---|
| **AUD-01** | ✅ **ИСПРАВЛЕН И ДОКАЗАН** | `Aud01RegressionTests` (5) — повреждённый карантин, конфликт qid, блокировки | candidate_queue.py на реальных данных | quarantine-логика в pipeline |
| **AUD-02** | ✅ **ИСПРАВЛЕН И ДОКАЗАН** | evidence-spans validated (source_url/original_quote) | `validate_structure_result` единственный вход, все callers через gate | claims stage contract |
| **AUD-03** | ✅ **ИСПРАВЛЕН И ДОКАЗАН** | ambiguous_quote/offsets_verified, fuzzy≠доказательство | offsets в одном представлении | evidence-matching stage |
| **AUD-04** | ✅ **ИСПРАВЛЕН И ДОКАЗАН** | NetworkBlocked-тесты (adapter + socket) | multi-layer блок на каждой сетевой точке | `network_calls_total=0`, self-check PASS |
| **AUD-05** | ✅ **ИСПРАВЛЕН И ДОКАЗАН** | canonical key tests, no raw-fallback + реестр URL-конфликтов | canonical page index, collisions → conflict | source-materials registry: обе версии + sha256 сохраняются в diagnostics, conflict-URL исключён |
| **AUD-06** | ✅ **ИСПРАВЛЕН И ДОКАЗАН** (Windows-контракт + до consumers) | AtomicReplaceTests + fsync_dir-отказ + Windows-контракт + append_jsonl | atomic_io + CandidateQueue strict/weak → DurabilityError; append_jsonl_line strict/weak | — |
| **AUD-07** | ✅ **ИСПРАВЛЕН И ДОКАЗАН** | ownership regression (brand-mention ≠ confirmation) | явное ownership-отношение | use-case-research stage |
| **AUD-08** | ⚠️ **PARTIAL** — связь исправлена, независимая семантика не доказана | claim_id_not_bound, verifier-double contract | claim→source_url→excerpt связь | semantic-verification PASS = согласованность stored-verdict, **не** независимая оценка |
| **AUD-09** | ✅ **ИСПРАВЛЕН И ДОКАЗАН** | 47 unit-тестов, bool-safe version | legacy-адаптеры на реальных evidence-store (abcmouse/minecraft ok=True errors=0) | claims stage PASS |
| **AUD-10** | ✅ **ИСПРАВЛЕН И ДОКАЗАН** | 26 unit-тестов (+returncode guard, venv/deps-glob, pip_install_args, pip-freeze→INFRA_ERROR, интеграционная установка) | изолированные venv + requirements-glob + установка deps + full results | реальный прогон: BASELINE_FAILURE, REGRESSION=none, deps stdlib-only фиксировано |
| **Replay (P1-3)** | ✅ **ИСПРАВЛЕН (честно)** — M-1 исправлен | status-разделение, multi-layer isolation, negative-тест, deterministic fingerprint | deterministic replay + stored-verdict consistency; ложные PASS устранены | raw-http NOT_REPLAYABLE, approved-dataset MISSING — **полный HTTP→карточка путь не доказан** |

**Разделение статусов §19-2:**
- **Исправлено и доказано:** AUD-01–AUD-07, AUD-09, AUD-10 — механизмы исправлены и подтверждены.
- **PARTIAL:** AUD-08 — связь step→claim→quote→url исправлена, независимая семантическая оценка сохранённого verdict не выполнена (ограничение: запрещённые платные вызовы).
- **Исправлено, но не доказано полностью:** AUD-08 (связь доказательств исправлена, независимая семантическая оценка сохранённого verdict не выполнена — требует live платных вызовов, запрещено); Replay (P1-3) ложные PASS устранены, но сквозной путь raw-http→карточка не доказан (артефакты отсутствуют).
- **Исправлено, но не проверено:** — (replay independent verification ограничена by сохранением платных Gemini-вызовов, что запрещено).
- **Не воспроизводится:** — (raw-http NOT_REPLAYABLE — отсутствие сохранённых байтов, не ошибка механизма).
- **Осталось неисправленным:** — (нет).

**Финальный вердикт §19-2:** приёмка по дефектам AUD-01–AUD-10 **РЕКОМЕНДАВАНА** на уровне воспроизводимости и доказательности механизмов; оставшиеся MISSING/NOT_REPLAYABLE артефакты честно фиксированы и не выданы за успешную проверку. Merge/deploy НЕ выполнены.
