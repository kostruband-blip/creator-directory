# Cloudflare Pages — справка по выкладке

> **Предупреждение:** команды в этом документе выполняют внешние действия. Наличие команды в документации не является разрешением на публикацию. Production deploy допускается только после отдельного явного разрешения пользователя.

## 1. Авторизация Wrangler

Команда открывает внешний поток авторизации и может сохранить credentials в локальном окружении:

```powershell
npx wrangler login
```

Не запускайте её в рамках read-only аудита или PR без необходимости и разрешения.

## 2. Локальная сборка статической папки

Из `MegaCatalog-v2/`, используя отдельную временную директорию:

```powershell
npm run build:site -- --export-dir ./exported-release --origin https://catalog.example --out ./tmp/out-site
```

Входной export должен соответствовать контракту, который принимает текущий `scripts/build-static-site.mjs`. Выходной каталог должен быть пустым или отсутствовать.

## 3. Preview и Production

Preview-команда из старой инструкции:

```powershell
npx wrangler pages deploy ./tmp/out-site --project-name mega-catalog-v2 --branch preview
```

Она всё равно обращается к Cloudflare и создаёт deployment. Запускайте её только после отдельного разрешения на Preview.

Production-команда:

```powershell
npm run deploy:pages
```

**Не запускать без отдельного явного разрешения на Production deploy.** Перед использованием проверьте текущий npm script, целевой project, credentials, branch/production semantics и содержимое собранной папки.

Для обычной проверки PR ограничьтесь локальной сборкой и тестами; не вызывайте Wrangler.
