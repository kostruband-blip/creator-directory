# LinguaKids (tales/linguakids)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales linguakids approve <комментарий>
/review tales linguakids request_revision <что исправить>
/review tales linguakids reject <почему>
/review tales linguakids need_more_evidence <каких данных не хватает>
/review tales linguakids defer <почему>
/review tales linguakids approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "linguakids",
  "name": "LinguaKids",
  "name_en": "LinguaKids",
  "type": "youtube",
  "ages": [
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
  "price_en": "Free",
  "price_ru": "Бесплатно",
  "price_uk": "Безкоштовно",
  "ads": true,
  "offline": false,
  "url": "https://www.youtube.com/@linguakids",
  "desc_en": "A YouTube channel focused on teaching English to children through storytelling, animated adventures, and vocabulary-building exercises.",
  "desc_ru": "YouTube-канал, ориентированный на обучение детей английскому языку через рассказывание историй, анимационные приключения и упражнения на расширение словарного запаса.",
  "desc_uk": "YouTube-канал, орієнтований на навчання дітей англійської мови через розповідання історій, анімаційні пригоди та вправи на розширення словникового запасу.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-12-25"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «YouTube-канал, ориентированный на обучение детей английскому языку через рассказывание историй, анимационные приключения и упражнения на расширение словарного запаса.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.youtube.com/@linguakids | official_youtube_channel | 200 | 2026-12-25T08:38:20Z |

## Факты и подтверждающие фрагменты
- `name` = "LinguaKids" — **partially_verified** «… Name":"WEB","clientVersion":"2.20261222.00.00","osName":"Windows","osVersion":"10.0","originalUrl":"https://www.youtube.com/@linguakids","platform":"DESKTOP","clientFormFactor":"UNKNOWN_FORM_FACTOR"»
- `type` = "youtube" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `url` = "https://www.youtube.com/@linguakids" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-25T08:38:26Z
- блокирует [A research_incomplete → insufficient]: required facts not confirmed: ages, langs, pricing.type
- блокирует [F age_unconfirmed → human]: the card says ages 3-5, 5-7, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-25T08:38:20Z created: 
- 2026-12-25T08:38:20Z source_added: research (research-1)
- 2026-12-25T08:38:20Z claim_added: research (research-1)
- 2026-12-25T08:38:20Z claim_added: research (research-1)
- 2026-12-25T08:38:20Z claim_added: research (research-1)
- 2026-12-25T08:38:20Z claim_added: research (research-1)
- 2026-12-25T08:38:20Z status_changed: research (research-1)
- 2026-12-25T08:38:26Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
