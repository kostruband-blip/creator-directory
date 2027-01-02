# WonderPath (tales/wonderpath)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- **спорный возраст: издатель его не подтверждает** — the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales wonderpath approve <комментарий>
/review tales wonderpath request_revision <что исправить>
/review tales wonderpath reject <почему>
/review tales wonderpath need_more_evidence <каких данных не хватает>
/review tales wonderpath defer <почему>
/review tales wonderpath approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "wonderpath",
  "name": "Тропа Чудес",
  "name_en": "WonderPath",
  "type": "website",
  "ages": [
    "3-5",
    "5-7",
    "7-10"
  ],
  "langs": [
    "en",
    "uk",
    "ru"
  ],
  "platforms": [
    "web"
  ],
  "pricing": "free",
  "price_en": "Free",
  "price_ru": "Бесплатно",
  "price_uk": "Безкоштовно",
  "ads": false,
  "offline": false,
  "url": "https://wonderpath-quest.vercel.app/",
  "desc_en": "An interactive story book and game for kids aged 4-9: three ready-made adventures of four chapters each, where the child chooses what happens next. A backpack of found items, trophies, an archive of finished stories, read-aloud voice and gentle background music. English, Ukrainian and Russian, free, no ads, no sign-up; progress stays in your browser.",
  "desc_ru": "Интерактивная книга-игра для детей 4–9 лет: три готовых приключения по четыре главы, где ребёнок сам выбирает, что будет дальше. Рюкзак с находками, трофеи, архив пройденных историй, чтение вслух и спокойная фоновая музыка. Русский, украинский и английский, бесплатно, без рекламы и регистрации; прогресс хранится только в вашем браузере.",
  "desc_uk": "Інтерактивна книга-гра для дітей 4–9 років: три готові пригоди по чотири розділи, де дитина сама обирає, що буде далі. Рюкзак зі знахідками, трофеї, архів пройдених історій, читання вголос і спокійна фонова музика. Українська, російська та англійська, безкоштовно, без реклами й реєстрації; прогрес зберігається лише у вашому браузері.",
  "featured": true,
  "plan": "top",
  "added_at": "2026-12-10",
  "own": true
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Интерактивная книга-игра для детей 4–9 лет: три готовых приключения по четыре главы, где ребёнок сам выбирает, что будет дальше. Рюкзак с находками, трофеи, архив пройденных историй, чтение вслух и спокойная фоновая музыка. Русский, украинский и английский, бесплатно, без рекламы и регистрации; прогресс хранится только в вашем браузере.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://wonderpath-quest.vercel.app/ | official_website | 200 | 2026-12-15T21:35:46Z |

## Факты и подтверждающие фрагменты
- `langs` = ["ru"] — **partially_verified** «page language: ru»
- `name` = "Тропа Чудес" — **verified** «Тропа Чудес — WonderPath»
- `platforms` = ["web"] — **verified** «Тропа Чудес — WonderPath»
- `type` = "website" — **partially_verified** «Тропа Чудес — WonderPath»
- `url` = "https://wonderpath-quest.vercel.app/" — **verified** «Тропа Чудес — WonderPath»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-15T21:35:52Z
- блокирует [A research_incomplete → insufficient]: required facts not confirmed: ages, pricing.type
- блокирует [F age_unconfirmed → human]: the card says ages 3-5, 5-7, 7-10, no publisher source confirms it
- замечание [F ads_unknown]: ads are not confirmed either way
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-15T21:18:23Z claim_added: research (research-1)
- 2026-12-15T21:18:23Z claim_added: research (research-1)
- 2026-12-15T21:18:23Z claim_added: research (research-1)
- 2026-12-15T21:18:23Z claim_added: research (research-1)
- 2026-12-15T21:18:23Z claim_added: research (research-1)
- 2026-12-15T21:18:23Z claim_added: research (research-1)
- 2026-12-15T21:18:23Z status_changed: research (research-1)
- 2026-12-15T21:18:30Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
- 2026-12-15T21:35:46Z claim_changed: research (research-1)
- 2026-12-15T21:35:52Z quality_decision: Quality Controller (quality-1): age_unconfirmed, research_incomplete
- раньше: решение HUMAN_REVIEW_REQUIRED (2026-12-15T21:18:30Z)
