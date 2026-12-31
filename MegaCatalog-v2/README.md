# MegaCatalog-v2

Независимый каталог с доказательной подготовкой карточек и статической витриной. Проект использует Next.js/TypeScript для публичного приложения и Python/Node.js для исследования, проверки, экспорта и сборки каталога.

> Для coding-агентов обязательны правила [AGENTS.md](AGENTS.md). Корневой [README.md](../README.md) описывает другой, legacy-проект CreatorDirectory.

## С чего начать

1. [AGENTS.md](AGENTS.md) — рабочие правила coding-агента, защищённые контракты, тесты и Git/PR.
2. [docs/PRODUCT-SCOPE.md](docs/PRODUCT-SCOPE.md) — утверждённые границы продукта.
3. [docs/SECURITY-BASELINE.md](docs/SECURITY-BASELINE.md) — бюджет и базовые требования безопасности.
4. [docs/USAGE.md](docs/USAGE.md) — карта команд и безопасные способы локальной проверки.
5. [profiles/](profiles/) — тематические профили.
6. [DATA-CONTRACTS/](DATA-CONTRACTS/) — контракты данных, если задача затрагивает соответствующий этап.

Документы этапов и аудитов в `docs/` могут быть историческими записями конкретного решения или прогона. Дата, статус этапа и разрешение на действие из старого отчёта не являются текущей авторизацией. Для фактического поведения проверяйте актуальный код на `main`.

## Архитектура

| Путь | Назначение |
|---|---|
| `src/app/` | Публичное приложение и маршруты |
| `src/lib/` | Контракты, проверки фактов, композиция карточек, SEO/Quality/Publication gates и связанные модули |
| `research/` | Python-контур исследования, извлечения доказательств и подготовки досье |
| `discovery/` | Поиск кандидатов, очередь и правила Discovery |
| `scripts/` | Оркестрация, экспорт датасета, сборка статической витрины и служебные проверки |
| `profiles/` | Настройки тематики и витрины |
| `data/` | Репозиторные данные и контракты; runtime-данные могут находиться вне Git |
| `tests/` | Node.js-тесты проекта |
| `docs/` | Scope, security, usage, архитектурные и исторические отчёты |

Runtime-пути не следует угадывать по README. Они определяются фактической конфигурацией и переменными окружения, в частности `MC_ROOT`, `MC_DATA`, `MC_EXPORTS_DIR`, `MC_PROFILE` и `MC_CATALOG`. См. `scripts/paths_cfg.py` и [AGENTS.md](AGENTS.md).

## Основные стадии

1. Discovery добавляет кандидатов в очередь.
2. Research собирает страницы и формирует досье с доказательствами.
3. Semantic Verification оценивает, следует ли утверждение из цитаты.
4. Fact checking и composition формируют черновик карточки.
5. SEO Review и Quality Gate проверяют черновик.
6. Human Review и Publication Gate определяют возможность публикации.
7. Export и static-site build формируют артефакты витрины.

**Не смешивайте статусы:** кандидат, собранное досье, поддержанное утверждение, автоматически одобренный черновик, решение Human Review и опубликованная карточка — разные состояния. Проверяйте конкретные контракты и отчёты.

## Локальная разработка

Из каталога `MegaCatalog-v2/`:

```bash
npm install
npm run dev
```

Проверки:

```bash
npm run typecheck
npm test
npm run build
```

Их объединённая команда:

```bash
npm run verify:all
```

Важно: `npm test` запускает только Node.js-тесты `tests/*.test.mjs`. Он не запускает Python pytest. Python-зависимости и способ запуска Python-тестов проверяйте по текущей конфигурации проекта.

## Сборка статической витрины

CLI находится в `scripts/build-static-site.mjs`, npm-скрипт — `build:site`. Команда принимает ровно один источник: `--input <dataset.json>` либо `--export-dir <dir>`, а также обязательные `--origin` и `--out`.

Пример с JSON-датасетом:

```bash
npm run build:site -- --input ./dataset.json --origin https://catalog.example --out ./out-site
```

Пример с export directory:

```bash
npm run build:site -- --export-dir ./exported-release --origin https://catalog.example --out ./out-site
```

Выходной каталог должен быть пустым или отсутствовать. Используйте временный локальный путь, не production-папку.

## Операции с внешними эффектами

Следующие операции не являются обычными локальными проверками:

- `scripts/run-batch.sh` — batch-конвейер, который использует runtime-данные и может обращаться к внешним AI/сайтам, менять очередь и архивы, экспортировать данные и запускать deploy.
- `npm run publish:pipeline` — сквозной pipeline из кандидатов в release/export/site; изучите аргументы и побочные эффекты перед запуском.
- `npm run deploy:pages` и команды Wrangler — выкладка.
- `scripts/export-approved-dataset.mjs` и `scripts/build-full-cards.py` — операции записи экспортных/сайтовых артефактов; не считайте их read-only.

Не запускайте batch, publish, export в общие runtime-пути или deploy на production без отдельного явного разрешения пользователя. Для PR используйте изолированные временные данные и заглушки внешних команд.

## Документация

- [USAGE.md](docs/USAGE.md) — команды и безопасные режимы.
- [PRODUCT-SCOPE.md](docs/PRODUCT-SCOPE.md) — scope.
- [SECURITY-BASELINE.md](docs/SECURITY-BASELINE.md) — безопасность.
- [RELEASE-DELIVERY.md](docs/RELEASE-DELIVERY.md) — техническая документация доставки Stage 13; читать как описание реализации/ограничений, не как разрешение на публикацию.
- [STATIC-SITE-BUILD-ARCHITECTURE.md](docs/STATIC-SITE-BUILD-ARCHITECTURE.md) и [STAGE14-LINUX-VERIFY.md](docs/STAGE14-LINUX-VERIFY.md) — архитектурные и исторические материалы Stage 14; не использовать старые статусы/результаты как доказательство текущего состояния.
- [CLOUDFLARE-PAGES.md](docs/CLOUDFLARE-PAGES.md) — инструкция провайдера; production deploy требует отдельного разрешения.
