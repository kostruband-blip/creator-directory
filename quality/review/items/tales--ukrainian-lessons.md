# Ukrainian Lessons (tales/ukrainian-lessons)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 7-10, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 7-10, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales ukrainian-lessons approve <комментарий>
/review tales ukrainian-lessons request_revision <что исправить>
/review tales ukrainian-lessons reject <почему>
/review tales ukrainian-lessons need_more_evidence <каких данных не хватает>
/review tales ukrainian-lessons defer <почему>
/review tales ukrainian-lessons approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "ukrainian-lessons",
  "name": "Ukrainian Lessons",
  "name_en": "Ukrainian Lessons",
  "type": "podcast",
  "ages": [
    "7-10"
  ],
  "langs": [
    "uk",
    "en"
  ],
  "platforms": [
    "podcast"
  ],
  "pricing": "freemium",
  "price_en": "Free episodes, paid materials",
  "price_ru": "Бесплатные эпизоды, платные материалы",
  "price_uk": "Безкоштовні епізоди, платні матеріали",
  "ads": false,
  "offline": true,
  "url": "https://www.ukrainianlessons.com/",
  "desc_en": "Educational podcast that includes storytelling segments in Ukrainian, suitable for older children (7-10) learning the language or practicing listening skills.",
  "desc_ru": "Образовательный подкаст, включающий сегменты со сказками на украинском языке, подходящий для детей старшего возраста (7-10 лет), изучающих язык.",
  "desc_uk": "Освітній подкаст, що включає сегменти з казками українською мовою, підходить для дітей старшого віку (7-10 років), які вивчають мову.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-12-31"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Образовательный подкаст, включающий сегменты со сказками на украинском языке, подходящий для детей старшего возраста (7-10 лет), изучающих язык.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.ukrainianlessons.com/ | official_website | 200 | 2026-12-31T08:43:56Z |

## Факты и подтверждающие фрагменты
- `langs` = ["en"] — **partially_verified** «page language: en»
- `name` = "Ukrainian Lessons" — **verified** «Ukrainian Lessons: Inspiring Resources for Learning Ukrainian Language»
- `platforms` = ["web"] — **verified** «Ukrainian Lessons: Inspiring Resources for Learning Ukrainian Language»
- `type` = "website" — **partially_verified** «Ukrainian Lessons: Inspiring Resources for Learning Ukrainian Language»
- `url` = "https://www.ukrainianlessons.com/" — **verified** «Ukrainian Lessons: Inspiring Resources for Learning Ukrainian Language»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-31T08:44:19Z
- блокирует [A research_incomplete → insufficient]: required facts not confirmed: ages, pricing.type
- блокирует [F age_unconfirmed → human]: the card says ages 7-10, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-31T08:43:56Z created: 
- 2026-12-31T08:43:56Z source_added: research (research-1)
- 2026-12-31T08:43:56Z claim_added: research (research-1)
- 2026-12-31T08:43:56Z claim_added: research (research-1)
- 2026-12-31T08:43:56Z claim_added: research (research-1)
- 2026-12-31T08:43:56Z claim_added: research (research-1)
- 2026-12-31T08:43:56Z claim_added: research (research-1)
- 2026-12-31T08:43:56Z claim_added: research (research-1)
- 2026-12-31T08:43:56Z status_changed: research (research-1)
- 2026-12-31T08:44:19Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
