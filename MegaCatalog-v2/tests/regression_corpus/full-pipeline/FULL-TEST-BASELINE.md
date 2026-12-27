# FULL-TEST-BASELINE — Этап 0: зафиксированное исходное состояние

**Дата:** 2026-11-25 (UTC, локальное) / запись протокола 2026-12-27
**Задание:** MEGACATALOG — полный сквозной production test на реальных данных V1

## 1. Repository и ветка

| Параметр | Значение |
|---|---|
| Repository | `kostruband-blip/creator-directory` |
| Основной checkout | `/home/user/creator-directory` |
| Ветка контекста | `arena/8ef994e3-creator-directory` |
| HEAD (основной checkout) | `acc0bf61a930addbf7caa88f0224a075c8875123` («Sync live Oracle code (SEO, i18n, theme, sticky dispatcher)») |
| Worktree (место работы) | `/tmp/tz-impl-wt` |
| Ветка worktree | `fix/kids-pipeline-defects-2026-12-26` |
| HEAD worktree | `3ee6aaa865ff67e8815454ebe3ade75828778027` |
| PR | **#162** — OPEN, MERGEABLE, `mergedAt=null` |
| Базовый commit (branch point) | `acc0bf61a930addbf7caa88f0224a075c8875123` |

## 2. Состояние рабочего дерева

**Основной checkout** (`/home/user/creator-directory`, ветка `arena/8ef994e3-creator-directory`):
- **527 изменённых файлов** (`git status`): 431 файл с реальными правками (+5933/−1968 строк),
  включая `MegaCatalog-v2/research/`, `MegaCatalog-v2/scripts/`, `MegaCatalog-v2/src/lib/`,
  корневые каталоги (`tools.json`, `sitemap.xml`, `kids-directory/`).
- **96 неучтённых файлов**.
- Это служебное состояние (синхронизация live-кода) — **не трогается** в этом задании.

**Worktree** (`/tmp/tz-impl-wt`, ветка PR #162):
- `git status` — чистый (после восстановления worktree по remote-ref).
- Все предыдущие deliverables (ТЗ H.1–H.4.2, ТЗ C/D, Regression Corpus V1) на месте.

## 3. Verсия ПО и зависимости

| Что | Версия |
|---|---|
| Python | 3.11.2 |
| Node.js | v22.22.3 |
| npm | 10.9.8 |
| зависимости (npm) | `node_modules` установлен (package.json unchanged) |
| pytest | не установлен (блоковые тесты — ручные runner; unittest для `test_*.py`) |

## 4. Доступные тестовые команды

| Командная строка | Назначение |
|---|---|
| `python3 -m unittest discover -s MegaCatalog-v2/tests -p "test_*.py"` | Python unit/integration (285 тестов) |
| `npm test` (в `MegaCatalog-v2`) | Node tests (144 теста) |
| `python3 <tests/test_block_*.py>` | Блоковые тесты A–D + интеграционные (ручной runner) |
| `python3 MegaCatalog-v2/tests/regression_corpus/runners/run_regression.py --mode integrity\|offline` | Regression Corpus V1 |
| `python3 MegaCatalog-v2/tests/regression_corpus/tests/test_corpus_*.py` | Тесты корпуса (integrity/data-flow/regression/negative) |

## 5. Результаты существующих тестов до нового прогона

| Suite | Результат |
|---|---|
| Python unittest | **285 tests, 1 failure** — пред-существующий: R415 `test_r415_item_identity_and_unique_canonical_source_urls` (`test_research_engine.ResearchEngineReworkTests`) |
| Node (`npm test`) | **136 pass / 8 fail** — пред-существующие stage14-site-generator |
| Блок A–D + интеграционные | PASS (A1–A13, B1–B13, A+B интеграция) |
| Corpus runner integrity | **PASS** — версия/manifest/SHA-256/полнота |
| Corpus tests (27) | PASS: integrity 9/9, data-flow 6/6, regression 5/5, negative 7/7 |

## 6. Состояние Regression Corpus V1

- Корпус на ветке PR #162: `MegaCatalog-v2/tests/regression_corpus/`,
  HEAD `3ee6aaa`.
- **Не принадлежит основному checkout** (`/home/user/creator-directory`) —
  доступен в worktree `/tmp/tz-impl-wt`.
- Frozen baseline: `expected/baseline.json` (observed + required invariants) —
  **не подлежит изменению**.
- raw: `raw/archive/kids-6-raw.tar.gz` + 52 JSON-файла (SHA-256 в
  `checksums.sha256`) — 6 slug: abcmouse, duolingo-abc, little-passports,
  minecraft, pbs-kids-games, qustodio.
- Corpus version 1.0.0, manifest, checksums, DATA-FLOW-MAP — на месте.

## 7. Источники реальных данных (доступные)

| Источник | Расположение | Размер | Примечание |
|---|---|---|---|
| kids-6 archive (six-cards run 2026-12-24) | worktree root `kids-6-raw.tar.gz` + corpus `raw/` | 168 KB / 52 JSON | главный production run; также в корпусе V1 |
| kids-6 derived dumps | `kids-6-full.txt` (1 MB), `kids-6-digest.txt` (128 KB) | — | плоские dumps того же run; не входят в корпус |
| code-org fixture | `MegaCatalog-v2/tests/data/code-org-evidence-store.json` | — | фикстура price_classifier (4 facts + 1 counter-fact) |
| Profiles (discovery) | `MegaCatalog-v2/profiles/*.json` (4) | — | kids-products, kids-stories, music, saas |
| Root catalog data | `tools.json` (220 KB), `collections.json`, `i18n.json`, `stacks.json`, `outreach.json`, `tool_details.json` | — | data flow public-catalog |
| Runtime-данные | `MC_DATA` не задан; `/var/lib/megacatalog` отсутствует | — | production runtime вне checkout |

## 8. Ограничения и границы тестирования

- **Не выполнять** merge, deploy, публикацию, Stage 7, повторное исследование
  шести карточек, внешние API-запросы без разрешения, платные модели.
- **Не менять** защищённые области: `src/lib/`, contracts Quality/Publication Gate,
  `hasLimitCaveat`, hooks в `build-full-cards.py`, `_site_origin()`, `MC_SITE_TITLE`,
  `research/gemini_dispatcher.py`, корень repo, ветка `server-status`,
  исторические artifacts, frozen baseline Corpus V1.
- **Не исправлять** обнаруженные дефекты до завершения диагностики и отчёта.
- Внешние этапы (Discovery fetch, Gemini research) — **BLOCKED_EXTERNAL_DEPENDENCY**
  при необходимости; использовать сохранённые реальные результаты.

**Этап 0 выполнен: ничего не изменено.** Далее — Этап 1: инвентаризация
полной актуальной выборки (`CURRENT-DATA-INVENTORY.md`).
