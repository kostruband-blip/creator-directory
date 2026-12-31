# Команды MegaCatalog-v2

Этот документ — краткая карта команд, сверенная с `MegaCatalog-v2/package.json`, `scripts/build-static-site.mjs`, `research/gemini_pipeline.py` и `scripts/run-batch.sh` на базовом коммите обновления документации. Перед каждым запуском проверяйте актуальные аргументы и побочные эффекты в исходном коде.

## 1. Установка и локальная разработка

Из каталога `MegaCatalog-v2/`:

```bash
npm install
npm run dev
```

Основные проверки:

```bash
npm run typecheck
npm test
npm run build
npm run verify:all
```

Фактические npm scripts из `package.json`:

| Команда | Что запускает |
|---|---|
| `npm run dev` | `next dev` |
| `npm run typecheck` | `tsc --noEmit` |
| `npm test` | `node --test tests/*.test.mjs` |
| `npm run build` | `next build` |
| `npm run verify:all` | typecheck, npm test и build последовательно |
| `npm run build:site` | `node scripts/build-static-site.mjs` |
| `npm run publish:pipeline` | `node scripts/publish-pipeline.mjs` |
| `npm run deploy:pages` | Wrangler deploy в Cloudflare Pages |

**Важно:** `npm test` не запускает Python pytest. Не считайте Python-тесты выполненными после успешного `npm test`. Способ запуска Python-тестов и зависимости определяйте по актуальным файлам проекта и среде.

## 2. Очередь кандидатов и исследование

Статистика очереди:

```bash
python -m research.gemini_pipeline stats
```

Обработка одного уже поставленного в очередь кандидата:

```bash
python -u -m research.gemini_pipeline process-one
```

Вторая команда запускает исследовательский конвейер, может обращаться к внешним сайтам и Gemini, потреблять бесплатную квоту и записывать runtime-артефакты. Запускайте её только в изолированной среде с явно заданными runtime-путями и допустимым кандидатом. Она не является read-only проверкой.

Команда legacy-пути `research.gemini_pipeline discover --source ... --id ...` предназначена для импорта одной legacy source record; не используйте её как общий современный Discovery без проверки вызываемого `collect_one()` и формата исходной записи.

Не полагайтесь на старые утверждения о конкретной модели Gemini, фиксированном пороге длины страницы или обязательном составе выходных файлов. Эти детали менялись; проверяйте текущие `research/gemini_dispatcher.py`, `research/gemini_pipeline.py` и фактические схемы артефактов.

## 3. Сборка статической витрины изолированно

CLI: `scripts/build-static-site.mjs`. Передаются ровно один входной источник и два обязательных параметра:

- `--input <dataset.json>` **или** `--export-dir <dir>`;
- `--origin <https://host>`;
- `--out <dir>`.

Пример с JSON:

```bash
npm run build:site -- --input ./dataset.json --origin https://catalog.example --out ./tmp/out-site
```

Пример с export directory:

```bash
npm run build:site -- --export-dir ./exported-release --origin https://catalog.example --out ./tmp/out-site
```

Выходной каталог должен быть пустым или отсутствовать. Не указывайте runtime- или production-папку в качестве `--out` во время обычной разработки.

## 4. Сквозной publish pipeline

`npm run publish:pipeline` требует все параметры:

```text
--candidates <file.json>
--release-id <id>
--built-at <ISO timestamp>
--export-dir <dir>
--origin <https://host>
--out <dir>
```

Команда запускает pipeline, создаёт release, экспортирует его и собирает сайт. Это операция с файловыми побочными эффектами, а не тестовая команда по умолчанию. Перед использованием прочитайте `scripts/publish-pipeline.mjs` и вызываемые модули; применяйте только к временным изолированным путям и тестовым данным.

## 5. Batch-конвейер и deploy — опасные операции

`scripts/run-batch.sh` — серверный batch-конвейер. Текущая реализация:
- использует `MC_ROOT`, `MC_DATA`, `MC_EXPORTS_DIR`, `MC_PROFILE`, `MC_CATALOG` и настройки из `/etc/megacatalog.env`;
- очищает/подготавливает runtime-состояние, добавляет кандидатов и запускает Research/Use Case/Draft pipeline;
- экспортирует датасет, строит карточки и архивирует отклонённые записи;
- при наличии `VERCEL_TOKEN` может запускать production deploy и проверку сайта.

Поэтому **не запускайте `scripts/run-batch.sh` локально или на сервере в рамках обычного PR, аудита или проверки документации**. Не пытайтесь «безопасно протестировать» его на реальных runtime-путях. Для тестов нужны временные данные и заглушки внешних процессов/деплоя.

Аналогично, `npm run deploy:pages` — реальная команда Cloudflare Pages deploy. Wrangler preview и production deployment также могут обращаться к внешнему сервису. Любая выкладка требует отдельного явного разрешения пользователя.

## 6. Правила отчётности

В результатах проверки указывайте точные команды, рабочую директорию, код выхода, количество тестов, пропуски и ограничения среды. Не заявляйте Python-тесты, production data flow, внешний API или deploy проверенными, если они фактически не запускались. См. [../AGENTS.md](../AGENTS.md).
