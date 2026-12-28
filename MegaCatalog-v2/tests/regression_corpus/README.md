# Regression Corpus V1 — kids-6 (реальные данные production-конвейера)

Постоянный корпус реальных данных для прогонов и тестирования. Является
«датчиком» реальных входов/выходов для сквозной проверки конвейера
MegaCatalog-v2: независимой семантической проверки (AUD-08), replay,
построения карточек и регрессионных тестов.

**Корпус — это реальные данные, а не fixtures.** Запрещено использовать его
как «фиктивные» данные и запрещено выдавать за него синтетику.

## Происхождение

- Run: `20261224-155238Z` (root run `kids-6-check-06`), 6 slugs:
  `abcmouse`, `duolingo-abc`, `little-passports`, `minecraft`,
  `pbs-kids-games`, `qustodio`.
- Получен production-конвейером 2026-12-24 (batch kids-6-check-06,
 .merge PR #165 `batch/2026-12-27-kids-6-check-06`).
- Semantic assessments исходного прогона получены платной моделью
  (`gemini-3.5-flash-lite`) — это часть **исходных** данных, не воспроизводится
  бесплатно и не имитируется.

## Состав

- `raw/archive/kids-6-raw.tar.gz` — архив исходных данных (эталон).
  SHA-256: `eaf2da6a6d3e5f3d9ccde64d4dcc82ee54569b12e7a593432acce6c35267f633`
- `raw/20261224-155238Z/` — распакованные данные, 52 JSON-файла,
  проверенные на байт-в-байт идентичность архиву (8–9 файлов на slug:
  `source-materials.json`, `evidence-store-bundle.json`,
  `semantic-assessments.json`, `use-cases.json`, `stage4-dossier.json`,
  `editorial.json`, `draft-report.json`, `report.json`, у части slug —
  `dropped-claims.json`; корневой `report.json`).
- `checksums.sha256` — SHA-256 архива и всех 52 распакованных файлов.
- `verify_corpus.py` — проверка целостности: sha256 архива, повторное
  извлечение байт-в-байт == `raw/`, количество файлов, контрольные суммы.

## Проверка

```bash
python3 tests/regression_corpus/verify_corpus.py
```

## Известные ограничения корпуса (фиксируются честно)

1. **Нет raw HTTP bodies.** В прогоне-источнике тела HTTP-ответов не
   сохранялись (write_raw_http появился позже). `source-materials.json`
   содержит извлечённый текст страниц — это продукт acquisition, но не
   полные response bodies. Поэтому replay из корпуса воспроизводит
   обработку от извлечённых материалов, но НЕ от HTTP-уровня.
2. **Все 6 items — QUARANTINED** (не AUTO_APPROVED): у всех отсутствует
   supported-coverage секции pricing. Корпус не может служить источником
   approved-dataset со статусом AUTO_APPROVED без подмены статусов
   (что запрещено).
3. `semantic-assessments.json` — вердикты платной модели исходного прогона.
   Они являются входом для сравнения при независимой перепроверке, но не
   основанием для нового вердикта.

## Правила использования

- Данные корпуса не редактировать; изменения только через новый корпус
  (новая директория/архив с новой версией и checksums).
- Любое использование в прогонах фиксирует commit SHA корпуса и SHA-256
  использованных файлов.
