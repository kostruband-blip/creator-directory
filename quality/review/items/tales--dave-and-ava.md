# Dave and Ava (tales/dave-and-ava)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 0-3, 3-5, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 0-3, 3-5, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales dave-and-ava approve <комментарий>
/review tales dave-and-ava request_revision <что исправить>
/review tales dave-and-ava reject <почему>
/review tales dave-and-ava need_more_evidence <каких данных не хватает>
/review tales dave-and-ava defer <почему>
/review tales dave-and-ava approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "dave-and-ava",
  "name": "Dave and Ava",
  "name_en": "Dave and Ava",
  "type": "youtube",
  "ages": [
    "0-3",
    "3-5"
  ],
  "langs": [
    "en"
  ],
  "platforms": [
    "youtube"
  ],
  "pricing": "free",
  "price_en": "Free on YouTube with ads",
  "price_ru": "Бесплатно на YouTube с рекламой",
  "price_uk": "Безкоштовно на YouTube з рекламою",
  "ads": true,
  "offline": false,
  "url": "https://www.youtube.com/@daveandava",
  "desc_en": "Official channel of the Lviv-based Ukrainian animation studio featuring English nursery rhymes, counting songs, and bedtime lullabies for kids aged 0–5. Free to watch on YouTube with ads.",
  "desc_ru": "Официальный канал львовской украинской студии анимации с английскими потешками, счётом в песнях и колыбельными для детей 0–5 лет. Видео доступны бесплатно на YouTube с рекламой.",
  "desc_uk": "Офіційний канал львівської української студії анімації з англійськими потішками, піснями про лічбу та колисковими для дітей 0–5 років. Усі відео доступні безкоштовно на YouTube з рекламою.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-12-22",
  "songs": [
    "lullabies",
    "kids"
  ]
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Официальный канал львовской украинской студии анимации с английскими потешками, счётом в песнях и колыбельными для детей 0–5 лет. Видео доступны бесплатно на YouTube с рекламой.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.youtube.com/@daveandava | official_youtube_channel | 200 | 2026-12-22T08:39:03Z |

## Факты и подтверждающие фрагменты
- `type` = "youtube" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `url` = "https://www.youtube.com/@daveandava" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-22T08:39:17Z
- блокирует [A research_incomplete → insufficient]: required facts not confirmed: name, ages, langs, pricing.type
- блокирует [F age_unconfirmed → human]: the card says ages 0-3, 3-5, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-22T08:39:03Z created: 
- 2026-12-22T08:39:03Z source_added: research (research-1)
- 2026-12-22T08:39:03Z claim_added: research (research-1)
- 2026-12-22T08:39:03Z claim_added: research (research-1)
- 2026-12-22T08:39:03Z claim_added: research (research-1)
- 2026-12-22T08:39:03Z status_changed: research (research-1)
- 2026-12-22T08:39:17Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
