# -*- coding: utf-8 -*-
"""POST /api/crypto_invoice — create a @CryptoBot invoice for a listing plan.

Request JSON:  {"plan": "fast19" | "top49", "url": "https://your-tool.com", "contact": "@you or email", "lang": "en|ru|uk"}
Response JSON: {"ok": true, "pay_url": "https://t.me/CryptoBot?start=IV...", "invoice_id": 123}
               {"ok": false, "error": "bad_url" | "bad_plan" | "not_configured" | "payment_error"}

The price is fixed on the server (USD, paid in USDT or TON). The tool link and contact are stored
in the invoice payload, so the paid webhook (api/crypto_webhook.py) knows which listing was paid.
"""

import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _cryptopay import (  # noqa: E402
    ACCEPTED_ASSETS, PLANS, SITE_URL, THANKS, CryptoPayError, call, read_body, send_json, token,
)

CONTACT_RE = re.compile(r"^[\w@.+\-:/ ]{0,80}$", re.UNICODE)


def clean_url(raw: str) -> str:
    url = (raw or "").strip()
    if url and not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    p = urlparse(url)
    if len(url) > 300 or p.scheme not in ("http", "https") or "." not in (p.hostname or ""):
        return ""
    return url


def create(data: dict) -> tuple[int, dict]:
    plan_id = str(data.get("plan") or "")
    lang = data.get("lang") if data.get("lang") in ("en", "ru", "uk") else "en"
    plan = PLANS.get(plan_id)
    if not plan:
        return 400, {"ok": False, "error": "bad_plan"}
    url = clean_url(str(data.get("url") or ""))
    if not url:
        return 400, {"ok": False, "error": "bad_url"}
    contact = str(data.get("contact") or "").strip()[:80]
    if not CONTACT_RE.match(contact):
        contact = ""
    if not token():
        return 503, {"ok": False, "error": "not_configured"}

    title = plan["title"][lang]
    payload = json.dumps({"src": "creatordirectory", "plan": plan_id, "url": url, "contact": contact, "lang": lang},
                         ensure_ascii=False, separators=(",", ":"))
    try:
        inv = call("createInvoice", {
            "currency_type": "fiat",
            "fiat": "USD",
            "amount": str(plan["usd"]),
            "accepted_assets": ACCEPTED_ASSETS,
            "description": f"CreatorDirectory — {title}: {url}"[:1024],
            "hidden_message": THANKS[lang],
            "paid_btn_name": "callback",
            "paid_btn_url": f"{SITE_URL}/{'' if lang == 'en' else lang + '/'}?paid=crypto#submit",
            "payload": payload,
            "allow_comments": True,
            "allow_anonymous": False,
            "expires_in": 3600,
        })
    except CryptoPayError as e:
        code = 503 if str(e) == "not_configured" else 502
        return code, {"ok": False, "error": "not_configured" if code == 503 else "payment_error", "detail": str(e)}
    pay_url = inv.get("bot_invoice_url") or inv.get("pay_url") or inv.get("mini_app_invoice_url")
    if not pay_url:
        return 502, {"ok": False, "error": "payment_error", "detail": "no_url"}
    return 200, {"ok": True, "pay_url": pay_url, "invoice_id": inv.get("invoice_id")}


class handler(BaseHTTPRequestHandler):  # noqa: N801 - required name for Vercel
    def do_GET(self):
        send_json(self, 200, {"ok": True, "service": "crypto_invoice", "configured": bool(token()),
                              "plans": {k: v["usd"] for k, v in PLANS.items()}})

    def do_POST(self):
        try:
            data = json.loads(read_body(self).decode("utf-8") or "{}")
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        try:
            status, out = create(data)
        except Exception as e:  # never leak a stack trace
            status, out = 500, {"ok": False, "error": "server_error", "detail": e.__class__.__name__}
        send_json(self, status, out)
