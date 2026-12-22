Команды MegaCatalog-v2


1. Поиск и сбор досье (Python-контур)

Поиск нового кандидата и добавление его в очередь %LOCALAPPDATA%\MegaCatalog-v2\discovery\queue.json:
powershell
py -m discovery.internet_discovery --category editing --limit 1
Будьте обачні, використовуючи код.
Обработка первого кандидата со статусом queued (с построчным логом FETCH, FALLBACK, PASS start / PASS done и перебором моделей Gemini):
powershell
py -u -m research.gemini_pipeline process-one
Будьте обачні, використовуючи код.
• Страницы короче 1200 символов отбрасываются как заглушки.
• В карусели research\gemini_dispatcher.py исключена устаревшая ветка gemini-2.5-* и приоритезирована gemini-3.5-flash-lite с автоматическим переключением при 429, 503 и таймаутах.
• На выходе создаётся папка %LOCALAPPDATA%\MegaCatalog-v2\research\<id>\gemini-runs\<timestamp>\ с файлами stage4-dossier.json и evidence-store-bundle.json; все утверждения имеют статус pending и publishable: false.

2. Подключение новой тематики (профиль profiles/<тема>.json)

Чтобы не привязывать сборщик к софтовым путям (/pricing, /docs) и агрегаторам отзывов вроде Trustpilot (неподходящим для детских сказок, музыки или узких справочников), настройки ниши выносятся в отдельный JSON-профиль:
• profile_id, label — код и название тематики (например, saas, kids-stories, music, hardware).
• url_suffixes — допустимые подпути на домене объекта ([], если используется только исходная ссылка; ["/pricing", "/docs"] только для ПО и сервисов; ["/about", "/audio"] для сказок; ["/about", "/releases"] для музыки).
• external_sources — шаблоны внешних справочников с {domain} или {name} ([], если внешние отзовики не нужны).
• passes — тематический фокус для четырёх обязательных слотов контракта (capability, limit, pricing, alternative) и дополнительных заметок (caveat, audience):
	• capability — функции (ПО) / сюжет, герои, формат (сказки) / жанр, состав, релизы (музыка).
	• pricing — тарифы и оплата (ПО) / бесплатный доступ, подписка, покупка книги (сказки) / стриминг, покупка, лицензия (музыка).
	• limit — квоты и лимиты (ПО) / возраст, длительность, наличие рекламы (сказки) / хронометраж, регион, права (музыка).
	• alternative — аналогичные сервисы (ПО) / похожие истории по возрасту и теме (сказки) / близкие исполнители и альбомы (музыка).
• content_rules — требования к тону и фильтрации (например, запрет грубой лексики и споров из отзывов для детских каталогов).
При переходе от досье к сборке карточки (composeCardDraft) поля витрины (slug, defaultLocale, publishedVersionId) подставляются на этапе сборки и не хранятся в сыром досье.

3. Полная проверка проекта (типы, тесты, сборка Next.js)

bash
npm run verify:all
Будьте обачні, використовуючи код.

4. Сборка статического сайта из JSON-датасета

bash
npm run build:site -- --input ./dataset.json --origin https://catalog.example --out ./out-site
Будьте обачні, використовуючи код.

5. Сборка статического сайта из проверенной папки экспорта Stage 12

bash
npm run build:site -- --export-dir ./exported-release --origin https://catalog.example --out ./out-site
Будьте обачні, використовуючи код.

6. Сквозной запуск: конвейер -> релиз -> экспорт -> проверка SHA-256 -> сайт

bash
npm run publish:pipeline -- \
  --candidates ./candidates.json \
  --release-id rel-2026-12-19 \
  --built-at 2026-12-19T12:00:00.000Z \
  --export-dir ./exported-release \
  --origin https://catalog.example \
  --out ./out-site
Будьте обачні, використовуючи код.