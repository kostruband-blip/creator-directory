# The Wiggles (tales/the-wiggles)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 0-3, 3-5, 5-7, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 0-3, 3-5, 5-7, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales the-wiggles approve <комментарий>
/review tales the-wiggles request_revision <что исправить>
/review tales the-wiggles reject <почему>
/review tales the-wiggles need_more_evidence <каких данных не хватает>
/review tales the-wiggles defer <почему>
/review tales the-wiggles approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "the-wiggles",
  "name": "The Wiggles",
  "name_en": "The Wiggles",
  "type": "youtube",
  "ages": [
    "0-3",
    "3-5",
    "5-7"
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
  "url": "https://www.youtube.com/@TheWiggles",
  "desc_en": "Official channel of the Australian children's music group with original songs, nursery rhymes, dance-alongs, and quiet lullabies for children aged 0–7. All channel videos are free with ads.",
  "desc_ru": "Официальный канал австралийской детской музыкальной группы с авторскими песнями, потешками, танцевальными композициями и спокойными колыбельными для детей 0–7 лет. Бесплатно с рекламой.",
  "desc_uk": "Офіційний канал австралійського дитячого музичного гурту з авторськими піснями, потішками, танцювальними композиціями та спокійними колисковими для дітей 0–7 років. Безкоштовно з рекламою.",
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
Предыдущей версии текста нет. Описание в карточке сейчас: «Официальный канал австралийской детской музыкальной группы с авторскими песнями, потешками, танцевальными композициями и спокойными колыбельными для детей 0–7 лет. Бесплатно с рекламой.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.youtube.com/@TheWiggles | official_youtube_channel | 200 | 2026-12-22T08:39:07Z |

## Факты и подтверждающие фрагменты
- `type` = "youtube" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `url` = "https://www.youtube.com/@TheWiggles" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-22T08:39:17Z
- блокирует [A research_incomplete → insufficient]: required facts not confirmed: name, ages, langs, pricing.type
- блокирует [F age_unconfirmed → human]: the card says ages 0-3, 3-5, 5-7, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-22T08:39:07Z created: 
- 2026-12-22T08:39:07Z source_added: research (research-1)
- 2026-12-22T08:39:07Z claim_added: research (research-1)
- 2026-12-22T08:39:07Z claim_added: research (research-1)
- 2026-12-22T08:39:07Z claim_added: research (research-1)
- 2026-12-22T08:39:07Z status_changed: research (research-1)
- 2026-12-22T08:39:17Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
