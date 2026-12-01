# -*- coding: utf-8 -*-
"""POST /api/crypto_webhook — Crypto Pay webhook (invoice_paid).

Set it once in @CryptoBot → Crypto Pay → My apps → <your app> → Webhooks:
    https://creator-directory-chi.vercel.app/api/crypto_webhook

Every request is verified with the crypto-pay-api-signature header (HMAC-SHA256 with the
SHA-256 of your app token). For a paid invoice from the catalog you get a Telegram message
(TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID) with the plan, the tool link and the contact.
"""

import html
import json
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _cryptopay import PLANS, notify_admin, read_body, send_json, valid_signature  # noqa: E402


def message_for(inv: dict) -> str:
    try:
        meta = json.loads(inv.get("payload") or "{}")
    except Exception:
        meta = {}
    plan = PLANS.get(meta.get("plan"), {})
    title = (plan.get("title") or {}).get("ru") or meta.get("plan") or "?"
    e = lambda v: html.escape(str(v), quote=False)  # noqa: E731
    lines = [
        f"🪙 <b>CreatorDirectory: оплачено {e(inv.get('amount'))} {e(inv.get('fiat') or inv.get('asset') or '')}</b>",
        f"Тариф: <b>{e(title)}</b>",
        f"Оплачено: {e(inv.get('paid_amount'))} {e(inv.get('paid_asset') or '')}",
        f"Сервис: {e(meta.get('url') or '—')}",
        f"Контакт: {e(meta.get('contact') or '—')}",
    ]
    if inv.get("comment"):
        lines.append(f"Комментарий: {e(inv['comment'])}")
    lines.append(f"Счёт #{e(inv.get('invoice_id'))}")
    return "\n".join(lines)


def process(raw: bytes, signature: str) -> tuple[int, dict]:
    if not valid_signature(raw, signature):
        return 401, {"ok": False, "error": "bad_signature"}
    try:
        update = json.loads(raw.decode("utf-8"))
    except Exception:
        return 400, {"ok": False, "error": "bad_json"}
    if update.get("update_type") != "invoice_paid":
        return 200, {"ok": True, "ignored": update.get("update_type")}
    inv = update.get("payload") or {}
    try:
        src = json.loads(inv.get("payload") or "{}").get("src")
    except Exception:
        src = None
    if src != "creatordirectory":  # invoices of your other projects on the same app
        return 200, {"ok": True, "ignored": "other_source"}
    sent = notify_admin(message_for(inv))
    return 200, {"ok": True, "notified": sent}


class handler(BaseHTTPRequestHandler):  # noqa: N801 - required name for Vercel
    def do_GET(self):
        send_json(self, 200, {"ok": True, "service": "crypto_webhook"})

    def do_POST(self):
        raw = read_body(self, limit=65536)
        try:
            status, out = process(raw, self.headers.get("crypto-pay-api-signature") or "")
        except Exception as e:
            status, out = 200, {"ok": False, "error": e.__class__.__name__}  # 200: don't make CryptoBot retry forever
        send_json(self, status, out)
