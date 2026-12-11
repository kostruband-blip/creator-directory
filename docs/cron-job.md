# Расписание через cron-job.org

Встроенное расписание GitHub (`schedule:`) в этом репозитории работало плохо. Деплой «каждые 2 часа» срабатывал раз в сутки, автопополнение в понедельник стартовало на 13 часов позже, фабрика 10 декабря не запустилась совсем. Поэтому `schedule:` из всех workflow убран. Теперь их запускает **[cron-job.org](https://cron-job.org)**: в нужное время он отправляет GitHub короткий запрос «запусти workflow».

Каждый такой workflow получил поле `scheduled`. Когда cron-job.org передаёт `"scheduled": "true"`, workflow ведёт себя как раньше по расписанию: соблюдает лимиты открытых PR, не повторяет ручные «отправить всё» и так далее.

## Шаг 1. Токен GitHub (один на все задания)

1. Откройте https://github.com/settings/personal-access-tokens/new.
2. Заполните:
   - **Token name:** `cron-job.org creator-directory`;
   - **Expiration:** самый долгий из доступных сроков. Поставьте себе напоминание продлить его.
   - **Repository access:** **Only select repositories** → `kostruband-blip/creator-directory`;
   - **Permissions → Repository permissions → Actions:** **Read and write**. Больше ничего не нужно.
3. Нажмите **Generate token** и скопируйте токен (начинается с `github_pat_`).
4. Никому его не пересылайте, в чат тоже. Он нужен только в cron-job.org.

## Шаг 2. Задания в cron-job.org

Для каждой строки таблицы: **Cronjobs → Create cronjob**.

| # | Название | Файл (в адрес) | Когда, по Киеву | Crontab (Europe/Kyiv) |
|---|---|---|---|---|
| 1 | Деплой сайтов | `vercel_deploy.yml` | каждые 2 часа, в :23 | `23 */2 * * *` |
| 2 | Новый каталог | `new_catalog.yml` | каждый день 08:23 | `23 8 * * *` |
| 3 | Пополнение каталогов | `replenish.yml` | четверг 11:17 | `17 11 * * 4` |
| 4 | CreatorDirectory +6 | `auto_update.yml` | понедельник 12:00 | `0 12 * * 1` |
| 5 | Outreach | `outreach.yml` | четверг 12:00 | `0 12 * * 4` |
| 6 | Проверка каталогов (60/90 дней) | `catalog_review.yml` | понедельник 08:41 | `41 8 * * 1` |
| 7 | Поисковики (Google, Яндекс) | `search_engines.yml` | понедельник 07:17 | `17 7 * * 1` |
| 8 | Платные места: снять истёкшие | `placements.yml` | каждый день 03:07 | `7 3 * * *`. Можно не создавать, пока платные размещения выключены. |
| 9 | Сводка сайтов в Telegram | `weekly_summary.yml` | понедельник 09:07 | `7 9 * * 1` |

### Вкладка «Common»

- **Title:** название из таблицы.
- **URL:** `https://api.github.com/repos/kostruband-blip/creator-directory/actions/workflows/ФАЙЛ/dispatches`, где вместо `ФАЙЛ` подставьте файл из таблицы. Например: `https://api.github.com/repos/kostruband-blip/creator-directory/actions/workflows/new_catalog.yml/dispatches`.
- **Execution schedule:** **Custom** → crontab из таблицы.

### Вкладка «Advanced»

- **Time zone:** `Europe/Kyiv`.
- **Request method:** `POST`.
- **Headers** (4 строки):

| Key | Value |
|---|---|
| `Accept` | `application/vnd.github+json` |
| `Authorization` | `Bearer ВАШ_ТОКЕН` |
| `X-GitHub-Api-Version` | `2022-11-28` |
| `Content-Type` | `application/json` |

- **Request body:**
  ```json
  {"ref":"main","inputs":{"scheduled":"true"}}
  ```

Нажмите **Create**.

## Шаг 3. Проверка

1. В cron-job.org нажмите у задания **«Деплой сайтов»** кнопку **Test run** / **Execute now**. Ответ должен быть **204** (это значит «принято»).
2. Откройте https://github.com/kostruband-blip/creator-directory/actions. Через 10–20 секунд там появится запуск «Deploy changed sites to Vercel» с пометкой `workflow_dispatch`.
3. Остальные задания тестовым запуском **не проверяйте**. Например, «Новый каталог» сразу создаст следующий каталог. Достаточно того, что сработал деплой: настройки у всех заданий одинаковые.

## Если ответ не 204

| Ответ | Что значит |
|---|---|
| 401 | Токен неверный или истёк. Создайте новый (шаг 1) и замените его в заголовке `Authorization` во всех заданиях. |
| 403 | У токена нет права **Actions: Read and write** или не выбран репозиторий. |
| 404 | Опечатка в адресе (имя файла) или токен не видит репозиторий. |
| 422 | Ошибка в теле запроса. Скопируйте его ещё раз точно как выше. |

Ручной запуск в GitHub (кнопка **Run workflow**) работает как раньше. Поле `scheduled` там не трогайте.
