# -*- coding: utf-8 -*-
"""Shared helpers for the Crypto Pay (@CryptoBot) endpoints. Standard library only.

Files starting with "_" are not exposed by Vercel as endpoints.

Environment (Vercel → Project → Settings → Environment Variables):
  CRYPTO_PAY_TOKEN     Crypto Pay app token from @CryptoBot → Crypto Pay → My apps.
                       Also accepted: CRYPTOPAY_TOKEN, CRYPTO_PAY_API_TOKEN, CRYPTOBOT_TOKEN,
                       CRYPTO_BOT_TOKEN, CRYPTOBOT_API_TOKEN.
  CRYPTO_PAY_NET       optional: "testnet" to use testnet-pay.crypt.bot (test coins).
  TELEGRAM_BOT_TOKEN   optional: bot that sends you a message about each paid invoice.
  TELEGRAM_CHAT_ID     optional: your chat id for those messages.
  SITE_URL             optional: defaults to https://creator-directory-chi.vercel.app
"""

import hashlib
import hmac
import json
import os
import urllib.error
import urllib.parse
import urllib.request

TOKEN_NAMES = (
    "CRYPTO_PAY_TOKEN", "CRYPTOPAY_TOKEN", "CRYPTO_PAY_API_TOKEN",
    "CRYPTOBOT_TOKEN", "CRYPTO_BOT_TOKEN", "CRYPTOBOT_API_TOKEN",
)
SITE_URL = (os.environ.get("SITE_URL") or "https://creator-directory-chi.vercel.app").rstrip("/")
BOT_URL = "https://t.me/remtex_shorts_ai_bot"
ACCEPTED_ASSETS = "USDT,TON"

# plan id -> price in USD and texts per language
PLANS = {
    "fast19": {
        "usd": 19,
        "title": {"en": "Fast-Track Review", "ru": "Ускоренная публикация", "uk": "Прискорена публікація"},
    },
    "top49": {
        "usd": 49,
        "title": {"en": "Top-3 Featured Spot", "ru": "Закрепление в ТОП-3", "uk": "Закріплення в ТОП-3"},
    },
}

THANKS = {
    "en": "Thank you! Payment received. Your tool will be published on CreatorDirectory within 24 hours. "
          "Questions: " + BOT_URL,
    "ru": "Спасибо! Оплата получена. Ваш сервис появится в CreatorDirectory в течение 24 часов. "
          "Вопросы: " + BOT_URL,
    "uk": "Дякуємо! Оплату отримано. Ваш сервіс з'явиться в CreatorDirectory протягом 24 годин. "
          "Питання: " + BOT_URL,
}


def token() -> str:
    for name in TOKEN_NAMES:
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    return ""


def api_base() -> str:
    net = (os.environ.get("CRYPTO_PAY_NET") or "").strip().lower()
    return "https://testnet-pay.crypt.bot/api/" if net == "testnet" else "https://pay.crypt.bot/api/"


class CryptoPayError(Exception):
    pass


def call(method: str, params: dict, timeout: int = 12) -> dict:
    """POST https://pay.crypt.bot/api/<method>; returns `result` or raises CryptoPayError."""
    tok = token()
    if not tok:
        raise CryptoPayError("not_configured")
    req = urllib.request.Request(
        api_base() + method,
        data=json.dumps(params).encode("utf-8"),
        headers={"Crypto-Pay-API-Token": tok, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read().decode("utf-8"))
        except Exception:
            raise CryptoPayError(f"http_{e.code}")
    except Exception as e:  # network, timeout, bad JSON
        raise CryptoPayError(f"network: {e.__class__.__name__}")
    if not data.get("ok"):
        err = data.get("error") or {}
        raise CryptoPayError(str(err.get("name") or err.get("code") or "api_error"))
    return data["result"]


def valid_signature(raw_body: bytes, signature: str) -> bool:
    """Webhook check: hex(HMAC-SHA256(body, key=SHA256(token))) == crypto-pay-api-signature."""
    tok = token()
    if not tok or not signature:
        return False
    secret = hashlib.sha256(tok.encode("utf-8")).digest()
    expected = hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def notify_admin(text: str) -> bool:
    """Send an HTML message to TELEGRAM_CHAT_ID; silently skipped when not configured."""
    bot = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if not bot or not chat:
        return False
    body = urllib.parse.urlencode({
        "chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true",
    }).encode("utf-8")
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{bot}/sendMessage", data=body, timeout=8):
            return True
    except Exception:
        return False


def send_json(handler, status: int, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def read_body(handler, limit: int = 16384) -> bytes:
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0 or length > limit:
        return b""
    return handler.rfile.read(length)
