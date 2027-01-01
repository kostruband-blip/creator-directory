#!/usr/bin/env python3
"""Оповещение о сбое партии (вызывается из run-requested-batch.sh при outcome=failed).

Использование: batch_alert.py <request_id> <catalog> <batch_rc> <publish_rc>

Секреты только из окружения, не из argv и не из вывода:
  MC_ALERT_TG_TOKEN, MC_ALERT_TG_CHAT_ID — Telegram Bot API (sendMessage); нужны оба;
  MC_ALERT_TG_API_BASE                  — база API (по умолчанию https://api.telegram.org);
  MC_ALERT_WEBHOOK_URL                  — JSON POST на указанный URL.

Вывод (по одной строке на канал или состояние):
  BATCH_ALERT_UNCONFIGURED: ...         — ни один канал не настроен; доставки не было;
  BATCH_ALERT_SENT: channel=<telegram|webhook>
  BATCH_ALERT_SEND_FAILED: channel=<...> reason=<тип ошибки>[ http=<код>]

В выводе и причинах нет URL, токена, тела ответа и текста исключения (оно может содержать URL).
Код выхода: 0 после любой попытки доставки (оповещение не меняет код партии; решение принимает
shell по batch_rc/publish_rc). 2 — неверные аргументы.
"""
import json
import os
import sys
import urllib.error
import urllib.request

TIMEOUT_SEC = 10


def _reason(batch_rc, publish_rc):
    if str(batch_rc) != "0":
        return "batch_failed"
    if str(publish_rc) != "0":
        return "publish_failed"
    return "unknown"


def _text(request_id, catalog, batch_rc, publish_rc, reason):
    return (f"MegaCatalog: сбой партии\nrequest_id={request_id}\ncatalog={catalog}\n"
            f"batch_rc={batch_rc}\npublish_rc={publish_rc}\nreason={reason}")


def _post(url, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8",
                                          "User-Agent": "MegaCatalog-batch-alert/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
        return resp.status, resp.read(4096)


def _send(channel, url, payload, telegram=False):
    try:
        status, raw = _post(url, payload)
    except urllib.error.HTTPError as exc:
        print(f"BATCH_ALERT_SEND_FAILED: channel={channel} reason=HTTPError http={exc.code}")
        return False
    except Exception as exc:  # только тип: str(exc) может содержать URL с токеном
        print(f"BATCH_ALERT_SEND_FAILED: channel={channel} reason={type(exc).__name__}")
        return False
    if telegram:
        try:
            ok = json.loads(raw.decode("utf-8", errors="replace")).get("ok") is True
        except (ValueError, AttributeError):
            ok = False
        if not ok:
            print(f"BATCH_ALERT_SEND_FAILED: channel={channel} reason=telegram_not_ok http={status}")
            return False
    if 200 <= status < 300:
        print(f"BATCH_ALERT_SENT: channel={channel}")
        return True
    print(f"BATCH_ALERT_SEND_FAILED: channel={channel} reason=http_status http={status}")
    return False


def main(argv):
    if len(argv) != 5:
        print("usage: batch_alert.py <request_id> <catalog> <batch_rc> <publish_rc>", file=sys.stderr)
        return 2
    request_id, catalog, batch_rc, publish_rc = argv[1], argv[2], argv[3], argv[4]
    tg_token = os.environ.get("MC_ALERT_TG_TOKEN", "").strip()
    tg_chat = os.environ.get("MC_ALERT_TG_CHAT_ID", "").strip()
    hook = os.environ.get("MC_ALERT_WEBHOOK_URL", "").strip()
    tg_ok = bool(tg_token and tg_chat)
    if not tg_ok and (tg_token or tg_chat) and not hook:
        print("BATCH_ALERT_UNCONFIGURED: telegram неполный, нужны MC_ALERT_TG_TOKEN и MC_ALERT_TG_CHAT_ID")
        return 0
    if not tg_ok and not hook:
        print("BATCH_ALERT_UNCONFIGURED: не заданы MC_ALERT_TG_TOKEN/MC_ALERT_TG_CHAT_ID и MC_ALERT_WEBHOOK_URL")
        return 0

    reason = _reason(batch_rc, publish_rc)
    text = _text(request_id, catalog, batch_rc, publish_rc, reason)
    if tg_ok:
        base = (os.environ.get("MC_ALERT_TG_API_BASE", "").strip() or "https://api.telegram.org").rstrip("/")
        _send("telegram", f"{base}/bot{tg_token}/sendMessage", {"chat_id": tg_chat, "text": text}, telegram=True)
    if hook:
        _send("webhook", hook, {"event": "batch_failed", "request_id": request_id, "catalog": catalog,
                                "batch_rc": str(batch_rc), "publish_rc": str(publish_rc), "reason": reason})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
