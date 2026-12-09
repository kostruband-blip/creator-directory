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
6. Запускает `validate_*.py` и `build_site.py` в папке, коммитит в main. После этого `vercel_deploy.yml` передеплоит каталог с правильными canonical и sitemap.
7. Выключает каталогу деплой от Git (`"git": {"deploymentEnabled": false}` в его `vercel.json`): выкладкой занимается `vercel_deploy.yml`.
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

Лимит общий для всех проектов аккаунта, включая `lunnye-skazki` и `sonny-shepot`. В него входят превью и сборки,
отменённые Ignored Build Step. Раньше каждый push в main запускал деплой **во всех** проектах репозитория: одно слияние
стоило 4 деплоя, даже если менялись только `.github/` или документация.

**Теперь Vercel сам по Git не деплоит.** В `vercel.json` каждого проекта стоит `"git": {"deploymentEnabled": false}`,
а выкладкой занимается workflow **Deploy changed sites to Vercel** (`.github/workflows/vercel_deploy.yml`,
скрипт `.github/scripts/vercel_deploy.py`):

1. Для каждого проекта берёт коммит его последнего живого (READY) production-деплоя.
2. Смотрит, какие файлы изменились с тех пор, и оставляет только те, что проект публикует:
   у каталога — файлы его папки без его `.vercelignore`; у CreatorDirectory — всё вне папок каталогов без корневого `.vercelignore`.
3. Деплоит только проекты, у которых что-то осталось. Деплой создаётся через API из Git-коммита, как при автопубликации.

| Что изменилось | Деплоев было | Деплоев стало |
|---|---|---|
| Только `.github/`, `docs/`, `README.md`, `*.py`-скрипты сборки | 4 | 0 |
| Один каталог | 4 | 1 |
| Все каталоги и корень | 4 | 4 |

Когда запускается: при каждом push в main; после workflow, которые коммитят в main ботом (автопополнение, пересборка,
автопубликация, поисковики); раз в 2 часа для подстраховки; вручную.

**Если лимит исчерпан,** деплой помечается как «отложен», и workflow не падает. Следующий запуск (не позже чем через 2 часа)
сам выложит его, как только в лимите появится место. Ничего повторять руками не нужно.

**Лимит в каждом отчёте.** Перед деплоем скрипт считает все деплои аккаунта за 24 часа (все проекты и репозитории,
превью и отменённые сборки тоже) и пишет в отчёт запуска: сколько занято из 100, какие проекты и источники
(`git` — Git-интеграция любого репозитория) их заняли и когда по этому подсчёту освободится место. Получив отказ
Vercel, он больше не обращается к нему в этом запуске: лимит общий на аккаунт, и остальные проекты просто ждут
следующего запуска. Отклонённая попытка деплоя не создаётся и место в лимите не занимает.

**Чужие репозитории тоже тратят лимит.** Деплои через Git-интеграцию (каждый push и каждая ветка = превью, даже
отменённые Ignored Build Step) в других репозиториях того же аккаунта Vercel идут в тот же лимит. Если в отчёте
видно, что лимит заняли они, отключите там автодеплой веток: в `vercel.json` того репозитория
`"git": {"deploymentEnabled": {"main": true, "*": false}}` (только `main`) или `false` (как здесь).

**Ручной запуск:** *Actions → Deploy changed sites to Vercel → Run workflow*. Поле `force`: имена проектов или папок через
запятую (или `all`), чтобы передеплоить без изменений; галочка `dry_run` — только показать, что будет задеплоено.

**Превью-деплоев для веток и PR больше нет:** проверка PR идёт в GitHub Actions (валидаторы и сборка).

Проверить, сколько деплоев осталось: *Actions → Vercel deployment limit → Run workflow*.
