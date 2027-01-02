# Ukrainian Fairy Tales (tales/ukrainian-fairy-tales)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales ukrainian-fairy-tales approve <комментарий>
/review tales ukrainian-fairy-tales request_revision <что исправить>
/review tales ukrainian-fairy-tales reject <почему>
/review tales ukrainian-fairy-tales need_more_evidence <каких данных не хватает>
/review tales ukrainian-fairy-tales defer <почему>
/review tales ukrainian-fairy-tales approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "ukrainian-fairy-tales",
  "name": "Ukrainian Fairy Tales",
  "name_en": "Ukrainian Fairy Tales",
  "type": "youtube",
  "ages": [
    "3-5",
    "5-7"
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
  "url": "https://www.youtube.com/@ukrainianfairytales",
  "desc_en": "A YouTube channel dedicated to traditional Ukrainian fairy tales presented through animation and narration for children aged 3-7.",
  "desc_ru": "YouTube-канал, посвященный традиционным украинским сказкам, представленным через анимацию и озвучку для детей 3-7 лет.",
  "desc_uk": "YouTube-канал, присвячений традиційним українським казкам, представленим через анімацію та озвучку для дітей 3-7 років.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-12-31"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «YouTube-канал, посвященный традиционным украинским сказкам, представленным через анимацию и озвучку для детей 3-7 лет.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.youtube.com/@ukrainianfairytales | official_youtube_channel | 200 | 2026-12-31T08:44:00Z |

## Факты и подтверждающие фрагменты
- `type` = "youtube" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `url` = "https://www.youtube.com/@ukrainianfairytales" — **verified** «(function ytBootstrapConfig() {window.ytplayer={}; ytcfg.set({"CLIENT_CANARY_STATE":"none","DEVICE":"cbr\u003dChrome\u0026cbrver\u003d131.0\u0026ceng\u003dWebKit\u0026cengver\u003d537.36\u0026cos\u003»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-31T08:44:19Z
- блокирует [A research_incomplete → insufficient]: required facts not confirmed: name, ages, langs, pricing.type
- блокирует [F age_unconfirmed → human]: the card says ages 3-5, 5-7, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-31T08:44:00Z created: 
- 2026-12-31T08:44:00Z source_added: research (research-1)
- 2026-12-31T08:44:00Z claim_added: research (research-1)
- 2026-12-31T08:44:00Z claim_added: research (research-1)
- 2026-12-31T08:44:00Z claim_added: research (research-1)
- 2026-12-31T08:44:00Z status_changed: research (research-1)
- 2026-12-31T08:44:19Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
