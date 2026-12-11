# Каталог без кода (шаг 5): `core/catalog.py`

Новый каталог состоит из папки с тремя файлами. Код писать не нужно:

| Файл | Что в нём |
|---|---|
| `site.json` | адрес, поля и фильтры, подборки, цвета, монетизация |
| `items.json` | сами позиции |
| `i18n.json` | тексты каталога на EN / RU / UK; общие тексты интерфейса («Открыть», «Подробнее», форма заявки, тарифы…) берутся из `core/defaults/i18n.json` и при необходимости переопределяются |

Общий сборщик `core/catalog.py` по этим файлам строит:
- главную страницу с поиском и фильтрами, страницы подборок и страницу каждой позиции на трёх языках;
- `sitemap.xml`, `robots.txt`, разметку schema.org, `hreflang`;
- `assets/data-<lang>.js`, общий `assets/app.js` и `assets/styles.css` (копируются из `core/assets/`), иконку сайта в цвете темы, `vercel.json` (Git-деплои выключены) и `.vercelignore`.

Готовый образец — `core/example/`: каталог бесплатных платформ обучения, 8 реальных сайтов, 5 полей, 3 подборки.

## Как создать новый каталог — по шагам

> Каталог можно не собирать руками: его черновик готовит фабрика, workflow «New catalog» ([catalog-factory.md](catalog-factory.md)). Ниже ручной способ.

1. Создать папку из образца (имя папки латиницей через дефис, оно же адрес):
   ```bash
   python3 core/catalog.py --new pet-shelters
   ```
2. Отредактировать `pet-shelters/site.json`: поля, подборки, цвет (раздел «site.json» ниже).
3. Заполнить `pet-shelters/items.json` реальными позициями и `pet-shelters/i18n.json` текстами.
4. Проверить и собрать:
   ```bash
   python3 core/catalog.py pet-shelters
   ```
   Если есть ошибки, сборщик перечислит их по-человечески, например «item #3 (abc): type must be one of [...]». Пока ошибки не исправлены, ничего не собирается.
5. Закоммитить папку целиком, вместе с собранными страницами, и открыть PR. Workflow **Validate config-driven catalogs** пересоберёт каталог и проверит, что страницы в PR совпадают со сборкой.
6. После слияния PR workflow **Publish new catalogs to Vercel** сам создаст проект на Vercel, подберёт адрес `*.vercel.app` и счётчик Метрики, пересоберёт страницы с настоящим адресом и зарегистрирует сайт в поисковиках.

Пересобрать все каталоги без кода: `python3 core/catalog.py --all`. Только проверить: `python3 core/catalog.py pet-shelters --check`.

## site.json

```json
{
  "engine": "core",
  "site_url": "https://pet-shelters.vercel.app",
  "vercel_names": ["pet-shelters"],
  "github_issues": "https://github.com/kostruband-blip/creator-directory/issues/new",
  "issue_label": "pet-shelters",
  "logo_icon": "paw",
  "schema_type": "Organization",
  "items": {"file": "items.json", "path": "t"},
  "fields": [
    {"id": "type", "kind": "enum", "values": ["shelter", "rescue"], "filter": "chips", "icons": {"shelter": "home", "rescue": "heart"}},
    {"id": "animals", "kind": "tags", "values": ["dogs", "cats"], "filter": "select", "card": true, "icon": "paw"},
    {"id": "volunteers", "kind": "flag", "filter": "toggle", "card": true},
    {"id": "city", "kind": "text", "card": true}
  ],
  "collections": [{"id": "cat-shelters", "icon": "heart", "rule": {"animals": "cats"}}],
  "theme": {"color": "#f7f4ef", "vars": {"--accent": "#8a4b00", "--accent-hover": "#6f3c00", "--accent-soft": "#fdf0e1"}},
  "monetization": {"enabled": true, "profile": "passive"}
}
```

| Ключ | Обязателен | Что делает |
|---|---|---|
| `engine` | да | всегда `"core"`: это признак каталога без кода |
| `site_url` | да | адрес сайта; после публикации его записывает workflow |
| `vercel_names` | нет | желаемые имена проекта на Vercel по порядку |
| `contact_email` / `github_issues` / `issue_label` | нет | куда уходят заявки из формы: на почту или в GitHub Issue с этой меткой |
| `logo_icon` | нет | иконка логотипа и favicon (список ниже) |
| `schema_type` | нет | тип schema.org страницы позиции: `CreativeWork` (по умолчанию), `Organization`, `LocalBusiness`, `SoftwareApplication`, `WebSite`… |
| `items.file` / `items.path` | нет | файл с позициями (`items.json`) и часть адреса страницы позиции (`/t/<id>/`) |
| `fields` | да | поля позиций, подробнее в таблице ниже; может быть пустым списком |
| `collections` | нет | подборки: `id`, `icon`, `rule`; в каждую должно попадать не меньше 3 позиций |
| `theme`, `monetization` | нет | как у остальных каталогов (см. `docs/core.md`), включая профили `passive` и `paid` |
| `noindex` | нет | `true`: на всех страницах появится `<meta name="robots" content="noindex">`, и поисковики уберут сайт из выдачи. Ставит обзор 60-го дня, см. [catalog-factory.md](catalog-factory.md) |
| `factory` | нет | паспорт каталога, созданного фабрикой: дата, тема, оценка темы, модели Gemini. По нему работает обзор 60/90 дней |

### Поля (`fields`)

| Вид (`kind`) | Значение в `items.json` | Фильтр (`filter`) | На карточке (`card: true`) |
|---|---|---|---|
| `enum` | одно значение из `values` | `chips` (кнопки над списком, только одно поле на каталог) или `select` | поле с `chips` — значок вверху карточки, остальные — строка с иконкой |
| `tags` | список значений из `values` | `select` | строка с иконкой: «Собаки, Кошки» |
| `flag` | `true` / `false` / `null` (неизвестно) | `toggle` — галочка «показать только с этим» | значок с названием поля, если `true` |
| `text` | короткий текст на трёх языках: `<id>_en`, `<id>_ru`, `<id>_uk` (до 80 символов) | — | внизу карточки, как цена |

Дополнительно у поля можно задать:
- `icon` — иконку строки или значка;
- `icons` — свою иконку для каждого значения поля `chips`;
- `facts: false` — не показывать поле в таблице на странице позиции;
- `required: false` — поле можно не заполнять.

Правило подборки (`rule`): `{"<поле>": значение или [значения]}`. Все условия должны выполняться одновременно:
- для `enum` — значение позиции входит в список;
- для `tags` — хотя бы одно значение совпадает;
- для `flag` — значение равно `true` или `false`.

Иконки: `app arrow book briefcase camera car check clock code coin download gift globe headphones heart home layers leaf mic moon music paw pin shield smile sparkles star tag telegram users video youtube` (файл `core/icons.py`).

## items.json

```json
{"updated": "2026-12-09", "items": [
  {"id": "happy-paws", "name": "Happy Paws", "url": "https://happypaws.example/",
   "desc_en": "...", "desc_ru": "...", "desc_uk": "...",
   "type": "shelter", "animals": ["dogs", "cats"], "volunteers": true,
   "city_en": "Kharkiv", "city_ru": "Харьков", "city_uk": "Харків",
   "name_uk": "Щасливі лапи", "featured": false}
]}
```

**Обязательные ключи:**
- `id` — латиница через дефис, станет адресом страницы;
- `name` — латиницей, показывается на английских страницах;
- `url` — только `https://`. Если ссылки пока нет, пишите `"url": ""`: вместо «Открыть» карточка покажет кнопку «Запросить в Telegram» (бот KoShorts, команда `/start req-<id>`). Другой адрес для запросов можно задать в `site.json` ключом `request_url`;
- `desc_en`, `desc_ru`, `desc_uk` — 20–460 символов; RU и UK действительно переведены, без чужих букв.

**Необязательные:**
- `name_ru` / `name_uk` — оригинальное название, на английской странице показывается под заголовком;
- `featured` — «Выбор редакции», карточка закрепляется вверху;
- `plan`, `own`, `added_at`;
- поля монетизации `affiliate_url`, `affiliate`, `commercial`.

Ключи, которых нет в `fields`, валидатор не пропустит: опечатка не превратится в молча потерянные данные.

## i18n.json

Для каждого языка (`en`, `ru`, `uk`):
- **обязательные:** `brand`, `title`, `metaDesc`, `heroTitle`, `heroSub`, `footer`;
- `fields.<id>.label`;
- `fields.<id>.all` — для `chips` и `select`, вариант «Все …»;
- `fields.<id>.values.<значение>` — для `enum` и `tags`;
- у `flag` по желанию `yes` / `no`;
- `collections.<id>.name` и `.intro` для каждой подборки;
- по желанию `faq`: `[["вопрос", "ответ"], ...]` — блок вопросов и разметка FAQ для Google;
- по желанию любые общие тексты из `core/defaults/i18n.json`. Например `itemsTitle`, `addTitle`, `tTitle` (заголовок страницы позиции; подстановки `{name}`, `{cat}`, `{brand}`) или блок `"paid"` с тарифами.

Английские тексты не должны содержать кириллицу: это проверяют и валидатор, и сборщик.

## Импорт из таблицы (Google Sheets / Excel / CSV)

Позиции не обязательно писать в `items.json` руками: можно вести таблицу и импортировать её.

**1. Получить пустую таблицу с нужными столбцами** (в ней одна строка-пример из каталога):
```bash
python3 core/catalog.py pet-shelters --check          # каталог в порядке
python3 core/importer.py pet-shelters --template pet-shelters.csv
```
Откройте `pet-shelters.csv` в Google Sheets: «Файл» → «Импорт» → «Загрузить».

**2. Заполнить таблицу.** Одна строка — одна позиция.
- **`url`** обязателен.
- **`id`** можно не заполнять: он будет создан из названия, латиницей через дефис.
- **Поля-списки** (`enum`) — значение или его подпись на любом языке: `courses`, `Courses`, `Курсы` и `Курси` подходят одинаково.
- **Несколько значений** (`tags`) — через `;`, например `Dogs; Кошки`.
- **Галочки** (`flag`) — `yes/no`, `да/нет`, `так/ні`, `1/0`; пустая ячейка = «не указано».
- **Тексты** (`text`) — три столбца: `city_en`, `city_ru`, `city_uk`.

**3. Проверить без изменений (dry run):**
```bash
python3 core/importer.py pet-shelters pet-shelters.csv --dry-run
```
Отчёт покажет, что будет добавлено, что уже есть в каталоге, что подозрительно (новая позиция на сайте, который уже есть в каталоге), и каждую ошибку с номером строки.

**4. Импортировать и собрать:**
```bash
python3 core/importer.py pet-shelters pet-shelters.csv
python3 core/catalog.py pet-shelters
```
Флаг `--update` дополнительно обновит уже существующие позиции. Меняются только непустые ячейки строки, остальное в карточке не трогается.

**Правила, которые соблюдаются всегда:**
- существующая позиция ищется по `id`, а если его нет — по ссылке (`www`, регистр букв и `/` в конце не важны);
- **существующие `id` никогда не меняются**: это адреса страниц. Если в таблице у известной ссылки другой `id`, это ошибка;
- одинаковые ссылки внутри таблицы и неизвестные столбцы — ошибка;
- если в таблице есть хоть одна ошибка или итог не проходит проверку каталога, **ничего не записывается**;
- понимает CSV через запятую, через `;` (Excel в русской или украинской локали) и TSV.

### То же самое без компьютера: workflow «Import items»
1. В Google Sheets: «Файл» → «Поделиться» → «Опубликовать в интернете» → лист → «CSV» → «Опубликовать», скопировать ссылку.
2. GitHub → [Actions → Import items](https://github.com/kostruband-blip/creator-directory/actions/workflows/import_items.yml) → «Run workflow».
3. Заполнить поля: папку каталога, ссылку на CSV. Галочка «Only show the report» включена: первый запуск только покажет отчёт (он будет в разделе Summary запуска).
4. Если отчёт в порядке, запустить ещё раз со снятой галочкой. Workflow обновит `items.json`, пересоберёт каталог и откроет pull request на проверку. Если GitHub запрещает ботам открывать PR, ветка всё равно будет отправлена, и PR можно открыть вручную. Разрешить ботам открывать PR: «Settings» → «Actions» → «General» → «Allow GitHub Actions to create and approve pull requests».

## Защита адресов: workflow «URL guard»

В каждом pull request проверяется, что ни одна опубликованная страница не исчезает: ни у каталогов, ни у CreatorDirectory. Страница может исчезнуть, если удалили позицию или изменили её `id`, а адрес уже знают Google и посетители. Если страница пропадает, проверка падает и подсказывает, какой редирект добавить в `vercel.json` каталога:

```json
"redirects": [{"source": "/:lang(ru|uk)?/t/old-id", "destination": "/:lang/t/new-id/", "permanent": true}]
```

Такой редирект закрывает сразу все три языка. Файлы подтверждения Google и Яндекса удалять нельзя никогда. Локальная проверка: `python3 .github/scripts/url_guard.py origin/main`.

## Что проверяется автоматически

- `python3 core/test_catalog.py`. Сборка образца, все страницы на трёх языках, факты, подборки, sitemap, повторная сборка даёт те же файлы. Плюс 22 типичные ошибки в данных, профили монетизации `passive` и `paid`, `--new`.
- `node core/test_catalog_js.js <папка>` (нужен `jsdom`). Карточки, которые рисует `app.js`, совпадают с карточками из Python. Проверяются фильтры-кнопки, списки, галочки, поиск, сброс, параметры в адресе и форма «Это ваш проект?».
- `python3 core/test_importer.py`. Шаблон, dry run, добавление, обновление, неизменность `id`, дубли, ошибки (ничего не записывается), CSV / TSV / `;`.
- `python3 core/test_factory.py`. Кольца Gemini и паузы, проверка ссылок, фабрика каталога целиком, обзор 60/90 дней. Всё без сети.
- `python3 .github/scripts/test_url_guard.py`. Удалённая страница без редиректа даёт ошибку, редиректы (точный, шаблон, все языки) принимаются.
- Workflow **Test catalog core** запускает все эти тесты. **Validate config-driven catalogs** проверяет каждую папку с `"engine": "core"`.

## Старые каталоги

TaleNook, WedWonders и ContentFactory Hub пока остаются на своих `build_site.py`. Общие части (заголовки, ссылки, монетизация, профили) у них уже из ядра. У них есть особенности, которых нет в общем шаблоне:
- возрастные диапазоны и предупреждение о рекламе у сказок;
- страницы идей у свадеб;
- этапы и стеки у Hub.

Перевод на общий сборщик изменил бы HTML страниц, которые уже проиндексированы. Делать его стоит только отдельным решением, по одному каталогу.
