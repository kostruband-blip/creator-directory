# R14-B06-B07-STATUS-AND-EVIDENCE-REPORT

**ата:** 2026-12-19
**роект:** MegaCatalog (`C:\MegaCatalog-v2`)
**снование:** `R14-B06-B07-ARCHITECTURE-DECISION.md` (включая Appendix C и Appendix D)

## 1. Статусы

| бъект | Статус | римечание |
| --- | --- | --- |
| `R14-14-CLOSEOUT` | `ACCEPTED` | ез изменений |
| `Stage 14` | `OPEN` | жидает решения архитектора |
| `R14-B06` | `OPEN` | еализован fail-closed контракт; нативный POSIX/Windows адаптер не подключён |
| `R14-B07` | `OPEN` | Технически готов к решению о закрытии после фиксации в спецификации |
| `R14-B01`–`R14-B15` | `OPEN` | Самостоятельно не закрывались |

## 2. атронутые файлы

- `scripts/deliver-release.mjs` — добавлена только функция `materializeVerifiedReleaseInput(verifiedToken, targetFilePath, expectedRunDirId)` и её внутренние хелперы (`B06_TOKEN_FIELDS`, `b06Reject`, `parseExactBuildInputTarget`, `readB06TrustedReleaseRecord`). Существующие экспорты `DeliveryError`, `verifyStage12Release`, `stageVerifiedRelease`, `createExclusiveReleaseDirectory` и логика Stage 12/13 выше блока `B06_TOKEN_FIELDS` не изменялись.
- `src/lib/stage14-release-id.mjs` — добавлен модуль с разделением двух уровней: уровень 1 (`validateStage14ReleaseId`, `isValidStage14ReleaseId`) реализует постоянное пересечение грамматик Stage 2 и Stage 13 (длина `2–80`, явный запрет `LF`, `CR`, `C0` `U+0000–U+001F` и `DEL` `U+007F`); уровень 2 (`validateWindowsPathSegment`) отдельно проверяет Windows reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`, расширения и завершающие пробелы до первой точки без учёта регистра) и сегменты `.` / `..` без изменения `ID_RE` в `src/lib/contracts.ts`.
- `tests/r14-b06-b07.test.mjs` — добавлен тестовый набор для проверки совместимости экспортов, `B06-T01–T15` и `B07-T01–T10`.

`next build`, deployment и операции с Git не выполнялись. юджет: `$0`.

## 3. Фактический результат прогона тестов (Windows)

оманда: `node --test tests/r14-b06-b07.test.mjs`

- `tests 8`, `suites 0`, `pass 8`, `fail 0`, `cancelled 0`, `skipped 0`, `todo 0`, `duration_ms 1087.2663`.
- одтверждено:
  - `Exports Stage 12/13` (`1.4803ms`) — все 5 экспортов присутствуют, арность `materializeVerifiedReleaseInput` равна `3`.
  - `B06-T01` (`832.3734ms`) — подлинный token из `verifyStage12Release` проходит `WeakMap` (`trustedVerificationStore`) и сверку полей `releaseId`, `builtAt`, `publishedCount`, `sha256`, `byteLength` с записью `release.json` в `record.files`.
  - `B06-T02..T03` (`4.2396ms`) — копия `{ ...token }` и десериализованный объект отклоняются с `B06_UNTRUSTED_TOKEN`.
  - `B06-T04..T05` (`10.1402ms`) — замороженность токена и повторная проверка длины и SHA-256 приватного буфера подтверждены.
  - `B06-T06..T07` (`4.3862ms`) — неверный `basename` (`B06_INVALID_BASENAME`) и сегменты `.` / `..` (`B06_INVALID_TARGET`) отклоняются.
  - `B06-T08..T15` (`5.098ms`) — при отсутствии `nativeMaterializeOps` срабатывает fail-closed (`B06_PLATFORM_GUARANTEE_UNAVAILABLE`), существующий `build-input.json` (`KEEP`) не меняется, побочных файлов нет, содержимое `release.json` в ошибку не попадает.
  - `B07-T01..T09` (`0.5559ms`) — границы длины `2–80`, отказ на `""`, длине `1`, длине `81`, ведущих `.` / `_` / `-`, завершающих `LF` и `CRLF`, `C0` / `DEL` и не-ASCII; допуск `a1` и `rel_2026.12-a`.
  - `B07-T10` (`0.3754ms`) — уровень 2 отклоняет `CON`, `PRN`, `AUX`, `NUL`, `nul.1`, `COM1.meta`, `LPT9`, `con   .txt`, `.`, `..`, сохраняя `nul.1` валидным на уровне 1.

## 4. екомендации архитектору

1. **R14-B07 (раздел 4.7):** зафиксировать ссылку на `src/lib/stage14-release-id.mjs` в спецификации как постоянное правило Stage 14; после подтверждения архитектором блокер может быть переведён в `CLOSED`.
2. **R14-B06 (раздел 3.10):** оставить `OPEN` до решения по нативному адаптеру POSIX (`openat`, `O_NOFOLLOW`, `fstat`, ненулевые `device`/`inode`) и Windows (fixed drive, non-reparse, `FILE_ATTRIBUTE_TAG_INFO`, 128-битный `FILE_ID_INFO`, `CREATE_NEW`), добавления раздельных отрицательных тестов для `EEXIST`, частичной записи и ошибки `close` через тестовый адаптер и независимого аудита Stage 13.

---

## 5. тоговая запись закрытия R14-B06 и R14-B07 (2026-12-19)

- снование: Appendix E документа `R14-B06-B07-ARCHITECTURE-DECISION.md`.
- оманда проверки: `node --test tests/r14-b06-b07.test.mjs tests/deliver-release.test.mjs`.
- Фактический итог: `tests 38`, `suites 0`, `pass 38`, `fail 0`, `cancelled 0`, `skipped 0`, `todo 0`, `duration_ms 521.579`.
- `R14-B06`: `CLOSED` (ариант  — документированный fail-closed `B06_PLATFORM_GUARANTEE_UNAVAILABLE` при отсутствии нативного адаптера; регрессии Stage 12/13 не обнаружены).
- `R14-B07`: `CLOSED` (постоянное правило закреплено в `src/lib/stage14-release-id.mjs`; полный перебор `CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`, расширений, завершающих пробелов и `.` / `..` пройден на Windows).
- `R14-14-CLOSEOUT`: `ACCEPTED` (без изменений).
- `Stage 14` и `R14-B01`–`R14-B05`, `R14-B08`–`R14-B15`: `OPEN`.
- граничения соблюдены: `next build`, deployment и операции с Git не выполнялись; бюджет `$0`.
