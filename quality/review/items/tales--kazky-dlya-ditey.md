# Kazky dlya ditey (tales/kazky-dlya-ditey)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales kazky-dlya-ditey approve <комментарий>
/review tales kazky-dlya-ditey request_revision <что исправить>
/review tales kazky-dlya-ditey reject <почему>
/review tales kazky-dlya-ditey need_more_evidence <каких данных не хватает>
/review tales kazky-dlya-ditey defer <почему>
/review tales kazky-dlya-ditey approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "kazky-dlya-ditey",
  "name": "Казки для дітей",
  "name_en": "Kazky dlya ditey",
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
  "url": "https://t.me/kazky_dlya_ditey",
  "desc_en": "A Telegram channel providing a curated selection of audio tales and short stories in Ukrainian for children, perfect for bedtime listening.",
  "desc_ru": "Telegram-канал, предоставляющий подборку аудиосказок и коротких рассказов на украинском языке для детей, идеально подходящих для прослушивания перед сном.",
  "desc_uk": "Telegram-канал, що надає добірку аудіоказок та коротких оповідань українською мовою для дітей, що ідеально підходять для прослуховування перед сном.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-12-25"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Telegram-канал, предоставляющий подборку аудиосказок и коротких рассказов на украинском языке для детей, идеально подходящих для прослушивания перед сном.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://t.me/kazky_dlya_ditey | official_website | 200 | 2026-12-25T08:38:17Z |

## Факты и подтверждающие фрагменты
- `type` = "telegram" — **verified** «Telegram: Contact @kazky_dlya_ditey»
- `url` = "https://t.me/kazky_dlya_ditey" — **verified** «Telegram: Contact @kazky_dlya_ditey»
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
- 2026-12-25T08:38:17Z created: 
- 2026-12-25T08:38:17Z source_added: research (research-1)
- 2026-12-25T08:38:17Z claim_added: research (research-1)
- 2026-12-25T08:38:17Z claim_added: research (research-1)
- 2026-12-25T08:38:17Z claim_added: research (research-1)
- 2026-12-25T08:38:17Z status_changed: research (research-1)
- 2026-12-25T08:38:26Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
