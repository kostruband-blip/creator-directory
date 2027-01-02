# Kazkarka (tales/kazkarka)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales kazkarka approve <комментарий>
/review tales kazkarka request_revision <что исправить>
/review tales kazkarka reject <почему>
/review tales kazkarka need_more_evidence <каких данных не хватает>
/review tales kazkarka defer <почему>
/review tales kazkarka approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "kazkarka",
  "name": "Kazkarka",
  "name_en": "Kazkarka",
  "type": "youtube",
  "ages": [
    "3-5",
    "5-7",
    "7-10"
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
  "url": "https://www.youtube.com/@kazkarka",
  "desc_en": "A YouTube channel featuring Ukrainian folk tales and modern children's stories narrated by a professional voice actor. Content is suitable for children aged 3 to 10.",
  "desc_ru": "YouTube-канал с украинскими народными сказками и современными детскими историями, озвученными профессиональным диктором. Подходит для детей от 3 до 10 лет.",
  "desc_uk": "YouTube-канал, що містить українські народні казки та сучасні дитячі історії, озвучені професійним диктором. Контент підходить для дітей віком від 3 до 10 років.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-12-31"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «YouTube-канал с украинскими народными сказками и современными детскими историями, озвученными профессиональным диктором. Подходит для детей от 3 до 10 лет.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.youtube.com/@kazkarka | official_youtube_channel | 200 | 2026-12-31T08:43:54Z |

## Факты и подтверждающие фрагменты
- `name` = "Kazkarka" — **partially_verified** «… tName":"WEB","clientVersion":"2.20261222.00.00","osName":"Windows","osVersion":"10.0","originalUrl":"https://www.youtube.com/@kazkarka","platform":"DESKTOP","clientFormFactor":"UNKNOWN_FORM_FACTOR",»
- `type` = "youtube" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `url` = "https://www.youtube.com/@kazkarka" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-31T08:44:19Z
- блокирует [A research_incomplete → insufficient]: required facts not confirmed: ages, langs, pricing.type
- блокирует [F age_unconfirmed → human]: the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-31T08:43:54Z created: 
- 2026-12-31T08:43:54Z source_added: research (research-1)
- 2026-12-31T08:43:54Z claim_added: research (research-1)
- 2026-12-31T08:43:54Z claim_added: research (research-1)
- 2026-12-31T08:43:54Z claim_added: research (research-1)
- 2026-12-31T08:43:54Z claim_added: research (research-1)
- 2026-12-31T08:43:54Z status_changed: research (research-1)
- 2026-12-31T08:44:19Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
