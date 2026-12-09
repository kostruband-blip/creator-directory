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
- `url` — только `https://`;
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

## Что проверяется автоматически

- `python3 core/test_catalog.py`. Сборка образца, все страницы на трёх языках, факты, подборки, sitemap, повторная сборка даёт те же файлы. Плюс 22 типичные ошибки в данных, профили монетизации `passive` и `paid`, `--new`.
- `node core/test_catalog_js.js <папка>` (нужен `jsdom`). Карточки, которые рисует `app.js`, совпадают с карточками из Python. Проверяются фильтры-кнопки, списки, галочки, поиск, сброс, параметры в адресе и форма «Это ваш проект?».
- Workflow **Test catalog core** запускает оба теста. **Validate config-driven catalogs** проверяет каждую папку с `"engine": "core"`.

## Старые каталоги

TaleNook, WedWonders и ContentFactory Hub пока остаются на своих `build_site.py`. Общие части (заголовки, ссылки, монетизация, профили) у них уже из ядра. У них есть особенности, которых нет в общем шаблоне:
- возрастные диапазоны и предупреждение о рекламе у сказок;
- страницы идей у свадеб;
- этапы и стеки у Hub.

Перевод на общий сборщик изменил бы HTML страниц, которые уже проиндексированы. Делать его стоит только отдельным решением, по одному каталогу.
