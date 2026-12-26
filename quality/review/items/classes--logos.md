# Logos (classes/logos)

**Состояние:** ждёт решения · автоматическое решение: **REJECT** (оценка 80) · текст версии 1

## Почему на проверке
- **сомнительные сведения о безопасности или обучающие обещания** — card.desc.1 (educational_claim): Educational center providing online math tutoring for school; card.desc.2 (educational_claim): Live lessons help students master the school curriculum and
- **сомнительные сведения о безопасности или обучающие обещания** — card.desc.1 (educational_claim): Educational center providing online math tutoring for school; card.desc.2 (educational_claim): Live lessons help students master the school curriculum and
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review classes logos approve <комментарий>
/review classes logos request_revision <что исправить>
/review classes logos reject <почему>
/review classes logos need_more_evidence <каких данных не хватает>
/review classes logos defer <почему>
/review classes logos approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "logos",
  "name": "Logos",
  "url": "https://logos-school.com/",
  "desc_en": "Educational center providing online math tutoring for schoolchildren. Live lessons help students master the school curriculum and prepare for exams. Paid.",
  "desc_ru": "Образовательный центр, предоставляющий онлайн-репетиторство по математике. Живые уроки помогают освоить школьную программу и подготовиться к экзаменам. Платно.",
  "desc_uk": "Освітній центр, що надає онлайн-репетиторство з математики для школярів. Живі уроки допомагають засвоїти шкільну програму та підготуватися до іспитів. Платно.",
  "subject": "math",
  "learning_lang": "ukrainian",
  "added_at": "2026-12-26"
}
```

## Новая версия (текст 1, enriched, enrich-1)

**EN**
- summary: Logos is a school offering programs for children including coding, English, and math.
- audience: The PreSchool program is for children aged 5-6.
- format: The site says the interface language is English.

**RU**
- summary: Logos — это школа, предлагающая программы для детей, включая программирование, английский язык и математику.
- audience: Программа PreSchool предназначена для детей в возрасте 5-6 лет.
- format: На сайте сказано, что язык интерфейса — английский.

**UK**
- summary: Logos — це школа, що пропонує програми для дітей, включаючи програмування, англійську мову та математику.
- audience: Програма PreSchool призначена для дітей віком 5-6 років.
- format: На сайті сказано, що мова інтерфейсу — англійська.

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Образовательный центр, предоставляющий онлайн-репетиторство по математике. Живые уроки помогают освоить школьную программу и подготовиться к экзаменам. Платно.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://logos-school.com/ | official_website | 200 | 2026-12-26T08:39:27Z |

## Факты и подтверждающие фрагменты
- `ages` = "5-6" — **verified** «… в 4 роки, а вже з 5 років діти йдуть навчатися за програмою PreSchool! Наша програма PreSchool розрахована на дітей 5–6 років, які вже переросли формат дитячого садка, але до школи ще не йдуть. 2. У»
- `learning_lang` = "english-lang" — **partially_verified** «page language: en»
- `name` = "Logos" — **verified** «Logos School 🏫 Школа, де діти щасливі, а батьки задоволені»
- `purpose` = "Школа має власну ефективну методику освіти школярів, яка полягає в розумінні мотивації як рушійної сили в освіті дитини — **verified** «Школа має власну ефективну методику освіти школярів, яка полягає в розумінні мотивації як рушійної сили в освіті дитини. Київ: 0676466340 Дніпро: 0670096600»
- `subject` = ["coding", "english", "math"] — **verified** «… навчання. Що Ми Пропонуємо? Для молодшої школи 1. Piskel: учні вивчають створення анімації та піксельних мультфільмів. 2. Програмування на Code.org: курси візуального програмування, які розвивають л»; «… формат дитячого садка, але до школи ще не йдуть. 2. У першій половині дня проходять усі основні інтелектуальні заняття: математика, грамота, читання, навколишній світ, експерименти та English. 3. У »
- `url` = "https://www.logos-school.com/" — **verified** «Logos School 🏫 Школа, де діти щасливі, а батьки задоволені»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **fact_check_failed** (версия 1, gemini-flash-lite-latest)
- format.1 **PARTIALLY_VERIFIED** (product_fact): The site says the interface language is English.
- card.desc.1 **UNVERIFIED** (educational_claim): Educational center providing online math tutoring for schoolchildren.
- card.desc.2 **UNVERIFIED** (educational_claim): Live lessons help students master the school curriculum and prepare for exams.

## SEO-проверка
Статус: **seo_failed** (версия 1)
- ошибка: the Fact Checker failed the text: card.learning_lang: the card says "ukrainian", the sources say "english-lang"
- замечание: only 29 words in 3 sections

## Контроль качества
Решение: **REJECT**, оценка 80, 2026-12-26T08:46:36Z
- блокирует [C card_field_contradicted → reject]: card.learning_lang: the card says "ukrainian", the sources say "english-lang"
- блокирует [F child_safety → human]: card.desc.1 (educational_claim): Educational center providing online math tutoring for school; card.desc.2 (educational_claim): Live lessons help students master the school curriculum and
- замечание [D seo_short]: only 29 words in 3 sections
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-26T08:39:27Z claim_added: research (research-1)
- 2026-12-26T08:39:27Z claim_added: research (research-1)
- 2026-12-26T08:39:27Z claim_added: research (research-1)
- 2026-12-26T08:39:27Z claim_added: research (research-1)
- 2026-12-26T08:39:27Z status_changed: research (research-1)
- 2026-12-26T08:39:31Z enrichment_saved: enrichment (enrich-1)
- 2026-12-26T08:39:31Z status_changed: enrichment (enrich-1)
- 2026-12-26T08:45:27Z fact_check_saved: fact check (factcheck-1) of text version 1
- 2026-12-26T08:46:36Z seo_review_saved: SEO & editorial review (seo-1) of text version 1
- 2026-12-26T08:46:36Z quality_decision: Quality Controller (quality-1): card_field_contradicted, child_safety
