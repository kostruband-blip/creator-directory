#!/usr/bin/env python3
"""Состояние выполнения заявки для run-requested-batch.sh (PR-2).

Файлы в $MC_DATA:
  .last-batch-request-id   — маркер DONE: пишется ТОЛЬКО после успешной партии и успешной
                             публикации. Читает scheduler.py (контракт не меняется).
  .batch-run-state.json    — состояние попытки: {request_id, state, outcome, pid, attempts,
                             updated_at}. state: started | finished; outcome: ok | failed.

Команды (код 0 — успех, 1 — ошибка ввода-вывода, 2 — неверные аргументы):
  decide <state> <request_id> <done> <max_attempts> <cooldown_sec>
      печатает "<ACTION> <attempts>", ACTION:
        DONE      — заявка уже выполнена успешно (маркер совпадает или состояние finished/ok)
        RUN       — заявка ещё не запускалась
        RECOVER   — состояние started при свободном flock: предыдущий запуск оборван
        RETRY     — предыдущий запуск завершился с ошибкой
        COOLDOWN  — повтор запрещён: не прошла пауза cooldown_sec после последней попытки
        EXHAUSTED — исчерпан лимит попыток max_attempts (заявка остаётся ожидающей)
  write <state> <request_id> <started|finished> <ok|failed|-> <attempts> <pid>
      атомарно (tmp + os.replace) записывает файл состояния
  done <done_path> <request_id>
      атомарно записывает маркер DONE (строка с request_id и переводом строки, как раньше)

Вызывается только внутри flock: параллельные запуски состояние не перезаписывают.
"""
import datetime as dt
import json
import os
import pathlib
import sys


def _utc_now():
    return dt.datetime.now(dt.timezone.utc)


def _load(path):
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _parse_ts(value):
    try:
        ts = dt.datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=dt.timezone.utc)
    return ts


def _atomic_write(path, text):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-%d" % os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def decide(state_path, request_id, done_path, max_attempts, cooldown_sec, now=None):
    now = now or _utc_now()
    done = ""
    try:
        done = pathlib.Path(done_path).read_text(encoding="utf-8").strip()
    except OSError:
        pass
    if request_id and done == request_id:
        return "DONE", 0
    st = _load(state_path)
    if st.get("request_id") != request_id:
        return "RUN", 0
    attempts = int(st.get("attempts") or 0)
    if st.get("state") == "finished" and st.get("outcome") == "ok":
        return "DONE", attempts
    if attempts >= max_attempts:
        return "EXHAUSTED", attempts
    last = _parse_ts(st.get("updated_at"))
    if last is not None and (now - last).total_seconds() < cooldown_sec:
        return "COOLDOWN", attempts
    if st.get("state") == "started":
        return "RECOVER", attempts
    return "RETRY", attempts


def main(argv):
    if len(argv) < 2:
        print("usage: batch_run_state.py decide|write|done ...", file=sys.stderr)
        return 2
    cmd, args = argv[1], argv[2:]
    try:
        if cmd == "decide" and len(args) == 5:
            action, attempts = decide(args[0], args[1], args[2], int(args[3]), float(args[4]))
            print(f"{action} {attempts}")
            return 0
        if cmd == "write" and len(args) == 6:
            payload = {
                "request_id": args[1],
                "state": args[2],
                "outcome": None if args[3] == "-" else args[3],
                "pid": int(args[5]),
                "attempts": int(args[4]),
                "updated_at": _utc_now().isoformat(),
            }
            _atomic_write(args[0], json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            return 0
        if cmd == "done" and len(args) == 2:
            _atomic_write(args[0], args[1] + "\n")
            return 0
    except (OSError, ValueError) as exc:
        print(f"batch_run_state: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print("batch_run_state: неверные аргументы", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
