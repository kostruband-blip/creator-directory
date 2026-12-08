#!/usr/bin/env python3
"""One-off source for tales.json (research from November 2026). Edit tales.json directly afterwards;
re-running this script overwrites it."""
import json
import os

A = ["0-3", "3-5", "5-7", "7-10"]
FREE = ("Free", "Бесплатно", "Безкоштовно")
FREE_ADS = ("Free, with ads", "Бесплатно, с рекламой", "Безкоштовно, з рекламою")
FREE_YT = ("Free on YouTube", "Бесплатно на YouTube", "Безкоштовно на YouTube")

T = []


def add(id, name, name_en, type, ages, langs, platforms, pricing, price, ads, offline, url, en, ru, uk):
    T.append({"id": id, "name": name, "name_en": name_en, "type": type, "ages": ages, "langs": langs,
              "platforms": platforms, "pricing": pricing,
              "price_en": price[0], "price_ru": price[1], "price_uk": price[2],
              "ads": ads, "offline": offline, "url": url,
              "desc_en": en, "desc_ru": ru, "desc_uk": uk,
              "featured": False, "plan": "free", "added_at": "2026-11-25"})


# ---------------- English ----------------
add("storynory", "Storynory", "Storynory", "audio", A[1:], ["en"], ["web", "podcast"], "free", FREE, None, True,
    "https://storynory.com/",
    "Over 1,000 free audio stories read by professional actors: classic fairy tales, myths, poems and originals. Free since 2005, also in podcast apps, Spotify and YouTube.",
    "Более 1000 бесплатных аудиосказок в исполнении профессиональных актёров: классические сказки, мифы, стихи и авторские истории. Работает с 2005 года, есть в подкаст-приложениях, Spotify и YouTube.",
    "Понад 1000 безкоштовних аудіоказок у виконанні професійних акторів: класичні казки, міфи, вірші та авторські історії. Працює з 2005 року, є в подкаст-застосунках, Spotify і YouTube.")
add("storyberries", "Storyberries", "Storyberries", "website", A, ["en"], ["web"], "free", FREE_ADS, True, False,
    "https://www.storyberries.com/",
    "Free illustrated bedtime stories, fairy tales, poems and audiobooks sorted by age (0-3, 4-6, 7-12), reading time and theme. Bedtime Radio streams audio with no app or login.",
    "Бесплатные иллюстрированные сказки на ночь, стихи и аудиокниги с сортировкой по возрасту (0-3, 4-6, 7-12), времени чтения и теме. Раздел Bedtime Radio включает аудио без приложения и регистрации.",
    "Безкоштовні ілюстровані казки на ніч, вірші та аудіокниги із сортуванням за віком (0-3, 4-6, 7-12), часом читання і темою. Розділ Bedtime Radio вмикає аудіо без застосунку та реєстрації.")
add("storyline-online", "Storyline Online", "Storyline Online", "youtube", A[1:], ["en"], ["web", "ios", "android", "youtube"], "free", FREE, None, False,
    "https://storylineonline.net/",
    "Actors such as Chris Pine and Oprah Winfrey read picture books aloud on video. Run by the non-profit SAG-AFTRA Foundation, with activity guides and free iOS and Android apps.",
    "Известные актёры, например Крис Пайн и Опра Уинфри, читают детские книжки вслух на видео. Проект некоммерческого фонда SAG-AFTRA, есть задания к книгам и бесплатные приложения для iOS и Android.",
    "Відомі актори, зокрема Кріс Пайн і Опра Вінфрі, читають дитячі книжки вголос на відео. Проєкт некомерційного фонду SAG-AFTRA, є завдання до книжок і безкоштовні застосунки для iOS та Android.")
add("unite-for-literacy", "Unite for Literacy", "Unite for Literacy", "website", A[:3], ["en", "multi"], ["web"], "free", FREE, None, False,
    "https://www.uniteforliteracy.com/",
    "A free online library of 600+ original picture books for early readers, with narration in 50+ languages recorded by native speakers. Handy for bilingual families.",
    "Бесплатная онлайн-библиотека из 600+ авторских книжек с картинками для малышей, озвученных носителями более чем 50 языков. Удобно для двуязычных семей.",
    "Безкоштовна онлайн-бібліотека з 600+ авторських книжок із малюнками для малят, озвучених носіями понад 50 мов. Зручно для двомовних родин.")
add("free-kids-books", "Free Kids Books", "Free Kids Books", "website", A[1:], ["en"], ["web"], "free", FREE, None, True,
    "https://freekidsbooks.org/",
    "Free downloadable children's books in PDF under Creative Commons and public-domain licences, sorted by age and grade, from bedtime stories to chapter books.",
    "Бесплатные детские книги в PDF по лицензиям Creative Commons и из общественного достояния. Сортировка по возрасту и классу: от сказок на ночь до книг с главами.",
    "Безкоштовні дитячі книжки у PDF за ліцензіями Creative Commons та із суспільного надбання. Сортування за віком і класом: від казок на ніч до книжок із розділами.")
add("oxford-owl", "Oxford Owl", "Oxford Owl", "website", A[1:], ["en"], ["web"], "free",
    ("Free, sign-up required", "Бесплатно, нужна регистрация", "Безкоштовно, потрібна реєстрація"), False, False,
    "https://www.oxfordowl.co.uk/",
    "Oxford University Press reading site with a free eBook library for ages 3-11, including Oxford Reading Tree books, plus tips for parents. Free registration required.",
    "Сайт Oxford University Press с бесплатной библиотекой электронных книг для детей 3-11 лет, включая серию Oxford Reading Tree, и советами для родителей. Нужна бесплатная регистрация.",
    "Сайт Oxford University Press з безкоштовною бібліотекою електронних книжок для дітей 3-11 років, зокрема серії Oxford Reading Tree, і порадами для батьків. Потрібна безкоштовна реєстрація.")
add("epic", "Epic", "Epic", "app", A[1:], ["en"], ["web", "ios", "android"], "paid",
    ("Free trial, then subscription", "Пробный период, затем подписка", "Пробний період, потім підписка"), False, False,
    "https://www.getepic.com/",
    "Digital library for kids 12 and under with books, audiobooks and read-to-me titles. Free for educators; families start with a free trial before a paid subscription.",
    "Цифровая библиотека для детей до 12 лет: книги, аудиокниги и книги с озвучкой. Бесплатна для педагогов, семьям даётся пробный период, затем платная подписка.",
    "Цифрова бібліотека для дітей до 12 років: книжки, аудіокниги та книжки з озвученням. Безкоштовна для педагогів, родинам дається пробний період, потім платна підписка.")
add("vooks", "Vooks", "Vooks", "app", A[:3], ["en"], ["web", "ios", "android"], "paid",
    ("Free trial, then subscription", "Пробный период, затем подписка", "Пробний період, потім підписка"), False, False,
    "https://www.vooks.com/",
    "Picture books turned into gently animated read-alouds with narration, music and read-along text. Ad-free subscription with a free trial.",
    "Книжки с картинками, превращённые в мягкую анимацию с чтением вслух: озвучка, музыка и текст, по которому можно читать вместе. Подписка без рекламы, есть пробный период.",
    "Книжки з малюнками, перетворені на м'яку анімацію з читанням уголос: озвучення, музика і текст, за яким можна читати разом. Підписка без реклами, є пробний період.")
add("libby", "Libby", "Libby", "app", A, ["en", "multi"], ["ios", "android", "web"], "free",
    ("Free with a library card", "Бесплатно по читательскому билету", "Безкоштовно за читацьким квитком"), False, True,
    "https://libbyapp.com/",
    "OverDrive's library app: borrow children's ebooks and audiobooks for free with a public library card. Loans download for offline listening and return automatically.",
    "Библиотечное приложение OverDrive: бесплатно берите детские электронные и аудиокниги по читательскому билету публичной библиотеки. Книги скачиваются для офлайн-прослушивания и возвращаются сами.",
    "Бібліотечний застосунок OverDrive: безкоштовно беріть дитячі електронні та аудіокниги за читацьким квитком публічної бібліотеки. Книжки завантажуються для офлайн-прослуховування і повертаються самі.")
add("circle-round", "Circle Round (WBUR)", "Circle Round (WBUR)", "podcast", A[1:], ["en"], ["podcast", "web"], "free", FREE, None, True,
    "https://www.wbur.org/circleround",
    "Award-winning podcast from Boston's NPR station: folktales from around the world as 15-25 minute radio plays with original music. Each episode ends with an activity for kids and grown-ups.",
    "Подкаст бостонской радиостанции NPR с наградами: народные сказки со всего мира в виде радиоспектаклей на 15-25 минут с оригинальной музыкой. В конце каждого выпуска есть задание для детей и взрослых.",
    "Подкаст бостонської радіостанції NPR із нагородами: народні казки з усього світу у вигляді радіовистав на 15-25 хвилин з оригінальною музикою. Наприкінці кожного випуску є завдання для дітей і дорослих.")
add("little-stories-tiny-people", "Little Stories for Tiny People", "Little Stories for Tiny People", "podcast", A[:3], ["en"], ["podcast", "web"], "freemium",
    ("Free; Premium subscription", "Бесплатно; есть Premium", "Безкоштовно; є Premium"), True, True,
    "https://www.littlestoriestinypeople.com/",
    "Original stories with recurring characters, written and performed by Rhea Pechter since 2015, for car rides and bedtime. 100+ free episodes; Premium removes ads and adds a sleep podcast.",
    "Авторские истории с постоянными героями, которые Реа Пехтер пишет и читает с 2015 года, для поездок и сна. Более 100 бесплатных выпусков, Premium убирает рекламу и добавляет подкаст для засыпания.",
    "Авторські історії з постійними героями, які Реа Пехтер пише і читає з 2015 року, для поїздок і сну. Понад 100 безкоштовних випусків, Premium прибирає рекламу і додає подкаст для засинання.")
add("pinna", "Pinna", "Pinna", "app", A[1:], ["en"], ["ios", "android", "web"], "paid",
    ("From $5.99/mo (annual), free trial", "От $5,99/мес. при оплате за год, пробный период", "Від $5,99/міс. при оплаті за рік, пробний період"), False, True,
    "https://pinna.fm/",
    "Screen-free, ad-free audio streaming for kids 3-12: podcasts, audiobooks, music and voice-activated audio games, including Grimm, Grimmer, Grimmest fairy tales. Downloads for offline listening.",
    "Аудиосервис без экрана и рекламы для детей 3-12 лет: подкасты, аудиокниги, музыка и аудиоигры с голосовым управлением, включая сказки Grimm, Grimmer, Grimmest. Можно скачивать для офлайна.",
    "Аудіосервіс без екрана і реклами для дітей 3-12 років: подкасти, аудіокниги, музика та аудіоігри з голосовим керуванням, зокрема казки Grimm, Grimmer, Grimmest. Можна завантажувати для офлайну.")
add("moshi", "Moshi Kids", "Moshi Kids", "app", A, ["en"], ["ios", "android"], "freemium",
    ("Some free content; subscription", "Часть бесплатно; подписка", "Частина безкоштовно; підписка"), False, False,
    "https://www.moshikids.com/",
    "BAFTA-winning sleep and relaxation app with 400+ audio stories, meditations, sounds and music, including guest narrators Goldie Hawn and Patrick Stewart. 100% ad-free; some content is free.",
    "Приложение для сна и расслабления с премией BAFTA: более 400 аудиосказок, медитаций, звуков и музыки, среди рассказчиков Голди Хоун и Патрик Стюарт. Без рекламы, часть контента бесплатна.",
    "Застосунок для сну і розслаблення з премією BAFTA: понад 400 аудіоказок, медитацій, звуків і музики, серед оповідачів Голді Гоун і Патрік Стюарт. Без реклами, частина контенту безкоштовна.")
add("yoto", "Yoto Player", "Yoto Player", "audio", A[1:], ["en"], ["device", "ios", "android"], "paid",
    ("Player and cards are paid", "Плеер и карточки платные", "Плеєр і картки платні"), False, True,
    "https://yotoplay.com/",
    "Screen-free audio player for children: kids insert a Yoto Card to play a story. Includes the free Yoto Daily podcast and Yoto Radio, a night light and Make Your Own cards for your recordings.",
    "Аудиоплеер без экрана для детей: ребёнок вставляет карточку Yoto, и звучит история. Есть бесплатный подкаст Yoto Daily и Yoto Radio, ночник и карточки для собственных записей.",
    "Аудіоплеєр без екрана для дітей: дитина вставляє картку Yoto, і звучить історія. Є безкоштовний подкаст Yoto Daily та Yoto Radio, нічник і картки для власних записів.")
add("tonies", "Toniebox (tonies)", "Toniebox (tonies)", "audio", A[:3], ["en", "multi"], ["device"], "paid",
    ("Box and figures are paid", "Колонка и фигурки платные", "Колонка і фігурки платні"), False, True,
    "https://tonies.com/",
    "Soft screen-free speaker for small children: put a Tonie figure on top and a story or song plays. Creative-Tonies hold your own recordings, such as a grandparent reading a fairy tale.",
    "Мягкая колонка без экрана для малышей: ставите сверху фигурку Tonie, и звучит сказка или песня. На Creative-Tonie можно записать своё, например бабушкино чтение сказки.",
    "М'яка колонка без екрана для малят: ставите зверху фігурку Tonie, і звучить казка чи пісня. На Creative-Tonie можна записати своє, наприклад бабусине читання казки.")
add("readmio", "Readmio", "Readmio", "app", A[1:], ["en", "ru", "uk", "multi"], ["ios", "android", "web"], "freemium",
    ("Free set; from $5.99/mo or $159 lifetime", "Бесплатный набор; от $5,99/мес. или $159 навсегда", "Безкоштовний набір; від $5,99/міс. або $159 назавжди"), False, True,
    "https://www.readmio.com/",
    "A parent reads aloud and the app adds sounds and music at the right moment. 150+ fairy tales and stories; downloaded stories and speech recognition work offline. Free starter set, subscription or lifetime access.",
    "Родитель читает вслух, а приложение в нужный момент добавляет звуки и музыку. Более 150 сказок и историй; скачанные сказки и распознавание речи работают офлайн. Бесплатный стартовый набор, подписка или доступ навсегда.",
    "Батьки читають уголос, а застосунок у потрібну мить додає звуки й музику. Понад 150 казок та історій; завантажені казки і розпізнавання мовлення працюють офлайн. Безкоштовний стартовий набір, підписка або доступ назавжди.")
add("rebel-girls", "Rebel Girls", "Rebel Girls", "app", A[2:], ["en"], ["ios", "podcast"], "free", FREE, False, True,
    "https://www.rebelgirls.com/",
    "350+ fairy-tale-style audio stories about inspiring real women, from the Good Night Stories for Rebel Girls books and podcast. The iOS app has been 100% free since February 2024, with offline downloads.",
    "Более 350 аудиоисторий в стиле сказок о реальных выдающихся женщинах по книгам и подкасту Good Night Stories for Rebel Girls. Приложение для iOS полностью бесплатно с февраля 2024 года, истории можно скачать.",
    "Понад 350 аудіоісторій у стилі казок про реальних видатних жінок за книжками та подкастом Good Night Stories for Rebel Girls. Застосунок для iOS повністю безкоштовний з лютого 2024 року, історії можна завантажити.")
add("sooper-books", "Sooper Books", "Sooper Books", "website", A, ["en"], ["web", "ios", "android"], "freemium",
    ("Free on the web; Premium GBP 79/yr", "Бесплатно на сайте; Premium 79 GBP/год", "Безкоштовно на сайті; Premium 79 GBP/рік"), True, True,
    "https://www.sooperbooks.com/",
    "UK-made original bedtime stories by age, theme and length, free to read on the website. The Premium app adds audio with the screen off, offline downloads and Yoto support.",
    "Авторские сказки на ночь из Великобритании с подбором по возрасту, теме и длине, бесплатно на сайте. Приложение Premium добавляет аудио с выключенным экраном, офлайн и поддержку Yoto.",
    "Авторські казки на ніч із Великої Британії з добором за віком, темою і довжиною, безкоштовно на сайті. Застосунок Premium додає аудіо з вимкненим екраном, офлайн і підтримку Yoto.")
add("brightly-storytime", "Brightly Storytime", "Brightly Storytime", "youtube", A[:3], ["en"], ["youtube", "web"], "free", FREE_YT, None, False,
    "https://sites.prh.com/brightly-storytime",
    "Penguin Random House read-aloud channel: storyteller Ms. Linda reads full-length picture books, with new videos every week, flip-alongs and author storytimes.",
    "Канал издательства Penguin Random House: рассказчица Ms. Linda читает книжки с картинками целиком, новые видео каждую неделю, а также листалки и чтения от авторов.",
    "Канал видавництва Penguin Random House: оповідачка Ms. Linda читає книжки з малюнками повністю, нові відео щотижня, а також гортанки та читання від авторів.")
add("fairy-tales-stories-for-kids", "Fairy Tales and Stories for Kids", "Fairy Tales and Stories for Kids", "youtube", A[1:3], ["en"], ["youtube"], "free", FREE_YT, True, False,
    "https://www.youtube.com/@FairyTales.English",
    "YouTube channel with nearly 1,000 animated classic fairy tales in English: Cinderella, Rapunzel, Thumbelina, Jack and the Beanstalk and more, many in 3D and 4K.",
    "YouTube-канал почти с 1000 анимированных классических сказок на английском: «Золушка», «Рапунцель», «Дюймовочка», «Джек и бобовый стебель» и другие, многие в 3D и 4K.",
    "YouTube-канал майже з 1000 анімованих класичних казок англійською: «Попелюшка», «Рапунцель», «Дюймовочка», «Джек і бобове стебло» та інші, багато у 3D і 4K.")
add("story-pirates", "Story Pirates Podcast", "Story Pirates Podcast", "podcast", A[2:], ["en"], ["podcast", "web"], "freemium",
    ("Free; Creator Club is paid", "Бесплатно; Creator Club платный", "Безкоштовно; Creator Club платний"), None, True,
    "https://www.storypirates.com/",
    "Award-winning podcast that turns stories written by kids into sketch comedy and songs, with guests such as Kristen Bell and Lin-Manuel Miranda. Free in podcast apps; Creator Club adds bonus episodes.",
    "Подкаст с наградами, где истории, придуманные детьми, превращают в скетчи и песни; в гостях Кристен Белл и Лин-Мануэль Миранда. Бесплатно в подкаст-приложениях, Creator Club даёт бонусные выпуски.",
    "Подкаст із нагородами, де історії, вигадані дітьми, перетворюють на скетчі та пісні; у гостях Крістен Белл і Лін-Мануель Міранда. Безкоштовно в подкаст-застосунках, Creator Club дає бонусні випуски.")
add("librivox", "LibriVox", "LibriVox", "audio", A[2:], ["en", "multi"], ["web"], "free", FREE, False, True,
    "https://librivox.org/",
    "Volunteer-read public-domain audiobooks, including classic fairy tales by Andersen, the Brothers Grimm and Perrault, free to stream or download as MP3.",
    "Аудиокниги из общественного достояния, начитанные волонтёрами, в том числе классические сказки Андерсена, братьев Гримм и Перро. Слушать онлайн или скачать MP3 можно бесплатно.",
    "Аудіокниги із суспільного надбання, начитані волонтерами, зокрема класичні казки Андерсена, братів Грімм і Перро. Слухати онлайн або завантажити MP3 можна безкоштовно.")
add("storybooks-ukraine", "Storybooks Ukraine (Global Storybooks)", "Storybooks Ukraine (Global Storybooks)", "website", A[1:], ["uk", "en", "multi"], ["web"], "free", FREE, False, True,
    "https://global-asp.github.io/storybooks-ukraine/",
    "40 illustrated African Storybook tales with text and audio in Ukrainian, English and other languages, sorted into five reading levels. Free under Creative Commons, with PDFs to download.",
    "40 иллюстрированных историй из African Storybook с текстом и аудио на украинском, английском и других языках, по пяти уровням чтения. Бесплатно по лицензии Creative Commons, можно скачать PDF.",
    "40 ілюстрованих історій з African Storybook з текстом і аудіо українською, англійською та іншими мовами, за п'ятьма рівнями читання. Безкоштовно за ліцензією Creative Commons, можна завантажити PDF.")

# ---------------- Ukrainian ----------------
add("audiokazky", "Аудіоказки Українською", "Audiokazky Ukrainskoiu (Ukrainian Audio Tales)", "app", A, ["uk"], ["ios", "android"], "paid",
    ("$1.99/mo or $9.99/yr", "$1,99/мес. или $9,99/год", "$1,99/міс. або $9,99/рік"), None, False,
    "https://audiokazky.com/download",
    "One of the largest collections of Ukrainian audio fairy tales: 900+ folk and author tales, lullabies and sleep music, staged with professional voices and original music. Also has a YouTube channel.",
    "Одна из крупнейших коллекций аудиосказок на украинском: более 900 народных и авторских сказок, колыбельных и музыки для сна с профессиональной озвучкой и авторской музыкой. Есть и YouTube-канал.",
    "Одна з найбільших колекцій аудіоказок українською: понад 900 народних та авторських казок, колискових і музики для сну з професійним озвученням та авторською музикою. Є і YouTube-канал.")
add("suspilne-kazky", "Суспільне Казки", "Suspilne Kazky (Public Broadcaster Tales)", "telegram", A[1:], ["uk"], ["telegram", "podcast", "youtube"], "free", FREE, False, True,
    "https://t.me/suspilne_kazky",
    "Fairy tale project of Ukraine's public broadcaster since 2017: 200+ Ukrainian folk and world tales read by Serhiy Prytula, Jamala, Serhiy Zhadan and others. Short 2-5 minute files you can download.",
    "Аудиосказки Общественного вещателя Украины с 2017 года: более 200 украинских народных сказок и сказок народов мира в исполнении Сергея Притулы, Джамалы, Сергея Жадана и других. Короткие файлы на 2-5 минут можно скачать.",
    "Аудіоказки Суспільного мовлення з 2017 року: понад 200 українських народних казок і казок народів світу у виконанні Сергія Притули, Джамали, Сергія Жадана та інших. Короткі файли на 2-5 хвилин можна завантажити.")
add("brobaks", "Бробакс", "Brobaks", "app", A[1:3], ["uk"], ["ios", "android", "web"], "free",
    ("Free, no ads", "Бесплатно, без рекламы", "Безкоштовно, без реклами"), False, False,
    "https://brobaks.suspilne.media/",
    "Free kids' platform from Ukraine's public broadcaster with 250+ hours of safe Ukrainian content: cartoons, educational shows, sign-language versions and an audio fairy tale catalogue. No ads, no registration.",
    "Бесплатная детская платформа Общественного вещателя Украины: более 250 часов безопасного украинского контента, мультфильмы, познавательные шоу, версии на жестовом языке и каталог аудиосказок. Без рекламы и регистрации.",
    "Безкоштовна дитяча платформа Суспільного: понад 250 годин безпечного українського контенту, мультфільми, пізнавальні шоу, версії жестовою мовою та каталог аудіоказок. Без реклами і реєстрації.")
add("derevo-kazok", "Дерево Казок", "Derevo Kazok (Fairy Tale Tree)", "website", A[1:], ["uk", "ru", "en"], ["web", "telegram"], "free", FREE, None, False,
    "https://derevo-kazok.org/",
    "A large site of fairy tales to read online in Ukrainian since 2014: 1,600+ Ukrainian folk tales plus thousands of author and world tales under Creative Commons BY-SA. Also has RU, EN and PL versions.",
    "Большой сайт сказок для чтения онлайн на украинском с 2014 года: более 1600 украинских народных сказок и тысячи авторских сказок и сказок народов мира по лицензии Creative Commons BY-SA. Есть версии на русском, английском и польском.",
    "Великий сайт казок для читання онлайн українською з 2014 року: понад 1600 українських народних казок і тисячі авторських казок та казок народів світу за ліцензією Creative Commons BY-SA. Є версії російською, англійською та польською.")
add("baby-sos", "Baby SOS: аудіоказки", "Baby SOS Audio Tales", "audio", A, ["uk"], ["web"], "free", FREE_ADS, True, False,
    "https://baby-sos.com/archives/category/audiokazki-audiovirshi-online",
    "Free Ukrainian audio fairy tales, poems and lullabies for ages 1-9, with an age filter and a new tale of the evening every night. Short 1-2 minute tales for when a child is already falling asleep.",
    "Бесплатные аудиосказки, стихи и колыбельные на украинском для детей 1-9 лет: фильтр по возрасту и новая «сказка вечера» каждый день. Короткие сказки на 1-2 минуты, когда ребёнок уже засыпает.",
    "Безкоштовні аудіоказки, вірші та колискові українською для дітей 1-9 років: фільтр за віком і нова «казка вечора» щодня. Короткі казки на 1-2 хвилини, коли дитина вже засинає.")
add("kazky-ukrainskoiu", "Казки українською (YouTube)", "Kazky: Ukrainian Fairy Tales (YouTube)", "youtube", A[:3], ["uk", "en"], ["youtube"], "free", FREE_YT, None, False,
    "https://www.youtube.com/@Ukrainian_fairy_tales",
    "Volodymyr Marshala's channel with 400K+ subscribers: Ukrainian folk tales as animated cartoons and illustrated audio stories, such as Kolobok, Ripka and Koza-Dereza, plus English versions and kids' songs.",
    "Канал Владимира Маршалы, более 400 тыс. подписчиков: украинские народные сказки в виде мультфильмов и иллюстрированных аудиосказок, например «Колобок», «Репка» и «Коза-дереза», а также английские версии и детские песни.",
    "Канал Володимира Маршали, понад 400 тис. підписників: українські народні казки у вигляді мультфільмів та ілюстрованих аудіоказок, як-от «Колобок», «Ріпка» і «Коза-дереза», а також англійські версії та дитячі пісні.")
add("kazkaua", "KazkaUA", "KazkaUA", "youtube", A[1:3], ["uk", "en"], ["youtube"], "free", FREE_YT, None, False,
    "https://www.youtube.com/channel/UC6TaLnHvsDG-W3g_-njFlNQ",
    "YouTube channel of audio fairy tales in Ukrainian and English for children of different ages: for bedtime, car trips and first steps in English.",
    "YouTube-канал аудиосказок на украинском и английском для детей разного возраста: перед сном, в дорогу и для первых шагов в английском.",
    "YouTube-канал аудіоказок українською та англійською для дітей різного віку: перед сном, у дорогу і для перших кроків в англійській.")
add("imasha", "iMasha Казки-мультики", "iMasha Fairy Tale Cartoons", "youtube", A[:3], ["uk"], ["youtube"], "free", FREE_YT, None, False,
    "https://www.youtube.com/@iMashaukrcartoonsandfairytales",
    "Animated folk and classic fairy tales in Ukrainian: Kurochka Riaba, The Three Little Pigs, Cinderella, Puss in Boots, Thumbelina and more. New cartoons every Tuesday and Friday.",
    "Мультфильмы по народным и классическим сказкам на украинском: «Курочка Ряба», «Три поросёнка», «Золушка», «Кот в сапогах», «Дюймовочка» и другие. Новые мультики по вторникам и пятницам.",
    "Мультфільми за народними та класичними казками українською: «Курочка Ряба», «Троє поросят», «Попелюшка», «Кіт у чоботях», «Дюймовочка» та інші. Нові мультики щовівторка і щоп'ятниці.")
add("pavlusha-i-yava", "Павлуша і Ява", "Pavlusha i Yava", "telegram", A[1:3], ["uk"], ["telegram"], "free", FREE, None, True,
    "https://t.me/pavlushaiyava",
    "Telegram channel created in 2022 for families in shelters: Ukrainian fairy tales and lullabies read by actors and students of the Karpenko-Kary theatre university. Small files that play with the screen off.",
    "Telegram-канал, созданный в 2022 году для семей в укрытиях: украинские сказки и колыбельные читают актёры и студенты театрального университета имени Карпенко-Карого. Небольшие файлы играют с выключенным экраном.",
    "Telegram-канал, створений у 2022 році для родин в укриттях: українські казки та колискові читають актори й студенти театрального університету імені Карпенка-Карого. Невеликі файли грають із вимкненим екраном.")
add("ukr-audiokazky-android", "Українські аудіоказки дітям", "Ukrainian Audio Tales for Kids (Android)", "app", A[:3], ["uk"], ["android"], "free", FREE_ADS, True, True,
    "https://play.google.com/store/apps/details?id=com.alterego.skazkaukr.forkids",
    "Free Android app with Ukrainian folk tales and lullabies, such as Pan Kotskyi, Rukavychka and Kotyhoroshko, that work without internet. Sleep timer and favourites list; contains ads.",
    "Бесплатное Android-приложение с украинскими народными сказками и колыбельными, например «Пан Коцкий», «Рукавичка» и «Котигорошек», работает без интернета. Таймер сна и избранное; есть реклама.",
    "Безкоштовний Android-застосунок з українськими народними казками та колисковими, як-от «Пан Коцький», «Рукавичка» і «Котигорошко», працює без інтернету. Таймер сну і обране; є реклама.")
add("chytanka", "Читанка", "Chytanka", "app", A[1:], ["uk"], ["ios", "android"], "freemium",
    ("Free app; books from $0.99", "Приложение бесплатно; книги от $0,99", "Застосунок безкоштовний; книжки від $0,99"), None, False,
    "https://play.google.com/store/apps/details?id=com.beleven.chytanka",
    "Ukrainian e-book app with classics, modern authors and translations, including children's books for preschoolers. Bookmarks, shelves and several books at once.",
    "Приложение электронных книг на украинском: классика, современные авторы и переводы, в том числе детские книги для дошкольников. Закладки, полки и несколько книг одновременно.",
    "Застосунок електронних книжок українською: класика, сучасні автори та переклади, зокрема дитячі книжки для дошкільнят. Закладки, полиці і кілька книжок одночасно.")
add("abuk", "Абук", "Abuk", "app", A[1:], ["uk"], ["ios", "android", "web"], "freemium",
    ("Free titles; abuk+ from $4.99/mo", "Есть бесплатные; abuk+ от $4,99/мес.", "Є безкоштовні; abuk+ від $4,99/міс."), False, True,
    "https://abuk.com.ua/",
    "The first Ukrainian audiobook store, including children's audiobooks voiced by professional narrators and Ukrainian writers. Free app with free titles, abuk+ subscription or single purchases; downloads play offline.",
    "Первый украинский магазин аудиокниг, в том числе детских, с профессиональными чтецами и украинскими писателями. Бесплатное приложение с бесплатными книгами, подписка abuk+ или покупка по одной; скачанное работает офлайн.",
    "Перша українська аудіокнигарня, зокрема з дитячими книжками, які озвучують професійні читці та українські письменники. Безкоштовний застосунок із безкоштовними книжками, підписка abuk+ або купівля окремо; завантажене працює офлайн.")
add("chytasyk", "ЧИТАСИК: дитячі аудіокнижки", "Chytasyk Kids' Audiobooks", "podcast", A[:3], ["uk"], ["podcast", "youtube"], "free", FREE, None, True,
    "https://open.spotify.com/show/4ZfLsGCPnfKWDdxocxi467",
    "Podcast by Anastasiia Boiko made to help the youngest children love the Ukrainian language: folk and author tales from around the world read aloud, with illustrated versions on YouTube.",
    "Подкаст Анастасии Бойко, чтобы самые маленькие полюбили украинский язык: народные и авторские сказки со всего мира, прочитанные вслух, с иллюстрированными версиями на YouTube.",
    "Подкаст Анастасії Бойко, щоб наймолодші полюбили українську мову: народні та авторські казки з усього світу, прочитані вголос, з ілюстрованими версіями на YouTube.")
add("svit-kazok", "Аудіокниги для дітей «Світ казок»", "Svit Kazok Kids' Audiobooks", "podcast", A[2:], ["uk"], ["podcast"], "free", FREE, None, True,
    "https://open.spotify.com/show/5OvjWC2KgO6zizmjmKmE6w",
    "Ukrainian podcast of longer children's audiobooks read by Viktoriia Tkachuk: Khukha-Mokhovynka, Karlsson-on-the-Roof, Oscar Wilde's The Star-Child and more, 17-40 minutes each.",
    "Украинский подкаст с длинными детскими аудиокнигами в исполнении Виктории Ткачук: «Хуха-Моховинка», «Малыш и Карлсон», «Мальчик-звезда» Оскара Уайльда и другие, по 17-40 минут.",
    "Український подкаст із довгими дитячими аудіокнигами у виконанні Вікторії Ткачук: «Хуха-Моховинка», «Малий і Карлсон», «Хлопчик-Зірка» Оскара Вайльда та інші, по 17-40 хвилин.")

# ---------------- Russian ----------------
add("nukadeti", "Нукадети", "Nukadeti", "audio", A, ["ru"], ["web"], "free", FREE, None, False,
    "https://nukadeti.ru/audioskazki",
    "Large Russian-language audio fairy tale site: 190+ Russian folk tales alone, plus author and world tales, with filters by age from toddlers to 10, length and theme.",
    "Большой сайт аудиосказок на русском: только русских народных более 190, а ещё авторские сказки и сказки народов мира, с фильтрами по возрасту от малышей до 10 лет, длительности и теме.",
    "Великий сайт аудіоказок російською: лише російських народних понад 190, а ще авторські казки та казки народів світу, з фільтрами за віком від малят до 10 років, тривалістю і темою.")
add("audiobaby", "AudioBaby", "AudioBaby", "audio", A[:3], ["ru"], ["web", "ios", "android"], "free", FREE, None, True,
    "https://audiobaby.net/",
    "Russian-language audio fairy tales to stream free online, with apps for iPhone, Android and HarmonyOS that let you listen without internet. Includes 130+ Russian folk tales.",
    "Аудиосказки на русском бесплатно онлайн, а в приложениях для iPhone, Android и HarmonyOS их можно слушать без интернета. Среди прочего более 130 русских народных сказок.",
    "Аудіоказки російською безкоштовно онлайн, а в застосунках для iPhone, Android і HarmonyOS їх можна слухати без інтернету. Серед іншого понад 130 російських народних казок.")
add("skazkinson", "Сказкинсон", "Skazkinson", "app", A[:3], ["ru", "en"], ["ios", "android"], "freemium",
    ("3 tales free; in-app purchases", "3 сказки бесплатно; покупки в приложении", "3 казки безкоштовно; покупки в застосунку"), False, False,
    "https://apps.apple.com/ru/app/id1570601478",
    "Personalised original tales: your child's name appears in every story, parents can record their own voice, and stories help with fears and falling asleep. No violence and no ads; narration in Russian and English.",
    "Персональные авторские сказки: имя ребёнка звучит в каждой истории, родители могут озвучить сказку своим голосом, а истории помогают справляться со страхами и засыпать. Без насилия и рекламы; озвучка на русском и английском.",
    "Персональні авторські казки: ім'я дитини звучить у кожній історії, батьки можуть озвучити казку своїм голосом, а історії допомагають долати страхи й засинати. Без насильства і реклами; озвучення російською та англійською.")
add("skaska", "СкаСка: бесконечная история для детей", "SkaSka: Endless Story for Kids", "podcast", A[1:], ["ru"], ["podcast"], "free", FREE, None, True,
    "https://podcasts.apple.com/us/podcast/id1819116948",
    "Russian-language podcast of short 5-7 minute magical stories for ages 3-10: princesses and trolls, dragons and knights, pirates and talking animals, with a new story every week.",
    "Подкаст коротких волшебных историй на 5-7 минут для детей 3-10 лет: принцессы и тролли, драконы и рыцари, пираты и говорящие звери, новая история каждую неделю.",
    "Подкаст коротких чарівних історій на 5-7 хвилин російською для дітей 3-10 років: принцеси й тролі, дракони й лицарі, пірати та звірі, що розмовляють, нова історія щотижня.")
add("skazka-na-noch-zakirov", "Сказка на ночь (Эльдар Закиров)", "Bedtime Story by Eldar Zakirov", "podcast", A[1:], ["ru"], ["podcast"], "free", FREE, None, True,
    "https://open.spotify.com/show/61lsyahXcA6KrscdrhPIVw",
    "Russian-language podcast of good fairy tales and stories for children read by Eldar Zakirov, made for the bedtime routine and pleasant for parents to listen to as well.",
    "Подкаст с хорошими сказками и рассказами для детей в исполнении Эльдара Закирова: для вечернего ритуала, и взрослым тоже приятно послушать.",
    "Подкаст із добрими казками та оповіданнями для дітей російською у виконанні Ельдара Закірова: для вечірнього ритуалу, і дорослим теж приємно послухати.")

out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tales.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump({"updated": "2026-11-25", "tales": T}, f, ensure_ascii=False, indent=2)
    f.write("\n")
print("wrote", len(T), "tales to", out)
