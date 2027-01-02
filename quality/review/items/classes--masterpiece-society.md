# Masterpiece Society (classes/masterpiece-society)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка 72) · текст версии 1

## Почему на проверке
- **неподтверждённые существенные утверждения или низкая уверенность проверки фактов** — statements for a person: before_signup.1
- **сомнительные сведения о безопасности или обучающие обещания** — summary (educational_claim): Masterpiece Society is a homeschool art curriculum that prov; audience.1 (age_claim): The site says this is for ages 8 and up.; before_signup.1 (age_claim): Check the site for full details on lesson language and speci
- **неподтверждённые существенные утверждения или низкая уверенность проверки фактов** — statements for a person: before_signup.1
- **сомнительные сведения о безопасности или обучающие обещания** — summary (educational_claim): Masterpiece Society is a homeschool art curriculum that prov; audience.1 (age_claim): The site says this is for ages 8 and up.; before_signup.1 (age_claim): Check the site for full details on lesson language and speci
- **SEO-проверка просит человека** — the SEO review asks a person (seo_human_review)
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review classes masterpiece-society approve <комментарий>
/review classes masterpiece-society request_revision <что исправить>
/review classes masterpiece-society reject <почему>
/review classes masterpiece-society need_more_evidence <каких данных не хватает>
/review classes masterpiece-society defer <почему>
/review classes masterpiece-society approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "masterpiece-society",
  "name": "Masterpiece Society",
  "url": "https://masterpiecesociety.com/",
  "desc_en": "Online art studio for kids and teens featuring guided video courses in acrylics, watercolor, pastels, and art history exploration.",
  "desc_ru": "Онлайн-арт-студия для детей и подростков с видеокурсами по акрилу, акварели, пастели и истории искусств.",
  "desc_uk": "Онлайн-арт-студія для дітей та підлітків із відеокурсами з акрилу, акварелі, пастелі та історії мистецтв.",
  "subject": "art",
  "learning_lang": "english-lang",
  "added_at": "2026-12-23"
}
```

## Новая версия (текст 1, enriched, enrich-1)

**EN**
- summary: Masterpiece Society is a homeschool art curriculum that provides step-by-step lessons in drawing, painting, mixed media, and art expression.
- audience: The site says this is for ages 8 and up.
- format: The site interface is in English.
- before_signup: Check the site for full details on lesson language and specific age requirements.

**RU**
- summary: Masterpiece Society — это учебная программа по искусству для домашнего обучения, которая предоставляет пошаговые уроки по рисованию, живописи, смешанной технике и художественному самовыражению.
- audience: Сайт сообщает, что это предназначено для возраста от 8 лет и старше.
- format: Интерфейс сайта на английском языке.
- before_signup: Проверьте сайт для получения полной информации о языке уроков и конкретных возрастных требованиях.

**UK**
- summary: Masterpiece Society — це навчальна програма з мистецтва для домашнього навчання, яка надає покрокові уроки з малювання, живопису, змішаної техніки та мистецького самовираження.
- audience: Сайт повідомляє, що це призначено для віку від 8 років і старше.
- format: Інтерфейс сайту англійською мовою.
- before_signup: Перевірте сайт для отримання повної інформації про мову уроків та конкретні вікові вимоги.

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Онлайн-арт-студия для детей и подростков с видеокурсами по акрилу, акварели, пастели и истории искусств.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://masterpiecesociety.com/ | official_website | 200 | 2026-12-23T08:39:35Z |
| src-002 | https://masterpiecesociety.com/about/ | official_website | 200 | 2026-12-23T08:39:35Z |

## Факты и подтверждающие фрагменты
- `ages` = "8+" — **partially_verified** «… that introduce young artists to art materials, techniques, creativity, & artistic confidence. Explore Early Elementary Art Ages 8+ Build skills and confidence through step-by-step drawing, painting,»
- `learning_lang` = "english-lang" — **partially_verified** «page language: en»
- `name` = "Masterpiece Society" — **verified** «Masterpiece Society Homeschool Art Curriculum»
- `publisher` = "Alisha Gratehouse Designs" — **partially_verified** «… Let's make something beautiful together! Explore the Art Curriculum Try a Free Sample Lesson Facebook Instagram © Alisha Gratehouse Designs, Inc., Masterpiece Society. All rights reserved. \| Privacy»; «… guides, creative affirmations, digital artist prints, and more! Get the FREE Bluebird Lesson Facebook Instagram © Alisha Gratehouse Designs, Inc., Masterpiece Society. All rights reserved. \| Privacy»
- `purpose` = "An engaging homeschool art curriculum with step-by-step lessons in drawing, painting, mixed media, art expression and m — **verified** «An engaging homeschool art curriculum with step-by-step lessons in drawing, painting, mixed media, art expression and more for kids and teens.»
- `subject` = ["art", "math"] — **verified** «… art history and art appreciation. Integrate with other schools subjects such as literature, history, geography, cultures, math, and nature. Create beautiful handicrafts as treasured keepsakes or to »; «… A-La-Carte Art My Courses Member Login 0 Items ART CURRICULUM The Complete Guide to Homeschool Art Curriculum Online Art Classes for Homeschoolers \| Kids & Teens Elementary Homeschool Art: A Creativ»
- `url` = "https://masterpiecesociety.com/" — **verified** «Masterpiece Society Homeschool Art Curriculum»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **fact_check_human_review** (версия 1, gemini-flash-lite-latest)
- summary **PARTIALLY_VERIFIED** (educational_claim): Masterpiece Society is a homeschool art curriculum that provides step-by-step lessons in drawing, painting, mixed media, and art expression.
- audience.1 **PARTIALLY_VERIFIED** (age_claim): The site says this is for ages 8 and up.
- format.1 **PARTIALLY_VERIFIED** (product_fact): The site interface is in English.
- before_signup.1 **NEEDS_HUMAN_REVIEW** (age_claim): Check the site for full details on lesson language and specific age requirements.
- card.desc.1 **PARTIALLY_VERIFIED** (product_fact): Online art studio for kids and teens featuring guided video courses in acrylics, watercolor, pastels, and art history exploration.

## SEO-проверка
Статус: **seo_human_review** (версия 1)
- человеку: the Fact Checker wants a person to decide
- замечание: only 48 words in 4 sections

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка 72, 2026-12-23T08:49:40Z
- блокирует [C fact_human → human]: statements for a person: before_signup.1
- блокирует [F child_safety → human]: summary (educational_claim): Masterpiece Society is a homeschool art curriculum that prov; audience.1 (age_claim): The site says this is for ages 8 and up.; before_signup.1 (age_claim): Check the site for full details on lesson language and speci
- замечание [D seo_short]: only 48 words in 4 sections
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-23T08:39:35Z claim_added: research (research-1)
- 2026-12-23T08:39:35Z claim_added: research (research-1)
- 2026-12-23T08:39:35Z claim_added: research (research-1)
- 2026-12-23T08:39:35Z claim_added: research (research-1)
- 2026-12-23T08:39:35Z status_changed: research (research-1)
- 2026-12-23T08:43:17Z enrichment_saved: enrichment (enrich-1)
- 2026-12-23T08:43:17Z status_changed: enrichment (enrich-1)
- 2026-12-23T08:49:33Z fact_check_saved: fact check (factcheck-1) of text version 1
- 2026-12-23T08:49:40Z seo_review_saved: SEO & editorial review (seo-1) of text version 1
- 2026-12-23T08:49:40Z quality_decision: Quality Controller (quality-1): child_safety, fact_human
