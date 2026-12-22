## Linux-проверка Stage 14 (arm64)
* **Дата:** 19 декабря 2026 г.
* **Среда:** Ubuntu 22.04 (`linux | arm64`, `glibc 2.35`), Python `3.10.12`, временный Node.js `v22.24.0` (распакован в `/tmp/node22` без изменения системных пакетов, Snap и запущенных сервисов; удалён после прогона).
* **Сборка и smoke-тест нативного адаптера:** `bash scripts/verify-posix-adapter.sh` (`node-gyp@13.2.0`) собрал `native/build/Release/stage14_posix_adapter.node` из `native/stage14_posix_adapter.c` и завершился со статусом `POSIX_NATIVE_SMOKE_OK` (код выхода `0`).
* **Общий прогон тестов:** `node --test --test-reporter=spec tests/*.test.mjs` — `21` тест, `21` пройден, `0` ошибок, `0` пропусков (`duration_ms: 502.97`, `EXIT_CODE=0`):
  * `tests/audit-stage14-negative.test.mjs` — 7/7 (валидация сегментов путей Windows, fail-closed в `evaluateOsPreflight`, атомарность снимка исходников, проверка семейств путей и матрицы путей, валидация HTML, арность и токен в `materializeVerifiedReleaseInput`).
  * `tests/r14-b12-b13-b15.test.mjs` — 3/3 (`R14-B12`, `R14-B13`, `R14-B15`).
  * `tests/stage14-posix-adapter-contract.test.mjs` — 3/3 (отказ на `win32`, проверка `O_NOFOLLOW` и методов дескриптора, возврат замороженного объекта операций на `linux`).
  * `tests/stage14-posix-loader.test.mjs` — 2/2 (fail-closed на `win32`, привязка валидного аддона и отклонение неполного на `linux`).
  * `tests/stage14-site-generator.test.mjs` — 6/6 (пустой каталог, детерминированные локали/sitemap/manifest, проверка `https`, фильтрация в `adaptDatasetToSiteItems`, экранирование HTML, отсортированный UTF-8 `Map`).
* **Примечания по окружению:** перед сборкой обновлены метки времени файлов (`touch`) для устранения сдвига часов после копирования с Windows; для `audit-stage14-negative.test.mjs` добавлены `scripts/deliver-release.mjs` и содержимое `src/lib/` (включая `contracts.ts`). Полный лог сохранён в `stage14-test-report.txt`.
