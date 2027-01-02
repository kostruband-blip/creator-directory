# Little Baby Bum (tales/little-baby-bum)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 0-3, 3-5, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 0-3, 3-5, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales little-baby-bum approve <комментарий>
/review tales little-baby-bum request_revision <что исправить>
/review tales little-baby-bum reject <почему>
/review tales little-baby-bum need_more_evidence <каких данных не хватает>
/review tales little-baby-bum defer <почему>
/review tales little-baby-bum approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "little-baby-bum",
  "name": "Little Baby Bum",
  "name_en": "Little Baby Bum",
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
  "url": "https://www.youtube.com/@LittleBabyBum",
  "desc_en": "Official YouTube channel featuring 3D-animated English classic nursery rhymes, learning songs, and gentle lullaby compilations for babies and preschoolers aged 0–5. Free with ads on YouTube.",
  "desc_ru": "Официальный канал на YouTube с 3D-анимированными классическими английскими детскими песнями, обучающими рифмами и сборниками колыбельных для малышей 0–5 лет. Бесплатно с рекламой.",
  "desc_uk": "Офіційний канал на YouTube із 3D-анімованими класичними англійськими дитячими піснями, навчальними віршиками та добірками колискових для малюків 0–5 років. Безкоштовно з рекламою.",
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
Предыдущей версии текста нет. Описание в карточке сейчас: «Официальный канал на YouTube с 3D-анимированными классическими английскими детскими песнями, обучающими рифмами и сборниками колыбельных для малышей 0–5 лет. Бесплатно с рекламой.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.youtube.com/@LittleBabyBum | official_youtube_channel | 200 | 2026-12-22T08:39:05Z |

## Факты и подтверждающие фрагменты
- `type` = "youtube" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `url` = "https://www.youtube.com/@LittleBabyBum" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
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
- 2026-12-22T08:39:05Z created: 
- 2026-12-22T08:39:05Z source_added: research (research-1)
- 2026-12-22T08:39:05Z claim_added: research (research-1)
- 2026-12-22T08:39:05Z claim_added: research (research-1)
- 2026-12-22T08:39:05Z claim_added: research (research-1)
- 2026-12-22T08:39:05Z status_changed: research (research-1)
- 2026-12-22T08:39:17Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
