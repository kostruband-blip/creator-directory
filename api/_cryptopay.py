# -*- coding: utf-8 -*-
"""Shared helpers for the direct crypto payment of listing plans (Crypto Pay API by @CryptoBot).

Standard library only. Files starting with "_" are not exposed by Vercel as endpoints.

Environment (Vercel → creator-directory → Settings → Environment Variables), values never in the repo:
  CRYPTO_TOKEN         Crypto Pay app token (@CryptoBot → Crypto Pay → My apps → API token).
                       Empty → crypto is switched off on the site, the form offers the Telegram bot.
  TELEGRAM_BOT_TOKEN   bot that sends you a message about every paid listing.
  ADMIN_ID             your Telegram user id (the chat that receives those messages).
  KV_REST_API_URL      optional Vercel KV / Upstash Redis REST URL   (or UPSTASH_REDIS_REST_URL)
  KV_REST_API_TOKEN    optional Vercel KV / Upstash Redis REST token (or UPSTASH_REDIS_REST_TOKEN)
                       Without KV the submission is packed into the invoice payload (JSON ≤ 500 chars).
  CRYPTO_PAY_NET       optional "testnet" → testnet-pay.crypt.bot (token from @CryptoTestnetBot).
"""

import hashlib
import hmac
import html
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

SITE_URL = "https://creator-directory-chi.vercel.app"
BOT_URL = "https://t.me/remtex_shorts_ai_bot"

PLANS = {
    "fast19": {"amount": "19.00", "title": "Fast-Track Review"},
    "top49": {"amount": "49.00", "title": "Top-3 Featured Spot"},
}
PLAN_RU = {"fast19": "Ускоренная публикация ($19)", "top49": "Закрепление в ТОП-3 ($49)"}
CATEGORIES = ("shorts", "captions", "dubbing", "thumbnails", "analytics", "telegram",
              "ideas", "script", "visuals", "editing", "publish", "money")
LANGS = ("en", "ru", "uk")
PAYLOAD_MAX = 500           # packed submission when KV is not available
SUB_TTL = 60 * 60 * 24 * 45  # keep submissions in KV for 45 days
INVOICE_TTL = 3600


def _env(*names: str) -> str:
    for n in names:
        v = (os.environ.get(n) or "").strip()
        if v:
            return v
    return ""


# ---------------------------------------------------------------- Crypto Pay
def token() -> str:
    return _env("CRYPTO_TOKEN")


def enabled() -> bool:
    return bool(token())


def api_base() -> str:
    return ("https://testnet-pay.crypt.bot/api/" if _env("CRYPTO_PAY_NET").lower() == "testnet"
            else "https://pay.crypt.bot/api/")


class CryptoPayError(Exception):
    pass


def call(method: str, params: dict, timeout: int = 12):
    """POST <base>/<method>. Auth ONLY via the Crypto-Pay-API-Token header (query ?token= gives 401)."""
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
    except Exception as e:
        raise CryptoPayError(f"network:{e.__class__.__name__}")
    if not isinstance(data, dict) or not data.get("ok"):
        err = (data or {}).get("error") if isinstance(data, dict) else None
        if isinstance(err, dict):
            raise CryptoPayError(str(err.get("name") or err.get("code") or "api_error"))
        raise CryptoPayError(str(err or "api_error"))
    return data.get("result")


def get_invoice(invoice_id: int):
    res = call("getInvoices", {"invoice_ids": str(int(invoice_id))})
    items = res.get("items") if isinstance(res, dict) else res
    return items[0] if items else None


def valid_signature(raw_body: bytes, signature: str) -> bool:
    """Webhook check: hex(HMAC-SHA256(body, key=SHA256(token))) == crypto-pay-api-signature."""
    tok = token()
    if not tok or not signature:
        return False
    secret = hashlib.sha256(tok.encode("utf-8")).digest()
    expected = hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


# ---------------------------------------------------------------- KV (Upstash REST)
def kv_enabled() -> bool:
    return bool(_env("KV_REST_API_URL", "UPSTASH_REDIS_REST_URL") and _env("KV_REST_API_TOKEN", "UPSTASH_REDIS_REST_TOKEN"))


def kv(*command):
    """Run one Redis command via the REST API. Returns `result` or raises."""
    url = _env("KV_REST_API_URL", "UPSTASH_REDIS_REST_URL").rstrip("/")
    tok = _env("KV_REST_API_TOKEN", "UPSTASH_REDIS_REST_TOKEN")
    if not url or not tok:
        raise RuntimeError("kv_not_configured")
    req = urllib.request.Request(
        url, data=json.dumps([str(c) for c in command]).encode("utf-8"),
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=6) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError(str(data["error"]))
    return data.get("result") if isinstance(data, dict) else None


# ---------------------------------------------------------------- submissions
URL_RE = re.compile(r"^https?://[^\s/]+\.[^\s/]{2,}", re.I)
EMAIL_RE = re.compile(r"^[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,}$")


def clean_text(v, limit: int) -> str:
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(v or "")).strip()
    return re.sub(r"[ \t]+", " ", s)[:limit]


def validate(data: dict):
    """Returns (submission, None) or (None, {field: error_code})."""
    sub = {
        "plan": clean_text(data.get("plan"), 10),
        "name": clean_text(data.get("name"), 80),
        "url": clean_text(data.get("url"), 300),
        "desc": clean_text(data.get("desc"), 460),
        "cat": clean_text(data.get("cat"), 20),
        "email": clean_text(data.get("email"), 120),
        "lang": clean_text(data.get("lang"), 2),
    }
    if sub["url"] and not re.match(r"^https?://", sub["url"], re.I):
        sub["url"] = "https://" + sub["url"]
    errors = {}
    if sub["plan"] not in PLANS:
        errors["plan"] = "bad_plan"
    if len(sub["name"]) < 2:
        errors["name"] = "required"
    if not URL_RE.match(sub["url"]):
        errors["url"] = "bad_url"
    if len(sub["desc"]) < 20:
        errors["desc"] = "too_short"
    if sub["cat"] not in CATEGORIES:
        errors["cat"] = "bad_category"
    if not EMAIL_RE.match(sub["email"]):
        errors["email"] = "bad_email"
    if sub["lang"] not in LANGS:
        errors["lang"] = "bad_lang"
    return (None, errors) if errors else (sub, None)


def new_id() -> str:
    return time.strftime("%y%m%d", time.gmtime()) + "-" + secrets.token_hex(4)


def pack(sub: dict, sub_id: str) -> str:
    """Compact JSON for the invoice payload, ≤ PAYLOAD_MAX chars (description is shortened first)."""
    obj = {"src": "cd", "id": sub_id, "p": sub["plan"], "n": sub["name"], "u": sub["url"], "c": sub["cat"],
           "e": sub["email"], "l": sub["lang"], "d": sub["desc"]}
    dump = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":"))  # noqa: E731
    s = dump(obj)
    while len(s) > PAYLOAD_MAX and obj["d"]:
        over = len(s) - PAYLOAD_MAX
        obj["d"] = obj["d"][: max(0, len(obj["d"]) - over - 1)].rstrip() + "…"
        if len(obj["d"]) <= 1:
            obj["d"] = ""
        obj["cut"] = 1
        s = dump(obj)
    return s


def unpack(payload: str):
    """Invoice payload → (sub_id, submission or None, truncated flag)."""
    payload = payload or ""
    if payload.startswith("cd:"):  # stored in KV
        sub_id = payload[3:]
        try:
            raw = kv("GET", "cd:sub:" + sub_id)
            return sub_id, (json.loads(raw) if raw else None), False
        except Exception:
            return sub_id, None, False
    try:
        o = json.loads(payload)
    except Exception:
        return None, None, False
    if not isinstance(o, dict) or o.get("src") != "cd":
        return None, None, False
    sub = {"plan": o.get("p"), "name": o.get("n"), "url": o.get("u"), "cat": o.get("c"),
           "email": o.get("e"), "lang": o.get("l"), "desc": o.get("d")}
    return o.get("id"), sub, bool(o.get("cut"))


def is_ours(inv: dict) -> bool:
    p = (inv or {}).get("payload") or ""
    return p.startswith("cd:") or p.startswith('{"src":"cd"')


# ---------------------------------------------------------------- admin notification
_NOTIFIED_LOCAL = set()  # fallback dedupe inside one warm instance when KV is off


def admin_message(inv: dict) -> str:
    sub_id, sub, cut = unpack(inv.get("payload"))
    e = lambda v: html.escape(str(v if v not in (None, "") else "—"), quote=False)  # noqa: E731
    sub = sub or {}
    lines = [
        "🪙 <b>CreatorDirectory: новая оплаченная заявка</b>",
        f"Тариф: <b>{e(PLAN_RU.get(sub.get('plan'), sub.get('plan')))}</b>",
        f"Сумма: <b>{e(inv.get('amount'))} {e(inv.get('asset'))}</b>"
        + (f" (оплачено {e(inv.get('paid_amount'))} {e(inv.get('paid_asset'))})" if inv.get("paid_asset") else ""),
        f"Invoice ID: <code>{e(inv.get('invoice_id'))}</code>",
        f"Заявка: <code>{e(sub_id)}</code>",
        "",
        f"Название: <b>{e(sub.get('name'))}</b>",
        f"URL: {e(sub.get('url'))}",
        f"Категория: {e(sub.get('cat'))}",
        f"Email: {e(sub.get('email'))}",
        f"Язык описания: {e(sub.get('lang'))}",
        f"Описание{' (сокращено, KV не подключён)' if cut else ''}:",
        e(sub.get("desc")),
    ]
    if not sub:
        lines.append("⚠️ Данные заявки не найдены (KV недоступен). Payload: " + e(inv.get("payload")))
    return "\n".join(lines)


def send_admin(text: str) -> bool:
    bot, chat = _env("TELEGRAM_BOT_TOKEN"), _env("ADMIN_ID")
    if not bot or not chat:
        return False
    body = urllib.parse.urlencode({"chat_id": chat, "text": text, "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"}).encode("utf-8")
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{bot}/sendMessage", data=body, timeout=8) as r:
            return json.loads(r.read().decode("utf-8")).get("ok", False)
    except Exception:
        return False


def _paid_recently(inv: dict, max_age: int = 2 * 3600) -> bool:
    """Without KV there is no global dedupe, so only fresh payments trigger a message."""
    from datetime import datetime
    raw = str(inv.get("paid_at") or "")
    try:
        ts = datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return True  # unknown format: do not lose the notification
    return time.time() - ts <= max_age


def notify_paid_once(inv: dict) -> bool:
    """Send the admin message for a paid invoice once. Exactly once with KV (SET NX);
    without KV: once per warm instance and only within 2 hours after payment."""
    inv_id = str(inv.get("invoice_id"))
    if inv_id in _NOTIFIED_LOCAL:
        return False
    use_kv = kv_enabled()
    if use_kv:
        try:
            if kv("SET", "cd:notified:" + inv_id, str(int(time.time())), "NX", "EX", SUB_TTL) != "OK":
                _NOTIFIED_LOCAL.add(inv_id)
                return False  # already sent by another request
        except Exception:
            use_kv = False
    if not use_kv and not _paid_recently(inv):
        return False
    _NOTIFIED_LOCAL.add(inv_id)
    sent = send_admin(admin_message(inv))
    if not sent:  # allow the next poll / webhook retry
        _NOTIFIED_LOCAL.discard(inv_id)
        if use_kv:
            try:
                kv("DEL", "cd:notified:" + inv_id)
            except Exception:
                pass
    return sent


# ---------------------------------------------------------------- HTTP helpers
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
