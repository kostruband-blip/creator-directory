Мега каталог (v2.0)

Изолированный каркас на базе Next.js (App Router) + TypeScript со статической генерацией и отдельным Python-контуром сбора проверяемых досье для любых тематик (ПО и сервисы, детские сказки, музыка, техника и др.).

Структура

• docs/ — утверждённый scope, базовые правила безопасности и команды запуска.
• profiles/ — профили тематик (<тема>.json): подпути сайта, шаблоны внешних источников, фокус проходов и правила фильтрации тона.
• src/app/ — публичный контур каталога (статическая сборка).
• src/lib/ — чистые модули проверки цепочки доказательств (fact-checker.ts), сборки черновика карточки (card-composer.ts), ревью (seo-reviewer.ts, quality-gate.ts) и контроля публикации (publication-gate.ts).
• data/ — контур данных (sources, evidence, items).
• research/ — изолированный контур Python-скриптов исследования (gemini_dispatcher.py, gemini_pipeline.py, research_engine.py).
• tests/ — локальные проверки и тесты.

Разделение этапов

1. Сбор досье (research/) — забирает кандидата queued из %LOCALAPPDATA%\MegaCatalog-v2\discovery\queue.json, отсекает заглушки короче 1200 символов, прогоняет проходы через карусель моделей Gemini, проверяет дословное совпадение цитаты quote и сохраняет stage4-dossier.json и evidence-store-bundle.json в %LOCALAPPDATA%\MegaCatalog-v2\research\<id>\gemini-runs\<timestamp>\ со статусом утверждений pending (publishable: false).
2. Смысловая сверка — проверяет, следует ли русская формулировка statement строго из своей цитаты excerpt (entailed -> supported, contradicted -> contradicted, inconclusive -> insufficient).
3. Сборка и публикация (src/lib/) — на входе в composeCardDraft добавляет поля витрины (slug, defaultLocale, publishedVersionId), не требуя их на этапе сбора, и пропускает карточку в релиз только после seo_review, quality_gate и явного одобрения human_review.

Локальные команды

• npm run dev — локальный запуск для разработки.
• npm run typecheck — проверка типов TypeScript.
• npm run build — статическая сборка проекта.