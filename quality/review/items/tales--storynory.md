# Storynory (tales/storynory)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales storynory approve <комментарий>
/review tales storynory request_revision <что исправить>
/review tales storynory reject <почему>
/review tales storynory need_more_evidence <каких данных не хватает>
/review tales storynory defer <почему>
/review tales storynory approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "storynory",
  "name": "Storynory",
  "name_en": "Storynory",
  "type": "audio",
  "ages": [
    "3-5",
    "5-7",
    "7-10"
  ],
  "langs": [
    "en"
  ],
  "platforms": [
    "web",
    "podcast"
  ],
  "pricing": "free",
  "price_en": "Free",
  "price_ru": "Бесплатно",
  "price_uk": "Безкоштовно",
  "ads": null,
  "offline": true,
  "url": "https://storynory.com/",
  "desc_en": "Over 1,000 free audio stories read by professional actors: classic fairy tales, myths, poems and originals. Free since 2005, also in podcast apps, Spotify and YouTube.",
  "desc_ru": "Более 1000 бесплатных аудиосказок в исполнении профессиональных актёров: классические сказки, мифы, стихи и авторские истории. Работает с 2005 года, есть в подкаст-приложениях, Spotify и YouTube.",
  "desc_uk": "Понад 1000 безкоштовних аудіоказок у виконанні професійних акторів: класичні казки, міфи, вірші та авторські історії. Працює з 2005 року, є в подкаст-застосунках, Spotify і YouTube.",
  "featured": true,
  "plan": "free",
  "added_at": "2026-11-25"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Более 1000 бесплатных аудиосказок в исполнении профессиональных актёров: классические сказки, мифы, стихи и авторские истории. Работает с 2005 года, есть в подкаст-приложениях, Spotify и YouTube.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|

## Факты и подтверждающие фрагменты
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-15T21:18:30Z
- блокирует [A no_evidence → insufficient]: no sources in the Evidence Record
- блокирует [F age_unconfirmed → human]: the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-15T21:18:25Z created: 
- 2026-12-15T21:18:25Z claim_added: research (research-1)
- 2026-12-15T21:18:25Z status_changed: research (research-1)
- 2026-12-15T21:18:30Z quality_decision: Quality Controller (quality-1): age_unconfirmed, no_evidence
