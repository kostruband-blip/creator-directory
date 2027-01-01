# Chess Wizards (classes/chess-wizards)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка 67) · текст версии 1

## Почему на проверке
- **сомнительные сведения о безопасности или обучающие обещания** — card.desc.1 (age_claim): US-based chess school for children ages 6 to 12.; card.desc.3 (educational_claim): Focuses on chess rules, tactics, strategy, and sportsmanship
- **сомнительные сведения о безопасности или обучающие обещания** — card.desc.1 (age_claim): US-based chess school for children ages 6 to 12.; card.desc.3 (educational_claim): Focuses on chess rules, tactics, strategy, and sportsmanship
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review classes chess-wizards approve <комментарий>
/review classes chess-wizards request_revision <что исправить>
/review classes chess-wizards reject <почему>
/review classes chess-wizards need_more_evidence <каких данных не хватает>
/review classes chess-wizards defer <почему>
/review classes chess-wizards approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "chess-wizards",
  "name": "Chess Wizards",
  "url": "https://chesswizards.com/",
  "desc_en": "US-based chess school for children ages 6 to 12. Offers live online group lessons, interactive games, and seasonal camps taught by trained instructors. Focuses on chess rules, tactics, strategy, and sportsmanship. Paid enrollment per session.",
  "desc_ru": "Американская шахматная школа для детей 6–12 лет. Проводит живые онлайн-занятия в группах, учебные турниры и сезонные лагеря с тренерами. Дети изучают правила, тактику, стратегию и спортивную этику. Обучение платное, оплата за курс.",
  "desc_uk": "Американська шахова школа для дітей 6–12 років. Проводить живі онлайн-заняття в групах, навчальні турніри та сезонні табори з тренерами. Діти вивчають правила, тактику, стратегію й спортивну етику. Навчання платне, оплата за курс.",
  "subject": "chess",
  "learning_lang": "english-lang",
  "added_at": "2027-01-01"
}
```

## Новая версия (текст 1, enriched, enrich-1)

**EN**
- summary: Chess Wizards provides activities focused on chess.
- format: According to the website, the interface is in English.
- before_signup: Parents should verify the language used in lessons, as only the site interface language is indicated.

**RU**
- summary: Chess Wizards предоставляет мероприятия, ориентированные на шахматы.
- format: Согласно сайту, интерфейс на английском языке.
- before_signup: Родителям следует проверить язык, используемый на уроках, поскольку указан только язык интерфейса сайта.

**UK**
- summary: Chess Wizards надає заходи, орієнтовані на шахи.
- format: Згідно з сайтом, інтерфейс англійською мовою.
- before_signup: Батькам слід перевірити мову, яка використовується на уроках, оскільки вказано лише мову інтерфейсу сайту.

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Американская шахматная школа для детей 6–12 лет. Проводит живые онлайн-занятия в группах, учебные турниры и сезонные лагеря с тренерами. Дети изучают правила, тактику, стратегию и спортивную этику. Обучение платное, оплата за курс.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://chesswizards.com/ | official_website | 200 | 2027-01-01T08:45:35Z |
| src-002 | https://chesswizards.com/faq/ | official_faq | 200 | 2027-01-01T08:45:35Z |
| src-003 | https://chesswizards.com/about/ | official_website | 200 | 2027-01-01T08:45:35Z |

## Факты и подтверждающие фрагменты
- `learning_lang` = "english-lang" — **partially_verified** «page language: en»
- `name` = "Chess Wizards" — **verified** «Home - Chess Is The Best With Chess Wizards»
- `publisher` = "Chess Wizards Privacy Policy" — **partially_verified** «… Submit Home About us For Schools Camps Online Lessons Practice Blog and Buzz Contact us FAQ Careers Follow Us © 2026 Chess Wizards Privacy Policy»; «… Home About us For Schools Camps Online Lessons Practice Blog and Buzz Contact us FAQ Careers Follow Us © 2027 Chess Wizards Privacy Policy»
- `purpose` = "Chess Is The Best With Chess Wizards!" — **verified** «Chess Is The Best With Chess Wizards!»
- `subject` = ["chess"] — **verified** «Home - Chess Is The Best With Chess Wizards About Us For Schools Careers Camps Blog Log In Register About Us For Schools Careers Camps …»; «FAQ - Chess Is The Best With Chess Wizards About Us For Schools Careers Camps Blog Log In Register About Us For Schools Careers Camps …»
- `url` = "https://chesswizards.com/" — **verified** «Home - Chess Is The Best With Chess Wizards»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **fact_check_passed** (версия 1, gemini-3.6-flash)
- summary **PARTIALLY_VERIFIED** (product_fact): Chess Wizards provides activities focused on chess.
- format.1 **PARTIALLY_VERIFIED** (product_fact): According to the website, the interface is in English.
- before_signup.1 **NOT_APPLICABLE** (editorial_interpretation): Parents should verify the language used in lessons, as only the site interface language is indicated.
- card.desc.1 **NEEDS_HUMAN_REVIEW** (age_claim): US-based chess school for children ages 6 to 12.
- card.desc.2 **PARTIALLY_VERIFIED** (product_fact): Offers live online group lessons, interactive games, and seasonal camps taught by trained instructors.
- card.desc.3 **UNVERIFIED** (educational_claim): Focuses on chess rules, tactics, strategy, and sportsmanship.
- card.desc.4 **UNVERIFIED** (pricing_claim): Paid enrollment per session.

## SEO-проверка
Статус: **seo_warning** (версия 1)
- замечание: only 32 words in 3 sections
- замечание: EN: meta description of 242 characters
- замечание: RU: meta description of 231 characters
- замечание: UK: meta description of 230 characters

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка 67, 2027-01-01T08:51:55Z
- блокирует [F child_safety → human]: card.desc.1 (age_claim): US-based chess school for children ages 6 to 12.; card.desc.3 (educational_claim): Focuses on chess rules, tactics, strategy, and sportsmanship
- замечание [D seo_short]: only 32 words in 3 sections
- замечание [D seo_description]: EN: meta description of 242 characters
- замечание [D seo_description]: RU: meta description of 231 characters
- замечание [D seo_description]: UK: meta description of 230 characters
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2027-01-01T08:45:35Z claim_added: research (research-1)
- 2027-01-01T08:45:35Z claim_added: research (research-1)
- 2027-01-01T08:45:35Z claim_added: research (research-1)
- 2027-01-01T08:45:35Z claim_added: research (research-1)
- 2027-01-01T08:45:35Z status_changed: research (research-1)
- 2027-01-01T08:50:17Z enrichment_saved: enrichment (enrich-1)
- 2027-01-01T08:50:17Z status_changed: enrichment (enrich-1)
- 2027-01-01T08:51:06Z fact_check_saved: fact check (factcheck-1) of text version 1
- 2027-01-01T08:51:55Z seo_review_saved: SEO & editorial review (seo-1) of text version 1
- 2027-01-01T08:51:55Z quality_decision: Quality Controller (quality-1): child_safety
