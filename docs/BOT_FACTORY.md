# ContentFactory AI в боте: параметры `factory`, `factory_diy`, `factory_setup`

Карточка и страница ContentFactory AI в каталоге открывают бот @remtex_shorts_ai_bot с разными параметрами. По параметру бот понимает, откуда пришёл человек и что ему ответить:

| Где кнопка | Ссылка | Что делает бот |
|---|---|---|
| Карточка: «Заказать в Telegram»; промо-блок на страницах KoShorts, NicheRadar, Thumbnail & Title Lab | `?start=factory` | Рассказывает о ContentFactory и даёт выбрать тариф |
| Страница сервиса, тариф «DIY-лицензия $59» | `?start=factory_diy` | Сразу показывает DIY и кнопки оплаты |
| Страница сервиса, тариф «Установка под ключ от $149» | `?start=factory_setup` | Просит короткий бриф, чтобы назвать точную цену |
| Страница сервиса, тариф «Ведение канала от $499/мес» | `?start=turnkey` | Ваша существующая ветка «Ведение канала» (как на сайте KoShorts) |

Язык ответа: если `language_code` пользователя `ru` или `uk`, бот отвечает по-русски, остальным — по-английски.

**Цены в Telegram Stars:** DIY — **3000 ⭐**. Покупатель платит примерно $59, вы получаете примерно $39. Установку под ключ вы считаете индивидуально и выставляете счёт командой `/cfinvoice`.

---

## 1. Тексты (HTML)

### `factory` — общий вход

**RU**

```html
🏭 <b>ContentFactory AI</b> — контент-завод для YouTube на автопилоте

Как это работает:
1️⃣ Вы закидываете видео в папку Google Диска
2️⃣ Раз в 3 дня система публикует его на YouTube с названием, описанием и первым комментарием
3️⃣ Нарезает 3 Shorts с субтитрами и ставит их по расписанию
4️⃣ Присылает в Telegram отчёт и готовые посты для Facebook и TikTok

Без ежемесячной оплаты серверов и Make/Zapier: работает на бесплатных лимитах GitHub Actions.

Выберите вариант 👇
```

Кнопки: `🛠 DIY-лицензия — $59` · `🔑 Установка под ключ — от $149` · `📈 Ведение канала — от $499/мес` · `❓ Задать вопрос`

**EN**

```html
🏭 <b>ContentFactory AI</b> — a YouTube content factory on autopilot

How it works:
1️⃣ You drop a video into a Google Drive folder
2️⃣ Every 3 days the system publishes it on YouTube with a title, description and first comment
3️⃣ It cuts 3 Shorts with captions and schedules them
4️⃣ You get a Telegram report and ready-to-post copy for Facebook and TikTok

No monthly server or Make/Zapier fees: it runs on the free GitHub Actions limits.

Choose an option 👇
```

Кнопки: `🛠 DIY license — $59` · `🔑 Turnkey setup — from $149` · `📈 Done-for-you channel — from $499/mo` · `❓ Ask a question`

### `factory_diy` — DIY-лицензия

**RU**

```html
🛠 <b>DIY-лицензия ContentFactory AI — $59 (разово)</b>

Что входит:
• полный комплект скриптов и workflow
• пошаговая инструкция по установке
• настраиваете сами на своих аккаунтах

Что понадобится: аккаунт Google (Диск), YouTube-канал, аккаунт GitHub и Telegram.

Выберите способ оплаты:
💳 <b>Картой</b> — счёт Payoneer (Visa / Mastercard), нужен только email
🪙 <b>Криптой</b> — $59 в USDT или TON через @CryptoBot
⭐ <b>Telegram Stars</b> — 3000 ⭐ прямо здесь
```

**EN**

```html
🛠 <b>ContentFactory AI DIY license — $59 (one-time)</b>

What you get:
• the full set of scripts and workflows
• a step-by-step setup guide
• you set it up on your own accounts

You'll need: a Google account (Drive), a YouTube channel, a GitHub account and Telegram.

Choose how to pay:
💳 <b>Card</b> — Payoneer invoice (Visa / Mastercard), just your email needed
🪙 <b>Crypto</b> — $59 in USDT or TON via @CryptoBot
⭐ <b>Telegram Stars</b> — 3000 ⭐ right here
```

Кнопки: `💳 Картой` / `💳 Card` · `🪙 Крипта (USDT / TON)` / `🪙 Crypto (USDT / TON)` · `⭐ 3000 Stars` · `⬅️ Назад` / `⬅️ Back`

### `factory_setup` — установка под ключ

**RU**

```html
🔑 <b>Установка под ключ — от $149 (разово)</b>

Что входит:
• настраиваем всё на ваших аккаунтах
• подключаем Google Диск, YouTube и отчёты в Telegram
• запускаем первый цикл вместе с вами

Чтобы назвать точную цену, пришлите одним сообщением:
1) ссылку на YouTube-канал (или несколько)
2) сколько каналов подключаем
3) язык роликов
4) куда отправлять готовые посты: Facebook, TikTok, Telegram-канал
```

**EN**

```html
🔑 <b>Turnkey setup — from $149 (one-time)</b>

What you get:
• we set everything up on your accounts
• Google Drive, YouTube and Telegram reports connected
• we run the first cycle together with you

To give you an exact price, send me in one message:
1) your YouTube channel link (or several)
2) how many channels to connect
3) the language of your videos
4) where to send ready posts: Facebook, TikTok, Telegram channel
```

### Ответы после действий

| Ситуация | RU | EN |
|---|---|---|
| Прислал бриф для установки | Спасибо! Посчитаю стоимость и отвечу здесь в течение 24 часов. Оплатить можно картой (счёт Payoneer), криптовалютой или Telegram Stars. | Thanks! I'll calculate the price and reply here within 24 hours. You can pay by card (Payoneer invoice), crypto or Telegram Stars. |
| Нажал «Задать вопрос» | Напишите вопрос одним сообщением — отвечу здесь. | Send your question in one message — I'll reply here. |
| Прислал вопрос | Вопрос получен, отвечу здесь в течение 24 часов. | Got it, I'll reply here within 24 hours. |
| DIY: нажал «Картой» | Напишите email, на который отправить счёт Payoneer на $59. | Please send the email address for your $59 Payoneer invoice. |
| DIY: прислал email | Готово! Счёт на $59 придёт на <b>{email}</b>, обычно в течение нескольких часов. Комплект и инструкцию пришлю сюда после оплаты. | Done! A $59 invoice will be sent to <b>{email}</b>, usually within a few hours. I'll send the package and guide here after payment. |
| DIY: нажал «Крипта» | Пришлю сюда ссылку на счёт @CryptoBot на $59 (USDT или TON), обычно в течение нескольких часов. | I'll send a @CryptoBot invoice for $59 (USDT or TON) to this chat, usually within a few hours. |
| Оплатил Stars | Оплата получена, спасибо! ✅ Пришлю всё сюда в течение 24 часов. | Payment received, thank you! ✅ I'll send everything here within 24 hours. |

---

## 2. Готовый код (aiogram 3)

Сохраните как `factory.py` и подключите **раньше** общего обработчика `/start` (вместе с `payments.py` из [`BOT_PAYMENTS.md`](BOT_PAYMENTS.md), если он уже стоит):

```python
from factory import router as factory_router
dp.include_router(factory_router)   # до роутера с обычным /start
```

Команды `/send` (написать пользователю) и `/refund` (вернуть Stars) уже есть в `payments.py`. Если его у вас нет, скопируйте эти две функции оттуда.

Код проверен на aiogram 3.22: весь путь прогнан на тестовых обновлениях без реального Telegram.

```python
import html
import re

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                           LabeledPrice, Message, PreCheckoutQuery)

ADMIN_CHAT_ID = 123456789  # <- ваш chat id
BOT_LINK = "https://t.me/remtex_shorts_ai_bot"
DIY_USD, DIY_STARS = 59, 3000
router = Router()

T = {
    "ru": {
        "intro": ("🏭 <b>ContentFactory AI</b> — контент-завод для YouTube на автопилоте\n\n"
                  "Как это работает:\n"
                  "1️⃣ Вы закидываете видео в папку Google Диска\n"
                  "2️⃣ Раз в 3 дня система публикует его на YouTube с названием, описанием и первым комментарием\n"
                  "3️⃣ Нарезает 3 Shorts с субтитрами и ставит их по расписанию\n"
                  "4️⃣ Присылает в Telegram отчёт и готовые посты для Facebook и TikTok\n\n"
                  "Без ежемесячной оплаты серверов и Make/Zapier: работает на бесплатных лимитах GitHub Actions.\n\n"
                  "Выберите вариант 👇"),
        "b_diy": "🛠 DIY-лицензия — $59", "b_setup": "🔑 Установка под ключ — от $149",
        "b_dfy": "📈 Ведение канала — от $499/мес", "b_ask": "❓ Задать вопрос", "b_back": "⬅️ Назад",
        "diy": ("🛠 <b>DIY-лицензия ContentFactory AI — $59 (разово)</b>\n\n"
                "Что входит:\n• полный комплект скриптов и workflow\n• пошаговая инструкция по установке\n"
                "• настраиваете сами на своих аккаунтах\n\n"
                "Что понадобится: аккаунт Google (Диск), YouTube-канал, аккаунт GitHub и Telegram.\n\n"
                "Выберите способ оплаты:\n"
                "💳 <b>Картой</b> — счёт Payoneer (Visa / Mastercard), нужен только email\n"
                "🪙 <b>Криптой</b> — $59 в USDT или TON через @CryptoBot\n"
                "⭐ <b>Telegram Stars</b> — 3000 ⭐ прямо здесь"),
        "b_card": "💳 Картой", "b_crypto": "🪙 Крипта (USDT / TON)", "b_stars": f"⭐ {DIY_STARS} Stars",
        "setup": ("🔑 <b>Установка под ключ — от $149 (разово)</b>\n\n"
                  "Что входит:\n• настраиваем всё на ваших аккаунтах\n"
                  "• подключаем Google Диск, YouTube и отчёты в Telegram\n• запускаем первый цикл вместе с вами\n\n"
                  "Чтобы назвать точную цену, пришлите одним сообщением:\n"
                  "1) ссылку на YouTube-канал (или несколько)\n2) сколько каналов подключаем\n"
                  "3) язык роликов\n4) куда отправлять готовые посты: Facebook, TikTok, Telegram-канал"),
        "brief_ok": ("Спасибо! Посчитаю стоимость и отвечу здесь в течение 24 часов. "
                     "Оплатить можно картой (счёт Payoneer), криптовалютой или Telegram Stars."),
        "ask": "Напишите вопрос одним сообщением — отвечу здесь.",
        "ask_ok": "Вопрос получен, отвечу здесь в течение 24 часов.",
        "ask_email": f"Напишите email, на который отправить счёт Payoneer на ${DIY_USD}.",
        "bad_email": "Похоже, это не email. Попробуйте ещё раз, например: name@example.com",
        "email_ok": (f"Готово! Счёт на ${DIY_USD} придёт на <b>{{email}}</b>, обычно в течение нескольких часов. "
                     "Комплект и инструкцию пришлю сюда после оплаты."),
        "crypto": f"Пришлю сюда ссылку на счёт @CryptoBot на ${DIY_USD} (USDT или TON), обычно в течение нескольких часов.",
        "inv_title": "ContentFactory AI: DIY", "inv_desc": "DIY-лицензия: скрипты, workflow и пошаговая инструкция.",
        "paid": "Оплата получена, спасибо! ✅ Пришлю всё сюда в течение 24 часов.",
        "text_only": "Пожалуйста, пришлите это текстом одним сообщением.",
    },
    "en": {
        "intro": ("🏭 <b>ContentFactory AI</b> — a YouTube content factory on autopilot\n\n"
                  "How it works:\n"
                  "1️⃣ You drop a video into a Google Drive folder\n"
                  "2️⃣ Every 3 days the system publishes it on YouTube with a title, description and first comment\n"
                  "3️⃣ It cuts 3 Shorts with captions and schedules them\n"
                  "4️⃣ You get a Telegram report and ready-to-post copy for Facebook and TikTok\n\n"
                  "No monthly server or Make/Zapier fees: it runs on the free GitHub Actions limits.\n\n"
                  "Choose an option 👇"),
        "b_diy": "🛠 DIY license — $59", "b_setup": "🔑 Turnkey setup — from $149",
        "b_dfy": "📈 Done-for-you channel — from $499/mo", "b_ask": "❓ Ask a question", "b_back": "⬅️ Back",
        "diy": ("🛠 <b>ContentFactory AI DIY license — $59 (one-time)</b>\n\n"
                "What you get:\n• the full set of scripts and workflows\n• a step-by-step setup guide\n"
                "• you set it up on your own accounts\n\n"
                "You'll need: a Google account (Drive), a YouTube channel, a GitHub account and Telegram.\n\n"
                "Choose how to pay:\n"
                "💳 <b>Card</b> — Payoneer invoice (Visa / Mastercard), just your email needed\n"
                "🪙 <b>Crypto</b> — $59 in USDT or TON via @CryptoBot\n"
                "⭐ <b>Telegram Stars</b> — 3000 ⭐ right here"),
        "b_card": "💳 Card", "b_crypto": "🪙 Crypto (USDT / TON)", "b_stars": f"⭐ {DIY_STARS} Stars",
        "setup": ("🔑 <b>Turnkey setup — from $149 (one-time)</b>\n\n"
                  "What you get:\n• we set everything up on your accounts\n"
                  "• Google Drive, YouTube and Telegram reports connected\n• we run the first cycle together with you\n\n"
                  "To give you an exact price, send me in one message:\n"
                  "1) your YouTube channel link (or several)\n2) how many channels to connect\n"
                  "3) the language of your videos\n4) where to send ready posts: Facebook, TikTok, Telegram channel"),
        "brief_ok": ("Thanks! I'll calculate the price and reply here within 24 hours. "
                     "You can pay by card (Payoneer invoice), crypto or Telegram Stars."),
        "ask": "Send your question in one message — I'll reply here.",
        "ask_ok": "Got it, I'll reply here within 24 hours.",
        "ask_email": f"Please send the email address for your ${DIY_USD} Payoneer invoice.",
        "bad_email": "That doesn't look like an email. Please try again, e.g. name@example.com",
        "email_ok": (f"Done! A ${DIY_USD} invoice will be sent to <b>{{email}}</b>, usually within a few hours. "
                     "I'll send the package and guide here after payment."),
        "crypto": f"I'll send a @CryptoBot invoice for ${DIY_USD} (USDT or TON) to this chat, usually within a few hours.",
        "inv_title": "ContentFactory AI: DIY", "inv_desc": "DIY license: scripts, workflows and a step-by-step guide.",
        "paid": "Payment received, thank you! ✅ I'll send everything here within 24 hours.",
        "text_only": "Please send it as text in one message.",
    },
}

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class CF(StatesGroup):
    brief = State()
    question = State()
    email = State()


def lang_of(user) -> str:
    return "ru" if (user.language_code or "").split("-")[0] in ("ru", "uk") else "en"


def who(user) -> str:
    name = html.escape(user.full_name or str(user.id))
    tag = f" @{user.username}" if user.username else ""
    return f'<a href="tg://user?id={user.id}">{name}</a>{tag} (id <code>{user.id}</code>)'


async def notify(bot: Bot, text: str) -> None:
    await bot.send_message(ADMIN_CHAT_ID, text, parse_mode="HTML", disable_web_page_preview=True)


def kb_menu(t: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t["b_diy"], callback_data="cf:diy")],
        [InlineKeyboardButton(text=t["b_setup"], callback_data="cf:setup")],
        # Ведение канала — ваша существующая ветка ?start=turnkey
        [InlineKeyboardButton(text=t["b_dfy"], url=f"{BOT_LINK}?start=turnkey")],
        [InlineKeyboardButton(text=t["b_ask"], callback_data="cf:ask")],
    ])


def kb_diy(t: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t["b_card"], callback_data="cfpay:card"),
         InlineKeyboardButton(text=t["b_crypto"], callback_data="cfpay:crypto")],
        [InlineKeyboardButton(text=t["b_stars"], callback_data="cfpay:stars")],
        [InlineKeyboardButton(text=t["b_back"], callback_data="cf:menu")],
    ])


async def show(target: Message, state: FSMContext, lang: str, screen: str) -> None:
    t = T[lang]
    await state.clear()
    await state.update_data(lang=lang)
    if screen == "diy":
        await target.answer(t["diy"], parse_mode="HTML", reply_markup=kb_diy(t))
    elif screen == "setup":
        await state.set_state(CF.brief)
        await target.answer(t["setup"], parse_mode="HTML")
    else:
        await target.answer(t["intro"], parse_mode="HTML", reply_markup=kb_menu(t))


# ---------- Любая команда отменяет ожидание брифа / вопроса / email и идёт дальше ----------
@router.message(StateFilter(CF.brief, CF.question, CF.email), F.text.startswith("/"))
async def leave_on_command(message: Message, state: FSMContext):
    await state.clear()
    raise SkipHandler()  # команду обработает следующий подходящий обработчик (/start и т.д.)


# ---------- Вход из каталога: /start factory | factory_diy | factory_setup ----------
@router.message(CommandStart(deep_link=True, magic=F.args.in_({"factory", "factory_diy", "factory_setup"})))
async def start_factory(message: Message, command: CommandObject, state: FSMContext, bot: Bot):
    screen = {"factory": "menu", "factory_diy": "diy", "factory_setup": "setup"}[command.args]
    await show(message, state, lang_of(message.from_user), screen)
    await notify(bot, f"🏭 ContentFactory: {who(message.from_user)} открыл <code>{command.args}</code> из CreatorDirectory")


# ---------- Кнопки меню ----------
@router.callback_query(F.data.startswith("cf:"))
async def menu_click(call: CallbackQuery, state: FSMContext, bot: Bot):
    action = call.data.split(":", 1)[1]
    lang = (await state.get_data()).get("lang") or lang_of(call.from_user)
    await call.answer()
    if action == "ask":
        await state.update_data(lang=lang)
        await state.set_state(CF.question)
        await call.message.answer(T[lang]["ask"])
    else:
        await show(call.message, state, lang, {"diy": "diy", "setup": "setup"}.get(action, "menu"))
        if action in ("diy", "setup"):
            await notify(bot, f"🏭 ContentFactory: {who(call.from_user)} выбрал <b>{action}</b>")


# ---------- Бриф на установку под ключ ----------
@router.message(CF.brief, F.text, ~F.text.startswith("/"))
async def got_brief(message: Message, state: FSMContext, bot: Bot):
    lang = (await state.get_data()).get("lang", "en")
    await state.set_state(None)
    await message.answer(T[lang]["brief_ok"])
    uid = message.from_user.id
    await notify(bot, f"🔑 <b>Бриф на установку ContentFactory</b> от {who(message.from_user)}\n\n"
                      f"{html.escape(message.text[:2000])}\n\n"
                      f"Ответить: <code>/send {uid} текст</code>\n"
                      f"Счёт в Stars: <code>/cfinvoice {uid} 7500</code> (≈ $149)")


# ---------- Вопрос ----------
@router.message(CF.question, F.text, ~F.text.startswith("/"))
async def got_question(message: Message, state: FSMContext, bot: Bot):
    lang = (await state.get_data()).get("lang", "en")
    await state.set_state(None)
    await message.answer(T[lang]["ask_ok"])
    await notify(bot, f"❓ <b>Вопрос по ContentFactory</b> от {who(message.from_user)}\n\n"
                      f"{html.escape(message.text[:2000])}\n\n"
                      f"Ответить: <code>/send {message.from_user.id} текст</code>")


# ---------- DIY: оплата ----------
@router.callback_query(F.data.startswith("cfpay:"))
async def diy_pay(call: CallbackQuery, state: FSMContext, bot: Bot):
    method = call.data.split(":", 1)[1]
    lang = (await state.get_data()).get("lang") or lang_of(call.from_user)
    t = T[lang]
    await call.answer()
    if method == "card":
        await state.update_data(lang=lang)
        await state.set_state(CF.email)
        await call.message.answer(t["ask_email"])
    elif method == "crypto":
        await call.message.answer(t["crypto"])
        await notify(bot, f"🪙 {who(call.from_user)} хочет оплатить DIY ContentFactory: <b>${DIY_USD} в USDT/TON</b>.\n"
                          f"Создайте счёт в @CryptoBot и отправьте:\n"
                          f"<code>/send {call.from_user.id} Счёт на оплату: ССЫЛКА</code>")
    elif method == "stars":
        await call.message.answer_invoice(
            title=t["inv_title"], description=t["inv_desc"],
            payload=f"cf:diy:{call.from_user.id}:{DIY_STARS}",
            currency="XTR", prices=[LabeledPrice(label=t["inv_title"], amount=DIY_STARS)],
            provider_token="",
        )


@router.message(CF.email, F.text, ~F.text.startswith("/"))
async def diy_email(message: Message, state: FSMContext, bot: Bot):
    lang = (await state.get_data()).get("lang", "en")
    email = message.text.strip()
    if not EMAIL_RE.match(email):
        return await message.answer(T[lang]["bad_email"])
    await state.set_state(None)
    await message.answer(T[lang]["email_ok"].format(email=html.escape(email)), parse_mode="HTML")
    await notify(bot, f"💳 {who(message.from_user)} — счёт Payoneer на <b>${DIY_USD}</b> (DIY ContentFactory)\n"
                      f"Email: <code>{html.escape(email)}</code>\nPayoneer → Receive → Request a payment.")


# ---------- Stars: подтверждение и оплата (DIY и счета /cfinvoice) ----------
@router.pre_checkout_query(F.invoice_payload.startswith("cf:"))
async def cf_pre_checkout(query: PreCheckoutQuery):
    parts = query.invoice_payload.split(":")  # cf:<diy|setup>:<user_id>:<stars>
    ok = (len(parts) == 4 and parts[1] in ("diy", "setup") and query.currency == "XTR"
          and parts[3].isdigit() and query.total_amount == int(parts[3]))
    await query.answer(ok=ok, error_message=None if ok else "Invoice expired, please start again.")


@router.message(F.successful_payment.invoice_payload.startswith("cf:"))
async def cf_paid(message: Message, bot: Bot):
    sp = message.successful_payment
    kind = sp.invoice_payload.split(":")[1]
    await message.answer(T[lang_of(message.from_user)]["paid"])
    what = "DIY-лицензия" if kind == "diy" else "установка под ключ"
    await notify(bot, f"⭐ <b>ContentFactory: оплачено {sp.total_amount} Stars</b> — {what}\n"
                      f"От: {who(message.from_user)}\n\n"
                      f"Отправить: <code>/send {message.from_user.id} текст</code>\n"
                      f"Возврат: <code>/refund {message.from_user.id} {sp.telegram_payment_charge_id}</code>")


# ---------- Не текст (стикер, фото…), пока ждём бриф / вопрос / email ----------
@router.message(StateFilter(CF.brief, CF.question, CF.email), ~F.successful_payment, ~F.text.startswith("/"))
async def need_text(message: Message, state: FSMContext):
    lang = (await state.get_data()).get("lang", "en")
    await message.answer(T[lang]["text_only"])


# ---------- Админ: счёт в Stars на установку под ключ ----------
@router.message(Command("cfinvoice"), F.chat.id == ADMIN_CHAT_ID)
async def cf_invoice(message: Message, command: CommandObject, bot: Bot):
    """/cfinvoice <user_id> <stars> — например /cfinvoice 123456789 7500 (≈ $149)."""
    try:
        user_id, stars = (command.args or "").split()
        user_id, stars = int(user_id), int(stars)
        await bot.send_invoice(
            chat_id=user_id, title="ContentFactory AI: setup",
            description="Установка под ключ / Turnkey setup",
            payload=f"cf:setup:{user_id}:{stars}", currency="XTR",
            prices=[LabeledPrice(label="ContentFactory AI setup", amount=stars)], provider_token="",
        )
        await message.answer(f"✅ Счёт на {stars} ⭐ отправлен")
    except Exception as e:
        await message.answer(f"Формат: /cfinvoice USER_ID STARS\nОшибка: {e}")
```

### Как пользоваться

1. **Вход.** Когда кто-то открывает бот с карточки, вам приходит «🏭 ContentFactory: … открыл `factory`». Так видно, что человек пришёл из каталога и на какой кнопке.
2. **DIY.**
   - Stars: оплата проходит автоматически, вам приходит «⭐ оплачено». Комплект отправляете командой `/send`.
   - Карта: в Payoneer → *Request a payment* на email из уведомления.
   - Крипта: создаёте счёт в @CryptoBot и отправляете ссылку через `/send`.
3. **Установка под ключ.**
   - Приходит бриф. Считаете цену и отвечаете через `/send`.
   - Оплата Stars: `/cfinvoice <id> <звёзды>`. Ориентир: 7500 ⭐ ≈ $149 для покупателя.
   - Оплата картой или криптой: как в DIY.
4. **Ведение канала** открывает вашу ветку `turnkey`, ничего менять не нужно.

### Проверка перед запуском

- Откройте `https://t.me/remtex_shorts_ai_bot?start=factory` и пройдите все кнопки.
- Откройте `?start=factory_diy` и `?start=factory_setup`.
- Оплатите DIY звёздами (3000 ⭐ спишутся по-настоящему) и верните их командой `/refund` из уведомления.
