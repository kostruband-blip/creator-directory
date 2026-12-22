# Epic (tales/epic)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales epic approve <комментарий>
/review tales epic request_revision <что исправить>
/review tales epic reject <почему>
/review tales epic need_more_evidence <каких данных не хватает>
/review tales epic defer <почему>
/review tales epic approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "epic",
  "name": "Epic",
  "name_en": "Epic",
  "type": "app",
  "ages": [
    "3-5",
    "5-7",
    "7-10"
  ],
  "langs": [
    "en"
  ],
  "platforms": [
    "web",
    "ios",
    "android"
  ],
  "pricing": "paid",
  "price_en": "Free trial, then subscription",
  "price_ru": "Пробный период, затем подписка",
  "price_uk": "Пробний період, потім підписка",
  "ads": false,
  "offline": false,
  "url": "https://www.getepic.com/",
  "desc_en": "Digital library for kids 12 and under with books, audiobooks and read-to-me titles. Free for educators; families start with a free trial before a paid subscription.",
  "desc_ru": "Цифровая библиотека для детей до 12 лет: книги, аудиокниги и книги с озвучкой. Бесплатна для педагогов, семьям даётся пробный период, затем платная подписка.",
  "desc_uk": "Цифрова бібліотека для дітей до 12 років: книжки, аудіокниги та книжки з озвученням. Безкоштовна для педагогів, родинам дається пробний період, потім платна підписка.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-11-25"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Цифровая библиотека для детей до 12 лет: книги, аудиокниги и книги с озвучкой. Бесплатна для педагогов, семьям даётся пробный период, затем платная подписка.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.getepic.com/ | official_website | 200 | 2026-12-22T08:39:22Z |

## Факты и подтверждающие фрагменты
- `author` = "Epic Kids Inc." — **partially_verified** «author: Epic Kids Inc.»
- `langs` = ["en"] — **partially_verified** «page language: en»
- `name` = "Epic" — **verified** «Instantly Access 40K+ Kids' Books & More \| Epic»
- `platforms` = ["web"] — **verified** «Instantly Access 40K+ Kids' Books & More \| Epic»
- `pricing.trial` = "free trial" — **verified** «… digital library for kids Inspire a lifetime of reading and discovery with over 40,000 high-quality books and videos. Free Trial for Families Free for Educators Explore over 40,000 books, audiobooks »
- `type` = "website" — **partially_verified** «Instantly Access 40K+ Kids' Books & More \| Epic»
- `url` = "https://www.getepic.com/" — **verified** «Instantly Access 40K+ Kids' Books & More \| Epic»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-15T21:35:52Z
- блокирует [A research_incomplete → insufficient]: required facts not confirmed: ages, pricing.type
- блокирует [F age_unconfirmed → human]: the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-15T21:18:28Z claim_added: research (research-1)
- 2026-12-15T21:18:28Z claim_added: research (research-1)
- 2026-12-15T21:18:28Z claim_added: research (research-1)
- 2026-12-15T21:18:28Z claim_added: research (research-1)
- 2026-12-15T21:18:28Z claim_added: research (research-1)
- 2026-12-15T21:18:28Z claim_added: research (research-1)
- 2026-12-15T21:18:28Z status_changed: research (research-1)
- 2026-12-15T21:18:30Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
- 2026-12-15T21:35:43Z claim_changed: research (research-1)
- 2026-12-15T21:35:52Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
- раньше: решение HUMAN_REVIEW_REQUIRED (2026-12-15T21:18:30Z)
