#!/usr/bin/env python3
"""One-off generator for tools.json (first release, December 2026). Do not re-run after manual edits to tools.json.

Every tool was checked to exist in late 2026 (official site, GitHub repo or 2026 reviews).
Prices are deliberately coarse (free / free plan / trial / paid / commission) because exact plans change often;
only our own products carry exact prices.
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = []


def T(tid, name, url, stage, price, flags, en, ru, uk, **extra):
    t = {"id": tid, "name": name, "url": url, "stage": stage, "price": price,
         "api": "api" in flags, "oss": price == "oss", "desc_en": en, "desc_ru": ru, "desc_uk": uk}
    t.update(extra)
    TOOLS.append(t)


OWN = dict(own=True)

# ---------------- 1. ideas ----------------
S = "ideas"
T("nicheradar-ai", "NicheRadar AI", "https://creator-studio-ai-psi.vercel.app/", S, "free", "",
  "Paste a channel or video link and get a niche report in seconds: your niche, top 5 competitors with stats and 10 video ideas based on what already works.",
  "Вставьте ссылку на канал или видео и за секунды получите отчёт: ниша, 5 главных конкурентов со статистикой и 10 идей видео на основе того, что уже работает.",
  "Вставте посилання на канал або відео й за секунди отримайте звіт: ніша, 5 головних конкурентів зі статистикою та 10 ідей відео на основі того, що вже працює.",
  price_en="Free, no sign-up", price_ru="Бесплатно, без регистрации", price_uk="Безкоштовно, без реєстрації", **OWN)
T("vidiq", "vidIQ", "https://vidiq.com/", S, "freemium", "",
  "Keyword research, daily video ideas and competitor tracking for YouTube, plus an AI coach that suggests topics for your channel.",
  "Подбор ключевых слов, ежедневные идеи видео и отслеживание конкурентов на YouTube, плюс ИИ-коуч, который предлагает темы для канала.",
  "Підбір ключових слів, щоденні ідеї відео та відстеження конкурентів на YouTube, а також ШІ-коуч, який пропонує теми для каналу.")
T("tubebuddy", "TubeBuddy", "https://www.tubebuddy.com/", S, "freemium", "",
  "Browser extension for YouTube keyword research, tag suggestions, A/B tests of thumbnails and titles and bulk editing of descriptions.",
  "Расширение браузера для YouTube: подбор ключевых слов и тегов, A/B-тесты обложек и заголовков, массовое редактирование описаний.",
  "Розширення браузера для YouTube: підбір ключових слів і тегів, A/B-тести обкладинок і заголовків, масове редагування описів.")
T("nexlev", "NexLev", "https://www.nexlev.io/", S, "paid", "",
  "Research suite built for faceless YouTube: niche finder with estimated RPM, faceless outlier videos and a Chrome extension with channel analytics.",
  "Исследовательский набор специально для faceless YouTube: поиск ниш с оценкой RPM, вирусные faceless-видео и расширение Chrome с аналитикой каналов.",
  "Дослідницький набір спеціально для faceless YouTube: пошук ніш з оцінкою RPM, вірусні faceless-відео та розширення Chrome з аналітикою каналів.")
T("tubelab", "TubeLab", "https://tubelab.net/", S, "paid", "",
  "Outlier database for faceless channels: find breakout channels and videos by RPM, revenue and a faceless filter, then reuse proven title formats.",
  "База «выстреливших» видео для faceless-каналов: ищите растущие каналы и ролики по RPM, доходу и фильтру faceless, используйте проверенные форматы заголовков.",
  "База відео, що «вистрілили», для faceless-каналів: шукайте канали й ролики, що ростуть, за RPM, доходом і фільтром faceless, використовуйте перевірені формати заголовків.")
T("1of10", "1of10", "https://1of10.com/", S, "paid", "",
  "Finds videos that performed far above their channel average, so you can spot topics and packaging that already proved themselves.",
  "Находит видео, которые набрали намного больше среднего по своему каналу, чтобы вы видели темы и упаковку, которые уже доказали эффективность.",
  "Знаходить відео, що набрали значно більше за середнє на своєму каналі, щоб ви бачили теми й упаковку, які вже довели ефективність.")
T("viewstats", "ViewStats", "https://www.viewstats.com/", S, "freemium", "",
  "YouTube analytics from the MrBeast team: channel growth charts, outlier videos and thumbnail search across niches.",
  "Аналитика YouTube от команды MrBeast: графики роста каналов, видео-«выбросы» и поиск по обложкам в разных нишах.",
  "Аналітика YouTube від команди MrBeast: графіки зростання каналів, відео-«викиди» та пошук за обкладинками в різних нішах.")
T("google-trends", "Google Trends", "https://trends.google.com/trends/", S, "free", "",
  "Free demand check: compare search interest over time, filter by YouTube Search and country and catch seasonal topics early.",
  "Бесплатная проверка спроса: сравнивайте интерес к темам во времени, фильтруйте по поиску YouTube и стране, ловите сезонные темы заранее.",
  "Безкоштовна перевірка попиту: порівнюйте інтерес до тем у часі, фільтруйте за пошуком YouTube і країною, ловіть сезонні теми заздалегідь.")
T("social-blade", "Social Blade", "https://socialblade.com/", S, "freemium", "",
  "Public stats for any YouTube, TikTok or Instagram account: subscriber and view history and estimated earnings to size up a niche.",
  "Публичная статистика любого аккаунта YouTube, TikTok или Instagram: история подписчиков и просмотров и оценка дохода для анализа ниши.",
  "Публічна статистика будь-якого акаунта YouTube, TikTok чи Instagram: історія підписників і переглядів та оцінка доходу для аналізу ніші.")
T("playboard", "Playboard", "https://playboard.co/", S, "freemium", "",
  "YouTube channel rankings by country and category, including Shorts and super chat charts, to see which formats grow in each market.",
  "Рейтинги YouTube-каналов по странам и категориям, включая Shorts и суперчаты, чтобы видеть, какие форматы растут на каждом рынке.",
  "Рейтинги YouTube-каналів за країнами та категоріями, зокрема Shorts і суперчати, щоб бачити, які формати ростуть на кожному ринку.")
T("answerthepublic", "AnswerThePublic", "https://answerthepublic.com/", S, "freemium", "",
  "Turns a keyword into the questions people actually search for, a quick source of video topics and FAQ-style scripts.",
  "Превращает ключевое слово в вопросы, которые люди реально ищут: быстрый источник тем для видео и сценариев в формате вопрос-ответ.",
  "Перетворює ключове слово на запитання, які люди справді шукають: швидке джерело тем для відео та сценаріїв у форматі запитання-відповідь.")
T("exploding-topics", "Exploding Topics", "https://explodingtopics.com/", S, "freemium", "",
  "List of fast-growing topics before they peak, useful for picking an evergreen niche or an early trend for a new channel.",
  "Список быстрорастущих тем до пика популярности: помогает выбрать вечнозелёную нишу или ранний тренд для нового канала.",
  "Список тем, що швидко зростають, до піку популярності: допомагає обрати вічнозелену нішу або ранній тренд для нового каналу.")
T("keyword-tool", "Keyword Tool", "https://keywordtool.io/youtube", S, "freemium", "",
  "YouTube autocomplete keywords for any language and country, handy for titles and descriptions in Russian, Ukrainian and English.",
  "Ключевые слова из автодополнения YouTube для любого языка и страны: удобно для заголовков и описаний на русском, украинском и английском.",
  "Ключові слова з автодоповнення YouTube для будь-якої мови й країни: зручно для заголовків і описів українською, англійською та російською.")

# ---------------- 2. script ----------------
S = "script"
T("chatgpt", "ChatGPT", "https://chatgpt.com/", S, "freemium", "api",
  "General AI assistant for outlines, hooks and full scripts; custom GPTs keep your channel tone and structure the same across videos.",
  "Универсальный ИИ-ассистент для планов, хуков и полных сценариев; собственные GPT сохраняют тон и структуру канала от видео к видео.",
  "Універсальний ШІ-асистент для планів, хуків і повних сценаріїв; власні GPT зберігають тон і структуру каналу від відео до відео.")
T("claude", "Claude", "https://claude.ai/", S, "freemium", "api",
  "AI assistant that is strong at long, well-structured scripts and retention pacing; Projects store your style guide and past scripts.",
  "ИИ-ассистент, который хорошо пишет длинные структурные сценарии и держит темп удержания; в Projects хранятся гайд по стилю и прошлые сценарии.",
  "ШІ-асистент, який добре пише довгі структуровані сценарії й тримає темп утримання; у Projects зберігаються гайд зі стилю та минулі сценарії.")
T("gemini", "Gemini", "https://gemini.google.com/", S, "freemium", "api",
  "Google's AI assistant: drafts scripts, summarizes long YouTube videos you link and plugs into Google Docs and Drive.",
  "ИИ-ассистент Google: пишет черновики сценариев, пересказывает длинные YouTube-видео по ссылке и работает с Google Docs и Диском.",
  "ШІ-асистент Google: пише чернетки сценаріїв, переказує довгі YouTube-відео за посиланням і працює з Google Docs і Диском.")
T("perplexity", "Perplexity", "https://www.perplexity.ai/", S, "freemium", "api",
  "AI search with sources: collect facts, dates and quotes for a script and keep the links, which matters for documentary and explainer channels.",
  "ИИ-поиск с источниками: собирайте факты, даты и цитаты для сценария вместе со ссылками, что важно для документальных и объясняющих каналов.",
  "ШІ-пошук із джерелами: збирайте факти, дати й цитати для сценарію разом із посиланнями, що важливо для документальних і пояснювальних каналів.")
T("notebooklm", "NotebookLM", "https://notebooklm.google.com/", S, "free", "",
  "Upload your own sources (PDFs, sites, videos) and get grounded summaries, outlines and Q&A, so the script stays tied to real material.",
  "Загрузите свои источники (PDF, сайты, видео) и получите конспекты, планы и ответы строго по ним, чтобы сценарий опирался на реальный материал.",
  "Завантажте свої джерела (PDF, сайти, відео) й отримайте конспекти, плани та відповіді суто за ними, щоб сценарій спирався на реальний матеріал.")
T("grok", "Grok", "https://grok.com/", S, "freemium", "api",
  "xAI's assistant with live access to posts on X, useful for news and trend channels that need what people discuss right now.",
  "Ассистент xAI с доступом к свежим постам в X: полезен новостным и трендовым каналам, которым нужно то, что обсуждают прямо сейчас.",
  "Асистент xAI з доступом до свіжих постів у X: корисний новинним і трендовим каналам, яким потрібне те, що обговорюють просто зараз.")
T("subscribr", "Subscribr", "https://subscribr.ai/", S, "freemium", "",
  "YouTube-specific script writer: studies competitors and your channel voice, builds an outline, then writes the full script; free plan covers ideas only.",
  "Сценарист специально для YouTube: изучает конкурентов и голос вашего канала, строит план и пишет полный сценарий; бесплатный план только для идей.",
  "Сценарист спеціально для YouTube: вивчає конкурентів і голос вашого каналу, будує план і пише повний сценарій; безкоштовний план лише для ідей.")
T("getyoutubetranscript", "GetYouTubeTranscript", "https://getyoutubetranscript.com/", S, "free", "",
  "Free transcript of any YouTube video for research; use it to study structure, not to retell someone else's video.",
  "Бесплатная расшифровка любого YouTube-видео для исследования; используйте её, чтобы изучать структуру, а не пересказывать чужой ролик.",
  "Безкоштовна розшифровка будь-якого YouTube-відео для дослідження; використовуйте її, щоб вивчати структуру, а не переказувати чужий ролик.")
T("jasper", "Jasper", "https://www.jasper.ai/", S, "trial", "",
  "Marketing-focused AI writer with brand voice and templates, a fit for channel networks that need many on-brand scripts and descriptions.",
  "ИИ-копирайтер для маркетинга с голосом бренда и шаблонами: подходит сеткам каналов, которым нужно много сценариев и описаний в одном стиле.",
  "ШІ-копірайтер для маркетингу з голосом бренду та шаблонами: підходить мережам каналів, яким потрібно багато сценаріїв і описів в одному стилі.")
T("writesonic", "Writesonic", "https://writesonic.com/", S, "freemium", "",
  "AI writer with web research and SEO tools for video descriptions, blog versions of scripts and keyword-rich copy.",
  "ИИ-копирайтер с веб-поиском и SEO-инструментами: описания видео, статьи по сценариям и тексты с ключевыми словами.",
  "ШІ-копірайтер із вебпошуком і SEO-інструментами: описи відео, статті за сценаріями й тексти з ключовими словами.")
T("deepl", "DeepL", "https://www.deepl.com/", S, "freemium", "api",
  "High-quality translation for running the same channel in several languages; keeps tone better than most machine translators.",
  "Качественный перевод, чтобы вести один канал на нескольких языках; сохраняет тон лучше большинства машинных переводчиков.",
  "Якісний переклад, щоб вести один канал кількома мовами; зберігає тон краще за більшість машинних перекладачів.")
T("grammarly", "Grammarly", "https://www.grammarly.com/", S, "freemium", "",
  "Grammar, clarity and tone check for English scripts and descriptions before they go to the voiceover.",
  "Проверка грамматики, ясности и тона английских сценариев и описаний перед озвучкой.",
  "Перевірка граматики, ясності й тону англійських сценаріїв і описів перед озвученням.")
T("notion", "Notion", "https://www.notion.com/", S, "freemium", "api",
  "Content calendar and script database in one place: idea pipeline, script drafts and publishing status for every video.",
  "Контент-календарь и база сценариев в одном месте: воронка идей, черновики сценариев и статус публикации каждого видео.",
  "Контент-календар і база сценаріїв в одному місці: воронка ідей, чернетки сценаріїв і статус публікації кожного відео.")
T("quillbot", "QuillBot", "https://quillbot.com/", S, "freemium", "",
  "Paraphraser and summarizer to tighten scripts and rewrite your own drafts in a simpler spoken style.",
  "Перефразирование и сокращение текста: помогает ужать сценарий и переписать свой черновик более простым разговорным языком.",
  "Перефразування й скорочення тексту: допомагає стиснути сценарій і переписати свою чернетку простішою розмовною мовою.")

# ---------------- 3. voice & audio ----------------
S = "voice"
T("elevenlabs", "ElevenLabs", "https://elevenlabs.io/", S, "freemium", "api",
  "The reference AI voiceover: natural voices in dozens of languages including Ukrainian and Russian, voice cloning and an API; paid plans add commercial rights.",
  "Эталонная ИИ-озвучка: естественные голоса на десятках языков, включая русский и украинский, клонирование голоса и API; платные планы дают коммерческие права.",
  "Еталонне ШІ-озвучення: природні голоси десятками мов, зокрема українською та російською, клонування голосу й API; платні плани дають комерційні права.")
T("fish-audio", "Fish Audio", "https://fish.audio/", S, "freemium", "api",
  "Cheaper AI voice alternative with a large community voice library, voice cloning and an API for batch voiceovers.",
  "Более дешёвая альтернатива ИИ-озвучки: большая библиотека голосов сообщества, клонирование голоса и API для пакетной озвучки.",
  "Дешевша альтернатива ШІ-озвучення: велика бібліотека голосів спільноти, клонування голосу й API для пакетного озвучення.")
T("murf", "Murf AI", "https://murf.ai/", S, "freemium", "api",
  "Studio-style text-to-speech with many narrator voices, pitch and pause control and timing to video, for explainer and training channels.",
  "Озвучка в студийном стиле: много дикторских голосов, управление тоном и паузами и подгонка под видео для объясняющих и обучающих каналов.",
  "Озвучення в студійному стилі: багато дикторських голосів, керування тоном і паузами та підгонка під відео для пояснювальних і навчальних каналів.")
T("cartesia", "Cartesia", "https://cartesia.ai/", S, "freemium", "api",
  "Fast, expressive voice API with cloning, built for automated pipelines that generate many voiceovers.",
  "Быстрый выразительный голосовой API с клонированием, рассчитанный на автоматические конвейеры с большим числом озвучек.",
  "Швидкий виразний голосовий API з клонуванням, розрахований на автоматичні конвеєри з великою кількістю озвучень.")
T("minimax-audio", "MiniMax Audio", "https://www.minimax.io/audio", S, "freemium", "api",
  "Text-to-speech and voice cloning from the makers of Hailuo video, with many languages and an API.",
  "Синтез речи и клонирование голоса от создателей видео Hailuo: много языков и API.",
  "Синтез мовлення й клонування голосу від творців відео Hailuo: багато мов і API.")
T("speechify", "Speechify", "https://speechify.com/", S, "freemium", "",
  "Text-to-speech app with a voiceover studio and many voices, easy for beginners who want quick narration.",
  "Приложение синтеза речи со студией озвучки и множеством голосов: просто для новичков, которым нужна быстрая начитка.",
  "Застосунок синтезу мовлення зі студією озвучення та безліччю голосів: просто для новачків, яким потрібне швидке начитування.")
T("wellsaid", "WellSaid", "https://www.wellsaid.io/", S, "trial", "api",
  "Premium narrator voices for corporate-quality explainers, with pronunciation control and team workspaces.",
  "Премиальные дикторские голоса для объясняющих роликов корпоративного уровня, с контролем произношения и командной работой.",
  "Преміальні дикторські голоси для пояснювальних роликів корпоративного рівня, з контролем вимови та командною роботою.")
T("resemble", "Resemble AI", "https://www.resemble.ai/", S, "paid", "api",
  "Voice cloning and speech-to-speech with built-in watermarking and deepfake detection, for brands that care about voice rights.",
  "Клонирование голоса и преобразование речи с водяными знаками и детектором дипфейков, для брендов, которым важны права на голос.",
  "Клонування голосу й перетворення мовлення з водяними знаками та детектором діпфейків, для брендів, яким важливі права на голос.")
T("kokoro", "Kokoro-82M", "https://github.com/hexgrad/kokoro", S, "oss", "api",
  "Small open-source TTS model (Apache 2.0) that runs on an ordinary computer, a $0 voiceover option for English and several other languages.",
  "Небольшая open-source модель синтеза речи (Apache 2.0), работает на обычном компьютере: озвучка за $0 для английского и ряда других языков.",
  "Невелика open-source модель синтезу мовлення (Apache 2.0), працює на звичайному комп'ютері: озвучення за $0 для англійської та кількох інших мов.")
T("qwen3-tts", "Qwen3-TTS", "https://github.com/QwenLM/Qwen3-TTS", S, "oss", "api",
  "Open-source multilingual TTS from the Qwen team (Apache 2.0) with voice cloning, for self-hosted pipelines without per-minute fees.",
  "Open-source многоязычный синтез речи от команды Qwen (Apache 2.0) с клонированием голоса, для своих конвейеров без оплаты за минуты.",
  "Open-source багатомовний синтез мовлення від команди Qwen (Apache 2.0) з клонуванням голосу, для власних конвеєрів без оплати за хвилини.")
T("cosyvoice", "CosyVoice", "https://github.com/QwenAudio/CosyVoice", S, "oss", "api",
  "Open-source voice generation and zero-shot cloning (Apache 2.0) with strong multilingual support, popular in self-hosted faceless stacks.",
  "Open-source генерация голоса и клонирование по образцу (Apache 2.0) с хорошей многоязычностью, популярна в самостоятельных faceless-стеках.",
  "Open-source генерація голосу й клонування за зразком (Apache 2.0) з гарною багатомовністю, популярна в самостійних faceless-стеках.")
T("adobe-podcast", "Adobe Podcast Enhance", "https://podcast.adobe.com/enhance", S, "freemium", "",
  "One-click cleanup that makes a home microphone recording sound like a studio, for channels that narrate with their own voice.",
  "Очистка звука в один клик: запись на домашний микрофон звучит как студийная, для каналов с собственным голосом за кадром.",
  "Очищення звуку одним кліком: запис на домашній мікрофон звучить як студійний, для каналів із власним голосом за кадром.")
T("suno", "Suno", "https://suno.com/", S, "freemium", "",
  "AI music generator for background tracks and intros; check the plan terms, because commercial use requires a paid subscription.",
  "ИИ-генератор музыки для фоновых треков и заставок; проверьте условия плана: коммерческое использование требует платной подписки.",
  "ШІ-генератор музики для фонових треків і заставок; перевірте умови плану: комерційне використання потребує платної підписки.")
T("epidemic-sound", "Epidemic Sound", "https://www.epidemicsound.com/", S, "trial", "",
  "Royalty-free music and sound effects cleared for YouTube monetization when your channel is connected to the subscription.",
  "Музыка и звуковые эффекты без роялти, разрешённые для монетизации на YouTube, когда канал подключён к подписке.",
  "Музика та звукові ефекти без роялті, дозволені для монетизації на YouTube, коли канал підключено до підписки.")
T("pixabay-music", "Pixabay Music", "https://pixabay.com/music/", S, "free", "",
  "Free music and sound effects under the Pixabay license, a $0 option for background tracks.",
  "Бесплатная музыка и звуковые эффекты по лицензии Pixabay: вариант за $0 для фоновых треков.",
  "Безкоштовна музика та звукові ефекти за ліцензією Pixabay: варіант за $0 для фонових треків.")

# ---------------- 4. visuals ----------------
S = "visuals"
T("thumbnail-title-lab", "Thumbnail & Title Lab", "https://creator-studio-ai-psi.vercel.app/thumbnails", S, "free", "",
  "Describe the video or upload a photo and get 3 ready 1280x720 thumbnails and 6 title ideas with a CTR estimate.",
  "Опишите видео или загрузите фото и получите 3 готовые обложки 1280×720 и 6 вариантов заголовков с оценкой CTR.",
  "Опишіть відео або завантажте фото й отримайте 3 готові обкладинки 1280×720 та 6 варіантів заголовків з оцінкою CTR.",
  price_en="Free, no sign-up", price_ru="Бесплатно, без регистрации", price_uk="Безкоштовно, без реєстрації", **OWN)
T("kling", "Kling AI", "https://klingai.com/", S, "freemium", "api",
  "Text- and image-to-video model with realistic motion, widely used for B-roll and story scenes in faceless videos.",
  "Модель «текст/картинка в видео» с реалистичным движением, широко используется для перебивок и сюжетных сцен в faceless-роликах.",
  "Модель «текст/зображення у відео» з реалістичним рухом, широко використовується для перебивок і сюжетних сцен у faceless-роликах.")
T("veo", "Google Veo", "https://deepmind.google/models/veo/", S, "paid", "api",
  "Google's video model with native sound, available in Gemini, Flow and the Gemini API for high-quality cinematic shots.",
  "Видеомодель Google со встроенным звуком, доступна в Gemini, Flow и Gemini API для качественных кинематографичных кадров.",
  "Відеомодель Google із вбудованим звуком, доступна в Gemini, Flow і Gemini API для якісних кінематографічних кадрів.")
T("runway", "Runway", "https://runway.com/", S, "freemium", "api",
  "AI video generation and editing suite: generate shots, extend clips, remove objects and keep a consistent style across scenes.",
  "Набор ИИ-генерации и редактирования видео: создание кадров, продление клипов, удаление объектов и единый стиль во всех сценах.",
  "Набір ШІ-генерації та редагування відео: створення кадрів, подовження кліпів, видалення об'єктів і єдиний стиль у всіх сценах.")
T("hailuo", "Hailuo AI", "https://hailuoai.video/", S, "freemium", "api",
  "MiniMax video model known for good value per clip, a common choice for Shorts B-roll at volume.",
  "Видеомодель MiniMax с хорошим соотношением цены и качества за клип: частый выбор для перебивок в Shorts в больших объёмах.",
  "Відеомодель MiniMax з гарним співвідношенням ціни та якості за кліп: частий вибір для перебивок у Shorts у великих обсягах.")
T("dreamina", "Dreamina (Seedance)", "https://dreamina.capcut.com/", S, "freemium", "",
  "ByteDance's creative studio with the Seedance video model and image generation, closely tied to CapCut editing.",
  "Креативная студия ByteDance с видеомоделью Seedance и генерацией изображений, тесно связана с монтажом в CapCut.",
  "Креативна студія ByteDance з відеомоделлю Seedance та генерацією зображень, тісно пов'язана з монтажем у CapCut.")
T("luma", "Luma Dream Machine", "https://lumalabs.ai/", S, "freemium", "api",
  "Video generation with camera control and image-to-video, good for smooth establishing shots and transitions.",
  "Генерация видео с управлением камерой и режимом «картинка в видео»: хороша для плавных общих планов и переходов.",
  "Генерація відео з керуванням камерою та режимом «зображення у відео»: добра для плавних загальних планів і переходів.")
T("wan", "Wan", "https://wan.video/", S, "oss", "api",
  "Alibaba's video model family with open-weight versions that run on your own GPU, or through cloud APIs without a subscription.",
  "Семейство видеомоделей Alibaba с версиями с открытыми весами: можно запускать на своей видеокарте или через облачные API без подписки.",
  "Сімейство відеомоделей Alibaba з версіями з відкритими вагами: можна запускати на власній відеокарті або через хмарні API без підписки.")
T("midjourney", "Midjourney", "https://www.midjourney.com/", S, "paid", "",
  "Image generator with a strong artistic style for scenes, characters and thumbnail backgrounds.",
  "Генератор изображений с выразительным художественным стилем для сцен, персонажей и фонов обложек.",
  "Генератор зображень із виразним художнім стилем для сцен, персонажів і фонів обкладинок.")
T("ideogram", "Ideogram", "https://ideogram.ai/", S, "freemium", "api",
  "Image model that renders readable text, useful for thumbnails, title cards and posters inside videos.",
  "Модель изображений, которая хорошо рисует читаемый текст: полезна для обложек, титров и плакатов внутри видео.",
  "Модель зображень, яка добре малює читабельний текст: корисна для обкладинок, титрів і плакатів усередині відео.")
T("leonardo", "Leonardo.Ai", "https://leonardo.ai/", S, "freemium", "api",
  "Image and video generation with consistent characters and style presets, handy for story channels with recurring heroes.",
  "Генерация изображений и видео с постоянными персонажами и пресетами стиля: удобно для сюжетных каналов с повторяющимися героями.",
  "Генерація зображень і відео з постійними персонажами та пресетами стилю: зручно для сюжетних каналів із героями, що повторюються.")
T("flux", "FLUX (Black Forest Labs)", "https://bfl.ai/", S, "paid", "api",
  "Family of image models with an API and open-weight versions, a base for automated scene and thumbnail generation.",
  "Семейство моделей изображений с API и версиями с открытыми весами: основа для автоматической генерации сцен и обложек.",
  "Сімейство моделей зображень з API та версіями з відкритими вагами: основа для автоматичної генерації сцен і обкладинок.")
T("canva", "Canva", "https://www.canva.com/", S, "freemium", "",
  "Design tool with YouTube thumbnail and banner templates, background remover and simple video editing.",
  "Сервис дизайна с шаблонами обложек и баннеров YouTube, удалением фона и простым видеомонтажом.",
  "Сервіс дизайну з шаблонами обкладинок і банерів YouTube, видаленням фону та простим відеомонтажем.")
T("pikzels", "Pikzels", "https://pikzels.com/", S, "paid", "",
  "AI thumbnail generator trained on YouTube thumbnails: recreate a style, swap faces or objects and test variants.",
  "ИИ-генератор обложек, обученный на YouTube-превью: повторяет стиль, заменяет лица и объекты, помогает тестировать варианты.",
  "ШІ-генератор обкладинок, навчений на YouTube-прев'ю: повторює стиль, замінює обличчя й об'єкти, допомагає тестувати варіанти.")
T("pexels", "Pexels", "https://www.pexels.com/", S, "free", "api",
  "Free stock photos and videos with an API, the classic $0 source of B-roll for script-to-video pipelines.",
  "Бесплатные стоковые фото и видео с API: классический источник перебивок за $0 для конвейеров «сценарий в видео».",
  "Безкоштовні стокові фото й відео з API: класичне джерело перебивок за $0 для конвеєрів «сценарій у відео».")
T("storyblocks", "Storyblocks", "https://www.storyblocks.com/", S, "paid", "",
  "Subscription stock library with unlimited downloads of video, music and templates, cleared for commercial YouTube use.",
  "Стоковая библиотека по подписке с безлимитными загрузками видео, музыки и шаблонов, разрешённых для коммерческого YouTube.",
  "Стокова бібліотека за підпискою з безлімітними завантаженнями відео, музики та шаблонів, дозволених для комерційного YouTube.")

# ---------------- 5. editing ----------------
S = "editing"
T("koshorts", "KoShorts AI Studio", "https://koshorts.vercel.app/", S, "freemium", "",
  "AI clipper inside Telegram: send a YouTube link or a video file and get up to 3 ready 9:16 Shorts with word-by-word captions in a few minutes; paid plans publish to YouTube Shorts in one tap.",
  "ИИ-нарезка прямо в Telegram: отправьте ссылку на YouTube или файл и через несколько минут получите до 3 готовых Shorts 9:16 с пословными субтитрами; на платных тарифах публикация в YouTube Shorts в одно касание.",
  "ШІ-нарізка просто в Telegram: надішліть посилання на YouTube або файл і за кілька хвилин отримайте до 3 готових Shorts 9:16 з пословними субтитрами; на платних тарифах публікація в YouTube Shorts одним дотиком.",
  price_en="10 free videos; Creator $9 or Studio $29 per 30 days", price_ru="10 видео бесплатно; Creator $9 или Studio $29 за 30 дней",
  price_uk="10 відео безкоштовно; Creator $9 або Studio $29 за 30 днів", tg="https://t.me/remtex_shorts_ai_bot", **OWN)
T("capcut", "CapCut", "https://www.capcut.com/", S, "freemium", "",
  "Free editor for desktop, web and phone with auto captions, text-to-speech, templates and effects; enough to launch a faceless channel at $0.",
  "Бесплатный редактор для компьютера, браузера и телефона с автосубтитрами, озвучкой текста, шаблонами и эффектами; хватает, чтобы запустить faceless-канал за $0.",
  "Безкоштовний редактор для комп'ютера, браузера й телефона з автосубтитрами, озвученням тексту, шаблонами й ефектами; вистачає, щоб запустити faceless-канал за $0.")
T("davinci-resolve", "DaVinci Resolve", "https://www.blackmagicdesign.com/products/davinciresolve", S, "free", "",
  "Professional editing, color and audio in one free app; the paid Studio version adds AI tools and higher performance.",
  "Профессиональный монтаж, цвет и звук в одной бесплатной программе; платная версия Studio добавляет ИИ-инструменты и скорость.",
  "Професійний монтаж, колір і звук в одній безкоштовній програмі; платна версія Studio додає ШІ-інструменти та швидкість.")
T("descript", "Descript", "https://www.descript.com/", S, "freemium", "",
  "Edit video by editing the transcript, remove filler words, regenerate voice lines and export clips, great for narrated channels.",
  "Монтаж видео через редактирование текста расшифровки, удаление слов-паразитов, перегенерация фраз голосом и экспорт клипов для каналов с закадровым голосом.",
  "Монтаж відео через редагування тексту розшифровки, видалення слів-паразитів, перегенерація фраз голосом і експорт кліпів для каналів із закадровим голосом.")
T("invideo", "InVideo AI", "https://invideo.io/", S, "freemium", "",
  "Prompt-to-video generator: describe the video and get a draft with script, stock footage, voiceover and captions that you edit with text commands.",
  "Генератор «промпт в видео»: опишите ролик и получите черновик со сценарием, стоковыми кадрами, озвучкой и субтитрами, который правится текстовыми командами.",
  "Генератор «промпт у відео»: опишіть ролик і отримайте чернетку зі сценарієм, стоковими кадрами, озвученням і субтитрами, яку можна правити текстовими командами.")
T("pictory", "Pictory", "https://pictory.ai/", S, "trial", "",
  "Turns a script or article into a video with matching stock B-roll, voiceover and captions, popular with explainer channels.",
  "Превращает сценарий или статью в видео с подходящими стоковыми перебивками, озвучкой и субтитрами; популярен у объясняющих каналов.",
  "Перетворює сценарій або статтю на відео з відповідними стоковими перебивками, озвученням і субтитрами; популярний у пояснювальних каналів.")
T("fliki", "Fliki", "https://fliki.ai/", S, "freemium", "",
  "Text-to-video with a big voice library in many languages and voice cloning, quick for list and facts formats.",
  "«Текст в видео» с большой библиотекой голосов на многих языках и клонированием голоса: быстро для форматов списков и фактов.",
  "«Текст у відео» з великою бібліотекою голосів багатьма мовами та клонуванням голосу: швидко для форматів списків і фактів.")
T("revid", "Revid AI", "https://www.revid.ai/", S, "freemium", "",
  "Short-form video generator for TikTok, Reels and Shorts: script, voice, visuals and captions from a prompt or a link.",
  "Генератор коротких видео для TikTok, Reels и Shorts: сценарий, голос, визуал и субтитры по промпту или ссылке.",
  "Генератор коротких відео для TikTok, Reels і Shorts: сценарій, голос, візуал і субтитри за промптом або посиланням.")
T("autoshorts", "AutoShorts.ai", "https://autoshorts.ai/", S, "paid", "",
  "Faceless Shorts on autopilot: picks a topic, generates the video with voice and captions and can post on a schedule.",
  "Faceless-Shorts на автопилоте: выбирает тему, создаёт видео с голосом и субтитрами и может публиковать по расписанию.",
  "Faceless-Shorts на автопілоті: обирає тему, створює відео з голосом і субтитрами та може публікувати за розкладом.")
T("opusclip", "OpusClip", "https://www.opus.pro/", S, "freemium", "",
  "Cuts long videos into Shorts with AI virality scores, animated captions and auto-reframing to 9:16.",
  "Нарезает длинные видео на Shorts с ИИ-оценкой виральности, анимированными субтитрами и автокадрированием в 9:16.",
  "Нарізає довгі відео на Shorts з ШІ-оцінкою віральності, анімованими субтитрами та автокадруванням у 9:16.")
T("submagic", "Submagic", "https://www.submagic.co/", S, "trial", "",
  "Animated captions, emojis, B-roll and zooms added automatically to short videos in dozens of languages.",
  "Анимированные субтитры, эмодзи, перебивки и зумы автоматически добавляются в короткие видео на десятках языков.",
  "Анімовані субтитри, емодзі, перебивки та зуми автоматично додаються в короткі відео десятками мов.")
T("vizard", "Vizard.ai", "https://vizard.ai/", S, "freemium", "",
  "AI clipping and editing for long videos and podcasts, with captions, templates and scheduling to social platforms.",
  "ИИ-нарезка и монтаж длинных видео и подкастов с субтитрами, шаблонами и планированием публикаций в соцсетях.",
  "ШІ-нарізка та монтаж довгих відео й подкастів із субтитрами, шаблонами та плануванням публікацій у соцмережах.")
T("veed", "VEED", "https://www.veed.io/", S, "freemium", "",
  "Browser video editor with auto subtitles, translations, AI avatars and stock, good for quick edits without installing software.",
  "Видеоредактор в браузере с автосубтитрами, переводом, ИИ-аватарами и стоком: удобно для быстрых правок без установки программ.",
  "Відеоредактор у браузері з автосубтитрами, перекладом, ШІ-аватарами та стоком: зручно для швидких правок без встановлення програм.")
T("heygen", "HeyGen", "https://www.heygen.com/", S, "freemium", "api",
  "AI avatars and video translation with lip sync, for faceless channels that want a stock or custom presenter.",
  "ИИ-аватары и перевод видео с синхронизацией губ для faceless-каналов, которым нужен стоковый или собственный ведущий.",
  "ШІ-аватари та переклад відео із синхронізацією губ для faceless-каналів, яким потрібен стоковий або власний ведучий.")
T("moneyprinterturbo", "MoneyPrinterTurbo", "https://github.com/harry0703/MoneyPrinterTurbo", S, "oss", "api",
  "Popular open-source script-to-video generator (MIT): give a topic and it writes the script, adds stock footage, voice, captions and music.",
  "Популярный open-source генератор «сценарий в видео» (MIT): задайте тему, и он напишет сценарий, подберёт стоковые кадры, голос, субтитры и музыку.",
  "Популярний open-source генератор «сценарій у відео» (MIT): задайте тему, і він напише сценарій, добере стокові кадри, голос, субтитри й музику.")
T("narratoai", "NarratoAI", "https://github.com/linyqh/NarratoAI", S, "oss", "api",
  "Open-source tool (MIT) that writes and voices commentary for your own footage and edits it automatically, for recap and commentary channels.",
  "Open-source инструмент (MIT), который пишет и озвучивает комментарий к вашему видеоматериалу и сам его монтирует, для каналов с разборами и комментариями.",
  "Open-source інструмент (MIT), який пише й озвучує коментар до вашого відеоматеріалу та сам його монтує, для каналів із розборами й коментарями.")

# ---------------- 6. publishing & automation ----------------
S = "publish"
T("contentfactory-ai", "ContentFactory AI", "https://koshorts.vercel.app/#pricing", S, "paid", "",
  "Content pipeline on autopilot: drop a raw video into Google Drive and it transcribes, writes the SEO title, description and pinned comment, publishes to YouTube, cuts 3 Shorts with captions and schedules them, then sends a Telegram report.",
  "Контент-завод на автопилоте: загрузите исходник на Google Диск, и система сделает расшифровку, напишет SEO-название, описание и первый комментарий, опубликует ролик на YouTube, нарежет 3 Shorts с субтитрами, поставит их по расписанию и пришлёт отчёт в Telegram.",
  "Контент-завод на автопілоті: завантажте вихідне відео на Google Диск, і система зробить розшифровку, напише SEO-назву, опис і перший коментар, опублікує ролик на YouTube, наріже 3 Shorts із субтитрами, поставить їх за розкладом і надішле звіт у Telegram.",
  price_en="DIY license $59 · turnkey setup from $149 (one-time) · done-for-you $499/mo",
  price_ru="DIY-лицензия $59 · установка под ключ от $149 (разово) · ведение под ключ $499/мес",
  price_uk="DIY-ліцензія $59 · встановлення під ключ від $149 (разово) · ведення під ключ $499/міс",
  tg="https://t.me/remtex_shorts_ai_bot?start=factory", **OWN)
T("youtube-studio", "YouTube Studio", "https://studio.youtube.com/", S, "free", "api",
  "Free native scheduling, AI-use disclosure, Shorts remixing settings and analytics; the YouTube Data API automates uploads.",
  "Бесплатное планирование публикаций, отметка об использовании ИИ, настройки Shorts и аналитика; YouTube Data API автоматизирует загрузки.",
  "Безкоштовне планування публікацій, позначка про використання ШІ, налаштування Shorts та аналітика; YouTube Data API автоматизує завантаження.")
T("metricool", "Metricool", "https://metricool.com/", S, "freemium", "",
  "Schedule posts to YouTube, TikTok, Instagram and more from one calendar, with analytics and competitor tracking.",
  "Планирование публикаций в YouTube, TikTok, Instagram и другие сети из одного календаря, с аналитикой и отслеживанием конкурентов.",
  "Планування публікацій у YouTube, TikTok, Instagram та інші мережі з одного календаря, з аналітикою та відстеженням конкурентів.")
T("buffer", "Buffer", "https://buffer.com/", S, "freemium", "",
  "Simple social media scheduler with a free plan, supporting YouTube Shorts, TikTok, Instagram and others.",
  "Простой планировщик соцсетей с бесплатным планом, поддерживает YouTube Shorts, TikTok, Instagram и другие.",
  "Простий планувальник соцмереж із безкоштовним планом, підтримує YouTube Shorts, TikTok, Instagram та інші.")
T("later", "Later", "https://later.com/", S, "trial", "",
  "Visual content calendar and scheduler for short videos with best-time-to-post suggestions and link-in-bio pages.",
  "Визуальный контент-календарь и планировщик коротких видео с подсказками лучшего времени публикации и страницей ссылок для профиля.",
  "Візуальний контент-календар і планувальник коротких відео з підказками найкращого часу публікації та сторінкою посилань для профілю.")
T("publer", "Publer", "https://publer.com/", S, "freemium", "",
  "Affordable scheduler with bulk uploads, recycling of evergreen posts and AI captions for many networks.",
  "Недорогой планировщик с массовой загрузкой, повторной публикацией вечнозелёных постов и ИИ-подписями для многих сетей.",
  "Недорогий планувальник із масовим завантаженням, повторною публікацією вічнозелених постів та ШІ-підписами для багатьох мереж.")
T("hootsuite", "Hootsuite", "https://www.hootsuite.com/", S, "trial", "",
  "Team-grade social media management: scheduling, inbox, approvals and reports for agencies running many channels.",
  "Управление соцсетями для команд: планирование, общий инбокс, согласования и отчёты для агентств с большим числом каналов.",
  "Керування соцмережами для команд: планування, спільний інбокс, погодження та звіти для агентств із великою кількістю каналів.")
T("repurpose-io", "Repurpose.io", "https://repurpose.io/", S, "trial", "",
  "Auto-reposts each new video from one platform to others, for example TikTok to Shorts and Reels, without watermarks.",
  "Автоматически переносит каждое новое видео с одной платформы на другие, например из TikTok в Shorts и Reels, без водяных знаков.",
  "Автоматично переносить кожне нове відео з однієї платформи на інші, наприклад із TikTok у Shorts і Reels, без водяних знаків.")
T("blotato", "Blotato", "https://www.blotato.com/", S, "trial", "api",
  "Automation-first publisher: one API and n8n/Make nodes post a video to many platforms, plus AI writing and faceless video templates.",
  "Публикатор для автоматизации: один API и узлы n8n/Make публикуют видео на многие платформы, плюс ИИ-тексты и шаблоны faceless-видео.",
  "Публікатор для автоматизації: один API та вузли n8n/Make публікують відео на багато платформ, плюс ШІ-тексти й шаблони faceless-відео.")
T("postiz", "Postiz", "https://postiz.com/", S, "oss", "api",
  "Open-source social media scheduler (AGPL) you can self-host for free, or use the hosted plan; has an API for pipelines.",
  "Open-source планировщик соцсетей (AGPL): можно бесплатно развернуть у себя или взять облачный план; есть API для конвейеров.",
  "Open-source планувальник соцмереж (AGPL): можна безкоштовно розгорнути в себе або взяти хмарний план; є API для конвеєрів.")
T("n8n", "n8n", "https://n8n.io/", S, "freemium", "api",
  "Workflow automation you can self-host: chain AI script, voice, video and upload steps into one content pipeline.",
  "Автоматизация процессов с возможностью развернуть у себя: соединяет сценарий, голос, видео и загрузку в один контент-конвейер.",
  "Автоматизація процесів із можливістю розгорнути в себе: поєднує сценарій, голос, відео та завантаження в один контент-конвеєр.")
T("make", "Make", "https://www.make.com/", S, "freemium", "api",
  "Visual no-code automation with ready modules for OpenAI, ElevenLabs, Google Drive and YouTube.",
  "Визуальная no-code автоматизация с готовыми модулями для OpenAI, ElevenLabs, Google Диска и YouTube.",
  "Візуальна no-code автоматизація з готовими модулями для OpenAI, ElevenLabs, Google Диска та YouTube.")
T("zapier", "Zapier", "https://zapier.com/", S, "freemium", "api",
  "The largest library of app integrations for simple trigger-action automations, such as new sheet row to new video task.",
  "Крупнейшая библиотека интеграций для простых автоматизаций «триггер-действие», например новая строка в таблице становится задачей на видео.",
  "Найбільша бібліотека інтеграцій для простих автоматизацій «тригер-дія», наприклад новий рядок у таблиці стає завданням на відео.")
T("airtable", "Airtable", "https://www.airtable.com/", S, "freemium", "api",
  "Database-spreadsheet that works as the control panel of a content factory: topics, statuses, assets and publish dates.",
  "Таблица-база данных, которая служит пультом управления контент-завода: темы, статусы, материалы и даты публикации.",
  "Таблиця-база даних, що слугує пультом керування контент-заводу: теми, статуси, матеріали та дати публікації.")

# ---------------- 7. monetization ----------------
S = "money"
T("youtube-partner-program", "YouTube Partner Program", "https://support.google.com/youtube/answer/72851", S, "free", "",
  "Ad revenue share, memberships and Super Thanks once the channel meets the eligibility thresholds and passes the originality review.",
  "Доля от рекламы, спонсорство канала и Super Thanks после выполнения порогов допуска и проверки на оригинальность.",
  "Частка від реклами, спонсорство каналу та Super Thanks після виконання порогів допуску та перевірки на оригінальність.")
T("amazon-associates", "Amazon Associates", "https://affiliate-program.amazon.com/", S, "commission", "",
  "The most common affiliate program for review and list channels: earn a commission on purchases from your links.",
  "Самая распространённая партнёрская программа для обзорных каналов и подборок: комиссия с покупок по вашим ссылкам.",
  "Найпоширеніша партнерська програма для оглядових каналів і добірок: комісія з покупок за вашими посиланнями.")
T("impact", "impact.com", "https://impact.com/", S, "commission", "",
  "Affiliate marketplace where many software and consumer brands run partner programs that creators can join.",
  "Партнёрский маркетплейс, где многие софтверные и потребительские бренды ведут партнёрские программы для авторов.",
  "Партнерський маркетплейс, де багато софтверних і споживчих брендів ведуть партнерські програми для авторів.")
T("partnerstack", "PartnerStack", "https://partnerstack.com/", S, "commission", "",
  "Partner network focused on SaaS, a source of recurring commissions from the AI tools your channel already reviews.",
  "Партнёрская сеть с фокусом на SaaS: источник регулярных комиссий от ИИ-сервисов, которые ваш канал и так обозревает.",
  "Партнерська мережа з фокусом на SaaS: джерело регулярних комісій від ШІ-сервісів, які ваш канал і так оглядає.")
T("passionfroot", "Passionfroot", "https://www.passionfroot.me/", S, "commission", "",
  "Sponsorship storefront and CRM: brands book your integrations and pay through the platform; no monthly fee, a commission per deal.",
  "Витрина и CRM для спонсорства: бренды бронируют интеграции и платят через платформу; без абонплаты, комиссия со сделки.",
  "Вітрина та CRM для спонсорства: бренди бронюють інтеграції та платять через платформу; без абонплати, комісія з угоди.")
T("gumroad", "Gumroad", "https://gumroad.com/", S, "commission", "",
  "Sell digital products such as templates, prompt packs and guides to your audience with no monthly fee.",
  "Продажа цифровых товаров вроде шаблонов, наборов промптов и гайдов вашей аудитории без абонплаты.",
  "Продаж цифрових товарів на кшталт шаблонів, наборів промптів і гайдів вашій аудиторії без абонплати.")
T("patreon", "Patreon", "https://www.patreon.com/", S, "commission", "",
  "Paid memberships with bonus videos, early access and community, a steady income that does not depend on ad rates.",
  "Платная подписка с бонусными видео, ранним доступом и сообществом: стабильный доход, не зависящий от рекламных ставок.",
  "Платна підписка з бонусними відео, раннім доступом і спільнотою: стабільний дохід, що не залежить від рекламних ставок.")
T("buymeacoffee", "Buy Me a Coffee", "https://buymeacoffee.com/", S, "commission", "",
  "Tips, memberships and small digital sales from a simple page you link in descriptions.",
  "Донаты, подписки и небольшие цифровые продажи на простой странице, ссылку на которую ставят в описании.",
  "Донати, підписки та невеликі цифрові продажі на простій сторінці, посилання на яку ставлять в описі.")
T("ko-fi", "Ko-fi", "https://ko-fi.com/", S, "free", "",
  "Donations with no platform fee on the free plan, plus shop and memberships for supporters.",
  "Донаты без комиссии платформы на бесплатном плане, а также магазин и подписки для поддерживающих.",
  "Донати без комісії платформи на безкоштовному плані, а також магазин і підписки для тих, хто підтримує.")
T("stan-store", "Stan Store", "https://stan.store/", S, "trial", "",
  "Link-in-bio store for selling courses, digital downloads and coaching straight from Shorts and TikTok traffic.",
  "Магазин в ссылке профиля для продажи курсов, цифровых файлов и консультаций прямо с трафика Shorts и TikTok.",
  "Магазин у посиланні профілю для продажу курсів, цифрових файлів і консультацій просто з трафіку Shorts і TikTok.")
T("beacons", "Beacons", "https://beacons.ai/", S, "freemium", "",
  "Link-in-bio page with a store, media kit and brand-deal tools for short-form creators.",
  "Страница ссылок профиля с магазином, медиакитом и инструментами для работы с брендами для авторов коротких видео.",
  "Сторінка посилань профілю з магазином, медіакітом та інструментами для роботи з брендами для авторів коротких відео.")
T("spring", "Spring", "https://www.spri.ng/", S, "commission", "",
  "Print-on-demand merch connected to the YouTube merch shelf, with no inventory or upfront costs.",
  "Мерч с печатью по запросу, подключённый к витрине мерча на YouTube, без склада и вложений заранее.",
  "Мерч із друком на замовлення, підключений до вітрини мерчу на YouTube, без складу та вкладень наперед.")
T("tribute", "Tribute", "https://tribute.tg/", S, "commission", "",
  "Paid subscriptions, donations and digital products inside Telegram, a way to monetize a channel audience outside YouTube.",
  "Платные подписки, донаты и цифровые товары внутри Telegram: способ монетизировать аудиторию канала вне YouTube.",
  "Платні підписки, донати та цифрові товари всередині Telegram: спосіб монетизувати аудиторію каналу поза YouTube.")
T("boosty", "Boosty", "https://boosty.to/", S, "commission", "",
  "Membership and donation platform popular with Russian-speaking audiences, with paid posts and subscription tiers.",
  "Платформа подписок и донатов, популярная у русскоязычной аудитории, с платными постами и уровнями подписки.",
  "Платформа підписок і донатів, популярна в російськомовної аудиторії, з платними постами та рівнями підписки.")


def main():
    data = {"updated": "2026-11-25", "tools": TOOLS}
    with open(os.path.join(ROOT, "tools.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    by = {}
    for t in TOOLS:
        by[t["stage"]] = by.get(t["stage"], 0) + 1
    print("wrote %d tools: %s" % (len(TOOLS), by))


if __name__ == "__main__":
    main()
