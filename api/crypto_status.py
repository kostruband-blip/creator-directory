# -*- coding: utf-8 -*-
"""/api/crypto-status?invoice_id=123 (rewritten to this file in vercel.json)

→ {"ok": true, "status": "active" | "paid" | "expired"}
The site polls it every 5 seconds. The first time an invoice of the catalog is seen as paid,
the admin gets one Telegram message with the whole submission (see _cryptopay.notify_paid_once).
Only the status is returned, never the submission data.
"""

import os
import sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _cryptopay import CryptoPayError, enabled, get_invoice, is_ours, notify_paid_once, send_json  # noqa: E402


def status_for(query: str):
    raw = (parse_qs(query).get("invoice_id") or [""])[0].strip()
    if not raw.isdigit() or len(raw) > 15:
        return 400, {"ok": False, "error": "bad_invoice_id"}
    if not enabled():
        return 200, {"ok": False, "error": "disabled"}
    try:
        inv = get_invoice(int(raw))
    except CryptoPayError as e:
        return 502, {"ok": False, "error": "payment_error", "detail": str(e)}
    if not inv or not is_ours(inv):
        return 404, {"ok": False, "error": "not_found"}
    status = inv.get("status") or "active"
    if status == "paid":
        notify_paid_once(inv)
    return 200, {"ok": True, "status": status}


class handler(BaseHTTPRequestHandler):  # noqa: N801 - required name for Vercel
    def do_GET(self):
        try:
            code, out = status_for(urlparse(self.path).query)
        except Exception as e:
            code, out = 502, {"ok": False, "error": "server_error", "detail": e.__class__.__name__}
        send_json(self, code, out)
