# -*- coding: utf-8 -*-
"""/api/crypto-submit (rewritten to this file in vercel.json)

GET  → {"ok": true, "enabled": <CRYPTO_TOKEN is set>, "plans": {...}}   (the site shows the crypto button only if enabled)
POST {"plan": "fast19|top49", "name", "url", "desc", "cat", "email", "lang": "en|ru|uk", "ui": "en|ru|uk"}
     → 200 {"ok": true, "invoice_id": 123, "pay_url": "https://t.me/CryptoBot?start=IV…", "amount": "19.00", "asset": "USDT"}
     → 400 {"ok": false, "error": "invalid", "fields": {"url": "bad_url", ...}}
     → 200 {"ok": false, "error": "disabled"}           CRYPTO_TOKEN is empty → use the Telegram bot
     → 502 {"ok": false, "error": "payment_error"}      Crypto Pay did not create the invoice

The submission is stored in KV (key cd:sub:<id>, payload "cd:<id>") or, without KV,
packed into the invoice payload as JSON of at most 500 characters.
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _cryptopay import (  # noqa: E402
    INVOICE_TTL, PLANS, SITE_URL, SUB_TTL, CryptoPayError, call, enabled, kv, kv_enabled, new_id, pack,
    read_body, send_json, validate,
)


def create(data: dict):
    if data.get("website"):  # honeypot field, invisible for people
        return 400, {"ok": False, "error": "invalid", "fields": {}}
    if not enabled():
        return 200, {"ok": False, "error": "disabled"}
    sub, errors = validate(data)
    if errors:
        return 400, {"ok": False, "error": "invalid", "fields": errors}

    sub_id = new_id()
    payload = None
    if kv_enabled():
        try:
            kv("SET", "cd:sub:" + sub_id, json.dumps(sub, ensure_ascii=False), "EX", SUB_TTL)
            payload = "cd:" + sub_id
        except Exception:
            payload = None
    if payload is None:
        payload = pack(sub, sub_id)

    plan = PLANS[sub["plan"]]
    ui = data.get("ui") if data.get("ui") in ("ru", "uk") else ""
    params = {
        "currency_type": "crypto",
        "asset": "USDT",
        "amount": plan["amount"],
        "description": f"CreatorDirectory: {plan['title']} - {sub['name']}"[:100],
        "payload": payload,
        "expires_in": INVOICE_TTL,
        "allow_comments": False,
        "allow_anonymous": False,
        "paid_btn_name": "callback",
        "paid_btn_url": f"{SITE_URL}/{ui + '/' if ui else ''}?crypto=check#submit",
    }
    try:
        inv = call("createInvoice", params)
    except CryptoPayError as e:
        return 502, {"ok": False, "error": "payment_error", "detail": str(e)}
    pay_url = inv.get("bot_invoice_url") or inv.get("pay_url")
    if not pay_url or not inv.get("invoice_id"):
        return 502, {"ok": False, "error": "payment_error", "detail": "no_invoice"}
    return 200, {"ok": True, "invoice_id": inv["invoice_id"], "pay_url": pay_url,
                 "web_url": inv.get("web_app_invoice_url") or "", "amount": plan["amount"], "asset": "USDT",
                 "expires_in": INVOICE_TTL}


class handler(BaseHTTPRequestHandler):  # noqa: N801 - required name for Vercel
    def do_GET(self):
        send_json(self, 200, {"ok": True, "enabled": enabled(), "plans": {k: v["amount"] for k, v in PLANS.items()},
                              "asset": "USDT"})

    def do_POST(self):
        try:
            data = json.loads(read_body(self).decode("utf-8") or "{}")
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        try:
            status, out = create(data)
        except Exception as e:  # never a bare 500 page
            status, out = 502, {"ok": False, "error": "server_error", "detail": e.__class__.__name__}
        send_json(self, status, out)
