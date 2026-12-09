# Автопубликация каталогов на Vercel

Workflow `.github/workflows/publish_catalogs.yml` публикует новые каталоги без ручных действий.

## Что считается новым каталогом

Папка верхнего уровня, в которой есть `site.json` **без** ключа `vercel_project`.

Пример `site.json` нового каталога:

```json
{
  "site_url": "",
  "title": "PetPals",
  "vercel_names": ["petpals", "petpals-app", "petpals-guide"],
  "contact_email": "",
  "github_issues": "https://github.com/kostruband-blip/creator-directory/issues/new",
  "metrika_id": ""
}
```

`vercel_names` — желаемые имена по порядку. Если их нет, имена берутся из имени папки
(`pets-directory` → `pets`, `pets-catalog`, `pets-site`, `pets-hub`, `pets-guide`, `pets-xxxx`).

## Что делает workflow (после merge в main)

1. Создаёт проект Vercel: Root Directory = папка, Framework = Other, связь с этим репозиторием.
   Если имя проекта занято — берёт следующее.
2. Запускает первый production-деплой и ждёт статуса READY.
3. Подбирает первый свободный поддомен `<имя>.vercel.app` из того же списка.
4. Если есть секрет `YANDEX_METRIKA_TOKEN` и `metrika_id` пустой — создаёт счётчик Метрики.
5. Записывает `site_url`, `vercel_project`, `metrika_id` в `site.json`, добавляет папку в корневой `.vercelignore`.
6. Запускает `validate_*.py` и `build_site.py` в папке, коммитит в main → Vercel передеплоит с правильными canonical и sitemap.
7. Ставит проекту «Ignored Build Step», чтобы он не пересобирался от чужих коммитов.
8. Шлёт уведомление в Telegram (если заданы `TELEGRAM_BOT_TOKEN` и `TELEGRAM_CHAT_ID`).
9. Запускает `search_engines.yml`: ключ IndexNow, регистрация в Google Search Console и Яндекс.Вебмастере (если заданы секреты), отправка всех страниц в IndexNow. Подробно: [search-engines.md](search-engines.md).

Повторный запуск безопасен: уже опубликованные каталоги пропускаются, проект с той же папкой переиспользуется.

## Секреты и переменные (Settings → Secrets and variables → Actions)

| Имя | Тип | Обязательно | Откуда |
|---|---|---|---|
| `VERCEL_TOKEN` | Secret | да | vercel.com → Account Settings → Tokens |
| `VERCEL_TEAM_ID` | Variable | только для командного аккаунта | Vercel → Team Settings → General → Team ID |
| `YANDEX_METRIKA_TOKEN` | Secret | нет | OAuth-токен с правом `metrika:write` |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Secret | нет | уже используются в auto_update |

## Ручной запуск

Actions → «Publish new catalogs to Vercel» → Run workflow (поле `folder` можно оставить пустым).

## Тест без Vercel

```
python .github/scripts/test_vercel_catalog.py
```

## Лимит Vercel Hobby: 100 деплоев в сутки на весь аккаунт

Лимит общий для всех проектов аккаунта, включая `lunnye-skazki`. В него входят и превью, и сборки, отменённые Ignored Build Step.
Поэтому в `vercel.json` каждого проекта стоит `"git": {"deploymentEnabled": {"arena/**": false}}`:
ветки агентов (`arena/...`) не создают превью, деплоится только `main`. Новым каталогам это правило дописывает `vercel_catalog.py`.
