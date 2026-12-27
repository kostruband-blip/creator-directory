# CURRENT-DATA-INVENTORY — Этап 1: инвентаризация полной актуальной выборки

**Дата:** 2026-12-27
**Проверенные источники:** server storage, GitHub checkout (main + worktree),
root data, MegaCatalog-v2 data, research artifacts, quality evidence.

## 1. Проверка server storage

| Расположение | Результат |
|---|---|
| `/var/lib/megacatalog` | **отсутствует** |
| `~/MegaCatalog-v2` | **отсутствует** |
| `MC_DATA` (env) | **не задан** |

**Вывод:** production runtime-хранилище вне git-checkout недоступно.
Данные доступны только как committed artifacts в репозитории.

## 2. Наборы данных — полный перечень

### 2.1 Набор A — Regression Corpus V1 (kids-6, historical baseline)

| Параметр | Значение |
|---|---|
| Расположение | `MegaCatalog-v2/tests/regression_corpus/` (worktree `fix/kids-pipeline-defects-2026-12-26`, HEAD `3ee6aaa`) |
| Файлов | 53 raw (archive + 52 JSON) + manifest/checksums/baseline/tests |
| Объектов | 6 карточек (slug): abcmouse, duolingo-abc, little-passports, minecraft, pbs-kids-games, qustodio |
| Подкатегории | Sources 29, Evidence 119, Claims 102, Semantic assessments 102, Editorial 6, Draft reports 6 |
| run_id | `20261224-155238Z` (run 2026-12-24) |
| Источник commit | `820b758` (merge PR #161, six-cards check-04) |
| schema/format | legacy evidence-store-bundle (sources/evidence/claims), stage4-dossier-v1, semantic-assessments |
| Полнота | **Полный** (завершённый run, все этапы сохранены) |
| Control sums | **есть** (SHA-256 в checksums.sha256) |
| Offline-прогон | **да** (runner, integrity/offline) |
| Примечание | **Historical baseline — НЕ замена актуальной выборки** (ТЗ §4) |

### 2.2 Набор B — Current production evidence-store (quality/evidence)

**Ключевой текущий набор.** Связан с publication-pipeline (classes/creators/tales),
не с kids-6 research pipeline.

| Параметр | Значение |
|---|---|
| Расположение | `quality/evidence/{classes,creators,tales}/*.json` |
| Файлов | **36** (classes 12, creators 9, tales 15) |
| Объектов | **36 карточек** (item_id), 55 sources, 190 claims, 1 conflict |
| schema_version | **1.0** (одинаков для всех) |
| Поля (record) | schema_version, item_id, catalog, status, publication, created_at, checked_at, sources[], claims[], conflicts[], enrichment[], reviews[], quality{}, history[] |
| Поля (source) | id, url, title, type, retrieved_at, last_checked_at, http_status, final_url |
| Поля (claim) | claim_id, field, value, status, source_ids[], evidence[], checked_at, confidence, notes |
| Поля (quality) | research{engine,at,pages[],blocked[]}, controller{...} |
| statuses | research_incomplete 23, enriched 9, researched 3, research_conflict 1 |
| publication | **published** для всех 36 |
| Даты запусков | **9 разных запусков**: 2026-12-15 (6+1), 2026-12-22 (5), 2026-12-23 (4+1), 2026-12-24 (6), 2026-12-25 (5), 2026-12-26 (5+1) |
| Control sums | **нет** (необязательный набор, не защищённый) |
| Offline-прогон | **да** (JSON, self-contained) |
| Связь с карточками | 12/36 имеют HTML-карточки в `kids-directory/classes/`; 24 (creators/tales) — **без HTML-карточки** в repo |
| run_id | нет явного run_id — набор агрегиран по `created_at`/`checked_at` |

**Важно:** это **разные запуски** — не объединяются с kids-6. Данные
quality/evidence — текущее состояние publication pipeline, kids-6 —
исторический research run. Искусственная целостность между ними **не создаётся**.

### 2.3 Набор C — kids-directory карточки (published cards)

| Параметр | Значение |
|---|---|
| Расположение | `kids-directory/{classes,games,best}/` |
| Файлов | **~44 HTML-карточки** (classes 43 dirs + games index + best) |
| Объектов | HTML-страницы карточек (index.html в каждом dir) |
| Связь | 12 карточек соответствуют quality/evidence (classes) |
| run_id | нет (static site) |
| Полнота | остаточная — созданы для части evidence-items |

### 2.4 Набор D — Root catalog data (public-catalog pipeline)

| Файл | Объекты | Примечание |
|---|---|---|
| `tools.json` (220 KB) | 159 tools, 12 categories, updated_at 2026-12-24 | catalog entries |
| `collections.json` (34 KB) | 1 dict | collections |
| `i18n.json` (37 KB) | локали | i18n |
| `stacks.json` (10 KB) | stacks | stack pages |
| `outreach.json` (7 KB) | 1 dict | outreach |
| `tool_details.json` (5 KB) | 1 dict (contentfactory-ai) | tool details |
| `tools.schema.json` | schema | validation |

Раздел pipeline: **public-catalog** (не kids research). Доступен offline.

### 2.5 Набор E — MegaCatalog-v2 конфигурация/фикстуры

| Файл | Объекты | Примечание |
|---|---|---|
| `MegaCatalog-v2/profiles/*.json` (4) | kids-products, kids-stories, music, saas | discovery profiles |
| `MegaCatalog-v2/tests/data/code-org-evidence-store.json` | 4 facts + 1 counter-fact | fixture price_classifier |
| `MegaCatalog-v2/DATA-CONTRACTS/examples.json` | contract sample (synthetic: true) | contracts |
| `MegaCatalog-v2/deploy/*.json` (3) | schedule, batch-request, analytics | deploy config |
| `MegaCatalog-v2/candidates.template.json` | 1 template item (ffmpeg) | candidate template |
| `MegaCatalog-v2/docs/evidence-recovery-dryrun.json` | recovery dry-run (abcmouse) | recovery test |

### 2.6 Набор F — derived dumps (kids-6, избыточные)

| Файл | Размер | Примечание |
|---|---|---|
| `kids-6-full.txt` (1 MB) | 52 FULL-записи | плоской dump archive |
| `kids-6-digest.txt` (128 KB) | report.json выписки | плоской dump |

Избыточные дубли Набора A — **не входят в корпус** (решение пользователя).

## 3. Какие наборы относятся к одному запуску

| Запуск | Наборы |
|---|---|
| kids-6 research run `20261224-155238Z` (2026-12-24, commit 820b758) | Набор A (+ F как dumps) |
| quality/evidence runs: 9 запусков 2026-12-15 → 2026-12-26 | Набор B (часть), Набор C (часть HTML) |
| public-catalog: 2026-12-24 | Набор D |

**Наборы A и B — разные запуски, разные pipelines (research vs publication),
разные форматы (legacy bundle vs schema-1.0 record). Не комбинируются.**

## 4. Недостающие данные (явно обозначены)

1. **Production runtime storage** (`/var/lib/megacatalog`, `MC_DATA`) —
   недоступно. Используем committed artifacts.
2. **Raw HTTP/fetch artifacts** — не сохраняются отдельно; fetch_results
   (URL, status, text_length) есть внутри report.json Набора A,
   full_text — в source-materials.json.
3. **Gemini raw outputs** — сохранены только агрегированные результаты
   (report.json: model/usage/claims counts), не сырые ответы.
4. **Discovery raw candidates** — profiles дают профили, сам список
   кандидатов не сохранён (только для kids-6 через report.json).
5. **Human Review артефакты** (reviews[] пустые в Наборе B, enrichment[]
   пустые) — этап human enrichment не выполнен для большинства карточек.
6. **SEO Review артефакты** — в kids-6 есть seoDecision в draft-report;
   в quality/evidence SEO-раздел отсутствует.

## 5. Выборка для сквозного прогона (решение)

**Полная актуальная выборка = Набор B (quality/evidence, 36 карточек,
9 запусков) + Набор A (kids-6, 6 карточек, historical baseline)**.

- Набор B — **текущая актуальная выборка** publication pipeline (36 карточек,
  55 sources, 190 claims, schema 1.0). Это «актуальное состояние системы».
- Набор A — исторический контрольный baseline для сравнения (Corpus V1,
  frozen, неизменён).

**Обоснование полноты:** все доступные committed datasources осмотрены;
runtime-хранилище вне repo отсутствует (ограничение фиксировано);
каких данных не хватает — перечислено в §4. Объединение разных запусков
в единую цепочку не делается.

## 6. Возможность offline-прогона

| Набор | Offline |
|---|---|
| A (kids-6) | да — runner + production функции |
| B (quality/evidence) | да — self-contained JSON, валидация связей |
| C (HTML-карты) | да — статический анализ |
| D (root catalog) | да — статическая валидация |
| Discovery fetch / Gemini research | **Нет** — BLOCKED_EXTERNAL_DEPENDENCY |

**Этап 1 выполнен.** Контрольная точка 1: инвентаризация завершена —
`CURRENT-DATA-INVENTORY.md` представлен на аудит. Далее — Этап 2
( карта production-связки скриптов) по подтверждению.
