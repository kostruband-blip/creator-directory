# Creativebug (classes/creativebug)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **источники противоречат друг другу** — conflicting sources for ages, publisher
- **источники противоречат друг другу** — conflicting sources for ages, publisher
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review classes creativebug approve <комментарий>
/review classes creativebug request_revision <что исправить>
/review classes creativebug reject <почему>
/review classes creativebug need_more_evidence <каких данных не хватает>
/review classes creativebug defer <почему>
/review classes creativebug approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "creativebug",
  "name": "Creativebug",
  "url": "https://www.creativebug.com/",
  "desc_en": "Subscription-based art and craft video platform with a dedicated kids and teens section. Self-paced tutorials cover drawing, painting, and DIY crafts. Offers a paid monthly subscription with a free trial.",
  "desc_ru": "Платформа видеоуроков по рисованию, живописи и рукоделию для детей и подростков. Формат самостоятельного просмотра мастер-классов от художников. Доступ по платной подписке с бесплатным пробным периодом.",
  "desc_uk": "Платформа відеоуроків з малювання, живопису та рукоділля для дітей і підлітків. Формат самостійного перегляду майстер-класів від художників. Доступ за платною підпискою з безкоштовним пробним періодом.",
  "subject": "art",
  "learning_lang": "english-lang",
  "added_at": "2027-01-01"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Платформа видеоуроков по рисованию, живописи и рукоделию для детей и подростков. Формат самостоятельного просмотра мастер-классов от художников. Доступ по платной подписке с бесплатным пробным периодом.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.creativebug.com/ | official_website | 200 | 2027-01-01T08:45:19Z |
| src-002 | https://apps.apple.com/us/app/creativebug-art-drawing-sewing/id740249957 | official_app_store | 200 | 2027-01-01T08:45:19Z |
| src-003 | https://play.google.com/store/apps/details?id=com.creativebug.android | official_google_play | 200 | 2027-01-01T08:45:19Z |
| src-004 | https://www.creativebug.com/site/about | official_website | 200 | 2027-01-01T08:45:19Z |

## Факты и подтверждающие фрагменты
- `age_rating` = "4+" — **verified** «… Online Art&Craft Video Classes Free · In‑App Purchases · Designed for iPad. Not verified for macOS. Share 420 Ratings 4.2 Age Rating 4+ Years Category Education Developer Creativebug LLC Language EN»
- `ages` = "4+" — **contradicted** «… Video Classes Free · In‑App Purchases · Designed for iPad. Not verified for macOS. Share 420 Ratings 4.2 Age Rating 4+ Years Category Education Developer Creativebug LLC Language EN English Size 54.»
- `ages` = "4-12" — **contradicted** «… Holiday & Party Home Décor Kids Paper Flowers Printing For Beginners Techniques See All Paper Classes ► Kids + Teens 4 to 7 Years 8 to 12 Years 13 years and up CB Live Daily Practice Drawing & Paint»; «… & Party Home Décor Kids Paper Flowers Printing For Beginners Techniques See All Paper Classes ► Kids + Teens 4 to 7 Years 8 to 12 Years 13 years and up CB Live Daily Practice Drawing & Painting Gene»
- `learning_lang` = "english-lang" — **partially_verified** «page language: en»
- `name` = "Creativebug" — **verified** «Creativebug - Craft Classes & Workshops - What will you make today?»
- `publisher` = "Apple Inc" — **contradicted** «… الولايات المتحدة США 美国 (简体中文) États-Unis (Français France) 미국 Estados Unidos (Português Brasil) Hoa Kỳ 美國 (繁體中文台灣) Copyright © 2027 Apple Inc. All rights reserved. Internet Service Terms App Store »
- `publisher` = "Creativebug Holdings" — **contradicted** «… of Collection Do Not Sell My Info -- Cancel Subscription GET OFFER Connect Download the App More Ways to Watch © 2026 Creativebug Holdings, LLC. Sign In Email/password combination not found. Please »; «… of Collection Do Not Sell My Info -- Cancel Subscription GET OFFER Connect Download the App More Ways to Watch © 2026 Creativebug Holdings, LLC. Sign In Email/password combination not found. Please »
- `purpose` = "Creativebug offers online video arts and crafts workshops and techniques. Learn how to paint, knit, crochet, sew, scree — **verified** «Creativebug offers online video arts and crafts workshops and techniques. Learn how to paint, knit, crochet, sew, screen print, and more.»
- `subject` = ["art"] — **verified** «… Needle For Beginners Techniques See All Needlework Classes ► Art + Design Craft Technology CB Live Ceramics Daily Practice Drawing & Illustration Home Décor Lettering Mixed Media Painting Printmakin»; «‎Creativebug Art,Drawing,Sewing App - App Store Search Today Games Apps Arcade Platform iPhone iPad Mac Vision Watch TV Creativebug …»
- `url` = "https://www.creativebug.com/" — **verified** «Creativebug - Craft Classes & Workshops - What will you make today?»
- `license` = null — **unknown** 

## Конфликты источников
- `ages`: [{"value": "4+", "source_ids": ["src-002"]}, {"value": "4-12", "source_ids": ["src-001", "src-004"]}]
- `publisher`: [{"value": "Apple Inc", "source_ids": ["src-002"]}, {"value": "Creativebug Holdings", "source_ids": ["src-001", "src-004"]}]

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2027-01-01T08:51:55Z
- блокирует [A source_conflict → human]: conflicting sources for ages, publisher
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2027-01-01T08:45:19Z claim_added: research (research-1)
- 2027-01-01T08:45:19Z conflict_opened: research (research-1): sources disagree
- 2027-01-01T08:45:19Z claim_added: research (research-1)
- 2027-01-01T08:45:19Z claim_added: research (research-1)
- 2027-01-01T08:45:19Z claim_added: research (research-1)
- 2027-01-01T08:45:19Z claim_added: research (research-1)
- 2027-01-01T08:45:19Z claim_added: research (research-1)
- 2027-01-01T08:45:19Z claim_added: research (research-1)
- 2027-01-01T08:45:19Z status_changed: research (research-1)
- 2027-01-01T08:51:55Z quality_decision: Quality Controller (quality-1): source_conflict
