# Malecha TV (tales/malecha-tv)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 0-3, 3-5, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 0-3, 3-5, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales malecha-tv approve <комментарий>
/review tales malecha-tv request_revision <что исправить>
/review tales malecha-tv reject <почему>
/review tales malecha-tv need_more_evidence <каких данных не хватает>
/review tales malecha-tv defer <почему>
/review tales malecha-tv approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "malecha-tv",
  "name": "Малеча TV",
  "name_en": "Malecha TV",
  "type": "youtube",
  "ages": [
    "0-3",
    "3-5"
  ],
  "langs": [
    "uk"
  ],
  "platforms": [
    "youtube"
  ],
  "pricing": "free",
  "price_en": "Free",
  "price_ru": "Бесплатно",
  "price_uk": "Безкоштовно",
  "ads": true,
  "offline": false,
  "url": "https://www.youtube.com/@MalechaTV",
  "desc_en": "Ukrainian channel offering a variety of children's songs, lullabies, and educational videos designed for early childhood development.",
  "desc_ru": "Украинский канал, предлагающий разнообразные детские песни, колыбельные и образовательные видео для раннего развития детей.",
  "desc_uk": "Український канал, що пропонує різноманітні дитячі пісні, колискові та освітні відео для раннього розвитку дітей.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-12-28",
  "songs": [
    "lullabies",
    "kids"
  ]
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Украинский канал, предлагающий разнообразные детские песни, колыбельные и образовательные видео для раннего развития детей.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.youtube.com/@MalechaTV | official_youtube_channel | 200 | 2026-12-28T08:38:07Z |

## Факты и подтверждающие фрагменты
- `type` = "youtube" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `url` = "https://www.youtube.com/@MalechaTV" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-28T08:38:20Z
- блокирует [A research_incomplete → insufficient]: required facts not confirmed: name, ages, langs, pricing.type
- блокирует [F age_unconfirmed → human]: the card says ages 0-3, 3-5, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-28T08:38:07Z created: 
- 2026-12-28T08:38:07Z source_added: research (research-1)
- 2026-12-28T08:38:07Z claim_added: research (research-1)
- 2026-12-28T08:38:07Z claim_added: research (research-1)
- 2026-12-28T08:38:07Z claim_added: research (research-1)
- 2026-12-28T08:38:07Z status_changed: research (research-1)
- 2026-12-28T08:38:20Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
