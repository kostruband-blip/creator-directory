/* CreatorDirectory front-end: no frameworks, no build step. */
(function () {
  "use strict";

  var LANGS = ["en", "ru", "uk"];
  var CATS = ["shorts", "captions", "dubbing", "thumbnails", "analytics", "telegram"];
  var PRICES = ["all", "free", "freemium", "paid"];

  /* ---------- Translations (EN must stay 100% Latin) ---------- */
  var I18N = {
    en: {
      htmlTitle: "CreatorDirectory - Best AI Tools and Telegram Bots for YouTube, TikTok, Reels and Telegram Creators",
      metaDesc: "Curated directory of the best AI tools and Telegram bots for video creators: Shorts clippers, auto captions, AI dubbing, thumbnails, analytics and Telegram channel growth. Free, freemium and paid.",
      skip: "Skip to catalog",
      navCatalog: "Catalog", navSubmit: "Submit Tool",
      heroTitle: "Best AI Tools and Telegram Bots for Video Creators",
      heroSub: "A curated catalog for YouTube, TikTok, Reels and Telegram creators: Shorts clippers, captions, AI dubbing, thumbnails, analytics and channel growth.",
      searchLabel: "Search tools", searchPh: "Search by name, description or tag...",
      catalogTitle: "Tool catalog", filterCategory: "Category", filterPrice: "Pricing",
      catAll: "All tools",
      cat: { shorts: "Shorts & Clips", captions: "Captions", dubbing: "AI Dubbing & Voice", thumbnails: "Thumbnails", analytics: "Analytics", telegram: "Telegram Tools" },
      price: { all: "All prices", free: "Free", freemium: "Freemium", paid: "Paid" },
      found: function (n, total) { return "Showing " + n + " of " + total + " tools"; },
      empty: "Nothing found. Try another keyword or reset the filters.",
      reset: "Reset filters",
      visit: "Visit website", openTg: "Open in Telegram", orderTg: "Order in Telegram", featured: "Featured",
      pricingLabel: "Price:", loadError: "Could not load the live catalog. Showing a cached version.",
      submitTitle: "Submit Your Tool",
      submitSub: "Get your AI tool or Telegram bot in front of thousands of YouTube, TikTok and Telegram creators. Choose a listing plan:",
      t1Name: "Standard Listing", t1Price: "Free",
      t1f1: "Moderation queue up to 14 days", t1f2: "Regular card in your category", t1f3: "EN / RU / UA description",
      t2Name: "Fast-Track Review", t2Price: "$19 (790 UAH)",
      t2f1: "Published within 24 hours", t2f2: "\"Verified\" check mark", t2f3: "Priority moderation and editing",
      t3Name: "Top-3 Featured Spot", t3Price: "$49 (1990 UAH)",
      t3f1: "Pinned at the top of the home page and category", t3f2: "30 days of placement", t3f3: "Gold frame and Featured badge",
      tCta: "Submit via Telegram", tPopular: "Most popular",
      payNote: "Pay by card (Payoneer invoice), Telegram Stars or crypto — USDT / TON via @CryptoBot",
      payCrypto: "Pay with USDT on the site", cryptoTitle: "Submit and pay with USDT",
      payMethods: "Payment:", payBot: "⭐ via the bot", payCryptoSite: "🪙 Crypto USDT (right on the site)",
      fName: "Your tool's name", fUrl: "Link to your website or Telegram bot", fDesc: "Short description of your tool",
      phName: "e.g. AI Clipper — Shorts from long videos", phNameShort: "e.g. AI Clipper",
      phUrl: "https://your-tool.com or https://t.me/your_bot", phUrlShort: "https://your-tool.com",
      phDesc: "e.g. An AI clipper that turns long YouTube videos into Shorts with subtitles. For vloggers and podcasters.",
      phEmail: "name@example.com — we will reply here", phEmailShort: "name@example.com",
      fDescHint: "20–460 characters: what it does and who it is for.", fCat: "Category", fEmail: "Your email for questions",
      fLang: "Description language", langEn: "English", langRu: "Russian", langUk: "Ukrainian",
      cryptoHint: "You will pay in USDT via @CryptoBot. This page checks the payment automatically.",
      cryptoGo: "Continue to payment", cryptoCancel: "Cancel", cryptoWait: "Creating invoice…",
      errName: "Enter the tool name.", errUrl: "Enter a valid link, for example https://your-tool.com",
      errDesc: "The description must be 20–460 characters long.", errCat: "Choose a category.", errEmail: "Enter a valid email.",
      cryptoUnavailable: "Crypto payment is unavailable right now. Please submit via our Telegram bot:",
      waitTitle: "Pay {amount} USDT", waitText: "The invoice opens in @CryptoBot in Telegram. Keep this page open: we check the payment every 5 seconds.",
      payBtn: "Pay in @CryptoBot", payWeb: "or pay in the browser", waiting: "Waiting for payment…",
      expired: "The invoice has expired. Create a new one, your answers are saved.", newInvoice: "Create a new invoice",
      doneTitle: "Application received", doneText: "Thank you! Payment confirmed. Your tool will be published within 24 hours.",
      doneEmail: "If we have questions, we will write to {email}.", doneClose: "Back to the catalog",
      cryptoPlans: { fast19: "Fast-Track Review — 19 USDT", top49: "Top-3 Featured Spot — 49 USDT" },
      paidNote: "Thank you! Payment received. Your tool will be published within 24 hours. If you have questions, write to our Telegram bot.",
      faqTitle: "FAQ",
      q1: "How are tools selected?",
      a1: "Every tool is checked by hand or by our automated pipeline: the website must be live, the product must solve a real task for video creators, and pricing must be transparent.",
      q2: "How often is the catalog updated?",
      a2: "New tools are added every week. Paid Fast-Track listings are published within 24 hours.",
      q3: "Which tool should I start with for Shorts?",
      a3: "If you already have long YouTube videos, start with KoShorts AI Studio: it turns a link into ready 9:16 Shorts with subtitles right inside Telegram, and the first 10 videos are free.",
      navCollections: "Collections", collectionsTitle: "Popular collections", collectionsAll: "All collections", ecoTitle: "Our tools for creators:",
      footerRights: "All rights reserved.", poweredBy: "Powered by",
      caseStudy: "Live Case Study: 100% automated Shorts workflow", details: "Details"
    },
    ru: {
      htmlTitle: "CreatorDirectory — лучшие ИИ-инструменты и Telegram-боты для авторов YouTube, TikTok, Reels и Telegram",
      metaDesc: "Каталог лучших ИИ-инструментов и Telegram-ботов для видеоавторов: нарезка Shorts, автосубтитры, ИИ-дубляж, превью, аналитика и рост Telegram-каналов. Бесплатные, условно-бесплатные и платные сервисы.",
      skip: "Перейти к каталогу",
      navCatalog: "Каталог", navSubmit: "Добавить сервис",
      heroTitle: "Лучшие ИИ-инструменты и Telegram-боты для видеоавторов",
      heroSub: "Отобранный каталог для авторов YouTube, TikTok, Reels и Telegram: нарезка Shorts, субтитры, ИИ-дубляж, превью, аналитика и рост каналов.",
      searchLabel: "Поиск сервисов", searchPh: "Поиск по названию, описанию или тегу…",
      catalogTitle: "Каталог сервисов", filterCategory: "Категория", filterPrice: "Стоимость",
      catAll: "Все сервисы",
      cat: { shorts: "Shorts и клипы", captions: "Субтитры", dubbing: "ИИ-дубляж и голос", thumbnails: "Превью", analytics: "Аналитика", telegram: "Инструменты Telegram" },
      price: { all: "Любая цена", free: "Бесплатно", freemium: "Условно-бесплатно", paid: "Платно" },
      found: function (n, total) { return "Показано " + n + " из " + total; },
      empty: "Ничего не найдено. Попробуйте другой запрос или сбросьте фильтры.",
      reset: "Сбросить фильтры",
      visit: "Перейти на сайт", openTg: "Открыть в Telegram", orderTg: "Заказать в Telegram", featured: "Закреплено",
      pricingLabel: "Цена:", loadError: "Не удалось загрузить актуальный каталог. Показана сохранённая версия.",
      submitTitle: "Добавить сервис",
      submitSub: "Покажите свой ИИ-сервис или Telegram-бота тысячам авторов YouTube, TikTok и Telegram. Выберите тариф размещения:",
      t1Name: "Базовое размещение", t1Price: "Бесплатно",
      t1f1: "Очередь модерации до 14 дней", t1f2: "Обычная карточка в категории", t1f3: "Описание на EN / RU / UA",
      t2Name: "Ускоренная публикация", t2Price: "$19 (790 грн)",
      t2f1: "Публикация за 24 часа", t2f2: "Отметка «Проверено»", t2f3: "Приоритетная модерация и редактура",
      t3Name: "Закрепление в ТОП-3", t3Price: "$49 (1990 грн)",
      t3f1: "Закрепление вверху главной страницы и категории", t3f2: "30 дней размещения", t3f3: "Золотая рамка и бейдж «Закреплено»",
      tCta: "Оставить заявку в Telegram", tPopular: "Самый популярный",
      payNote: "Оплата картой (счёт Payoneer), Telegram Stars или криптой — USDT / TON через @CryptoBot",
      payCrypto: "Оплатить USDT на сайте", cryptoTitle: "Заявка с оплатой в USDT",
      payMethods: "Оплата:", payBot: "⭐ через бота", payCryptoSite: "🪙 Crypto USDT (прямо на сайте)",
      fName: "Название вашего сервиса", fUrl: "Ссылка на ваш сайт или Telegram-бота", fDesc: "Короткое описание вашего сервиса",
      phName: "Например: ИИ-клиппер — Shorts из длинных видео", phNameShort: "Например: ИИ-клиппер",
      phUrl: "https://ваш-сервис.com или https://t.me/ваш_бот", phUrlShort: "https://ваш-сервис.com",
      phDesc: "Например: ИИ-сервис нарезает длинные видео на Shorts с субтитрами. Подходит ютуберам и подкастерам.",
      phEmail: "name@example.com — сюда ответим по заявке", phEmailShort: "name@example.com",
      fDescHint: "20–460 символов: что делает сервис и для кого он.", fCat: "Категория", fEmail: "Ваш email для связи",
      fLang: "Язык описания", langEn: "Английский", langRu: "Русский", langUk: "Украинский",
      cryptoHint: "Оплата в USDT через @CryptoBot. Страница сама проверит, что платёж прошёл.",
      cryptoGo: "Перейти к оплате", cryptoCancel: "Отмена", cryptoWait: "Создаём счёт…",
      errName: "Укажите название сервиса.", errUrl: "Укажите ссылку, например https://your-tool.com",
      errDesc: "Описание должно быть от 20 до 460 символов.", errCat: "Выберите категорию.", errEmail: "Укажите корректный email.",
      cryptoUnavailable: "Оплата криптой сейчас недоступна. Оставьте заявку через нашего Telegram-бота:",
      waitTitle: "Оплатите {amount} USDT", waitText: "Счёт откроется в @CryptoBot в Telegram. Не закрывайте эту страницу: мы проверяем оплату каждые 5 секунд.",
      payBtn: "Оплатить в @CryptoBot", payWeb: "или оплатить в браузере", waiting: "Ждём оплату…",
      expired: "Срок счёта истёк. Создайте новый, ваши ответы сохранены.", newInvoice: "Создать новый счёт",
      doneTitle: "Заявка получена", doneText: "Спасибо! Оплата подтверждена. Публикация в течение 24 часов.",
      doneEmail: "Если появятся вопросы, напишем на {email}.", doneClose: "Вернуться в каталог",
      cryptoPlans: { fast19: "Ускоренная публикация — 19 USDT", top49: "Закрепление в ТОП-3 — 49 USDT" },
      paidNote: "Спасибо! Оплата получена. Ваш сервис появится в каталоге в течение 24 часов. Если есть вопросы, напишите нашему Telegram-боту.",
      faqTitle: "Частые вопросы",
      q1: "Как отбираются сервисы?",
      a1: "Каждый сервис проверяется вручную или автоматической системой: сайт должен работать, продукт — решать реальную задачу видеоавторов, а цены — быть прозрачными.",
      q2: "Как часто обновляется каталог?",
      a2: "Новые сервисы добавляются каждую неделю. Платные заявки с ускоренной публикацией размещаются в течение 24 часов.",
      q3: "С какого инструмента начать делать Shorts?",
      a3: "Если у вас уже есть длинные видео на YouTube, начните с KoShorts AI Studio: он превращает ссылку в готовые Shorts 9:16 с субтитрами прямо в Telegram, а первые 10 видео бесплатны.",
      navCollections: "Подборки", collectionsTitle: "Популярные подборки", collectionsAll: "Все подборки", ecoTitle: "Наши инструменты для авторов:",
      footerRights: "Все права защищены.", poweredBy: "Работает на",
      caseStudy: "Живой кейс: Shorts на 100% на автомате", details: "Подробнее"
    },
    uk: {
      htmlTitle: "CreatorDirectory — найкращі ШІ-інструменти та Telegram-боти для авторів YouTube, TikTok, Reels і Telegram",
      metaDesc: "Каталог найкращих ШІ-інструментів і Telegram-ботів для відеоавторів: нарізка Shorts, автосубтитри, ШІ-дубляж, прев'ю, аналітика та зростання Telegram-каналів. Безкоштовні, умовно безкоштовні та платні сервіси.",
      skip: "Перейти до каталогу",
      navCatalog: "Каталог", navSubmit: "Додати сервіс",
      heroTitle: "Найкращі ШІ-інструменти та Telegram-боти для відеоавторів",
      heroSub: "Добірний каталог для авторів YouTube, TikTok, Reels і Telegram: нарізка Shorts, субтитри, ШІ-дубляж, прев'ю, аналітика та зростання каналів.",
      searchLabel: "Пошук сервісів", searchPh: "Пошук за назвою, описом або тегом…",
      catalogTitle: "Каталог сервісів", filterCategory: "Категорія", filterPrice: "Вартість",
      catAll: "Усі сервіси",
      cat: { shorts: "Shorts і кліпи", captions: "Субтитри", dubbing: "ШІ-дубляж і голос", thumbnails: "Прев'ю", analytics: "Аналітика", telegram: "Інструменти Telegram" },
      price: { all: "Будь-яка ціна", free: "Безкоштовно", freemium: "Умовно безкоштовно", paid: "Платно" },
      found: function (n, total) { return "Показано " + n + " з " + total; },
      empty: "Нічого не знайдено. Спробуйте інший запит або скиньте фільтри.",
      reset: "Скинути фільтри",
      visit: "Перейти на сайт", openTg: "Відкрити в Telegram", orderTg: "Замовити в Telegram", featured: "Закріплено",
      pricingLabel: "Ціна:", loadError: "Не вдалося завантажити актуальний каталог. Показано збережену версію.",
      submitTitle: "Додати сервіс",
      submitSub: "Покажіть свій ШІ-сервіс або Telegram-бота тисячам авторів YouTube, TikTok і Telegram. Оберіть тариф розміщення:",
      t1Name: "Базове розміщення", t1Price: "Безкоштовно",
      t1f1: "Черга модерації до 14 днів", t1f2: "Звичайна картка в категорії", t1f3: "Опис EN / RU / UA",
      t2Name: "Прискорена публікація", t2Price: "$19 (790 грн)",
      t2f1: "Публікація за 24 години", t2f2: "Позначка «Перевірено»", t2f3: "Пріоритетна модерація та редагування",
      t3Name: "Закріплення в ТОП-3", t3Price: "$49 (1990 грн)",
      t3f1: "Закріплення вгорі головної сторінки та категорії", t3f2: "30 днів розміщення", t3f3: "Золота рамка та бейдж «Закріплено»",
      tCta: "Залишити заявку в Telegram", tPopular: "Найпопулярніший",
      payNote: "Оплата карткою (рахунок Payoneer), Telegram Stars або криптою — USDT / TON через @CryptoBot",
      payCrypto: "Оплатити USDT на сайті", cryptoTitle: "Заявка з оплатою в USDT",
      payMethods: "Оплата:", payBot: "⭐ через бота", payCryptoSite: "🪙 Crypto USDT (просто на сайті)",
      fName: "Назва вашого сервісу", fUrl: "Посилання на ваш сайт або Telegram-бота", fDesc: "Короткий опис вашого сервісу",
      phName: "Наприклад: ШІ-кліппер — Shorts із довгих відео", phNameShort: "Наприклад: ШІ-кліппер",
      phUrl: "https://ваш-сервіс.com або https://t.me/ваш_бот", phUrlShort: "https://ваш-сервіс.com",
      phDesc: "Наприклад: ШІ-сервіс нарізає довгі відео на Shorts із субтитрами. Підходить ютуберам і подкастерам.",
      phEmail: "name@example.com — сюди відповімо щодо заявки", phEmailShort: "name@example.com",
      fDescHint: "20–460 символів: що робить сервіс і для кого він.", fCat: "Категорія", fEmail: "Ваш email для зв'язку",
      fLang: "Мова опису", langEn: "Англійська", langRu: "Російська", langUk: "Українська",
      cryptoHint: "Оплата в USDT через @CryptoBot. Сторінка сама перевірить, що платіж пройшов.",
      cryptoGo: "Перейти до оплати", cryptoCancel: "Скасувати", cryptoWait: "Створюємо рахунок…",
      errName: "Вкажіть назву сервісу.", errUrl: "Вкажіть посилання, наприклад https://your-tool.com",
      errDesc: "Опис має містити від 20 до 460 символів.", errCat: "Виберіть категорію.", errEmail: "Вкажіть коректний email.",
      cryptoUnavailable: "Оплата криптою зараз недоступна. Залиште заявку через нашого Telegram-бота:",
      waitTitle: "Сплатіть {amount} USDT", waitText: "Рахунок відкриється в @CryptoBot у Telegram. Не закривайте цю сторінку: ми перевіряємо оплату кожні 5 секунд.",
      payBtn: "Оплатити в @CryptoBot", payWeb: "або оплатити в браузері", waiting: "Чекаємо на оплату…",
      expired: "Термін рахунку минув. Створіть новий, ваші відповіді збережено.", newInvoice: "Створити новий рахунок",
      doneTitle: "Заявку отримано", doneText: "Дякуємо! Оплату підтверджено. Публікація протягом 24 годин.",
      doneEmail: "Якщо виникнуть питання, напишемо на {email}.", doneClose: "Повернутися до каталогу",
      cryptoPlans: { fast19: "Прискорена публікація — 19 USDT", top49: "Закріплення в ТОП-3 — 49 USDT" },
      paidNote: "Дякуємо! Оплату отримано. Ваш сервіс з'явиться в каталозі протягом 24 годин. Якщо є питання, напишіть нашому Telegram-боту.",
      faqTitle: "Часті запитання",
      q1: "Як відбираються сервіси?",
      a1: "Кожен сервіс перевіряється вручну або автоматичною системою: сайт має працювати, продукт — розв'язувати реальне завдання відеоавторів, а ціни — бути прозорими.",
      q2: "Як часто оновлюється каталог?",
      a2: "Нові сервіси додаються щотижня. Платні заявки з прискореною публікацією розміщуються протягом 24 годин.",
      q3: "З якого інструмента почати робити Shorts?",
      a3: "Якщо у вас уже є довгі відео на YouTube, почніть із KoShorts AI Studio: він перетворює посилання на готові Shorts 9:16 із субтитрами просто в Telegram, а перші 10 відео безкоштовні.",
      navCollections: "Добірки", collectionsTitle: "Популярні добірки", collectionsAll: "Усі добірки", ecoTitle: "Наші інструменти для авторів:",
      footerRights: "Усі права захищені.", poweredBy: "Працює на",
      caseStudy: "Живий кейс: Shorts на 100% на автоматі", details: "Детальніше"
    }
  };

  /* ---------- State ---------- */
  var state = { lang: "en", cat: "all", price: "all", q: "", tools: [] };

  var $ = function (sel) { return document.querySelector(sel); };
  var grid = $("#grid"), stats = $("#stats"), empty = $("#empty"), search = $("#search");
  var catBox = $("#catFilters"), priceBox = $("#priceFilters");

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function toolPath(id) { return "/tools/" + encodeURIComponent(id) + "/" + (state.lang === "en" ? "" : state.lang + "/"); }
  function safeUrl(u) { return /^https:\/\//i.test(u || "") ? u : "#"; }
  function t() { return I18N[state.lang]; }

  /* COLLECTIONS:START */
  var COLLECTION_LABELS = {"en": {"ai-shorts-clippers": "AI Shorts clippers", "ai-subtitle-generators": "AI subtitle generators", "ai-dubbing-voiceover": "AI dubbing & voiceover", "ai-youtube-thumbnails": "AI YouTube thumbnails", "youtube-analytics-seo": "YouTube analytics & SEO", "telegram-channel-tools": "Telegram channel tools", "free-ai-tools-for-creators": "Free AI tools for creators"}, "ru": {"ai-shorts-clippers": "Нарезка Shorts нейросетью", "ai-subtitle-generators": "Субтитры нейросетью", "ai-dubbing-voiceover": "ИИ-озвучка и дубляж", "ai-youtube-thumbnails": "Нейросети для обложек YouTube", "youtube-analytics-seo": "Аналитика и SEO для YouTube", "telegram-channel-tools": "Боты для Telegram-каналов", "free-ai-tools-for-creators": "Бесплатные нейросети для авторов"}, "uk": {"ai-shorts-clippers": "Нарізка Shorts нейромережею", "ai-subtitle-generators": "Субтитри нейромережею", "ai-dubbing-voiceover": "ШІ-озвучення та дубляж", "ai-youtube-thumbnails": "Нейромережі для обкладинок YouTube", "youtube-analytics-seo": "Аналітика та SEO для YouTube", "telegram-channel-tools": "Боти для Telegram-каналів", "free-ai-tools-for-creators": "Безкоштовні нейромережі для авторів"}};
  /* COLLECTIONS:END */
  function field(tool, base) { return tool[base + "_" + state.lang] || tool[base + "_en"] || ""; }

  /* ---------- URL <-> state ---------- */
  function readUrl() {
    var params = new URLSearchParams(location.search);
    var pathLang = (location.pathname.match(/^\/(ru|uk)\/?$/) || [])[1];
    var lang = params.get("lang") || pathLang || safeStorage("cd_lang") || "en";
    state.lang = LANGS.indexOf(lang) >= 0 ? lang : "en";
    var cat = params.get("cat");
    state.cat = CATS.indexOf(cat) >= 0 ? cat : "all";
    var price = params.get("price");
    state.price = PRICES.indexOf(price) >= 0 ? price : "all";
    state.q = (params.get("q") || "").slice(0, 100);
  }
  function writeUrl() {
    var params = new URLSearchParams();
    if (state.cat !== "all") params.set("cat", state.cat);
    if (state.price !== "all") params.set("price", state.price);
    if (state.q) params.set("q", state.q);
    var path = state.lang === "en" ? "/" : "/" + state.lang;
    // Opened as a local file: /ru and /uk paths can't be rewritten to index.html, so fall back to ?lang=
    if (location.protocol === "file:") {
      path = location.pathname;
      if (state.lang !== "en") params.set("lang", state.lang);
    }
    var qs = params.toString();
    history.replaceState(null, "", path + (qs ? "?" + qs : "") + location.hash);
  }
  function safeStorage(key, val) {
    try {
      if (val === undefined) return localStorage.getItem(key);
      localStorage.setItem(key, val);
    } catch (e) { return null; }
  }

  /* ---------- Static UI translation ---------- */
  function applyStaticI18n() {
    var d = t();
    document.documentElement.lang = state.lang;
    document.title = d.htmlTitle;
    var md = document.querySelector('meta[name="description"]');
    if (md) md.setAttribute("content", d.metaDesc);
    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      var v = d[el.getAttribute("data-i18n")];
      if (typeof v === "string") el.textContent = v;
    });
    document.querySelectorAll("[data-i18n-ph]").forEach(function (el) {
      el.setAttribute("placeholder", d[el.getAttribute("data-i18n-ph")]);
    });
    document.querySelectorAll("[data-i18n-aria]").forEach(function (el) {
      el.setAttribute("aria-label", d[el.getAttribute("data-i18n-aria")]);
    });
    document.querySelectorAll(".lang__btn").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-lang") === state.lang));
    });
    if (typeof cryptoI18n === "function") cryptoI18n(d);
    // Internal tool links in the footer (/tools/<id>/ + ru/ | uk/)
    document.querySelectorAll("[data-tool]").forEach(function (a) {
      a.setAttribute("href", toolPath(a.getAttribute("data-tool")));
    });
    // Collection links (/best/<slug>/ + ru/ | uk/)
    document.querySelectorAll("[data-col]").forEach(function (a) {
      var slug = a.getAttribute("data-col");
      a.setAttribute("href", "/best/" + (slug ? slug + "/" : "") + (state.lang === "en" ? "" : state.lang + "/"));
      var label = slug && COLLECTION_LABELS[state.lang] && COLLECTION_LABELS[state.lang][slug];
      if (label) a.textContent = label;
    });
  }

  /* ---------- Filters ---------- */
  function renderFilters() {
    var d = t();
    // Chip counts = what the grid will show for that category (pinned tools appear everywhere)
    var counts = { all: state.tools.length };
    CATS.forEach(function (c) {
      counts[c] = state.tools.filter(function (x) { return x.pinned === true || catsOf(x).indexOf(c) >= 0; }).length;
    });

    catBox.innerHTML = ["all"].concat(CATS).map(function (c) {
      var label = c === "all" ? d.catAll : d.cat[c];
      return '<button type="button" class="chip" data-cat="' + c + '" aria-pressed="' + (state.cat === c) + '">' +
        esc(label) + ' <span class="chip__count">' + (counts[c] || 0) + "</span></button>";
    }).join("");

    priceBox.innerHTML = PRICES.map(function (p) {
      return '<button type="button" class="chip" data-price="' + p + '" aria-pressed="' + (state.price === p) + '">' +
        esc(d.price[p]) + "</button>";
    }).join("");
  }

  // Main category + optional extra_categories
  function catsOf(x) {
    return [x.category].concat((x.extra_categories || []).filter(function (c) { return c !== x.category && CATS.indexOf(c) >= 0; }));
  }

  function normalize(s) { return String(s).toLowerCase().replace(/ё/g, "е"); }

  function matches(tool, words) {
    if (!words.length) return true;
    var hay = normalize([
      tool.name, tool.id, field(tool, "desc"), tool.desc_en, field(tool, "badge"),
      (tool.tags || []).join(" "), catsOf(tool).map(function (c) { return t().cat[c] + " " + c; }).join(" ")
    ].join(" "));
    return words.every(function (w) { return hay.indexOf(w) >= 0; });
  }

  function filtered() {
    var words = normalize(state.q).split(/\s+/).filter(Boolean);
    return state.tools.filter(function (x) {
      // Pinned tools (KoShorts) ignore category/price filters and stay on top; search still applies
      if (x.pinned === true) return matches(x, words);
      return (state.cat === "all" || catsOf(x).indexOf(state.cat) >= 0) &&
        (state.price === "all" || x.pricing_type === state.price) &&
        matches(x, words);
    });
  }

  /* ---------- Cards ---------- */
  function initials(name) {
    var parts = String(name).replace(/[^A-Za-z0-9 ]/g, " ").trim().split(/\s+/);
    return ((parts[0] || "?")[0] + (parts[1] ? parts[1][0] : "")).toUpperCase();
  }

  function card(x) {
    var d = t();
    var badge = field(x, "badge");
    var isOwn = /(koshorts|creator-studio-ai-psi|creator-directory-chi)\.vercel\.app/.test(x.url);
    var rel = isOwn ? "noopener" : "noopener nofollow";
    var html = '<article class="card' + (x.featured ? " card--featured" : "") + '" id="' + esc(x.id) + '">' +
      '<div class="card__top">' +
        '<div class="card__logo" aria-hidden="true">' + esc(x.logo || initials(x.name)) + "</div>" +
        '<div class="card__head">' +
          '<h3 class="card__title"><a href="' + esc(toolPath(x.id)) + '">' + esc(x.name) + "</a></h3>" +
          '<div class="card__meta">' +
            (x.featured ? '<span class="pill pill--featured"><span class="i i-star" aria-hidden="true"></span> ' + esc(d.featured) + "</span>" : "") +
            (badge ? '<span class="pill pill--badge">' + esc(badge) + "</span>" : "") +
             catsOf(x).map(function (c) { return '<span class="pill">' + esc(d.cat[c]) + "</span>"; }).join("") +
            '<span class="pill pill--' + esc(x.pricing_type) + '">' + esc(d.price[x.pricing_type]) + "</span>" +
          "</div>" +
        "</div>" +
      "</div>" +
      '<p class="card__desc">' + esc(field(x, "desc")) + "</p>" +
      '<p class="card__price"><strong>' + esc(d.pricingLabel) + "</strong> " + esc(field(x, "pricing")) + "</p>" +
      '<div class="tags">' + (x.tags || []).map(function (tag) {
        return '<button type="button" class="tag" data-tag="' + esc(tag) + '">#' + esc(tag) + "</button>";
      }).join("") + "</div>" +
      (x.case_study ? '<a class="case-link" href="' + esc(safeUrl(x.case_study)) + '" target="_blank" rel="noopener"><span class="i i-play" aria-hidden="true"></span> ' + esc(field(x, "case") || d.caseStudy) + "</a>"
        : field(x, "case") ? '<p class="case-link case-link--static"><span class="i i-play" aria-hidden="true"></span> ' + esc(field(x, "case")) + "</p>" : "") +
      '<div class="card__actions">' +
        (x.tg ? '<a class="btn btn--tg" href="' + esc(safeUrl(x.tg)) + '" target="_blank" rel="noopener">' + esc(x.tg_cta === "order" ? d.orderTg : d.openTg) + "</a>" : "") +
        (x.url !== x.tg ? '<a class="btn ' + (x.featured ? "btn--gold" : "btn--ghost") + '" href="' + esc(safeUrl(x.url)) + '" target="_blank" rel="' + rel + '">' + esc(d.visit) + ' <span class="i i-arrow" aria-hidden="true"></span></a>' : "") +
        '<a class="btn btn--link" href="' + esc(toolPath(x.id)) + '">' + esc(d.details) + "</a>" +
      "</div>" +
    "</article>";
    return html;
  }

  function renderGrid() {
    var list = filtered();
    grid.innerHTML = list.map(card).join("");
    empty.hidden = list.length > 0;
    stats.textContent = t().found(list.length, state.tools.length);
  }

  function renderAll() {
    applyStaticI18n();
    renderFilters();
    renderGrid();
    writeUrl();
  }

  /* ---------- Data ---------- */
  function sortTools(list) {
    // Featured first (keeps file order inside each group => KoShorts stays #1)
    return list.map(function (x, i) { return { x: x, i: i }; })
      .sort(function (a, b) {
        return (b.x.pinned === true) - (a.x.pinned === true) ||
          (b.x.featured === true) - (a.x.featured === true) || a.i - b.i;
      })
      .map(function (o) { return o.x; });
  }

  function load() {
    return fetch("/tools.json", { cache: "no-cache" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (data) {
        var tools = Array.isArray(data) ? data : data.tools;
        state.tools = sortTools((tools || []).filter(function (x) {
          return x && x.id && x.name && CATS.indexOf(x.category) >= 0;
        }));
      });
  }

  /* ---------- Events ---------- */
  var debounce;
  search.addEventListener("input", function () {
    clearTimeout(debounce);
    debounce = setTimeout(function () { state.q = search.value.trim(); renderGrid(); writeUrl(); }, 120);
  });
  catBox.addEventListener("click", function (e) {
    var b = e.target.closest("[data-cat]"); if (!b) return;
    state.cat = b.getAttribute("data-cat"); renderFilters(); renderGrid(); writeUrl();
  });
  priceBox.addEventListener("click", function (e) {
    var b = e.target.closest("[data-price]"); if (!b) return;
    state.price = b.getAttribute("data-price"); renderFilters(); renderGrid(); writeUrl();
  });
  grid.addEventListener("click", function (e) {
    var b = e.target.closest("[data-tag]"); if (!b) return;
    state.q = b.getAttribute("data-tag"); search.value = state.q; renderGrid(); writeUrl();
    search.scrollIntoView({ behavior: "smooth", block: "center" });
  });
  document.querySelectorAll(".lang__btn").forEach(function (b) {
    b.addEventListener("click", function () {
      state.lang = b.getAttribute("data-lang");
      safeStorage("cd_lang", state.lang);
      renderAll();
    });
  });
  $("#resetFilters").addEventListener("click", function () {
    state.cat = "all"; state.price = "all"; state.q = ""; search.value = "";
    renderAll();
  });

  /* ---------- Crypto payment: USDT via Crypto Pay (@CryptoBot), right on the site ----------
     GET  /api/crypto-submit          → { enabled }  (crypto UI stays hidden unless enabled)
     POST /api/crypto-submit          → { invoice_id, pay_url }
     GET  /api/crypto-status?invoice_id=…  every 5 s → { status: active | paid | expired } */
  var BOT_SUBMIT = {
    fast19: "https://t.me/remtex_shorts_ai_bot?start=submit_fast19",
    top49: "https://t.me/remtex_shorts_ai_bot?start=submit_top49"
  };
  var POLL_MS = 5000;
  var dlg = document.getElementById("cryptoDlg");
  var cForm = document.getElementById("cryptoForm");
  var cErr = document.getElementById("cryptoError");
  var cBtn = document.getElementById("cryptoSubmit");
  var cPlan = document.getElementById("cryptoPlan");
  var cWait = document.getElementById("cryptoWaitPane");
  var cDone = document.getElementById("cryptoDonePane");
  var cOpener = null, pollTimer = null, pending = null, cryptoOn = false;

  function fmt(str, vars) {
    return String(str).replace(/\{(\w+)\}/g, function (m, k) { return vars[k] != null ? vars[k] : m; });
  }
  function cryptoI18n(d) {
    var ph = [["cfName", d.phName, d.phNameShort], ["cfUrl", d.phUrl, d.phUrlShort], ["cfDesc", d.phDesc], ["cfEmail", d.phEmail, d.phEmailShort]];
    for (var i = 0; i < ph.length; i++) {
      var el = document.getElementById(ph[i][0]);
      if (!el) continue;
      el.setAttribute("placeholder", ph[i][1]);
      if (ph[i][2]) { el.setAttribute("data-ph-long", ph[i][1]); el.setAttribute("data-ph-short", ph[i][2]); }
    }
    fitPlaceholders();
    var sel = document.getElementById("cfCat");
    if (sel) Array.prototype.forEach.call(sel.options, function (o) { if (o.value) o.textContent = d.cat[o.value]; });
    if (cPlan && cPlan.getAttribute("data-plan")) cPlan.textContent = d.cryptoPlans[cPlan.getAttribute("data-plan")] || "";
    if (pending) {
      $("#cryptoWaitTitle").textContent = fmt(d.waitTitle, { amount: pending.amount });
      $("#cryptoDoneEmail").textContent = fmt(d.doneEmail, { email: pending.email || "" });
    }
  }
  function showPane(which) {
    cForm.hidden = which !== "form"; cWait.hidden = which !== "wait"; cDone.hidden = which !== "done";
    var focusEl = which === "form" ? $("#cfName") : which === "wait" ? $("#cryptoPay") : $("#cryptoDoneClose");
    if (focusEl) setTimeout(function () { focusEl.focus(); }, 30);
  }
  function setError(msg, link) {
    cErr.textContent = msg || "";
    if (link) {
      var a = document.createElement("a");
      a.href = link; a.target = "_blank"; a.rel = "noopener"; a.textContent = link.replace(/^https:\/\//, "");
      cErr.appendChild(document.createTextNode(" ")); cErr.appendChild(a);
    }
    cErr.hidden = !msg;
  }
  function markField(id, bad) {
    var el = document.getElementById(id); if (!el) return;
    if (bad) el.setAttribute("aria-invalid", "true"); else el.removeAttribute("aria-invalid");
  }
  function openDlg(opener) {
    cOpener = opener || null;
    if (!dlg.open) { if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", ""); }
    fitPlaceholders();
  }
  // Single-line fields: show the long hint only if it fits the field width, otherwise the short one
  var phCanvas = null;
  function fitPlaceholders() {
    document.querySelectorAll("#cryptoDlg [data-ph-long]").forEach(function (el) {
      if (!el.clientWidth) return;  // dialog closed: measured again on open
      var cs = getComputedStyle(el);
      phCanvas = phCanvas || document.createElement("canvas").getContext("2d");
      phCanvas.font = cs.fontStyle + " " + cs.fontWeight + " " + cs.fontSize + " " + cs.fontFamily;
      var room = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - 4;
      var long = el.getAttribute("data-ph-long");
      el.setAttribute("placeholder", phCanvas.measureText(long).width <= room ? long : el.getAttribute("data-ph-short"));
    });
  }
  var phResize = null;
  window.addEventListener("resize", function () { clearTimeout(phResize); phResize = setTimeout(fitPlaceholders, 100); });
  function closeDlg() {
    if (typeof dlg.close === "function") dlg.close(); else dlg.removeAttribute("open");
    if (cOpener) cOpener.focus();
  }
  function setCryptoVisible(on) {
    cryptoOn = on;
    document.querySelectorAll("[data-crypto], .tiers__method--crypto").forEach(function (el) { el.hidden = !on; });
  }
  function savePending(p) { safeStorage("cd_crypto", p ? JSON.stringify(p) : ""); }
  function loadPending() {
    try {
      var p = JSON.parse(safeStorage("cd_crypto") || "null");
      return p && p.id && p.exp > Date.now() ? p : null;
    } catch (e) { return null; }
  }
  function stopPoll() { clearTimeout(pollTimer); pollTimer = null; }
  function poll() {
    stopPoll();
    if (!pending) return;
    fetch("/api/crypto-status?invoice_id=" + encodeURIComponent(pending.id), { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (!pending) return;
        if (res && res.status === "paid") return paidDone();
        if (res && res.status === "expired") {
          $("#cryptoWaitStatus").textContent = t().expired;
          $("#cryptoNew").hidden = false; $("#cryptoPay").hidden = true; $("#cryptoWeb").hidden = true;
          savePending(null);
          return;
        }
        pollTimer = setTimeout(poll, POLL_MS);
      })
      .catch(function () { pollTimer = setTimeout(poll, POLL_MS); });  // network hiccup: keep trying
  }
  function startWait(p) {
    pending = p;
    var d = t();
    $("#cryptoWaitTitle").textContent = fmt(d.waitTitle, { amount: p.amount });
    $("#cryptoWaitStatus").textContent = d.waiting;
    var pay = $("#cryptoPay"); pay.href = p.pay; pay.hidden = false;
    var web = $("#cryptoWeb"); web.hidden = !p.web; if (p.web) web.href = p.web;
    $("#cryptoNew").hidden = true;
    showPane("wait");
    pollTimer = setTimeout(poll, POLL_MS);
  }
  function paidDone() {
    stopPoll();
    $("#cryptoDoneEmail").textContent = fmt(t().doneEmail, { email: pending && pending.email || "" });
    savePending(null);
    openDlg(cOpener);
    showPane("done");
    var pn = document.getElementById("paidNote"); if (pn) pn.hidden = false;
  }
  function openForm(plan, opener) {
    if (pending && pending.plan === plan && loadPending()) { openDlg(opener); startWait(pending); return; }
    pending = null; stopPoll();
    cPlan.setAttribute("data-plan", plan);
    cPlan.textContent = t().cryptoPlans[plan] || "";
    var langSel = document.getElementById("cfLang"); if (langSel && !langSel.dataset.touched) langSel.value = state.lang;
    setError(""); cBtn.disabled = false; cBtn.textContent = t().cryptoGo;
    openDlg(opener);
    showPane("form");
  }
  function validateForm() {
    var d = t(), v = {
      name: $("#cfName").value.trim(), url: $("#cfUrl").value.trim(), desc: $("#cfDesc").value.trim(),
      cat: $("#cfCat").value, email: $("#cfEmail").value.trim(), lang: $("#cfLang").value
    };
    var checks = [
      ["cfName", v.name.length >= 2, d.errName],
      ["cfUrl", /^(https?:\/\/)?[^\s\/]+\.[^\s\/]{2,}/i.test(v.url), d.errUrl],
      ["cfDesc", v.desc.length >= 20 && v.desc.length <= 460, d.errDesc],
      ["cfCat", CATS.indexOf(v.cat) >= 0, d.errCat],
      ["cfEmail", /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v.email), d.errEmail]
    ];
    var first = null;
    checks.forEach(function (c) { markField(c[0], !c[1]); if (!c[1] && !first) first = c; });
    return { values: v, first: first };
  }
  var SERVER_FIELD = { name: ["cfName", "errName"], url: ["cfUrl", "errUrl"], desc: ["cfDesc", "errDesc"], cat: ["cfCat", "errCat"], email: ["cfEmail", "errEmail"] };

  if (dlg && cForm) {
    document.querySelectorAll("[data-crypto]").forEach(function (b) {
      b.addEventListener("click", function () { openForm(b.getAttribute("data-crypto"), b); });
    });
    $("#cryptoCancel").addEventListener("click", closeDlg);
    $("#cryptoWaitClose").addEventListener("click", closeDlg);  // polling continues in the background
    $("#cryptoDoneClose").addEventListener("click", function () { showPane("form"); closeDlg(); });
    $("#cryptoNew").addEventListener("click", function () { pending = null; openForm(cPlan.getAttribute("data-plan"), cOpener); });
    $("#cfLang").addEventListener("change", function () { this.dataset.touched = "1"; });
    cForm.addEventListener("input", function (e) { if (e.target.getAttribute("aria-invalid")) { markField(e.target.id, false); setError(""); } });
    dlg.addEventListener("click", function (e) { if (e.target === dlg) closeDlg(); });
    cForm.addEventListener("submit", function (e) {
      e.preventDefault();
      var d = t(), plan = cPlan.getAttribute("data-plan"), chk = validateForm();
      if (chk.first) { setError(chk.first[2]); document.getElementById(chk.first[0]).focus(); return; }
      setError(""); cBtn.disabled = true; cBtn.textContent = d.cryptoWait;
      var body = chk.values; body.plan = plan; body.ui = state.lang; body.website = $("#cfWebsite").value;
      fetch("/api/crypto-submit", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
        .then(function (r) { return r.json().catch(function () { return { ok: false, error: "http_" + r.status }; }); })
        .then(function (res) {
          cBtn.disabled = false; cBtn.textContent = t().cryptoGo;
          if (res && res.ok && /^https:\/\//.test(res.pay_url || "")) {
            var p = { id: res.invoice_id, pay: res.pay_url, web: /^https:\/\//.test(res.web_url || "") ? res.web_url : "",
                      plan: plan, amount: res.amount, email: body.email, exp: Date.now() + (res.expires_in || 3600) * 1000 };
            savePending(p); startWait(p);
          } else if (res && res.error === "invalid" && res.fields) {
            var key = Object.keys(res.fields).filter(function (k) { return SERVER_FIELD[k]; })[0];
            if (key) { markField(SERVER_FIELD[key][0], true); setError(t()[SERVER_FIELD[key][1]]); document.getElementById(SERVER_FIELD[key][0]).focus(); }
            else setError(t().cryptoUnavailable, BOT_SUBMIT[plan]);
          } else {
            if (res && res.error === "disabled") setCryptoVisible(false);
            setError(t().cryptoUnavailable, BOT_SUBMIT[plan]);
          }
        })
        .catch(function () {
          cBtn.disabled = false; cBtn.textContent = t().cryptoGo;
          setError(t().cryptoUnavailable, BOT_SUBMIT[plan]);
        });
    });

    setCryptoVisible(false);
  }
  function cryptoBoot() {
    if (!dlg || !cForm) return;
    // Show the crypto option only if the server has CRYPTO_TOKEN
    fetch("/api/crypto-submit", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (res) { setCryptoVisible(!!(res && res.ok && res.enabled)); })
      .catch(function () { setCryptoVisible(false); });

    // Back from @CryptoBot ("?crypto=check") or a reload while an invoice is open: resume the check
    var qs = new URLSearchParams(location.search);
    var saved = loadPending();
    if (saved && qs.get("crypto") === "check") {
      cPlan.setAttribute("data-plan", saved.plan); cPlan.textContent = t().cryptoPlans[saved.plan] || "";
      openDlg(null); startWait(saved); poll();
    } else if (saved) {
      pending = saved; cPlan.setAttribute("data-plan", saved.plan); pollTimer = setTimeout(poll, 1000);
    } else if (qs.get("crypto") === "check" || qs.get("paid") === "crypto") {
      var pn = document.getElementById("paidNote"); if (pn) pn.hidden = false;
    }
  }

  /* ---------- Boot ---------- */
  var y = document.getElementById("year"); if (y) y.textContent = new Date().getFullYear();
  readUrl();
  search.value = state.q;
  applyStaticI18n();
  cryptoBoot();

  load().then(renderAll).catch(function (err) {
    // Fallback: keep the pre-rendered (SEO) cards that are already in the HTML.
    console.warn("CreatorDirectory: tools.json failed to load", err);
    stats.textContent = t().loadError;
  });
})();
