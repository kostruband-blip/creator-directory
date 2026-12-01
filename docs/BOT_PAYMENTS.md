# Платные тарифы в боте: `submit_fast19` и `submit_top49`

Кнопки тарифов на сайте открывают бот @remtex_shorts_ai_bot с параметром:

| Кнопка на сайте | Ссылка | Цена |
|---|---|---|
| Fast-Track Review | `https://t.me/remtex_shorts_ai_bot?start=submit_fast19` | $19 · 790 грн · 1000 ⭐ · $19 в USDT/TON |
| Top-3 Featured Spot | `https://t.me/remtex_shorts_ai_bot?start=submit_top49` | $49 · 1990 грн · 2500 ⭐ · $49 в USDT/TON |

Как проходит заказ:

1. **Шаг 1.** Бот описывает тариф и просит прислать ссылку на сервис и пару предложений о нём.
2. **Шаг 2.** Бот показывает три кнопки оплаты: 💳 картой (счёт Payoneer), 🪙 крипта (USDT / TON), ⭐ Telegram Stars.
3. **Шаг 3.** Оплата:
   - **Stars**: бот сразу выставляет счёт, и оплата проходит автоматически.
   - **Карта**: бот просит email, а вы вручную отправляете счёт через Payoneer → *Request a payment*.
   - **Крипта**: вы вручную создаёте счёт в @CryptoBot и отправляете ссылку пользователю командой `/send`.
4. Вам (админу) приходит уведомление на каждом шаге.

Язык выбирается так: если `language_code` пользователя `ru` или `uk`, бот отвечает по-русски, всем остальным — по-английски.

---

## 1. Тексты (можно вставлять как есть)

Разметка — HTML (`parse_mode="HTML"`).

### Fast-Track — первое сообщение

**RU**

```html
⚡ <b>Ускоренная публикация — $19 (790 грн)</b>

Что входит:
• публикация в каталоге CreatorDirectory за 24 часа
• отметка «Проверено»
• приоритетная модерация и редактура описания на EN / RU / UA

<b>Шаг 1 из 2.</b> Пришлите одним сообщением:
1) ссылку на сервис или бота
2) 1–2 предложения: что он делает и для кого
3) цену (бесплатно / есть бесплатный тариф / платно)

После этого я предложу способ оплаты.
```

**EN**

```html
⚡ <b>Fast-Track Review — $19</b>

What you get:
• published on CreatorDirectory within 24 hours
• "Verified" check mark
• priority moderation and a polished EN / RU / UA description

<b>Step 1 of 2.</b> Send me in one message:
1) a link to your tool or bot
2) 1–2 sentences: what it does and who it is for
3) pricing (free / freemium / paid)

Then I'll show you the payment options.
```

### TOP-3 — первое сообщение

**RU**

```html
🏆 <b>Закрепление в ТОП-3 — $49 (1990 грн)</b>

Что входит:
• закрепление вверху главной страницы и вашей категории
• 30 дней размещения
• золотая рамка и бейдж «Закреплено»

<b>Шаг 1 из 2.</b> Пришлите одним сообщением:
1) ссылку на сервис или бота
2) 1–2 предложения: что он делает и для кого
3) цену (бесплатно / есть бесплатный тариф / платно)

После этого я предложу способ оплаты.
```

**EN**

```html
🏆 <b>Top-3 Featured Spot — $49</b>

What you get:
• pinned at the top of the home page and your category
• 30 days of placement
• gold frame and Featured badge

<b>Step 1 of 2.</b> Send me in one message:
1) a link to your tool or bot
2) 1–2 sentences: what it does and who it is for
3) pricing (free / freemium / paid)

Then I'll show you the payment options.
```

### Шаг 2 — выбор оплаты

Подставьте значения: `{usd}` = 19 или 49, `{stars}` = 1000 или 2500.

**RU**

```html
Спасибо, заявка принята ✅

<b>Шаг 2 из 2. Оплата — ${usd}.</b> Выберите удобный способ:

💳 <b>Картой</b> — пришлём счёт Payoneer (Visa / Mastercard), нужен только email
🪙 <b>Криптой</b> — ${usd} в USDT или TON через @CryptoBot
⭐ <b>Telegram Stars</b> — {stars} ⭐ прямо здесь, в одно касание
```

Кнопки: `💳 Картой` · `🪙 Крипта (USDT / TON)` · `⭐ {stars} Stars`

**EN**

```html
Thanks, your request is in ✅

<b>Step 2 of 2. Payment — ${usd}.</b> Choose how you'd like to pay:

💳 <b>Card</b> — we'll send a Payoneer invoice (Visa / Mastercard), just your email needed
🪙 <b>Crypto</b> — ${usd} in USDT or TON via @CryptoBot
⭐ <b>Telegram Stars</b> — {stars} ⭐ right here, in one tap
```

Кнопки: `💳 Card` · `🪙 Crypto (USDT / TON)` · `⭐ {stars} Stars`

### После выбора способа

| Ситуация | RU | EN |
|---|---|---|
| 💳 нажал «Картой» | Напишите email, на который отправить счёт Payoneer на ${usd}. | Please send the email address for your ${usd} Payoneer invoice. |
| 💳 прислал email | Готово! Счёт на ${usd} придёт на <b>{email}</b>, обычно в течение нескольких часов. Публикация — в течение 24 часов после оплаты. | Done! A ${usd} invoice will be sent to <b>{email}</b>, usually within a few hours. Your listing goes live within 24 hours after payment. |
| 💳 email с ошибкой | Похоже, это не email. Попробуйте ещё раз, например: name@example.com | That doesn't look like an email. Please try again, e.g. name@example.com |
| 🪙 нажал «Крипта» | Пришлю сюда ссылку на счёт @CryptoBot на ${usd} (USDT или TON), обычно в течение нескольких часов. Оплатить можно из любого кошелька или с биржи. | I'll send a @CryptoBot invoice for ${usd} (USDT or TON) to this chat, usually within a few hours. You can pay from any wallet or exchange. |
| ⭐ оплатил Stars | Оплата получена, спасибо! ⭐ Публикация — в течение 24 часов, ссылку на карточку пришлю сюда. | Payment received, thank you! ⭐ Your listing goes live within 24 hours — I'll send the link here. |
| Публикация (вы шлёте через `/send`) | Готово 🎉 Ваш сервис в каталоге: {ссылка}. Код бейджа для сайта — на странице карточки. | Done 🎉 Your tool is live: {link}. The badge code is on your listing page. |

### `/paysupport` (обязательно для ботов, которые принимают Stars)

**RU:** `По вопросам оплаты и возвратов напишите сюда одним сообщением — ответим в течение 24 часов. Если услуга не оказана, вернём Stars полностью.`

**EN:** `For payment questions or refunds, describe the issue in one message here — we reply within 24 hours. If the service wasn't delivered, we refund your Stars in full.`

---

## 2. Готовый код (aiogram 3)

Создайте в боте файл `payments.py` и подключите роутер **раньше** вашего общего обработчика `/start`:

```python
from payments import router as payments_router
dp.include_router(payments_router)   # до роутера с обычным /start
```

Код проверен на aiogram 3.22: прогнан весь путь заказа на тестовых обновлениях без реального Telegram.

`ADMIN_CHAT_ID` — ваш chat id. Если в боте уже есть такая переменная (например, из `docs/BOT_CLAIM.md`), используйте её.

```python
import html
import re

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                           LabeledPrice, Message, PreCheckoutQuery)

ADMIN_CHAT_ID = 123456789  # <- ваш chat id
router = Router()

PLANS = {
    "fast19": {"usd": 19, "uah": 790, "stars": 1000,
               "title_ru": "Ускоренная публикация", "title_en": "Fast-Track Review"},
    "top49": {"usd": 49, "uah": 1990, "stars": 2500,
              "title_ru": "Закрепление в ТОП-3", "title_en": "Top-3 Featured Spot"},
}

STEP1_RU = ("<b>Шаг 1 из 2.</b> Пришлите одним сообщением:\n"
            "1) ссылку на сервис или бота\n"
            "2) 1–2 предложения: что он делает и для кого\n"
            "3) цену (бесплатно / есть бесплатный тариф / платно)\n\n"
            "После этого я предложу способ оплаты.")
STEP1_EN = ("<b>Step 1 of 2.</b> Send me in one message:\n"
            "1) a link to your tool or bot\n"
            "2) 1–2 sentences: what it does and who it is for\n"
            "3) pricing (free / freemium / paid)\n\n"
            "Then I'll show you the payment options.")

T = {
    "ru": {
        "intro_fast19": ("⚡ <b>Ускоренная публикация — $19 (790 грн)</b>\n\nЧто входит:\n"
                         "• публикация в каталоге CreatorDirectory за 24 часа\n"
                         "• отметка «Проверено»\n"
                         "• приоритетная модерация и редактура описания на EN / RU / UA\n\n" + STEP1_RU),
        "intro_top49": ("🏆 <b>Закрепление в ТОП-3 — $49 (1990 грн)</b>\n\nЧто входит:\n"
                        "• закрепление вверху главной страницы и вашей категории\n"
                        "• 30 дней размещения\n"
                        "• золотая рамка и бейдж «Закреплено»\n\n" + STEP1_RU),
        "step2": ("Спасибо, заявка принята ✅\n\n"
                  "<b>Шаг 2 из 2. Оплата — ${usd}.</b> Выберите удобный способ:\n\n"
                  "💳 <b>Картой</b> — пришлём счёт Payoneer (Visa / Mastercard), нужен только email\n"
                  "🪙 <b>Криптой</b> — ${usd} в USDT или TON через @CryptoBot\n"
                  "⭐ <b>Telegram Stars</b> — {stars} ⭐ прямо здесь, в одно касание"),
        "btn_card": "💳 Картой", "btn_crypto": "🪙 Крипта (USDT / TON)", "btn_stars": "⭐ {stars} Stars",
        "ask_email": "Напишите email, на который отправить счёт Payoneer на ${usd}.",
        "bad_email": "Похоже, это не email. Попробуйте ещё раз, например: name@example.com",
        "email_ok": ("Готово! Счёт на ${usd} придёт на <b>{email}</b>, обычно в течение нескольких часов. "
                     "Публикация — в течение 24 часов после оплаты."),
        "crypto": ("Пришлю сюда ссылку на счёт @CryptoBot на ${usd} (USDT или TON), обычно в течение нескольких часов. "
                   "Оплатить можно из любого кошелька или с биржи."),
        "inv_desc": "{title} в каталоге CreatorDirectory. Публикация в течение 24 часов после оплаты.",
        "paid": "Оплата получена, спасибо! ⭐ Публикация — в течение 24 часов, ссылку на карточку пришлю сюда.",
        "expired": "Заявка устарела. Откройте тариф заново на сайте CreatorDirectory.",
        "support": ("По вопросам оплаты и возвратов напишите сюда одним сообщением — ответим в течение 24 часов. "
                    "Если услуга не оказана, вернём Stars полностью."),
    },
    "en": {
        "intro_fast19": ("⚡ <b>Fast-Track Review — $19</b>\n\nWhat you get:\n"
                         "• published on CreatorDirectory within 24 hours\n"
                         "• \"Verified\" check mark\n"
                         "• priority moderation and a polished EN / RU / UA description\n\n" + STEP1_EN),
        "intro_top49": ("🏆 <b>Top-3 Featured Spot — $49</b>\n\nWhat you get:\n"
                        "• pinned at the top of the home page and your category\n"
                        "• 30 days of placement\n"
                        "• gold frame and Featured badge\n\n" + STEP1_EN),
        "step2": ("Thanks, your request is in ✅\n\n"
                  "<b>Step 2 of 2. Payment — ${usd}.</b> Choose how you'd like to pay:\n\n"
                  "💳 <b>Card</b> — we'll send a Payoneer invoice (Visa / Mastercard), just your email needed\n"
                  "🪙 <b>Crypto</b> — ${usd} in USDT or TON via @CryptoBot\n"
                  "⭐ <b>Telegram Stars</b> — {stars} ⭐ right here, in one tap"),
        "btn_card": "💳 Card", "btn_crypto": "🪙 Crypto (USDT / TON)", "btn_stars": "⭐ {stars} Stars",
        "ask_email": "Please send the email address for your ${usd} Payoneer invoice.",
        "bad_email": "That doesn't look like an email. Please try again, e.g. name@example.com",
        "email_ok": ("Done! A ${usd} invoice will be sent to <b>{email}</b>, usually within a few hours. "
                     "Your listing goes live within 24 hours after payment."),
        "crypto": ("I'll send a @CryptoBot invoice for ${usd} (USDT or TON) to this chat, usually within a few hours. "
                   "You can pay from any wallet or exchange."),
        "inv_desc": "{title} on CreatorDirectory. Goes live within 24 hours after payment.",
        "paid": "Payment received, thank you! ⭐ Your listing goes live within 24 hours — I'll send the link here.",
        "expired": "This request has expired. Please open the plan again on CreatorDirectory.",
        "support": ("For payment questions or refunds, describe the issue in one message here — we reply within "
                    "24 hours. If the service wasn't delivered, we refund your Stars in full."),
    },
}

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Order(StatesGroup):
    tool = State()
    email = State()


def lang_of(user) -> str:
    code = (user.language_code or "").split("-")[0]
    return "ru" if code in ("ru", "uk") else "en"


def who(user) -> str:
    name = html.escape(user.full_name or str(user.id))
    tag = f" @{user.username}" if user.username else ""
    return f'<a href="tg://user?id={user.id}">{name}</a>{tag} (id <code>{user.id}</code>)'


async def notify(bot: Bot, text: str) -> None:
    await bot.send_message(ADMIN_CHAT_ID, text, parse_mode="HTML", disable_web_page_preview=True)


# ---------- Шаг 1: /start submit_fast19 | submit_top49 ----------
@router.message(CommandStart(deep_link=True, magic=F.args.in_({"submit_fast19", "submit_top49"})))
async def start_paid(message: Message, command: CommandObject, state: FSMContext):
    plan = command.args.removeprefix("submit_")
    lang = lang_of(message.from_user)
    await state.clear()
    await state.set_state(Order.tool)
    await state.update_data(plan=plan, lang=lang)
    await message.answer(T[lang][f"intro_{plan}"], parse_mode="HTML", disable_web_page_preview=True)


# ---------- Шаг 2: получили описание сервиса → кнопки оплаты ----------
@router.message(Order.tool, F.text, ~F.text.startswith("/"))
async def got_tool(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    plan, lang = data["plan"], data["lang"]
    p, t = PLANS[plan], T[lang]
    await state.update_data(tool=message.text[:1500])
    await state.set_state(None)  # состояние сбрасываем, данные заявки остаются

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t["btn_card"], callback_data=f"pay:card:{plan}"),
         InlineKeyboardButton(text=t["btn_crypto"], callback_data=f"pay:crypto:{plan}")],
        [InlineKeyboardButton(text=t["btn_stars"].format(stars=p["stars"]), callback_data=f"pay:stars:{plan}")],
    ])
    await message.answer(t["step2"].format(usd=p["usd"], stars=p["stars"]), parse_mode="HTML", reply_markup=kb)
    await notify(bot, f"🆕 Заявка <b>{p['title_ru']} ${p['usd']}</b> от {who(message.from_user)}\n\n"
                      f"{html.escape(message.text[:1500])}")


# ---------- Выбор способа оплаты ----------
@router.callback_query(F.data.startswith("pay:"))
async def choose_payment(call: CallbackQuery, state: FSMContext, bot: Bot):
    _, method, plan = call.data.split(":")
    if plan not in PLANS:
        return await call.answer()
    data = await state.get_data()
    lang = data.get("lang") or lang_of(call.from_user)
    p, t = PLANS[plan], T[lang]
    await call.answer()

    if method == "card":
        await state.update_data(plan=plan, lang=lang)
        await state.set_state(Order.email)
        await call.message.answer(t["ask_email"].format(usd=p["usd"]))

    elif method == "crypto":
        await call.message.answer(t["crypto"].format(usd=p["usd"]))
        await notify(bot, f"🪙 {who(call.from_user)} хочет оплатить <b>${p['usd']} в USDT/TON</b> ({p['title_ru']}).\n"
                          f"Создайте счёт в @CryptoBot и отправьте ссылку:\n"
                          f"<code>/send {call.from_user.id} Счёт на оплату: ССЫЛКА</code>")

    elif method == "stars":
        await call.message.answer_invoice(
            title=p[f"title_{lang}"],
            description=t["inv_desc"].format(title=p[f"title_{lang}"]),
            payload=f"cd:{plan}:{call.from_user.id}",
            currency="XTR",                       # Telegram Stars
            prices=[LabeledPrice(label=p[f"title_{lang}"], amount=p["stars"])],
            provider_token="",                    # для Stars — пустая строка
        )


# ---------- 💳 Получили email для счёта Payoneer ----------
@router.message(Order.email, F.text, ~F.text.startswith("/"))
async def got_email(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    lang = data.get("lang", "en")
    plan = data.get("plan")
    if plan not in PLANS:
        await state.clear()
        return await message.answer(T[lang]["expired"])
    email = message.text.strip()
    if not EMAIL_RE.match(email):
        return await message.answer(T[lang]["bad_email"])
    p = PLANS[plan]
    await state.set_state(None)
    await message.answer(T[lang]["email_ok"].format(usd=p["usd"], email=html.escape(email)), parse_mode="HTML")
    await notify(bot, f"💳 {who(message.from_user)} — счёт Payoneer на <b>${p['usd']}</b> ({p['title_ru']})\n"
                      f"Email: <code>{html.escape(email)}</code>\n"
                      f"Payoneer → Receive → Request a payment.")


# ---------- ⭐ Stars: подтверждение и успешная оплата ----------
@router.pre_checkout_query(F.invoice_payload.startswith("cd:"))
async def pre_checkout(query: PreCheckoutQuery):
    plan = query.invoice_payload.split(":")[1]
    ok = plan in PLANS and query.total_amount == PLANS[plan]["stars"] and query.currency == "XTR"
    await query.answer(ok=ok, error_message=None if ok else "Plan not found, please start again.")


@router.message(F.successful_payment.invoice_payload.startswith("cd:"))
async def paid_stars(message: Message, state: FSMContext, bot: Bot):
    sp = message.successful_payment
    plan = sp.invoice_payload.split(":")[1]
    p = PLANS.get(plan, {"title_ru": plan, "stars": sp.total_amount})
    lang = lang_of(message.from_user)
    tool = (await state.get_data()).get("tool", "—")
    await message.answer(T[lang]["paid"])
    await notify(bot, f"⭐ <b>Оплачено {sp.total_amount} Stars</b> — {p['title_ru']}\n"
                      f"От: {who(message.from_user)}\n"
                      f"Заявка: {html.escape(tool)}\n\n"
                      f"Для возврата: <code>/refund {message.from_user.id} {sp.telegram_payment_charge_id}</code>")


# ---------- /paysupport (обязательно для Stars) ----------
@router.message(Command("paysupport"))
async def paysupport(message: Message):
    await message.answer(T[lang_of(message.from_user)]["support"])


# ---------- Команды админа ----------
@router.message(Command("send"), F.chat.id == ADMIN_CHAT_ID)
async def admin_send(message: Message, command: CommandObject, bot: Bot):
    """/send <user_id> <текст> — отправить пользователю сообщение от имени бота."""
    try:
        user_id, text = (command.args or "").split(maxsplit=1)
        await bot.send_message(int(user_id), text, disable_web_page_preview=False)
        await message.answer("✅ Отправлено")
    except Exception as e:
        await message.answer(f"Формат: /send USER_ID текст\nОшибка: {e}")


@router.message(Command("refund"), F.chat.id == ADMIN_CHAT_ID)
async def admin_refund(message: Message, command: CommandObject, bot: Bot):
    """/refund <user_id> <telegram_payment_charge_id> — вернуть Stars."""
    try:
        user_id, charge_id = (command.args or "").split()
        await bot.refund_star_payment(user_id=int(user_id), telegram_payment_charge_id=charge_id)
        await message.answer("✅ Stars возвращены")
    except Exception as e:
        await message.answer(f"Формат: /refund USER_ID CHARGE_ID\nОшибка: {e}")
```

### Как пользоваться

1. **Новая заявка.** Вам приходит «🆕 Заявка …» со ссылкой на сервис и описанием.
2. **⭐ Stars.** Вам приходит «⭐ Оплачено …». Публикуете карточку и отправляете ссылку:
   `/send 123456789 Готово 🎉 Ваш сервис в каталоге: https://creator-directory-chi.vercel.app/tools/<id>/`
3. **💳 Карта.** В Payoneer откройте *Receive → Request a payment*, укажите email из уведомления и сумму $19 или $49. Когда деньги придут, публикуете карточку и отправляете ссылку через `/send`.
4. **🪙 Крипта.** В @CryptoBot: *Crypto Pay → Счета → Создать счёт*, валюта USDT или TON (как попросит покупатель), сумма на $19 или $49. Ссылку на счёт отправляете командой `/send <id> …`. Оплату видно в @CryptoBot.
5. **Возврат Stars.** Скопируйте строку `/refund …` из уведомления об оплате и отправьте её боту.

Что поменять в `tools.json` после оплаты (подробно — в [`ADD_TOOL.md`](ADD_TOOL.md)):

- **Fast-Track:** добавьте карточку с `"featured": false` и бейджем `"badge_en": "Verified"`, `"badge_ru": "Проверено"`, `"badge_uk": "Перевірено"`.
- **ТОП-3:** поставьте `"featured": true` (золотая рамка и место вверху категории). Через 30 дней верните `false`. `pinned` не ставьте: он показывает карточку во всех категориях и нужен только вашим проектам.

### Проверка перед запуском

- Отправьте боту `/start submit_fast19` и пройдите оба шага.
- Оплатите Stars сами себе (1000 ⭐ спишутся по-настоящему), затем верните их командой `/refund` из уведомления.
- Проверьте `/paysupport`.
