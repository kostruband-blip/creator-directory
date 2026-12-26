# Art Classes for Kids (classes/art-classes-for-kids)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка 70) · текст версии 1

## Почему на проверке
- **сомнительные сведения о безопасности или обучающие обещания** — card.desc.1 (age_claim): Virtual art instruction platform for children aged 5-15 offe
- **сомнительные сведения о безопасности или обучающие обещания** — card.desc.1 (age_claim): Virtual art instruction platform for children aged 5-15 offe
- _заметка:_ возможные проблемы с авторскими правами: лицензия не найдена — no licence found: nothing of the source may be copied

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review classes art-classes-for-kids approve <комментарий>
/review classes art-classes-for-kids request_revision <что исправить>
/review classes art-classes-for-kids reject <почему>
/review classes art-classes-for-kids need_more_evidence <каких данных не хватает>
/review classes art-classes-for-kids defer <почему>
/review classes art-classes-for-kids approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "art-classes-for-kids",
  "name": "Art Classes for Kids",
  "url": "https://www.artclassesforkids.com/",
  "desc_en": "Virtual art instruction platform for children aged 5-15 offering step-by-step painting, drawing, and sculpting project courses.",
  "desc_ru": "Виртуальная арт-платформа для детей 5–15 лет, обучающая живописи, рисованию и лепке с помощью пошаговых видеоуроков.",
  "desc_uk": "Віртуальна арт-платформа для дітей 5–15 років, що навчає живопису, малюванню та ліпленню за допомогою покрокових відеоуроків.",
  "subject": "art",
  "learning_lang": "english-lang",
  "added_at": "2026-12-23"
}
```

## Новая версия (текст 1, enriched, enrich-1)

**EN**
- summary: According to the site, Art Classes for Kids is an online platform that focuses on art.
- format: The service is available as a website.
- format: According to the site, the interface is in English.
- limitations: According to the site, the interface is in English.
- before_signup: Parents should verify the language used in the lessons, as only the website interface language is stated.

**RU**
- summary: Согласно сайту, Art Classes for Kids — это онлайн-платформа, которая специализируется на искусстве.
- format: Сервис доступен в виде веб-сайта.
- format: Согласно сайту, интерфейс на английском языке.
- limitations: Согласно сайту, интерфейс на английском языке.
- before_signup: Родителям следует проверить язык, используемый на уроках, так как указан только язык интерфейса веб-сайта.

**UK**
- summary: Згідно з сайтом, Art Classes for Kids є онлайн-платформою, яка зосереджена на мистецтві.
- format: Сервіс доступний як вебсайт.
- format: Згідно з сайтом, інтерфейс англійською мовою.
- limitations: Згідно з сайтом, інтерфейс англійською мовою.
- before_signup: Батькам слід перевірити мову, яка використовується на уроках, оскільки вказано лише мову інтерфейсу вебсайту.

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Виртуальная арт-платформа для детей 5–15 лет, обучающая живописи, рисованию и лепке с помощью пошаговых видеоуроков.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.artclassesforkids.com/ | official_website | 200 | 2026-12-23T08:39:39Z |

## Факты и подтверждающие фрагменты
- `learning_lang` = "english-lang" — **partially_verified** «page language: en»
- `name` = "Art Classes for Kids" — **partially_verified** «… ":".\/error404"},"partialRouteMatchingAllowed":true},"searchWixCodeSdk":{"language":"en"},"seo":{"context":{"siteName":"Art Classes for Kids","siteUrl":"https:\/\/www.artclassesforkids.com","domain"»
- `subject` = ["art"] — **verified** «… oute":".\/error404"},"partialRouteMatchingAllowed":true},"searchWixCodeSdk":{"language":"en"},"seo":{"context":{"siteName":"Art Classes for …»
- `url` = "https://www.artclassesforkids.com/" — **verified** «{"siteFeaturesConfigs":{"accessibilityBrowserZoom":{"isBuilder":false,"isStudio":false,"isResponsive":false},"appMonitoring":{"appsWithMonitoring":[{"appId":"135c3d92-0fea-1f9d-2ba5-2a1dfb04297e","isW»
- `license` = null — **unknown** 

## Проверка фактов
Статус: **fact_check_passed** (версия 1, gemini-4-helium)
- summary **PARTIALLY_VERIFIED** (product_fact): According to the site, Art Classes for Kids is an online platform that focuses on art.
- format.1 **PARTIALLY_VERIFIED** (availability_claim): The service is available as a website.
- format.2 **PARTIALLY_VERIFIED** (product_fact): According to the site, the interface is in English.
- limitations.1 **PARTIALLY_VERIFIED** (product_fact): According to the site, the interface is in English.
- before_signup.1 **PARTIALLY_VERIFIED** (editorial_interpretation): Parents should verify the language used in the lessons, as only the website interface language is stated.
- card.desc.1 **NEEDS_HUMAN_REVIEW** (age_claim): Virtual art instruction platform for children aged 5-15 offering step-by-step painting, drawing, and sculpting project courses.

## SEO-проверка
Статус: **seo_warning** (версия 1)
- замечание: only 58 words in 4 sections
- замечание: the same item twice: format.2 = limitations.1

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка 70, 2026-12-26T08:46:36Z
- блокирует [F child_safety → human]: card.desc.1 (age_claim): Virtual art instruction platform for children aged 5-15 offe
- замечание [D seo_short]: only 58 words in 4 sections
- замечание [D seo_repeated]: the same item twice: format.2 = limitations.1
- замечание [F licence_unknown]: no licence found: nothing of the source may be copied

## История
- 2026-12-23T08:39:39Z claim_added: research (research-1)
- 2026-12-23T08:39:39Z claim_added: research (research-1)
- 2026-12-23T08:39:39Z claim_added: research (research-1)
- 2026-12-23T08:39:39Z status_changed: research (research-1)
- 2026-12-23T08:49:40Z quality_decision: Quality Controller (quality-1): no_text
- 2026-12-26T08:42:33Z enrichment_saved: enrichment (enrich-1)
- 2026-12-26T08:42:33Z status_changed: enrichment (enrich-1)
- 2026-12-26T08:45:29Z fact_check_saved: fact check (factcheck-1) of text version 1
- 2026-12-26T08:46:36Z seo_review_saved: SEO & editorial review (seo-1) of text version 1
- 2026-12-26T08:46:36Z quality_decision: Quality Controller (quality-1): child_safety
- раньше: решение INSUFFICIENT_DATA (2026-12-23T08:49:40Z)
