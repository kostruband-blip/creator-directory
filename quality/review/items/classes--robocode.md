# Robocode (classes/robocode)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка 69) · текст версии 1

## Почему на проверке
- **сомнительные сведения о безопасности или обучающие обещания** — summary (educational_claim): Robocode is a school offering courses in coding and math.; audience.1 (age_claim): The site says the school is for children aged 6-16.; card.desc.1 (educational_claim): Ukrainian children's programming and robotics school providi
- **сомнительные сведения о безопасности или обучающие обещания** — summary (educational_claim): Robocode is a school offering courses in coding and math.; audience.1 (age_claim): The site says the school is for children aged 6-16.; card.desc.1 (educational_claim): Ukrainian children's programming and robotics school providi
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review classes robocode approve <комментарий>
/review classes robocode request_revision <что исправить>
/review classes robocode reject <почему>
/review classes robocode need_more_evidence <каких данных не хватает>
/review classes robocode defer <почему>
/review classes robocode approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "robocode",
  "name": "Robocode",
  "url": "https://robocode.ua/",
  "desc_en": "Ukrainian children's programming and robotics school providing online courses in coding, game development, and web design. Paid structured lessons for children aged 6 to 16.",
  "desc_ru": "Украинская детская школа программирования и робототехники, проводящая онлайн-курсы по кодингу, разработке игр и веб-дизайну. Платные структурированные занятия для детей от 6 до 16 лет.",
  "desc_uk": "Українська дитяча школа програмування та робототехніки, що проводить онлайн-курси з кодингу, розробки ігор та вебдизайну. Платні структуровані заняття для дітей віком від 6 до 16 років.",
  "subject": "coding",
  "learning_lang": "ukrainian",
  "added_at": "2026-12-10"
}
```

## Новая версия (текст 1, enriched, enrich-1)

**EN**
- summary: Robocode is a school offering courses in coding and math.
- audience: The site says the school is for children aged 6-16.
- format: The school offers offline and online lessons.
- format: The site says the interface is in Ukrainian.

**RU**
- summary: Robocode — это школа, предлагающая курсы по программированию и математике.
- audience: На сайте сказано, что школа предназначена для детей в возрасте 6-16 лет.
- format: Школа предлагает офлайн и онлайн уроки.
- format: На сайте сказано, что интерфейс на украинском языке.

**UK**
- summary: Robocode — це школа, що пропонує курси з програмування та математики.
- audience: На сайті сказано, що школа призначена для дітей віком 6-16 років.
- format: Школа пропонує офлайн та онлайн уроки.
- format: На сайті сказано, що інтерфейс українською мовою.

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Украинская детская школа программирования и робототехники, проводящая онлайн-курсы по кодингу, разработке игр и веб-дизайну. Платные структурированные занятия для детей от 6 до 16 лет.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://robocode.ua/ | official_website | 200 | 2026-12-15T21:20:26Z |

## Факты и подтверждающие фрагменты
- `ages` = "6-16" — **partially_verified** «Школа робототехніки для дітей від 8 до 16 років записуйся на курси ROBOCODE Київ (Киев) (044) 355-23-24 Офлайн школа Онлайн школа Школа Навчання Project Ого івенти …»
- `learning_lang` = "ukrainian" — **partially_verified** «page language: uk»
- `name` = "Robocode" — **verified** «Школа робототехніки для дітей від 8 до 16 років записуйся на курси ROBOCODE Київ (Киев)»
- `purpose` = "Навчимо вашу дитину мислити нестандартно і знаходити правильні рішення в складних ситуаціях. Навички креативності та пі — **verified** «Навчимо вашу дитину мислити нестандартно і знаходити правильні рішення в складних ситуаціях. Навички креативності та підприємливості допоможуть дитині стати успішним дорослим до 23 років.»
- `subject` = ["coding", "math"] — **verified** «… Fest ▸Табори та відпочинок Блог Блог ЗМІ про нас Контакти Залишити відгук Команда +38 (044) 355-23-24 Школа embedded програмування Robocode 一 це вивчати нейронні мережі, створювати нові ринки і прод»; «… Роман Божок, засновник школи Robocode Програмування у Robocode 一 це покрокове освоєння коду, вивчення основ фізики та математики. Пройдений матеріал одразу ж засвоюється на практиці. Це виховує ціле»
- `url` = "https://robocode.ua/" — **verified** «Школа робототехніки для дітей від 8 до 16 років записуйся на курси ROBOCODE Київ (Киев)»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **fact_check_failed** (версия 1, gemini-flash-latest)
- summary **PARTIALLY_VERIFIED** (educational_claim): Robocode is a school offering courses in coding and math.
- audience.1 **CONTRADICTED** (age_claim): The site says the school is for children aged 6-16.
- format.1 **PARTIALLY_VERIFIED** (availability_claim): The school offers offline and online lessons.
- format.2 **PARTIALLY_VERIFIED** (product_fact): The site says the interface is in Ukrainian.
- card.desc.1 **PARTIALLY_VERIFIED** (educational_claim): Ukrainian children's programming and robotics school providing online courses in coding, game development, and web design.
- card.desc.2 **CONTRADICTED** (age_claim): Paid structured lessons for children aged 6 to 16.

## SEO-проверка
Статус: **seo_failed** (версия 1)
- ошибка: the Fact Checker failed the text: audience.1: The website explicitly specifies ages 8 to 16, not 6 to 16.
- замечание: only 35 words in 3 sections

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка 69, 2026-12-15T21:28:47Z
- блокирует [C fact_errors → revise]: audience.1: The website explicitly specifies ages 8 to 16, not 6 to 16.
- блокирует [F child_safety → human]: summary (educational_claim): Robocode is a school offering courses in coding and math.; audience.1 (age_claim): The site says the school is for children aged 6-16.; card.desc.1 (educational_claim): Ukrainian children's programming and robotics school providi
- замечание [D seo_short]: only 35 words in 3 sections
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-15T21:20:26Z claim_added: research (research-1)
- 2026-12-15T21:20:26Z claim_added: research (research-1)
- 2026-12-15T21:20:26Z claim_added: research (research-1)
- 2026-12-15T21:20:26Z claim_added: research (research-1)
- 2026-12-15T21:20:26Z status_changed: research (research-1)
- 2026-12-15T21:20:29Z enrichment_saved: enrichment (enrich-1)
- 2026-12-15T21:20:29Z status_changed: enrichment (enrich-1)
- 2026-12-15T21:26:36Z fact_check_saved: fact check (factcheck-1) of text version 1
- 2026-12-15T21:28:47Z seo_review_saved: SEO & editorial review (seo-1) of text version 1
- 2026-12-15T21:28:47Z quality_decision: Quality Controller (quality-1): child_safety, fact_errors
