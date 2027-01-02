# Knyzhkova Khata (tales/knyzhkova-khata)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales knyzhkova-khata approve <комментарий>
/review tales knyzhkova-khata request_revision <что исправить>
/review tales knyzhkova-khata reject <почему>
/review tales knyzhkova-khata need_more_evidence <каких данных не хватает>
/review tales knyzhkova-khata defer <почему>
/review tales knyzhkova-khata approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "knyzhkova-khata",
  "name": "Книжкова хата",
  "name_en": "Knyzhkova Khata",
  "type": "telegram",
  "ages": [
    "3-5",
    "5-7",
    "7-10"
  ],
  "langs": [
    "uk"
  ],
  "platforms": [
    "telegram"
  ],
  "pricing": "free",
  "price_en": "Free",
  "price_ru": "Бесплатно",
  "price_uk": "Безкоштовно",
  "ads": false,
  "offline": true,
  "url": "https://t.me/knyzhkovakhata",
  "desc_en": "A Telegram channel providing audio recordings of children's books and fairy tales in Ukrainian. It focuses on modern and classic literature, offering high-quality readings for children of various ages.",
  "desc_ru": "Telegram-канал, предоставляющий аудиозаписи детских книг и сказок на украинском языке. Фокусируется на современной и классической литературе, предлагая качественное чтение для детей разного возраста.",
  "desc_uk": "Telegram-канал, що надає аудіозаписи дитячих книг та казок українською мовою. Фокусується на сучасній та класичній літературі, пропонуючи якісне читання для дітей різного віку.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-12-31"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Telegram-канал, предоставляющий аудиозаписи детских книг и сказок на украинском языке. Фокусируется на современной и классической литературе, предлагая качественное чтение для детей разного возраста.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://t.me/knyzhkovakhata | official_website | 200 | 2026-12-31T08:44:00Z |

## Факты и подтверждающие фрагменты
- `type` = "telegram" — **verified** «Telegram: Contact @knyzhkovakhata»
- `url` = "https://t.me/knyzhkovakhata" — **verified** «Telegram: Contact @knyzhkovakhata»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-31T08:44:19Z
- блокирует [A research_incomplete → insufficient]: required facts not confirmed: name, ages, langs, pricing.type
- блокирует [F age_unconfirmed → human]: the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-31T08:44:00Z created: 
- 2026-12-31T08:44:00Z source_added: research (research-1)
- 2026-12-31T08:44:00Z claim_added: research (research-1)
- 2026-12-31T08:44:00Z claim_added: research (research-1)
- 2026-12-31T08:44:00Z claim_added: research (research-1)
- 2026-12-31T08:44:00Z status_changed: research (research-1)
- 2026-12-31T08:44:19Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
