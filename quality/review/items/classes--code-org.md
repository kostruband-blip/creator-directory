# Code.org (classes/code-org)

**Состояние:** ждёт решения · автоматическое решение: **REJECT** (оценка 66) · текст версии 1

## Почему на проверке
- **неподтверждённые существенные утверждения или низкая уверенность проверки фактов** — statements for a person: audience.1
- **сомнительные сведения о безопасности или обучающие обещания** — summary (educational_claim): It provides a K–12 curriculum focused on computer science, A; audience.1 (age_claim): The curriculum is for grades K through 12.; card.desc.1 (age_claim): Non-profit platform providing free computer science courses
- **неподтверждённые существенные утверждения или низкая уверенность проверки фактов** — statements for a person: audience.1
- **сомнительные сведения о безопасности или обучающие обещания** — summary (educational_claim): It provides a K–12 curriculum focused on computer science, A; audience.1 (age_claim): The curriculum is for grades K through 12.; card.desc.1 (age_claim): Non-profit platform providing free computer science courses
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review classes code-org approve <комментарий>
/review classes code-org request_revision <что исправить>
/review classes code-org reject <почему>
/review classes code-org need_more_evidence <каких данных не хватает>
/review classes code-org defer <почему>
/review classes code-org approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "code-org",
  "name": "Code.org",
  "url": "https://code.org/",
  "desc_en": "Non-profit platform providing free computer science courses for students of all ages. Includes self-paced tutorials, block-based coding, and curriculum for schools. Supports multiple languages.",
  "desc_ru": "Некоммерческая платформа, предоставляющая бесплатные курсы по информатике для учеников всех возрастов. Включает самостоятельные уроки, блочное программирование и учебные программы для школ. Поддерживает несколько языков.",
  "desc_uk": "Некомерційна платформа, що надає безкоштовні курси з інформатики для учнів різного віку. Включає самостійні уроки, блочне програмування та навчальні програми для шкіл. Підтримує кілька мов.",
  "subject": "coding",
  "learning_lang": "bilingual",
  "added_at": "2026-12-29"
}
```

## Новая версия (текст 1, enriched, enrich-1)

**EN**
- summary: It provides a K–12 curriculum focused on computer science, AI, and coding, with hands-on projects and teacher professional development.
- audience: The curriculum is for grades K through 12.
- format: According to the site, the page language is English.
- before_signup: According to the site, the page language is English; confirm the language of the lessons before signing up.

**RU**
- summary: Предоставляет учебную программу K–12, ориентированную на компьютерные науки, ИИ и программирование, с практическими проектами и профессиональным развитием учителей.
- audience: Учебная программа предназначена для классов с K по 12.
- format: Согласно сайту, язык страницы — английский.
- before_signup: Согласно сайту, язык страницы — английский; уточните язык уроков перед регистрацией.

**UK**
- summary: Надає навчальну програму K–12, зосереджену на комп'ютерних науках, ШІ та програмуванні, з практичними проєктами та професійним розвитком учителів.
- audience: Навчальна програма призначена для класів з K по 12.
- format: Згідно із сайтом, мова сторінки — англійська.
- before_signup: Згідно із сайтом, мова сторінки — англійська; уточніть мову уроків перед реєстрацією.

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Некоммерческая платформа, предоставляющая бесплатные курсы по информатике для учеников всех возрастов. Включает самостоятельные уроки, блочное программирование и учебные программы для школ. Поддерживает несколько языков.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://code.org/ | official_website | 200 | 2026-12-29T08:39:06Z |
| src-002 | https://code.org/about | official_website | 200 | 2026-12-29T08:39:06Z |

## Факты и подтверждающие фрагменты
- `learning_lang` = "english-lang" — **partially_verified** «page language: en»
- `name` = "Code.org" — **partially_verified** «… formerly… Watch the video June 2, 2026 Students Know AI Will Define Their Future. Now They Need The Tools To Understand It. Code.org becomes CodeAI to close the gap, expanding its mission from compu»
- `publisher` = "CodeAI" — **partially_verified** «… CodeAI In Your School Privacy & Safety Privacy Policy Accessibility IT Requirements Security Terms Of Service Manage Cookies © CodeAI, 2026. CodeAI, the CodeAI logo, Hour of AI, and CS Discoveries a»; «… CodeAI In Your School Privacy & Safety Privacy Policy Accessibility IT Requirements Security Terms Of Service Manage Cookies © CodeAI, 2026. CodeAI, the CodeAI logo, Hour of AI, and CS Discoveries a»
- `purpose` = "Bring computer science and AI education to your classroom with CodeAI’s free K–12 curriculum, hands-on projects, and te — **verified** «Bring computer science and AI education to your classroom with CodeAI’s free K–12 curriculum, hands-on projects, and teacher professional development—no prior experience needed.»
- `subject` = ["coding"] — **verified** «… every student leaves knowing not just how to use AI, but how to think about it too. Topics: Artificial Intelligence, Data, Programming, Web Development, ... School Year Explore curriculum Grades 3-5»
- `url` = "https://code.org/en-US" — **verified** «Free K–12 Curriculum for Digital Fluency \| CodeAI»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **fact_check_failed** (версия 1, gemini-4-hydrogen)
- summary **PARTIALLY_VERIFIED** (educational_claim): It provides a K–12 curriculum focused on computer science, AI, and coding, with hands-on projects and teacher professional development.
- audience.1 **NEEDS_HUMAN_REVIEW** (age_claim): The curriculum is for grades K through 12.
- format.1 **PARTIALLY_VERIFIED** (product_fact): According to the site, the page language is English.
- before_signup.1 **PARTIALLY_VERIFIED** (editorial_interpretation): According to the site, the page language is English; confirm the language of the lessons before signing up.
- card.desc.1 **NEEDS_HUMAN_REVIEW** (age_claim): Non-profit platform providing free computer science courses for students of all ages.
- card.desc.2 **PARTIALLY_VERIFIED** (educational_claim): Includes self-paced tutorials, block-based coding, and curriculum for schools.
- card.desc.3 **UNVERIFIED** (product_fact): Supports multiple languages.

## SEO-проверка
Статус: **seo_failed** (версия 1)
- ошибка: the Fact Checker failed the text: card.learning_lang: the card says "bilingual", the sources say "english-lang"
- замечание: only 55 words in 4 sections
- замечание: RU: meta description of 220 characters

## Контроль качества
Решение: **REJECT**, оценка 66, 2026-12-29T08:46:22Z
- блокирует [C card_field_contradicted → reject]: card.learning_lang: the card says "bilingual", the sources say "english-lang"
- блокирует [C fact_human → human]: statements for a person: audience.1
- блокирует [F child_safety → human]: summary (educational_claim): It provides a K–12 curriculum focused on computer science, A; audience.1 (age_claim): The curriculum is for grades K through 12.; card.desc.1 (age_claim): Non-profit platform providing free computer science courses
- замечание [D seo_short]: only 55 words in 4 sections
- замечание [D seo_description]: RU: meta description of 220 characters
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-29T08:39:06Z claim_added: research (research-1)
- 2026-12-29T08:39:06Z claim_added: research (research-1)
- 2026-12-29T08:39:06Z claim_added: research (research-1)
- 2026-12-29T08:39:06Z claim_added: research (research-1)
- 2026-12-29T08:39:06Z status_changed: research (research-1)
- 2026-12-29T08:40:40Z enrichment_saved: enrichment (enrich-1)
- 2026-12-29T08:40:40Z status_changed: enrichment (enrich-1)
- 2026-12-29T08:44:37Z fact_check_saved: fact check (factcheck-1) of text version 1
- 2026-12-29T08:46:22Z seo_review_saved: SEO & editorial review (seo-1) of text version 1
- 2026-12-29T08:46:22Z quality_decision: Quality Controller (quality-1): card_field_contradicted, child_safety, fact_human
