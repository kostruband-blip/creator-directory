# FULL-PRODUCTION-DATA-FLOW — Этап 2: фактическая production-связка скриптов

**Дата:** 2026-12-27
**Статус:** карту production-связки восстановили по коду. Указаны реальные
entry points, вызовы, аргументы, входные/выходные объекты и границы.

---

## 1. Общее: две независимые pipelines

В repo существуют **две разные production-цепочки** для **разных форматов**
и разных catalog-ов. Они **не пересекаются по данным**.

| | **Pipeline A: quality/evidence** (текущая publication-цепочка) | **Pipeline B: kids-6** (историческая research-цепочка) |
|---|---|---|
| Формат данных | `quality/evidence/<catalog>/<id>.json`, schema_version 1.0 | legacy `evidence-store-bundle.json`, stage4-dossier-v1 |
| Catalogs | creators / tales / classes | kids-products (6 slug) |
| Вход | catalog JSON (`tools.json`, `tales.json`, `classes.json`) | Discovery candidates + Gemini run |
| Orchestrator | `core/daily_update.py` | `research/automatic_pipeline.py` + `scripts/run-draft-pipeline.mjs` |
| Сторона | `core/quality/*` (Python) + `kids-directory/build_site.py` | `MegaCatalog-v2/research/*` + `MegaCatalog-v2/scripts/*` + `src/lib/*.ts` |
| Конечный результат | HTML-карточка (build_site.py) + evidence-record | draft-report + final card (build-full-cards.py) |

---

## 2. Pipeline A — quality/evidence (текущая publication-цепочка)

### 2.1 Orchestrator и run-mode

**Entry:** `core/daily_update.py main()` — `python3 core/daily_update.py run [--catalog auto|creators|tales|classes] [--count N] [--today D] [--dry-run]`

- `CATALOGS` (daily_update.py:38-65) — конфигурация каждого catalog:
  - `creators`: cmd `auto_update_directory.py`; paths tools/, quality/evidence/creators/
  - `tales`: cmd `core/replenish.py talenook --count N`; paths kids-directory/, quality/evidence/tales/
  - `classes`: cmd `core/replenish.py classes --count N`; paths kids-directory/, quality/evidence/classes/
- `run(cat, count, today, dry_run, ...)` (daily_update.py:581) — порядок этапов:

```
replenish (добавление карточек в catalog JSON)
  → research      (core/quality/research.py — observe)
  → enrich        (core/quality/enrich.py — observe)
  → factcheck     (core/quality/factcheck.py — observe)
  → publish_checks (build_site.py, validator, git diff)
  → seo_review    (core/quality/seo.py — observe)
  → quality_decision (controller — observe)
  → quality_gate  (enforced only in PRODUCTION_APPROVED)
  → discard при проблемах/dry-run (git checkout/clean catalog paths)
```

- `core/quality/pipeline.py run()` — stage-by-stage chain (stage 10):
  шаги: research → enrichment → fact_check → seo_review → quality_gate →
  human_review → monitoring. Каждый stage изолирован: ошибка
  одного stage reported, следующие продолжаются с тем, что сохранено.
- Run mode из `core/quality.json`: `observe` (default) — результаты
  пишутся в quality/evidence и отчитываются, **не решают публикацию**;
  `PRODUCTION_APPROVED` — gate enforced. Kill switch `enabled: false`.

### 2.2 Этап 1: Replenish (добавление карточек)

**Entry:** `core/replenish.py main()` — `python3 core/replenish.py <catalog> --count N [--dry-run]`
- `Adapter` (replenish.py:219) / `Tales` (458) / `Classes` (580) — по catalog.
- `run(ad, g, count, ...)` (replenish.py:668):
  - Иницирует `Gemini()` (core/gemini.py) — **внешний API** (BLOCKED для offline).
  - `g.ask_json(ad.prompt(...))` — запрос списка кандидатов (round по batch).
  - `ad.clean(r, ctx)` — валидация кандидата; невалидные → `rep["dropped"]`.
  - Проверка `check_one(ad, it, opener)` — HTTP-fetch страницы (внешний).
  - Успешные карточки добавляются в catalog JSON:
    - tales → `kids-directory/tales.json` (list_key `tales`)
    - classes → `kids-directory/classes.json` (list_key `classes`)
    - creators → `tools.json` (root, через auto_update_directory.py)
  - `write_json(self.path, self.data)` (replenish.py:168) — записывает JSON.
  - Затем `build_site.py` пересобирает HTML-страницы.

**Вход:** catalog JSON + Gemini candidates (внешний API).
**Выход:** новые записи в catalog JSON; `added/rejected/dropped` в report.
**Отклоняемые:** кандидаты, не прошедшие `clean()` (плохой URL, blocked TLD,
дубль) → `dropped`; непрочитанные страницы → warnings.

### 2.3 Этап 2: Evidence Store (storage + validator)

**Файл:** `core/quality/evidence.py` — `STORE = "quality/evidence"`.
- `new_record(catalog, item_id, ...)` (evidence.py:790) — структура
  schema_version 1.0: item_id, catalog, status, publication, created_at,
  checked_at, sources[], claims[], conflicts[], enrichment{}, reviews{},
  quality{}, history[].
- `validate_record(rec, today, path, items)` (evidence.py:283) — полная
  валидация: status в RECORD_STATUSES, claim-status в CLAIM_STATUSES,
  snippet refs `src-NNNN#sN` должны существовать, дата, секреты
  (`secret_in`), version_problem.
- `save_record(rec, root, today)` (evidence.py:985) — **validate → write**.
  Невалидная запись **никогда не записывается** (tmp-файл + os.replace).
- `load_record`, `get_record`, `catalog_ids` — чтение.
- `validate_store()` — валидация всего хранилища (used в tests/monitor).

**Вход:** готовый evidence-record (собирается stages).
**Выход:** `quality/evidence/<catalog>/<item_id>.json`.
**Отклоняемые:** невалидные записи (EvidenceError) — не записываются.

### 2.4 Этап 3: Research Engine (observe)

**Entry:** `core/quality/research.py run(catalog, ids, root, fetcher, cfg, today)`
- `research_card(rec, card, catalog, fetcher, max_pages, at)` (research.py:746):
  - `fetcher.get(url, "home")` — HTTP-fetch главной страницы (**внешний API**).
  - `pick_pages(home, max_pages-1)` — выбор подстраниц (pricing, about...).
  - `record_page(...)` (research.py:727) — каждая страница → source + snippets.
  - Извлекает факты/claims из текста (regex-based, fixed rules).
- `run()`:
  - `rec = E.get_record(...) or E.new_record(...)`, `rec["publication"]="published"`.
  - `research_card(...)` → `rec["quality"]["research"]` = {engine, at, pages[],
    blocked[], mismatches[], unconfirmed[], claims[]}.
  - `E.save_record(rec)` — запись с валидацией.
- Status: `researched` / `research_incomplete` / `research_conflict`.

**Вход:** card (URL) + fetcher (HTTP — внешний API).
**Выход:** rec.quality.research (pages, sources, claims) в evidence-record.
**Блокируется:** без внешнего fetch — `BLOCKED_EXTERNAL_DEPENDENCY`;
используем сохранённые records (36 шт.).

### 2.5 Этап 4: Enrichment (observe)

**Entry:** `core/quality/enrich.py run(catalog, ids, root, g, cfg, today)`
- `enrich_card(rec, card, ...)` — Gemini генерирует EN/RU/UK тексты
  **только из supported claims** (2 запроса на карточку — внешний API).
- Запись в `rec["enrichment"]` = {version, status, problems, texts...}.
- Status: `enriched` / `enrichment_failed` / `enrichment_review`.
- **Тексты хранятся в record, «не показываются на сайтах» (observe).**

**Вход:** rec (researched), claims.
**Выход:** rec.enrichment. **Блокируется:** без Gemini — BLOCKED_EXTERNAL.

### 2.6 Этап 5: Fact Check (observe)

**Entry:** `core/quality/factcheck.py run(catalog, ids, root, g, cfg, today)`
- Независимый Gemini-запрос (own prompt, quotes only) → предложение
  проверки; **фиксированные rules решают** VERIFIED/PARTIALLY_VERIFIED/
  UNVERIFIED/CONTRADICTED/OUTDATED/NOT_APPLICABLE.
- Запись в `rec["reviews"]["fact_check"]` = {version, status, per-statement}.
- Status claim-based; противоречия → CONTRADICTED.

**Вход:** rec.enrichment текст + claims. **Выход:** rec.reviews.fact_check.
**Блокируется:** без Gemini — BLOCKED_EXTERNAL.

### 2.7 Этап 6: SEO & Editorial Review (observe)

**Entry:** `core/quality/seo.py run(catalog, ids, root, cfg, today)`
- 9 критериев фиксированных rules: value, originality, depth, intent,
  editing, templates, factual_support, technical_seo, built page.
- **Читает built HTML-страницы** (`PAGE_PATHS`, seo.py:81-84):
  - tales → `kids-directory/t/{id}/index.html` (+ ru/, uk/)
  - classes → `kids-directory/classes/{id}/index.html` (+ ru/, uk/)
  - creators → `tools/{id}/index.html`
- Запись в `rec["reviews"]["seo"]` = {version, status, issues, scores}.
- `technical_seo` проверяет built page (title, H1, heading order, langs).

**Вход:** rec (enrichment + fact_check) + built HTML-страница.
**Выход:** rec.reviews.seo. **Блокируется:** без built page —
NO_PAGE issue (но страницы есть — все 36 карточек имеют HTML).

### 2.8 Этап 7: Quality Controller (observe / enforced)

**Entry:** `core/quality/controller.py run(catalog, ids, root, cfg, today, checks, mode)`
- `control_card(...)` — одно решение на карточку из всех checks:
  APPROVE / APPROVE_WITH_WARNINGS / NEEDS_HUMAN_REVIEW / INSUFFICIENT_DATA.
- Blocking rules, score 0-100, limited revisions.
- Запись в `rec["quality"]["controller"]` = {decision, score, blocking[], revision}.
- **Observe mode:** решение пишется и отчитывается, публикацию не остановляет.
- **PRODUCTION_APPROVED:** enforced — публикацию останавливает.

### 2.9 Этап 8: Human Review

**Файл:** `core/quality/review.py`
- `items(root)` — очередь карточек, требующих решения человека.
- Решения — через `/review` комментарии в `quality/review/decisions/`.
- `effective(rec, card, decs)` — итоговое решение (automatic + human).
- **Only safe inspection of existing data — без публикации.**

### 2.10 Этап 9: Monitoring

**Entry:** `core/quality/monitor.py run(catalog, root, fetcher, cfg, rcfg, today)`
- Перепроверка опубликованных карточек в daily run (due facts re-read).
- deep check (использует Research Engine) + light check (address only).
- Запись в `quality/monitor/{catalog}.json` — report only,
  **никогда не unpublishes**.

### 2.11 Этап 10: publish_ready (gate)

**Файл:** `core/quality/pipeline.py publish_ready(catalog, ids, root, today)`
- Читает card + evidence-record.
- Решение controller **пересчитывается заново** из stored checks
  (anti-bypass: stored decision не доверяет сам себе).
- Невалидный record → `evidence_invalid`; нет decision → не ready.
- Результат: [{id, may_publish, decision, by, reasons}].

### 2.12 Построение HTML-карточки (build_site)

**Файл:** `kids-directory/build_site.py` (tales/classes), `tools/` +
root `build_site.py` (creators).
- **Читает catalog JSON**: `tales.json`, `collections.json`,
  `i18n.json`, `site.json`, `classes.json` — **НЕ читает quality/evidence**.
- `Site.build()` — пишет HTML-страницы:
  - tales → `kids-directory/t/<id>/index.html` (+ ru/, uk/)
  - classes → `kids-directory/classes/<id>/index.html` (+ ru/, uk/)
  - creators → `tools/<id>/index.html`
- `main()` — `validate()` → build → cyrillic-EN check.
- **Ограничение:** enrichment-тексты из quality/evidence
  «не показываются на сайтах» (observe). HTML генерируется из
  catalog-JSON-полей (name, desc_en/ru/uk, url, pricing...).

### 2.13 Ключевой вывод: transition evidence-store → HTML-карточка

**Прямого transition от quality/evidence к HTML-карточке НЕ существует.**

- HTML-карты строятся из **catalog JSON** (`tales.json`/`classes.json`/
  `tools.json`) через `build_site.py`.
- `quality/evidence/` — это **параллельный quality-control store**
  (observe mode): хранит sources/claims/enrichment/reviews/quality
  для одних и тех же карточек, но **не является источником HTML**.
- Enrichment-тексты записывают в record и «не показывают на сайтах».
- **Почему 24 записи не имеют HTML-карточки (уточнение):** это
  **неверный вывод** из предварительной инвентаризации (проверяли
  только `kids-directory/classes/`). После точной проверки по
  seo.py PAGE_PATHS: **все 36 evidence-records имеют HTML-карточки**
  (tales → kids-directory/t/, classes → kids-directory/classes/,
  creators → tools/).

---

## 3. Pipeline B — kids-6 (историческая research-цепочка)

### 3.1 Discovery + Stage 4

**Entry:** `research/automatic_pipeline.py main()`
- `discover(source_path, candidate_id)` — читает legacy-источник, кладёт
  в CandidateQueue.
- `process_one()` — для одного кандидата:
  1. `fetch_page(url)` (automatic_pipeline.py:60) — HTTP-fetch (внешний API).
  2. `classify_page(page)` (`research/content_validator.py`) —
     валидация пригодности (soft-404, generic shell не идут в sources).
  3. Успешная страница → `raw_sources[]` (url, type, publisher, snippets).
  4. `fetch_results[]` — метаданные fetch (requested/final URL, statuses).
  5. `build_dossier(...)` (`research/research_engine.py:783`) —
     Stage 4 dossier: sources + content_hash (sha256 normalized full_text),
     sourceConflicts, candidateClaims, evidenceCoverage.
  6. Запись в `MC_DATA/research/<slug>/gemini-runs/<ts>/`.

### 3.2 Gemini Research (экстракция)

**Файл:** `research/gemini_pipeline.py` — `generate_content` (внешний API
через `gemini_dispatcher`).
- Экстракт claims + evidence-spans из страниц.
- Сохранение в `report.json` (gemini_model, gemini_usage,
  gemini_claims_returned, claims accepted/linked/unlinked,
  quote_match_exact/fuzzy, dropped_claims_by_reason).

### 3.3 Semantic Verification

**Файл:** `research/semantic_verifier.py`
- `verify_run_dir(run_dir, force)` — для каждого claim оценка semantic
  verdict (entailed/contradicted/inconclusive) → `semantic-assessments.json`.
- `_verify_evidence_records(bundle, assessments)` — quote validation:
  quote_validation, source_version_id, content_hash, source_independence,
  rejection_reason. Legacy-ветка: без versions[] → legacy_full_text.
- `_coverage_diagnostics` — coverage по секциям.
- `claim_verification_for_claims` — агрегированная проверка claim.
- Все чисто offline при полной оценке (assessments уже сохранены).

### 3.4 Claim Gate + Editorial Lint (draft pipeline)

**Entry:** `scripts/run-draft-pipeline.mjs`
- Читает `MC_DATA/research/<slug>/gemini-runs/<ts>/` (bundle, dossier,
  assessments, editorial, draft-report, use-cases).
- `splitSupportedClaims` (`scripts/claim-gate.mjs`) — supported/rejected.
- `checkEditorialLimits` (`scripts/editorial-lint.mjs`) — editorial
  ограничения (slop words, numbers, grounding).
- `applyClaimVerification` — привязка quote/semantic verification к claims.
- Запись `draft-report.json`: supportedClaims, rejectedClaims, seoDecision,
  qualityGateDecision, indexabilityPassed, cardVersion.

### 3.5 Final Card

**Entry:** `scripts/build-full-cards.py`
- Читает draft-report + use-cases.json (+ storefront tabs, analytics,
  catalog title, site origin — защищённые части).
- Генерирует финальный HTML-карточку из supportedClaims + editorial.
- Hooks в конце — защищённые (не трогаются).

### 3.6 Contracts (src/lib)

- `src/lib/fact-checker.ts` — `verifyClaim(claim, evidenceList, sources,
  asOfDate, semanticAssessment)` → FactCheckResult.
- `src/lib/evidence-store.ts` — EvidenceStore class.
- `src/lib/contracts.ts` — Quality Gate / Publication Gate contracts.
- **Защищённые — без правок.**

---

## 4. Таблица передачи данных между этапами (Pipeline A)

| Этап | Вход (объект/поля) | Выход | Сохранение |
|---|---|---|---|
| Replenish | catalog JSON, Gemini candidates | catalog JSON + new entries | tales.json/classes.json/tools.json |
| build_site | catalog JSON | HTML-страницы | kids-directory/, tools/ |
| Research | card URL, HTTP pages | rec.quality.research | quality/evidence/<cat>/<id>.json |
| Enrichment | rec (researched), claims | rec.enrichment (EN/RU/UK) | same record |
| Fact check | rec.enrichment, claims | rec.reviews.fact_check | same record |
| SEO review | rec + built HTML | rec.reviews.seo | same record |
| Controller | all checks | rec.quality.controller | same record |
| Human review | rec, decisions | effective decision | quality/review/decisions/ |
| Monitoring | published cards | quality/monitor/<cat>.json | report only |
| publish_ready | rec + card | may_publish decision | read-only |

## 5. Таблица передачи данных (Pipeline B — kids-6)

| Этап | Вход | Выход | Сохранение |
|---|---|---|---|
| Discovery | candidate URL | fetch_results, raw_sources | report.json, source-materials.json |
| Research Engine | raw_sources + full_text | stage4-dossier | stage4-dossier.json |
| Gemini extraction | dossier + pages | claims, evidence spans | evidence-store-bundle.json, report.json |
| Semantic verification | bundle + assessments | evidence_records, claim_verification | semantic-assessments.json |
| Claim Gate | enriched claims | supported/rejected | draft-report.json |
| Editorial Lint | editorial + claims | lint issues | draft-report.json |
| Final card | draft-report + use-cases | HTML-карточка | (final HTML) |

## 6. Недоступные участки цепочки

| Этап | Статус | Причина |
|---|---|---|
| Discovery fetch (Pipeline A: replenish HTTP) | **BLOCKED_EXTERNAL_DEPENDENCY** | внешняя сеть; используем сохранённые catalog JSON |
| Gemini research (Pipeline A: enrich/factcheck) | **BLOCKED_EXTERNAL_DEPENDENCY** | платный API; используем сохранённые records |
| Gemini research (Pipeline B) | **BLOCKED_EXTERNAL_DEPENDENCY** | сохранённые assessments/bundle |
| Human Review decisions | **NOT_TESTED (safe inspection)** | решения человека в decisions/; проверяем только существующие |
| Stage 7 (six-cards re-research) | **FORBIDDEN** | по условиям задания |
| PRODUCTION_APPROVED enforcement | **NOT_TESTED** | требует разрешения владельца; observe-режим default |

**Граница тестирования:** сквозной offline-прогон по сохранённым
реальным данным с использованием production-функций, без внешних API.

## 7. План безопасного запуска (Этап 3)

1. **Offline-валидация** quality/evidence (36 records) —
   `core/quality/evidence.py validate_record` / `validate_store`.
2. **Sквозной offline-прогон** Pipeline A stages по сохранённым records:
   research (re-validate) → enrichment (чтение stored) → factcheck
   (чтение stored) → seo (чтение stored + built HTML) → controller
   (recompute decision) → publish_ready.
3. **Sквозной offline-прогон** Pipeline B по corpus V1 (existing runner).
4. **Целостность передачи данных** — баланс INPUT→PROCESSED→REJECTED→LOST→OUTPUT.
5. **Сравнение с Corpus V1 baseline** — REGRESSION-COMPARISON.

**Этап 2 выполнен.** Контрольная точка 2: карта pipeline готова —
`FULL-PRODUCTION-DATA-FLOW.md` представлен на аудит.
