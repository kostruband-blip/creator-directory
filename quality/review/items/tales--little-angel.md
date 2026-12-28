# Little Angel (tales/little-angel)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 0-3, 3-5, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 0-3, 3-5, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales little-angel approve <комментарий>
/review tales little-angel request_revision <что исправить>
/review tales little-angel reject <почему>
/review tales little-angel need_more_evidence <каких данных не хватает>
/review tales little-angel defer <почему>
/review tales little-angel approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "little-angel",
  "name": "Little Angel",
  "name_en": "Little Angel",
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
  "price_en": "Free",
  "price_ru": "Бесплатно",
  "price_uk": "Безкоштовно",
  "ads": true,
  "offline": false,
  "url": "https://www.youtube.com/@LittleAngel",
  "desc_en": "Animated musical stories and songs for toddlers, focusing on daily routines, social skills, and classic nursery rhymes.",
  "desc_ru": "Анимированные музыкальные истории и песни для малышей, посвященные распорядку дня, социальным навыкам и классическим стишкам.",
  "desc_uk": "Анімовані музичні історії та пісні для малюків, присвячені розпорядку дня, соціальним навичкам та класичним віршикам.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-12-28",
  "songs": [
    "kids"
  ]
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Анимированные музыкальные истории и песни для малышей, посвященные распорядку дня, социальным навыкам и классическим стишкам.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.youtube.com/@LittleAngel | official_youtube_channel | 200 | 2026-12-28T08:38:11Z |

## Факты и подтверждающие фрагменты
- `type` = "youtube" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `url` = "https://www.youtube.com/@LittleAngel" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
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
- 2026-12-28T08:38:11Z created: 
- 2026-12-28T08:38:11Z source_added: research (research-1)
- 2026-12-28T08:38:11Z claim_added: research (research-1)
- 2026-12-28T08:38:11Z claim_added: research (research-1)
- 2026-12-28T08:38:11Z claim_added: research (research-1)
- 2026-12-28T08:38:11Z status_changed: research (research-1)
- 2026-12-28T08:38:20Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
