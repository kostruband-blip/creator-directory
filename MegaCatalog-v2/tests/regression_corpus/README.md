# MegaCatalog Regression Data Corpus V1

Постоянный, воспроизводимый тестовый корпус из **реальных данных** GitHub
checkout (real production run six-cards, 2026-12-24), подключённый к
настоящим production-обработчикам pipeline.

## Состав корпуса

| Параметр | Значение |
|---|---|
| Исходный archive | `raw/archive/kids-6-raw.tar.gz` (SHA-256 в `checksums.sha256`) |
| Raw данные | `raw/kids-6/20261224-155238Z/` — 52 JSON-файла |
| Карточки (slug) | 6: abcmouse, duolingo-abc, little-passports, minecraft, pbs-kids-games, qustodio |
| Sources / Evidence / Claims | 29 / 119 / 102 |
| Semantic assessments / Editorial / Draft | 102 / 6 / 6 |
| Вверхний отчёт | `raw/kids-6/20261224-155238Z/report.json` (6 записей) |

## Directory layout

```
regression_corpus/
├── README.md                 — это файл
├── INVENTORY-REPORT.md      — Stage-1 инвентаризация реальных данных
├── DATA-FLOW-MAP.md         — карта production data flow (Mermaid)
├── manifest.json             — canonical inventory и counts
├── checksums.sha256         — SHA-256 всех raw-файлов (archive + 52 JSON)
├── corpus-version.json      — версия корпуса и provenance
├── raw/                      — неизменяемые оригиналы (archive + JSON)
├── expected/
│   └── baseline.json         — frozen baseline: observed + required invariants
├── adapters/
│   └── corpus_adapter.py    — рабочая копия run-директории (raw не трогает)
├── runners/
│   └── run_regression.py    — regression runner
├── schemas/                 — validation schemas (bundle, assessment, draft-report)
├── reports/runs/<run_id>/   — отчёты прогонов (не перезаписываются)
└── tests/                   — integrity / data-flow / regression / negative
```

## Режимы runner

```bash
# 1. Интегритет: версия / manifest / SHA-256 / полнота
python MegaCatalog-v2/tests/regression_corpus/runners/run_regression.py --mode integrity

# 2. Полный offline-прогон: реальные входы -> production-компоненты
#    без платных API и квот (оценки берутся из реальных данных,
#    claim gate / editorial lint — чистые функции)
python MegaCatalog-v2/tests/regression_corpus/runners/run_regression.py --mode offline

# 3. External: только при явном разрешении (подключение внешних API)
python MegaCatalog-v2/tests/regression_corpus/runners/run_regression.py --mode external --allow-external
```

Exit code non-zero при любой ошибке. Прогоны никогда не перезаписывают
`raw/` или `expected/`; новые результаты — в `reports/runs/<run_id>/`.

## Производственные компоненты (без правок)

Runner использует как есть:

- `research/semantic_verifier.py` — `verify_run_dir`, `_verify_evidence_records`,
  `_coverage_diagnostics`, `claim_verification_for_claims`
- `scripts/claim-gate.mjs` — `splitSupportedClaims`
- `scripts/editorial-lint.mjs` — `checkEditorialLimits`, `applyClaimVerification`
- contracts Quality Gate / Publication Gate (защищённые, не трогаются)

Mock используется только на внешних границах (источник текста для
quote-validation берётся из реального `source-materials.json`).

## Baseline semantics (уточнение Б)

`expected/baseline.json` разделён на:

1. **observed** — что фактически выдавал production pipeline в прогоне
   от 24 декабря (counts, statuses, verdicts, node-статы);
2. **required_invariants** — что система обязана сохранять (links
   Claim↔Evidence, отсутствие orphan-записей, draft statuses);
3. **known limitations** — legacy-данные не имеют `versions[]` /
   `content_hash` / `sourceVersionId`; mechanics sourceVersionId проверяются
   отдельными unit-фикстурами, а не корпу.

## Тесты

```bash
cd MegaCatalog-v2/tests/regression_corpus
python3 tests/test_corpus_integrity.py     # 9 тестов: tamper-детекция
python3 tests/test_corpus_data_flow.py    # 6 тестов: реальный поток данных
python3 tests/test_corpus_regression.py   # 5 тестов: baseline-сравнение
python3 tests/test_corpus_negative.py     # 7 тестов: граничные условия
```

## Защита корпуса

- raw байт-в-байт (SHA-256, archive-сравнение в runner);
- runner не перезаписывает expected;
- новые прогоны в `reports/runs/<run_id>/`;
- unknown/пропущенные файлы — ошибка integrity.
