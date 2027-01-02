# Reading Eggs (tales/reading-eggs)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **источники противоречат друг другу** — conflicting sources for publisher
- **источники противоречат друг другу** — conflicting sources for publisher
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review tales reading-eggs approve <комментарий>
/review tales reading-eggs request_revision <что исправить>
/review tales reading-eggs reject <почему>
/review tales reading-eggs need_more_evidence <каких данных не хватает>
/review tales reading-eggs defer <почему>
/review tales reading-eggs approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "reading-eggs",
  "name": "Reading Eggs",
  "name_en": "Reading Eggs",
  "type": "app",
  "ages": [
    "3-5",
    "5-7",
    "7-10"
  ],
  "langs": [
    "en"
  ],
  "platforms": [
    "android",
    "ios",
    "web"
  ],
  "pricing": "freemium",
  "price_en": "Free trial, then subscription",
  "price_ru": "Бесплатный пробный период, затем подписка",
  "price_uk": "Безкоштовний пробний період, далі підписка",
  "ads": false,
  "offline": true,
  "url": "https://readingeggs.com/",
  "desc_en": "An educational platform that uses interactive stories, games, and activities to help children learn to read. It covers phonics, vocabulary, and comprehension for children aged 2 to 13.",
  "desc_ru": "Образовательная платформа, использующая интерактивные истории, игры и задания, чтобы помочь детям научиться читать. Охватывает фонетику, словарный запас и понимание прочитанного для детей от 2 до 13 лет.",
  "desc_uk": "Освітня платформа, що використовує інтерактивні історії, ігри та завдання, щоб допомогти дітям навчитися читати. Охоплює фонетику, словниковий запас та розуміння прочитаного для дітей від 2 до 13 років.",
  "featured": false,
  "plan": "free",
  "added_at": "2026-12-31"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Образовательная платформа, использующая интерактивные истории, игры и задания, чтобы помочь детям научиться читать. Охватывает фонетику, словарный запас и понимание прочитанного для детей от 2 до 13 лет.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://readingeggs.com/ | official_website | 200 | 2026-12-31T08:44:02Z |
| src-002 | https://apps.apple.com/us/app/reading-eggs-learn-to-read/id726696040 | official_app_store | 200 | 2026-12-31T08:44:02Z |
| src-003 | https://play.google.com/store/apps/details?id=com.blake.readingeggs.android | official_google_play | 200 | 2026-12-31T08:44:02Z |

## Факты и подтверждающие фрагменты
- `ads` = false — **verified** «… to Read in 30 days for FREE! JOIN FREE FOR 30 DAYS Save 34% with an Annual plan CLAIM NOW 1 of 7 20M+ children worldwide Ad-free kidSAFE certified ESA-approved Trusted by 16,000 schools Parents Buil»
- `age_rating` = "4+" — **verified** «… Mac Requires macOS 12.0 or later and a Mac with Apple M1 chip or later. Languages English Age Rating 4+ 4+ This app is rated 4+ with content restrictions. Some content may be rated higher, and may t»
- `ages` = "2-13" — **partially_verified** «… Bookstore Bookstore Get Started Where children learn to read Reading Eggs is the online reading and math program for kids aged 2 to 13. From first phonics to confident independent reading, math and »; «… Search Today Games Apps Arcade Platform iPhone iPad Mac Vision Watch TV Reading Eggs - Learn to Read Reading & Math for Ages 2–13 Free · In‑App Purchases · Designed for iPad. Not verified for macOS.»
- `langs` = ["en"] — **partially_verified** «page language: en»
- `name` = "Reading Eggs" — **verified** «Learning to Read for Kids \| Learn to Read with Phonics \| Free Trial – Reading Eggs»
- `platforms` = ["android", "ios", "web"] — **verified** «Learning to Read for Kids \| Learn to Read with Phonics \| Free Trial – Reading Eggs»; «‎Reading Eggs - Learn to Read App - App Store»
- `pricing.trial` = "free trial" — **verified** «Learning to Read for Kids \| Learn to Read with Phonics \| Free Trial – Reading Eggs Parents Schools Homeschoolers Parents About About About Us Why it works Parents Research results Why …»
- `pricing.type` = "freemium" — **verified** «… and managed by the developer through in-app controls. Learn More In-App Controls Age Assurance Parental Controls In-App Purchases Yes Reading Eggs+Mathseeds Monthly $13.99 Reading Eggs Monthly $9.99»
- `publisher` = "Apple Inc" — **contradicted** «… الولايات المتحدة США 美国 (简体中文) États-Unis (Français France) 미국 Estados Unidos (Português Brasil) Hoa Kỳ 美國 (繁體中文台灣) Copyright © 2026 Apple Inc. All rights reserved. Internet Service Terms App Store »
- `publisher` = "Blake eLearning" — **contradicted** «… My Info - US Residents Only Subscribe to our newsletter Get exclusive tips and freshly hatched content. Subscribe © 2026 Blake eLearning. All Rights Reserved. Terms of Use \| Privacy Policy …»
- `url` = "https://readingeggs.com/" — **verified** «Learning to Read for Kids \| Learn to Read with Phonics \| Free Trial – Reading Eggs»
- `license` = null — **unknown** 

## Конфликты источников
- `publisher`: [{"value": "Apple Inc", "source_ids": ["src-002"]}, {"value": "Blake eLearning", "source_ids": ["src-001"]}]

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-31T08:44:19Z
- блокирует [A source_conflict → human]: conflicting sources for publisher
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-31T08:44:02Z claim_added: research (research-1)
- 2026-12-31T08:44:02Z claim_added: research (research-1)
- 2026-12-31T08:44:02Z claim_added: research (research-1)
- 2026-12-31T08:44:02Z conflict_opened: research (research-1): sources disagree
- 2026-12-31T08:44:02Z claim_added: research (research-1)
- 2026-12-31T08:44:02Z claim_added: research (research-1)
- 2026-12-31T08:44:02Z claim_added: research (research-1)
- 2026-12-31T08:44:02Z claim_added: research (research-1)
- 2026-12-31T08:44:02Z status_changed: research (research-1)
- 2026-12-31T08:44:19Z quality_decision: Quality Controller (quality-1): source_conflict
