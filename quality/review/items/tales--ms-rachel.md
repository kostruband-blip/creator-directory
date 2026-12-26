# Ms. Rachel (tales/ms-rachel)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 0-3, 3-5, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 0-3, 3-5, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales ms-rachel approve <комментарий>
/review tales ms-rachel request_revision <что исправить>
/review tales ms-rachel reject <почему>
/review tales ms-rachel need_more_evidence <каких данных не хватает>
/review tales ms-rachel defer <почему>
/review tales ms-rachel approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "ms-rachel",
  "name": "Ms. Rachel",
  "name_en": "Ms. Rachel",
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
  "url": "https://www.youtube.com/@msrachel",
  "desc_en": "Official channel by educator Rachel Accurso combining English nursery rhymes, lullabies, fingerplays, and speech-focused songs for infants and toddlers aged 0–5. Free to stream on YouTube.",
  "desc_ru": "Официальный канал педагога Рейчел Аккурсо с английскими детскими песнями, колыбельными, пальчиковыми играми и речевыми упражнениями в песнях для малышей 0–5 лет. Бесплатно на YouTube.",
  "desc_uk": "Офіційний канал педагогині Рейчел Аккурсо з англійськими дитячими піснями, колисковими, пальчиковими іграми та піснями для розвитку мовлення малюків 0–5 років. Безкоштовно на YouTube.",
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
Предыдущей версии текста нет. Описание в карточке сейчас: «Официальный канал педагога Рейчел Аккурсо с английскими детскими песнями, колыбельными, пальчиковыми играми и речевыми упражнениями в песнях для малышей 0–5 лет. Бесплатно на YouTube.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.youtube.com/@msrachel | official_youtube_channel | 200 | 2026-12-22T08:39:09Z |

## Факты и подтверждающие фрагменты
- `type` = "youtube" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `url` = "https://www.youtube.com/@msrachel" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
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
- 2026-12-22T08:39:09Z created: 
- 2026-12-22T08:39:09Z source_added: research (research-1)
- 2026-12-22T08:39:09Z claim_added: research (research-1)
- 2026-12-22T08:39:09Z claim_added: research (research-1)
- 2026-12-22T08:39:09Z claim_added: research (research-1)
- 2026-12-22T08:39:09Z status_changed: research (research-1)
- 2026-12-22T08:39:17Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
