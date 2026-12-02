# -*- coding: utf-8 -*-
"""POST /api/crypto_webhook — optional Crypto Pay webhook (invoice_paid), a safety net for the polling.

If the buyer closes the site before the payment is confirmed, the status poll never sees "paid";
the webhook still delivers the admin message. With KV the message is sent exactly once,
whichever comes first (poll or webhook).

Turn it on in @CryptoBot → Crypto Pay → My apps → <app> → Webhooks:
    https://creator-directory-chi.vercel.app/api/crypto_webhook
Requests are verified with the crypto-pay-api-signature header.
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _cryptopay import is_ours, notify_paid_once, read_body, send_json, valid_signature  # noqa: E402


def process(raw: bytes, signature: str):
    if not valid_signature(raw, signature):
        return 401, {"ok": False, "error": "bad_signature"}
    try:
        update = json.loads(raw.decode("utf-8"))
    except Exception:
        return 400, {"ok": False, "error": "bad_json"}
    if update.get("update_type") != "invoice_paid":
        return 200, {"ok": True, "ignored": update.get("update_type")}
    inv = update.get("payload") or {}
    if not is_ours(inv):  # invoices of other projects on the same app
        return 200, {"ok": True, "ignored": "other_source"}
    return 200, {"ok": True, "notified": notify_paid_once(inv)}


class handler(BaseHTTPRequestHandler):  # noqa: N801 - required name for Vercel
    def do_GET(self):
        send_json(self, 200, {"ok": True, "service": "crypto_webhook"})

    def do_POST(self):
        raw = read_body(self, limit=65536)
        try:
            status, out = process(raw, self.headers.get("crypto-pay-api-signature") or "")
        except Exception as e:
            status, out = 200, {"ok": False, "error": e.__class__.__name__}
        send_json(self, status, out)
