# Iconosquare (creators/iconosquare)

**Состояние:** ждёт решения · автоматическое решение: **HUMAN_REVIEW_REQUIRED** (оценка —) · текст версии —

## Почему на проверке
- **источники противоречат друг другу** — conflicting sources for publisher
- **источники противоречат друг другу** — conflicting sources for publisher

## Как решить
Напишите комментарий в этом PR (одна строка — одно решение):

```
/review creators iconosquare approve <комментарий>
/review creators iconosquare request_revision <что исправить>
/review creators iconosquare reject <почему>
/review creators iconosquare need_more_evidence <каких данных не хватает>
/review creators iconosquare defer <почему>
/review creators iconosquare approve_with_edits desc_ru="новый текст" -- <комментарий>
```
Решения вступают в силу после слияния этого PR. Карточки и страницы сейчас не меняются (режим наблюдения).

## Исходная карточка
```json
{
  "id": "iconosquare",
  "name": "Iconosquare",
  "category": "analytics",
  "featured": false,
  "pricing_type": "paid",
  "pricing_en": "14-day free trial; paid from $33/mo",
  "pricing_ru": "14 дней бесплатно; тарифы от $33/мес",
  "pricing_uk": "14 днів безкоштовно; тарифи від $33/міс",
  "desc_en": "Iconosquare tracks performance, audience growth, engagement, and competitor benchmarks across Instagram, TikTok, and YouTube. Built for creators, brands, and agencies, it replaces messy spreadsheets with clear reporting and content scheduling.",
  "desc_ru": "Iconosquare отслеживает статистику, рост аудитории, вовлеченность и показатели конкурентов в Instagram, TikTok и YouTube. Платформа создана для авторов, брендов и агентств и заменяет громоздкие таблицы понятными отчетами и планированием контента.",
  "desc_uk": "Iconosquare відстежує статистику, зростання аудиторії, залученість і показники конкурентів в Instagram, TikTok і YouTube. Платформа створена для авторів, брендів та агенцій і замінює громіздкі таблиці зрозумілими звітами та плануванням контенту.",
  "tags": [
    "analytics",
    "instagram",
    "tiktok",
    "youtube",
    "reporting",
    "benchmarks"
  ],
  "url": "https://www.iconosquare.com",
  "added_at": "2026-12-24"
}
```

## Новая версия (текст —, —, —)

## Отличия
Предыдущей версии текста нет. Описание в карточке сейчас: «Iconosquare отслеживает статистику, рост аудитории, вовлеченность и показатели конкурентов в Instagram, TikTok и YouTube. Платформа создана для авторов, брендов и агентств и заменяет громоздкие таблицы понятными отчетами и планированием контента.»

## Источники
| id | адрес | тип | HTTP | проверен |
|---|---|---|---|---|
| src-001 | https://www.iconosquare.com | official_website | 200 | 2027-01-02T08:47:05Z |
| src-002 | https://apps.apple.com/us/app/iconosquare-companion-app/id6744056528 | official_app_store | 200 | 2027-01-02T08:47:05Z |
| src-003 | https://play.google.com/store/apps/details?id=com.iconosquare.appandroid | official_google_play | 200 | 2027-01-02T08:47:05Z |
| src-004 | https://www.iconosquare.com/en/about-us | official_website | 200 | 2027-01-02T08:47:05Z |

## Факты и подтверждающие фрагменты
- `name` = "Iconosquare" — **verified** «Iconosquare: Analytics-First Social Media Management Tool»
- `platforms` = ["android", "ios"] — **verified** «‎Iconosquare Companion App App - App Store»; «body,html{height:100%;overflow:hidden}body{-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale;color:rgba(0,0,0,0.87);font-family:Roboto,RobotoDraft,Helvetica,Arial,sans-serif;margin:»
- `pricing.type` = "freemium" — **verified** «… Vision Requires visionOS 1.0 or later. Languages English and 2 more English, French, German Age Rating 4+ 4+ Learn More In-App Purchases Yes Launch $33.00 Scale $69.00 Excel $115.99 Learn More Copyr»
- `publisher` = "Apple Inc" — **contradicted** «… الولايات المتحدة США 美国 (简体中文) États-Unis (Français France) 미국 Estados Unidos (Português Brasil) Hoa Kỳ 美國 (繁體中文台灣) Copyright © 2027 Apple Inc. All rights reserved. Internet Service Terms App Store »
- `publisher` = "Iconosquare SAS" — **contradicted** «… Positive Group Marketing partnerships Affiliate program Product updates Help center Contact us 100% EU GDPR compliant © 2026 Iconosquare SAS 12 rue Armand Barbès, 87000 Limoges, France Terms of use »; «… Positive Group Marketing partnerships Affiliate program Product updates Help center Contact us 100% EU GDPR compliant © 2026 Iconosquare SAS 12 rue Armand Barbès, 87000 Limoges, France Terms of use »
- `purpose` = "The all-in-one social media management platform for managers running 3+ profiles. Schedule, analyze, report, listen acr — **verified** «The all-in-one social media management platform for managers running 3+ profiles. Schedule, analyze, report, listen across every network, from one dashboard.»
- `url` = "https://www.iconosquare.com/en" — **verified** «Iconosquare: Analytics-First Social Media Management Tool»

## Конфликты источников
- `publisher`: [{"value": "Apple Inc", "source_ids": ["src-002"]}, {"value": "Iconosquare SAS", "source_ids": ["src-001", "src-004"]}]

## Проверка фактов
Статус: **нет для этой версии** (версия —, —)

## SEO-проверка
Статус: **нет для этой версии** (версия —)

## Контроль качества
Решение: **HUMAN_REVIEW_REQUIRED**, оценка None, 2026-12-24T08:44:07Z
- блокирует [A source_conflict → human]: conflicting sources for publisher

## История
- 2026-12-24T08:38:57Z claim_added: research (research-1)
- 2026-12-24T08:38:57Z claim_added: research (research-1)
- 2026-12-24T08:38:57Z claim_added: research (research-1)
- 2026-12-24T08:38:57Z status_changed: research (research-1)
- 2026-12-24T08:44:07Z quality_decision: Quality Controller (quality-1): source_conflict
- 2027-01-02T08:47:05Z source_updated: research (research-1)
- 2027-01-02T08:47:05Z source_updated: research (research-1)
- 2027-01-02T08:47:05Z source_updated: research (research-1)
- 2027-01-02T08:47:05Z source_updated: research (research-1)
- 2027-01-02T08:47:05Z monitoring_check: Quality Monitoring (monitor-1): card_differs, page_changed
