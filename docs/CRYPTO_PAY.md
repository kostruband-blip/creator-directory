# Прямая оплата криптой через @CryptoBot (Crypto Pay API)

На сайте под тарифами «Ускоренная публикация» ($19) и «Закрепление в ТОП-3» ($49) есть кнопка
**«Оплатить криптой (USDT / TON)»**. Как это работает:

1. Автор вводит ссылку на сервис (и, по желанию, свой Telegram или email) и нажимает «Перейти к оплате».
2. Сайт вызывает `POST /api/crypto_invoice`. Функция Vercel создаёт счёт в Crypto Pay:
   цена берётся из кода (19 или 49 USD), оплата принимается в **USDT или TON**, счёт живёт 1 час.
3. Автора перебрасывает в @CryptoBot, он оплачивает. После оплаты кнопка в боте ведёт обратно
   на сайт (`/?paid=crypto#submit`), где появляется «Спасибо! Оплата получена…».
4. Crypto Pay шлёт вебхук на `/api/crypto_webhook`. Функция проверяет подпись и присылает вам в Telegram:
   тариф, сумму, ссылку на сервис, контакт и номер счёта.

## Переменные окружения (Vercel → creator-directory → Settings → Environment Variables)

| Переменная | Обязательна | Что это |
|---|---|---|
| `CRYPTO_PAY_TOKEN` | да | Токен приложения: @CryptoBot → Crypto Pay → Мои приложения → API-токен. Также подходят имена `CRYPTOPAY_TOKEN`, `CRYPTO_PAY_API_TOKEN`, `CRYPTOBOT_TOKEN`, `CRYPTO_BOT_TOKEN`, `CRYPTOBOT_API_TOKEN` |
| `TELEGRAM_BOT_TOKEN` | для уведомлений | Токен любого вашего бота (например, KoShorts) |
| `TELEGRAM_CHAT_ID` | для уведомлений | Ваш chat id (узнать: написать @userinfobot). Сначала нажмите /start в этом боте |
| `CRYPTO_PAY_NET` | нет | `testnet`: тестовая сеть (токен из @CryptoTestnetBot) |

После добавления или изменения переменных нужен **Redeploy** (Deployments → … → Redeploy).

## Проверка

- `https://creator-directory-chi.vercel.app/api/crypto_invoice` в браузере вернёт
  `{"ok": true, "configured": true, ...}`. Если `configured: false`, токен не виден функции:
  проверьте имя переменной, среду (Production) и сделайте Redeploy. Сам токен функция никогда не показывает.
- Вебхук: @CryptoBot → Crypto Pay → Мои приложения → ваше приложение → **Webhooks** → включить и указать
  `https://creator-directory-chi.vercel.app/api/crypto_webhook`.

## Как сопоставить оплату с заявкой

Ссылка на сервис и контакт лежат в `payload` счёта, поэтому они приходят в уведомлении.
Их же видно в @CryptoBot → Crypto Pay → Мои приложения → Счета. Если сайт не смог создать счёт
(нет токена или CryptoBot недоступен), автор видит предложение оставить заявку в Telegram-боте.

Счета других ваших проектов на том же приложении вебхук игнорирует: обрабатываются только счета с `src: creatordirectory`.
