# INVENTORY-REPORT — Реальная инвентаризация данных MegaCatalog

**Дата инвентаризации:** 2026-11-25 (UTC)
**Репозиторий:** `kostruband-blip/creator-directory`
**Ветка:** `fix/kids-pipeline-defects-2026-12-26` (PR #162)
**Git commit инвентаризации:** `3fad3e056431e81e0465e484eb7879485f40e4c1`
**Рабочая директория:** `/tmp/tz-impl-wt` (worktree ветки PR)

---

## 1. Git commit, из которого получены данные

Все данные инвентаризации взяты из текущего checkout ветки PR #162:

- **HEAD:** `3fad3e056431e81e0465e484eb7879485f40e4c1`
- **Состояние ветки:** чистая (`git status` — нет правок)
- **PR #162:** OPEN, MERGEABLE, не слит
- **Baseline тесты до работы:** Python 285 (1 пред-существующая R415), Node 136 pass / 8 fail (пред-существующие stage14)

## 2. Полный список найденных источников данных

### 2.1 Основной источник: реальные artifacts six-cards research (kids-6)

**`kids-6-raw.tar.gz`** (168 341 байт, root repo) — archive реальных
результатов полного pipeline шести карточек kids-6-check-04
(run 2026-12-24, commit `820b758`). Содержит **70 файлов JSON**:

| Слой | Файлы | Содержимое |
|---|---|---|
| `report.json` (top-level) | 1 | Сводный отчёт по 6 slug: stage=quality_gate, reasons |
| `<slug>/gemini-runs/<run>/report.json` | 6 | candidate_id, fetch_results[16–31], duplicate_text_pages_skipped, gemini_model/usage, claims accepted/linked/unlinked, quote_match_exact/fuzzy, dropped_claims_by_reason, publishable, verification |
| `evidence-store-bundle.json` | 6 | **Sources / Evidence / Claims** — основные данные pipeline |
| `stage4-dossier.json` | 6 | schemaVersion=stage4-dossier-v1, item, sources, sourceConflicts, evidence, candidateClaims, evidenceCoverage, claimVerification, gaps |
| `semantic-assessments.json` | 6 | model, counts, assessments (вердикты семантической проверки) |
| `editorial.json` | 6 | lead, pros, tradeoffs, verdict, faq, disclosure |
| `draft-report.json` | 6 | status, publishable, supportedCount, rejectedCount, seoDecision, qualityGateDecision, indexabilityIssues, rejectedClaims, cardVersion |
| `source-materials.json` | 6 | сырые материалы источников |
| `use-cases.json` | 6 | use_cases, alternatives, missing_evidence |
| `dropped-claims.json` | 3 (little-passports, minecraft, pbs-kids-games) | отклонённые claims |

**6 slug:** abcmouse, duolingo-abc, little-passports, minecraft, pbs-kids-games, qustodio.

**Важные факты о структуре (проверены на реальных данных):**

- bundles — **legacy-формат**: `sources[]` **не имеют** `versions[]`,
  `content_hash: null`, `content_hash_status: null`; Evidence
  **не имеют** `sourceVersionId`. Claims имеют `status: "pending"`,
  `evidence_spans: []` (spans добавляет verifyClaim в реальном потоке).
- Claims привязаны к Evidence через `evidenceIds`;
- `semantic-assessments.json` содержит вердикты (entailed/inconclusive/contradicted);
- draft-report: все 6 карточек `status: QUARANTINED`, `publishable: false`.

**Размеры по slug (записи):**

| slug | sources | evidence | claims | assessments | editorial faq |
|---|---|---|---|---|---|
| abcmouse | 5 | 20 | 18 | 18 | 2 |
| duolingo-abc | 3 | 19 | 18 | 18 | 3 |
| little-passports | 4 | 34 | 32 | 32 | 3 |
| minecraft | 7 | 20 | 15 | 15 | 3 |
| pbs-kids-games | 2 | 2 | 1 | 1 | 2 |
| qustodio | 8 | 24 | 18 | 18 | 3 |
| **итого** | **29** | **119** | **102** | **102** | **16** |

### 2.2 Дополнительные реальные данные в repo

| Файл | Тип | Назначение |
|---|---|---|
| `MegaCatalog-v2/tests/data/code-org-evidence-store.json` | Test fixture | Regression-фикстура цены code.org (4 facts + 1 counter-fact), используется `test_price_classifier.py` |
| `MegaCatalog-v2/candidates.template.json` | Template | Template входных кандидатов (claims/evidence/sources для карточек) |
| `MegaCatalog-v2/DATA-CONTRACTS/examples.json` | Contract fixture | Примеры contracts (synthetic: true) |
| `MegaCatalog-v2/profiles/*.json` (4) | Config | Профили discovery (kids-products, kids-stories, music, saas) |
| `MegaCatalog-v2/docs/evidence-recovery-dryrun.json` | Report | Результаты dry-run восстановления evidence (abcmouse) |
| `MegaCatalog-v2/deploy/*.json` (3) | Config | schedule, batch-request, analytics (deploy-конфигурация) |
| `kids-6-full.txt` / `kids-6-digest.txt` | Derived text | Плоские dumps того же run (1 MB / 128 KB) — избыточно по отношению к tar.gz |

## 3. Количество файлов по категориям

| Категория | Файлов |
|---|---|
| Raw input (fetch results в report.json) | 6 (внутри report.json) |
| Research output (report.json, source-materials.json) | 12 |
| Source data (sources в bundle/dossier) | 6 (bundles) + 6 (dossiers) |
| Evidence (evidence-store-bundle.json) | 6 |
| Claims (evidence-store-bundle.json, stage4-dossier.json) | 6 + 6 |
| Validation output (semantic-assessments.json) | 6 |
| Pipeline output (draft-report.json, dropped-claims.json) | 6 + 3 |
| Card output (editorial.json, cardVersion в draft-report) | 6 |
| Test fixture (tests/data) | 1 |
| Template/contract | 2 |
| Config (profiles, deploy) | 7 |
| Derived text dumps | 2 |

## 4. Количество записей по категориям (kids-6 corpus)

- **Sources:** 29 (по slug: 5,3,4,7,2,8)
- **Evidence:** 119 (20,19,34,20,2,24)
- **Claims:** 102 (18,18,32,15,1,18), все `status: "pending"`
- **Semantic assessments:** 102
- **Editorial:** 6 (lead/pros/tradeoffs/verdict/faq)
- **Draft reports:** 6 (все QUARANTINED)
- **Top-level report:** 1 (6 entries)

## 5. Размер предполагаемого корпуса

- `kids-6-raw.tar.gz`: **168 341 байт** (70 файлов JSON).
- Проекция корпоры V1: ~170 KB (tar.gz + manifest + checksums), без
  derived text dumps (`kids-6-full.txt`/`kids-6-digest.txt` — избыточные
  дубли содержимого archive, не включаются).

## 6. Связи между источниками, Evidence, Claims и Cards

- `report.json` (research) → `evidence-store-bundle.json` (sources/evidence/claims)
  → `stage4-dossier.json` (candidateClaims с conflictingClaimIds) →
  `semantic-assessments.json` (assessments по claim id) →
  `draft-report.json` (supportedClaims, rejectedClaims, seo/qg decisions) →
  `editorial.json` (card content, indexability).
- Claim ↔ Evidence: через `claim.evidenceIds` → `evidence[].id`.
- Evidence ↔ Source: через `evidence.sourceId` → `sources[].id`.
- Claim ↔ semantic assessment: по claim id.
- Card ↔ Claims: `draft-report.cardVersion` (composed из supportedClaims).
- sourceVersionId: **отсутствует в данных** (legacy format) — проверка
  по versions[] не воспроизводится на этом наборе как production-ветка,
  но legacy-fallback (текущий full_text) — воспроизводится.

## 7. Какие данные являются полными

- **Полные:** evidence-store-bundle.json, stage4-dossier.json,
  semantic-assessments.json, draft-report.json, report.json,
  editorial.json, use-cases.json, source-materials.json, top-level
  report.json — все структурно корректные JSON, все ссылки
  (evidenceIds → evidence, sourceId → sources) валидны.
- Полные цепочки: Source → Evidence → Claim → assessment →
  draft-report → editorial.

## 8. Какие данные неполные

- **Version-механизм (Блок B ТЗ C/D):** bundles legacy — нет
  `versions[]`, `content_hash`, `sourceVersionId`. Сценарии
  sourceVersionId проверяются отдельными unit-тестами (legacy-ветка
  проверки цитат по текущему тексту воспроизводится на корпусе).
- `evidence_spans[]` на claims отсутствует (добавляется verifyClaim в
  реальном потоке; на корпусе воспроизводится через Claim Gate/Editorial
  Lint на bundle).
- Не все slug имеют dropped-claims.json (3 из 6) — это факт, не ошибка.
- Semantic-assessments без `evidence_verification`/`claim_verification`
  (эти ключи появились в коде позже этого run) — в корпусе baseline
  фиксируется фактическое состояние.

## 9. Какие реальные сценарии pipeline можно воспроизвести

| Stage | Воспроизводимо на корпусе | Entry point |
|---|---|---|
| Discovery | ❌ (требует сети/AI) | — |
| Research (fetch/Gemini) | ❌ (данные уже собраны) | — |
| Evidence extraction | ⚠️ статически (evidence в bundle) | — |
| Claims | ✅ (bundle claims) | `research_engine` структура |
| Fact Check (verifyClaim) | ✅ offline | `src/lib/fact-checker.ts` (verifyClaim) |
| Claim Gate | ✅ offline | `scripts/claim-gate.mjs` (splitSupportedClaims) |
| Editorial Lint | ✅ offline | `scripts/editorial-lint.mjs` (checkEditorialLimits) |
| Semantic verification | ✅ статически (assessments) | `semantic_verifier` (baseline) |
| Coverage diagnostics | ✅ offline | `semantic_verifier._coverage_diagnostics` |
| Evidence verification records | ✅ offline (legacy-ветка) | `semantic_verifier._verify_evidence_records` |
| Quality Gate | ⚠️ частично (структура draft-report) | — |
| Publication Gate | ⚠️ частично (cardVersion) | — |

## 10. Какие этапы пока не имеют сохранённых входов или выходов

- **Discovery / Research fetch** — нет сохранённых сырых HTTP-ответов
  (fetch_results — только метаданные: url, status, text_length).
- **Gemini raw responses** — отсутствуют (хранятся только агрегированные
  results в report.json).
- **Quality Gate / Publication Gate** — решения сохранены в
  draft-report.json, но входные контракты (reviews) не сохранены
  отдельно.

## 11. Какие тесты используют искусственные данные

- `tests/data/code-org-evidence-store.json` — фикстура (документирована
  как self-contained fixture), используется в `test_price_classifier.py`.
- `DATA-CONTRACTS/examples.json` — contract-fixture (synthetic: true).
- Все block-тесты A–D и integration — искусственные фикстуры
  (constructed dicts), не реальные данные pipeline.

## 12. Какие реальные данные сейчас вообще не покрыты тестами

- **kids-6-raw.tar.gz (70 файлов, 6 карточек)** — **не покрыты**:
  ни один существующий тест не читает эти файлы.
- report.json (fetch_results, gemini_usage, quote_match_*) — не покрыты.
- semantic-assessments.json — не покрыты (тесты строят собственные
  assessments).
- editorial.json / draft-report.json — не покрыты.
- profile-конфигурации и deploy-config — частично покрыты статически.

## 13. Какие ограничения обнаружены

1. **MC_DATA не задан** — runtime pipeline-данные (gemini-runs)
   хранятся вне repo; в данном checkout доступны только archived
   artifacts kids-6.
2. **Legacy-формат bundles** — отсутствуют version-поля; ветка
   sourceVersionId проверяется unit-тесты, не на корпусе.
3. **Отсутствуют сырые Gemini-ответы** — semantic-оценки можно
   только читать, не пересчитать.
4. **Quality/Publication Gate** — решения в draft-report, входные
   review-структуры не сохранены.
5. **Избыточные dumps** — kids-6-full.txt/kids-6-digest.txt дублируют
   archive; не включаются в корпус.
6. **Sensitive data** — проверка секретов в candidates: **не найдены**
   (API keys, tokens, пароли отсутствуют в выбранных файлах).

## 14. Утверждённый состав корпуса V1 (подтверждён пользователем)

**Raw (неизменённые оригиналы):**

- `kids-6-raw.tar.gz` → **оригинал архив сохранён** в
  `regression_corpus/raw/archive/kids-6-raw.tar.gz` (SHA-256 обязателен)
- 52 распакованных JSON-файла в
  `regression_corpus/raw/kids-6/20261224-155238Z/<slug>/gemini-runs/<run>/*.json`
- top-level `report.json` (внутри archive root)

**Утверждённые решения:**

| Компонент | Решение |
|---|---|
| 52 JSON-файла из `kids-6-raw.tar.gz` | Включить |
| `report.json` (top-level) | Включить |
| Sources — 29 | Сохранить все |
| Evidence — 119 | Сохранить все |
| Claims — 102 | Сохранить все |
| Semantic assessments — 102 | Сохранить все |
| Editorial — 6 | Сохранить все |
| Draft-reports — 6 | Сохранить все |
| `kids-6-full.txt` | Не включать |
| `kids-6-digest.txt` | Не включать |
| `package-lock`, `tsconfig` | Не включать в raw |

**Expected baseline — разделение (уточнение Б):**

1. **Observed baseline** — что фактически выдавал production pipeline
   в прогоне от 24 декабря (counts, statuses, verdicts, node-статы);
2. **Required invariants** — что система обязана сохранять и проверять
   (links Claim↔Evidence, отсутствие orphan-записей, draft statuses);
3. **Known limitations** — legacy-данные не имеют `versions[]`,
   `content_hash`, `sourceVersionId`; legacy quote-validation не
   считается универсальным эталоном правильности; mechanics
   sourceVersionId проверяются отдельными unit-фикстурами.

**Не включаются:** derived text dumps (full/digest), package-lock,
tsconfig, node_modules.

**Контрольная точка №1:** подтверждена пользователем. Корпус создан
(этапы 5–8 реализованы: runner, DATA-FLOW-MAP, baseline, тесты).
