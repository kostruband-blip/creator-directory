# Kazky UA (tales/kazky-ua)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales kazky-ua approve <комментарий>
/review tales kazky-ua request_revision <что исправить>
/review tales kazky-ua reject <почему>
/review tales kazky-ua need_more_evidence <каких данных не хватает>
/review tales kazky-ua defer <почему>
/review tales kazky-ua approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "kazky-ua",
  "name": "Kazky UA",
  "name_en": "Kazky UA",
  "type": "telegram",
  "ages": [
    "3-5",
    "5-7"
  ],
  "langs": [
    "uk"
  ],
  "platforms": [
    "telegram"
  ],
  "pricing": "free",
  "price_en": "Free",
  "price_ru": "Бесплатно",
  "price_uk": "Безкоштовно",
  "ads": false,
  "offline": true,
  "url": "https://t.me/kazky_ua",
  "desc_en": "A Telegram channel sharing classic and modern Ukrainian fairy tales in audio format, specifically curated for children's bedtime routines.",
  "desc_ru": "Telegram-канал, публикующий классические и современные украинские сказки в аудиоформате, специально подобранные для детского вечернего чтения.",
  "desc_uk": "Telegram-канал, що публікує класичні та сучасні українські казки в аудіоформаті, спеціально підібрані для дитячого вечірнього читання.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-12-25"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Telegram-канал, публикующий классические и современные украинские сказки в аудиоформате, специально подобранные для детского вечернего чтения.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://t.me/kazky_ua | official_website | 200 | 2026-12-25T08:38:22Z |

## Факты и подтверждающие фрагменты
- `type` = "telegram" — **verified** «Telegram: View @kazky_ua»
- `url` = "https://t.me/kazky_ua" — **verified** «Telegram: View @kazky_ua»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-25T08:38:26Z
- блокирует [A research_incomplete → insufficient]: required facts not confirmed: name, ages, langs, pricing.type
- блокирует [F age_unconfirmed → human]: the card says ages 3-5, 5-7, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-25T08:38:22Z created: 
- 2026-12-25T08:38:22Z source_added: research (research-1)
- 2026-12-25T08:38:22Z claim_added: research (research-1)
- 2026-12-25T08:38:22Z claim_added: research (research-1)
- 2026-12-25T08:38:22Z claim_added: research (research-1)
- 2026-12-25T08:38:22Z status_changed: research (research-1)
- 2026-12-25T08:38:26Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
