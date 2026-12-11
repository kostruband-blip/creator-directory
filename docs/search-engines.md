# Поисковики: IndexNow, Google Search Console, Яндекс.Вебмастер

Workflow [`search_engines.yml`](https://github.com/kostruband-blip/creator-directory/actions/workflows/search_engines.yml) сообщает поисковикам о каталогах сам.
Скрипт: `.github/scripts/search_engines.py`, тест без сети: `python .github/scripts/test_search_engines.py`.

| Поисковик | Что нужно от вас | Состояние |
|---|---|---|
| **IndexNow**: Bing, Яндекс, Seznam, Naver; DuckDuckGo и Yahoo берут выдачу у Bing | ничего | работает для всех каталогов |
| **Google Search Console** | 2 секрета, часть 1 ниже, около 10 минут | включится после секретов |
| **Яндекс.Вебмастер** | 1 секрет, часть 2 ниже, около 5 минут | включится после секрета |
| **Bing Webmaster** | 1 кнопка, часть 3 ниже, после Google | вручную, один раз |

Каталоги: TaleNook, WedWonders, CreatorDirectory (корень репозитория; ContentFactory Hub переехал в него, его старый адрес только перенаправляет), а также каждый новый каталог, который публикует `publish_catalogs.yml`.

## Как это работает

- **После каждого merge в main.** Страницы каталогов, которые изменились, уходят в IndexNow.
- **Новый каталог.** `publish_catalogs.yml` сам запускает `search_engines.yml`. Тот:
  - создаёт ключ IndexNow;
  - кладёт файлы подтверждения Google и Яндекса и коммитит их;
  - ждёт деплоя Vercel;
  - подтверждает сайт, добавляет вас владельцем и отправляет `sitemap.xml`.
- **Каждый понедельник.** Повторная проверка всех сайтов. Если всё уже сделано, ничего не меняется.
- **Если задан Telegram-бот** (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`), отчёт приходит в Telegram. Если что-то не так, там будет строка с ⚠️.

> **Не удаляйте** из папок каталогов файлы `<32 символа>.txt`, `google….html` и `yandex_….html`.
> Поисковики периодически перепроверяют их. Без файла сайт теряет подтверждение.

---

## Часть 1. Google Search Console

Понадобятся Google-аккаунт (Gmail) и доступ к настройкам репозитория на GitHub.

### Шаг 1. Создайте проект Google Cloud

1. Откройте **[console.cloud.google.com/projectcreate](https://console.cloud.google.com/projectcreate)**.
   При первом входе Google попросит принять условия: поставьте галочку и нажмите **Agree and continue**.
2. **Project name:** `catalogs-seo`. Поле **Location** не трогайте.
3. Нажмите **Create**, подождите 10–20 секунд.
4. Вверху страницы, рядом с логотипом Google Cloud, должен быть выбран `catalogs-seo`. Если выбран другой проект, нажмите на название и выберите `catalogs-seo`.

Банковская карта и платный тариф не нужны: оба API бесплатные.

### Шаг 2. Включите два API

Проверяйте, что вверху выбран проект `catalogs-seo`.

1. Откройте **[Google Search Console API](https://console.cloud.google.com/apis/library/searchconsole.googleapis.com)** и нажмите синюю кнопку **Enable**.
2. Откройте **[Site Verification API](https://console.cloud.google.com/apis/library/siteverification.googleapis.com)** и тоже нажмите **Enable**.

Если вместо **Enable** написано **Manage**, этот API уже включён.

### Шаг 3. Создайте сервисный аккаунт

1. Откройте **[IAM & Admin → Service Accounts](https://console.cloud.google.com/iam-admin/serviceaccounts)** и нажмите **+ Create service account**.
2. **Service account name:** `seo-bot`. Нажмите **Create and continue**.
3. В шаге **Permissions** роль не выбирайте, нажмите **Continue**. Затем нажмите **Done**.
4. В списке появится адрес вида `seo-bot@catalogs-seo.iam.gserviceaccount.com`.

### Шаг 4. Скачайте ключ

1. Нажмите на адрес `seo-bot@…` и откройте вкладку **Keys**.
2. Нажмите **Add key → Create new key**, выберите **JSON**, затем **Create**.
3. Скачается файл `catalogs-seo-xxxxxxxx.json`. **Это пароль: никому его не отправляйте и не кладите в репозиторий.**

Если Google пишет *«Service account key creation is disabled»*, у аккаунта есть организационное ограничение (так бывает в рабочем Google Workspace). Используйте личный Gmail.

### Шаг 5. Положите секреты в GitHub

1. Откройте **[New repository secret](https://github.com/kostruband-blip/creator-directory/settings/secrets/actions/new)**.
2. Первый секрет:
   - **Name:** `GOOGLE_SA_JSON`;
   - **Secret:** откройте скачанный JSON-файл Блокнотом, нажмите `Ctrl+A`, `Ctrl+C` и вставьте всё содержимое, от `{` до `}`;
   - нажмите **Add secret**.
3. Снова откройте **[New repository secret](https://github.com/kostruband-blip/creator-directory/settings/secrets/actions/new)**. Второй секрет:
   - **Name:** `GSC_OWNER_EMAIL`;
   - **Secret:** ваш Gmail, например `name@gmail.com`;
   - нажмите **Add secret**.

   На этот адрес сайты появятся в вашем Search Console.

### Шаг 6. Запустите регистрацию

1. Откройте **[Actions → Search engines](https://github.com/kostruband-blip/creator-directory/actions/workflows/search_engines.yml)**.
2. Справа нажмите **Run workflow**. Поля оставьте как есть: `register` и `all` отмечены. Нажмите зелёную **Run workflow**.
3. Через 5–10 минут запуск станет зелёным ✅. Откройте его: внизу страницы, в **Summary**, будет список вида `kids-directory: Google — сайт подтверждён`.

### Шаг 7. Проверьте

Откройте **[search.google.com/search-console](https://search.google.com/search-console)**. В списке ресурсов (слева вверху) должны быть `https://talenook.vercel.app/`, `https://wedwonders.vercel.app/`, `https://contentfactoryhub.vercel.app/` и `https://creator-directory-chi.vercel.app/`. В разделе **Файлы Sitemap** у каждого будет `sitemap.xml`. Статус «Успешно» появляется в течение суток.

---

## Часть 2. Яндекс.Вебмастер

Понадобится аккаунт Яндекса. Удобнее тот же, где Метрика.

> Если секрета `YANDEX_WEBMASTER_TOKEN` нет, workflow пробует токен Метрики `YANDEX_METRIKA_TOKEN`.
> Он подойдёт, только если при его получении в приложении были отмечены права Вебмастера. Иначе в отчёте будет
> «у токена YANDEX_METRIKA_TOKEN нет прав Вебмастера», и нужно сделать шаги ниже.

### Шаг 1. Создайте приложение

1. Откройте **[oauth.yandex.ru/client/new](https://oauth.yandex.ru/client/new)** и войдите в Яндекс.
2. Если Яндекс спрашивает тип приложения, выберите **«Для доступа к API или отладки»**.
3. **Название сервиса:** `Catalogs Webmaster`.
4. **Почта для связи:** ваша почта.
5. В блоке **«Доступ к данным»** введите в поиск `webmaster` и отметьте **оба** права:
   - `webmaster:hostinfo`: получение информации о сайтах;
   - `webmaster:verify`: добавление сайтов и проверка прав.

   С одним `hostinfo` не будет работать ни добавление, ни карта сайта.
6. Если есть поле **Redirect URI**, впишите `https://oauth.yandex.ru/verification_code`. Для типа «для отладки» оно заполнится само.
7. Нажмите **«Создать приложение»**.

### Шаг 2. Получите токен

1. На странице приложения скопируйте **ClientID** (32 символа).
2. Вставьте в адресную строку браузера эту ссылку, заменив `ВАШ_CLIENT_ID`:

   ```
   https://oauth.yandex.ru/authorize?response_type=token&client_id=ВАШ_CLIENT_ID
   ```

3. Нажмите **«Разрешить»**. На странице появится токен, длинная строка вида `y0_AgAAAA…`. Скопируйте его.

### Шаг 3. Положите секрет в GitHub

1. Откройте **[New repository secret](https://github.com/kostruband-blip/creator-directory/settings/secrets/actions/new)**.
2. **Name:** `YANDEX_WEBMASTER_TOKEN`, **Secret:** токен. Нажмите **Add secret**.

### Шаг 4. Запустите регистрацию

Так же, как в шаге 6 части 1: **[Run workflow](https://github.com/kostruband-blip/creator-directory/actions/workflows/search_engines.yml)**. Если Google уже подключён, повторный запуск ничего у него не испортит.

### Шаг 5. Проверьте

Откройте **[webmaster.yandex.ru/sites](https://webmaster.yandex.ru/sites/)**. Сайты должны быть в списке с подтверждёнными правами. Карта сайта видна в разделе **Индексирование → Файлы Sitemap**. Яндекс обрабатывает её от нескольких часов до нескольких дней.

### Карта сайта в Яндексе

С декабря 2026 инструмент «Файлы Sitemap» в Вебмастере работает «только для чтения»: Яндекс просит указывать карту в `robots.txt`.
У всех каталогов строка `Sitemap: https://…/sitemap.xml` в `robots.txt` уже есть, `build_site.py` пишет её сам. Вручную ничего добавлять не нужно.
Когда Яндекс вернёт инструмент, workflow добавит карты сам при следующем запуске.

### Когда токен истечёт

У токена ограниченный срок жизни. Когда он перестанет работать, в Telegram придёт
`Яндекс — токен недействителен или истёк`. Повторите шаги 2–3 части 2 с тем же приложением и замените значение секрета:
откройте **[Secrets](https://github.com/kostruband-blip/creator-directory/settings/secrets/actions)** → `YANDEX_WEBMASTER_TOKEN` → **Update**.
Пока токен не обновлён, IndexNow продолжает работать, в том числе для Яндекса.

---

## Часть 3. Bing Webmaster (после части 1)

1. Откройте **[bing.com/webmasters](https://www.bing.com/webmasters)** и войдите через Google тем же Gmail.
2. На странице **My Sites** нажмите **Import** в блоке *Import your sites from GSC*. Разрешите доступ, отметьте все сайты и нажмите **Import**.
3. Сайты подтвердятся автоматически, карты сайтов перенесутся.

Для каталогов, которые появятся позже, повторите импорт. Без этого Bing всё равно получает их страницы через IndexNow.

---

## Если что-то не так

| Сообщение (Summary запуска или Telegram) | Что сделать |
|---|---|
| `Google — нет доступа (HTTP 403) … API has not been used` | Не включён API: повторите шаг 2 части 1 и подождите 5 минут |
| `Google: ключ GOOGLE_SA_JSON не подходит` | В секрет попал не весь файл. Вставьте заново всё содержимое JSON |
| `Google: секрет GSC_OWNER_EMAIL не задан` | Добавьте секрет из шага 5 части 1, иначе сайты не видны в вашем кабинете |
| `файл … ещё не на сайте, проверка будет при следующем запуске` | Vercel не успел задеплоить. Запустите workflow ещё раз через 5 минут |
| `Яндекс — нет доступа (HTTP 403)` | У приложения нет `webmaster:verify`. Добавьте право и **получите новый токен**: старый новых прав не получает |
| `Яндекс — токен недействителен или истёк` | См. «Когда токен истечёт» |
| `IndexNow HTTP 403` | Файл ключа ещё не на сайте. Через 5 минут: Run workflow, поле `register` можно снять |

Ручной запуск с параметрами:

- `folder`: только одна папка, например `kids-directory`. Значение `.` означает корень (CreatorDirectory).
- `register`: снять, если нужен только IndexNow.
- `all`: отправить в IndexNow все страницы. После первого подключения не нужно: изменения отправляются сами после каждого merge.
