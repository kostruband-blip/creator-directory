#!/usr/bin/env python3
"""Планировщик прогонов MegaCatalog.

Читает deploy/schedule.json, проверяет текущее UTC-время и при наступлении
слота пишет deploy/batch-request.json — его подхватывает run-requested-batch.sh.

Редкий безопасный ритм: 2-4 слота в сутки на каталог, разнесённые по времени
от ночного 04:09 UTC, чтобы не выбивать квоты Gemini и дневной лимит деплоев
Vercel Hobby (100/сутки).

Ежедневные слоты: если в `id` слота есть шаблон `{date}`, он заменяется на
текущую UTC-дату (YYYY-MM-DD), например `daily-{date}-kids-01` ->
`daily-2026-12-30-kids-01`. Слоты без `{date}` работают как раньше.

Идемпотентность: слот не отправляется повторно (dispatched-set + проверка
.last-batch-request-id каталога). Не перекрывает вручную поставленную
заявку, которая ещё не прошла.
"""
import datetime as dt
import json
import os
import pathlib
import sys

MC_ROOT = pathlib.Path(os.environ.get("MC_ROOT", "/opt/megacatalog"))
MC_DATA = pathlib.Path(os.environ.get("MC_DATA", "/var/lib/megacatalog"))
SCHEDULE = MC_ROOT / "deploy" / "schedule.json"
STATE = MC_DATA / ".scheduler-state.json"

DATE_TOKEN = "{date}"


def _load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _data_dir_for(catalog: str) -> pathlib.Path:
    """Путь MC_DATA для каталога (соответствует run-requested-batch.sh)."""
    cat = (catalog or "").strip()
    if cat:
        v = (os.environ.get("MC_CATALOG_DATA") or "").strip()
        return pathlib.Path(v) if v else pathlib.Path(f"/var/lib/megacatalog-{cat}")
    v = (os.environ.get("MC_DATA") or "").strip()
    return pathlib.Path(v) if v else pathlib.Path("/var/lib/megacatalog")


def render_slot_id(template: str, now: dt.datetime) -> str:
    """Подставляет текущую UTC-дату в {date}; без токена возвращает строку как есть."""
    tpl = str(template or "").strip()
    if DATE_TOKEN not in tpl:
        return tpl
    return tpl.replace(DATE_TOKEN, now.astimezone(dt.timezone.utc).strftime("%Y-%m-%d"))


def main(batch_req_path=None, now=None, schedule_path=None, state_path=None):
    batch_req_path = pathlib.Path(batch_req_path) if batch_req_path is not None else (
        pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else (MC_ROOT / "deploy" / "batch-request.json"))
    schedule_path = pathlib.Path(schedule_path) if schedule_path is not None else SCHEDULE
    state_path = pathlib.Path(state_path) if state_path is not None else STATE
    if not schedule_path.exists():
        print("SCHEDULER_IDLE: no schedule.json")
        return 0
    sched = _load_json(schedule_path, {})
    slots = sched.get("slots") or []
    if not isinstance(slots, list):
        print("SCHEDULER_IDLE: invalid schedule")
        return 0

    now = now if now is not None else dt.datetime.now(dt.timezone.utc)
    now_hm = now.strftime("%H:%M")

    state = _load_json(state_path, {})
    dispatched = set(state.get("dispatched") or [])

    cur = _load_json(batch_req_path, {})
    cur_id = str(cur.get("id") or "").strip() if isinstance(cur, dict) else ""

    due = [
        s for s in slots
        if isinstance(s, dict)
        and str(s.get("at") or "").strip() <= now_hm
    ]
    for slot in sorted(due, key=lambda x: str(x.get("at") or "")):
        sid = render_slot_id(slot.get("id"), now)
        if not sid or sid in dispatched:
            continue
        catalog = str(slot.get("catalog") or "").strip()
        done_p = _data_dir_for(catalog) / ".last-batch-request-id"
        done_id = done_p.read_text(encoding="utf-8").strip() if done_p.exists() else ""
        # Не перекрываем вручную поставленную заявку, которая ещё не прошла:
        # cur_id != sid и cur_id != done_id → заявка в ожидании.
        if cur_id and cur_id != sid and cur_id != done_id:
            print(f"SCHEDULER_SKIP: pending request {cur_id} blocks slot {sid}")
            continue
        payload = {
            "id": sid,
            "topic": str(slot.get("topic") or ""),
            "profile": str(slot.get("profile") or "saas"),
            "catalog": catalog,
            "count": int(slot.get("count") or 2),
        }
        batch_req_path.parent.mkdir(parents=True, exist_ok=True)
        batch_req_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        dispatched.add(sid)
        state["dispatched"] = sorted(dispatched)
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"SCHEDULER_DISPATCHED: {sid} at {slot.get('at')} catalog={catalog or 'main'}")
        return 0

    print("SCHEDULER_IDLE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
