# Yakaboo (tales/yakaboo)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales yakaboo approve <комментарий>
/review tales yakaboo request_revision <что исправить>
/review tales yakaboo reject <почему>
/review tales yakaboo need_more_evidence <каких данных не хватает>
/review tales yakaboo defer <почему>
/review tales yakaboo approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "yakaboo",
  "name": "Yakaboo",
  "name_en": "Yakaboo",
  "type": "app",
  "ages": [
    "3-5",
    "5-7",
    "7-10"
  ],
  "langs": [
    "uk"
  ],
  "platforms": [
    "android",
    "ios"
  ],
  "pricing": "freemium",
  "price_en": "Free app, paid content",
  "price_ru": "Бесплатное приложение, платный контент",
  "price_uk": "Безкоштовний додаток, платний контент",
  "ads": false,
  "offline": true,
  "url": "https://www.yakaboo.ua/",
  "desc_en": "The largest Ukrainian bookstore platform offering a wide selection of children's audiobooks and e-books in Ukrainian. Users can purchase individual titles or access specific collections.",
  "desc_ru": "Крупнейшая украинская книжная платформа, предлагающая широкий выбор детских аудиокниг и электронных книг на украинском языке. Пользователи могут покупать отдельные книги или коллекции.",
  "desc_uk": "Найбільша українська книжкова платформа, що пропонує широкий вибір дитячих аудіокниг та електронних книг українською мовою. Користувачі можуть купувати окремі видання або колекції.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-12-25"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Крупнейшая украинская книжная платформа, предлагающая широкий выбор детских аудиокниг и электронных книг на украинском языке. Пользователи могут покупать отдельные книги или коллекции.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.yakaboo.ua/ | official_website | 200 | 2026-12-25T08:38:09Z |

## Факты и подтверждающие фрагменты
- `langs` = ["en", "ru", "uk"] — **partially_verified** «page language: en, ru, uk»
- `name` = "Yakaboo" — **verified** «YAKABOO – інтернет-магазин книг, купити книги в найбільшій онлайн-книгарні за кращими цінами в Україні»
- `platforms` = ["web"] — **verified** «YAKABOO – інтернет-магазин книг, купити книги в найбільшій онлайн-книгарні за кращими цінами в Україні»
- `type` = "website" — **partially_verified** «YAKABOO – інтернет-магазин книг, купити книги в найбільшій онлайн-книгарні за кращими цінами в Україні»
- `url` = "https://www.yakaboo.ua/" — **verified** «YAKABOO – інтернет-магазин книг, купити книги в найбільшій онлайн-книгарні за кращими цінами в Україні»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-25T08:38:26Z
- блокирует [A research_incomplete → insufficient]: required facts not confirmed: ages, pricing.type
- блокирует [F age_unconfirmed → human]: the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-25T08:38:09Z created: 
- 2026-12-25T08:38:09Z source_added: research (research-1)
- 2026-12-25T08:38:09Z claim_added: research (research-1)
- 2026-12-25T08:38:09Z claim_added: research (research-1)
- 2026-12-25T08:38:09Z claim_added: research (research-1)
- 2026-12-25T08:38:09Z claim_added: research (research-1)
- 2026-12-25T08:38:09Z claim_added: research (research-1)
- 2026-12-25T08:38:09Z claim_added: research (research-1)
- 2026-12-25T08:38:09Z status_changed: research (research-1)
- 2026-12-25T08:38:26Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
