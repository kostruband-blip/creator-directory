import hashlib, json, math, os, re, tempfile, threading, time, urllib.error, urllib.parse, urllib.request

API_BASE = "https://" + ".".join(("generativelanguage", "googleapis", "com")) + "/v1beta/models"
BAD = ("embedding","embedcontent","imagen","imagegen","image-generation","text-to-speech","tts","audio","speech","transcription","veo","video","lyria","music","robotics","live-api","image","nano-banana","omni","antigravity","deep-research","computer-use","transcribe","gemini-2.5-")
KEY_NAMES = ("GEMINI_API_KEY","GEMINI_API_KEY_2","GEMINI_API_KEY_3","GEMINI_API_KEY_4","GEMINI_API_KEY_5","GEMINI_KEY","GEMINI_KEY_2","GEMINI_KEY_3")
_LOCK = threading.RLock()
_ST = {"cells": [], "ts": 0.0, "cur": 0, "nxt": 0.0, "pcd": {}, "kcd": {}}
_log = lambda m: print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)
_ktag = lambda k: "key#" + hashlib.sha256(k.encode("utf-8")).hexdigest()[:6]

# Межпроцессное состояние пауз. В файл пишутся только теги ключей (короткий
# хэш, не сам ключ), имена моделей и метки expires_at (time.time()).
STATE_VERSION = 1

def _state_path():
    return os.environ.get("MC_GEMINI_STATE_FILE") or os.path.join(
        tempfile.gettempdir(), "megacatalog-gemini-dispatcher-state.json")

def _valid_expiry(value, now):
    # bool — подкласс int: True/False не считаются метками времени.
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(value) and value > now)

def read_pause_state(path, now=None):
    """Загрузить активные паузы (pcd по (tag, model), kcd по tag).

    Отсутствующий или повреждённый файл, нечисловые и истёкшие записи
    молча игнорируются: конвейер не останавливается.
    """
    now = time.time() if now is None else now
    pcd, kcd = {}, {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, TypeError, RecursionError):
        return pcd, kcd
    if not isinstance(data, dict):
        return pcd, kcd
    raw_pcd, raw_kcd = data.get("pcd"), data.get("kcd")
    for raw_key, entry in (raw_pcd.items() if isinstance(raw_pcd, dict) else []):
        parts = raw_key.split("|") if isinstance(raw_key, str) else []
        if len(parts) == 2 and all(parts) and isinstance(entry, dict) \
                and _valid_expiry(entry.get("expires_at"), now):
            pcd[(parts[0], parts[1])] = float(entry["expires_at"])
    for raw_key, entry in (raw_kcd.items() if isinstance(raw_kcd, dict) else []):
        if isinstance(raw_key, str) and raw_key and isinstance(entry, dict) \
                and _valid_expiry(entry.get("expires_at"), now):
            kcd[raw_key] = float(entry["expires_at"])
    return pcd, kcd

def write_pause_state(path, pcd, kcd, now=None):
    """Атомарно объединить активные паузы с файлом через max(old, new).

    Временный файл создаётся в том же каталоге, затем os.replace. Файловых
    локов нет. Ошибки записи не прерывают конвейер (возвращается False).
    """
    now = time.time() if now is None else now
    try:
        old_pcd, old_kcd = read_pause_state(path, now)
        merged_pcd, merged_kcd = dict(old_pcd), dict(old_kcd)
        for k, v in pcd.items():
            if _valid_expiry(v, now):
                merged_pcd[k] = max(merged_pcd.get(k, 0.0), float(v))
        for k, v in kcd.items():
            if _valid_expiry(v, now):
                merged_kcd[k] = max(merged_kcd.get(k, 0.0), float(v))
        payload = {
            "version": STATE_VERSION,
            "pcd": {f"{t}|{m}": {"expires_at": v} for (t, m), v in merged_pcd.items()},
            "kcd": {t: {"expires_at": v} for t, v in merged_kcd.items()},
        }
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".gemini-state-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except Exception as exc:
        _log(f"  STATE_SAVE_SKIPPED {type(exc).__name__}")
        return False
    return True

def _sync_pauses(now=None):
    """Подтянуть паузы других процессов в память (max по меткам времени)."""
    pcd, kcd = read_pause_state(_state_path(), now)
    with _LOCK:
        for k, v in pcd.items():
            _ST["pcd"][k] = max(_ST["pcd"].get(k, 0.0), v)
        for k, v in kcd.items():
            _ST["kcd"][k] = max(_ST["kcd"].get(k, 0.0), v)

def _persist_pauses(now=None):
    with _LOCK:
        pcd, kcd = dict(_ST["pcd"]), dict(_ST["kcd"])
    write_pause_state(_state_path(), pcd, kcd, now)

def _cells():
    with _LOCK:
        if _ST["cells"] and time.monotonic() - _ST["ts"] < 21600: return _ST["cells"]
        keys = list(dict.fromkeys(v for n in KEY_NAMES if (v := (os.environ.get(n) or "").strip())))
        if not keys: raise RuntimeError("No Gemini API keys found in environment")
        groups = []
        for k in keys:
            raw, tok, seen = [], None, set()
            while True:
                q = urllib.parse.urlencode({"pageSize": "1000", **({"pageToken": tok} if tok else {})})
                for _att in range(3):
                    try:
                        with urllib.request.urlopen(urllib.request.Request(f"{API_BASE}?{q}", headers={"x-goog-api-key": k}), timeout=30) as r:
                            d = json.loads(r.read().decode("utf-8", "replace"))
                        break
                    except Exception:
                        if _att == 2: raise
                        time.sleep(1.5)
                raw.extend(d.get("models") or []); tok = d.get("nextPageToken")
                if not tok or tok in seen: break
                seen.add(tok)
            sel = sorted({str(x.get("name","")).split("/")[-1] for x in raw if "generateContent" in (x.get("supportedGenerationMethods") or []) and not any(w in (str(x.get("name","")) + " " + str(x.get("displayName",""))).lower() for w in BAD)}, key=lambda s: (0 if s.lower() == "gemini-3.5-flash-lite" else (1 if "flash" in s.lower() else 2), s))
            groups.append([{"key": k, "tag": _ktag(k), "model": m} for m in sel])
            _log(f"models.list {_ktag(k)}: selected={len(sel)}")
        cells = [g[i] for i in range(max((len(g) for g in groups), default=0)) for g in groups if i < len(g)]
        if not cells: raise RuntimeError("No text Gemini models available")
        _ST.update(cells=cells, ts=time.monotonic(), cur=_ST["cur"] % len(cells))
        return cells

def generate_content(prompt, temperature=0.1, max_output_tokens=4096, system_instruction=None, **kwargs):
    cells = _cells()
    with _LOCK:
        order = cells[_ST["cur"]:] + cells[:_ST["cur"]]
    pl = {"contents": [{"parts": [{"text": str(prompt)}]}], "generationConfig": {"temperature": temperature, "maxOutputTokens": max_output_tokens, "responseMimeType": "application/json"}}
    if system_instruction: pl["systemInstruction"] = {"parts": [{"text": str(system_instruction)}]}
    body, skip, now = json.dumps(pl).encode("utf-8"), set(), time.time()
    _sync_pauses(now)
    for step, c in enumerate(order, 1):
        t, m = c["tag"], c["model"]
        if t in skip or _ST["kcd"].get(t, 0) > now or _ST["pcd"].get((t, m), 0) > now: continue
        with _LOCK:
            time.sleep(max(0.0, _ST["nxt"] - time.monotonic())); _ST["nxt"] = time.monotonic() + 7.0
        t0 = time.monotonic()
        try:
            req = urllib.request.Request(f"{API_BASE}/{m}:generateContent", data=body, method="POST", headers={"Content-Type": "application/json", "x-goog-api-key": c["key"]})
            with urllib.request.urlopen(req, timeout=45) as r: d = json.loads(r.read().decode("utf-8", "replace"))
            txt = "".join(str(x.get("text", "")) for x in ((d.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
            if not txt.strip(): _log(f"  TRY #{step} {t} | {m} -> empty"); continue
            with _LOCK:
                if c in cells: _ST["cur"] = cells.index(c)
            _log(f"  OK  #{step} {t} | {m} ({round(time.monotonic()-t0,1)}s, step={step})")
            return {"text": txt, "model": m, "response": d}
        except urllib.error.HTTPError as he:
            eb = he.read().decode("utf-8", "replace").lower()
            sc = "model" if any(w in eb for w in ("per_model","permodel","per-model","per model")) else ("key" if he.code in (401,403,429) else "model")
            rm = re.search(r'"retrydelay"\s*:\s*"(\d+(?:\.\d+)?)s"', eb) or re.search(r"retry in (\d+(?:\.\d+)?)s", eb)
            sec = float(rm.group(1)) if (he.code == 429 and rm) else (3600.0 if he.code in (401,403,404) else 60.0)
            (_ST["kcd"].__setitem__(t, time.time()+sec) or skip.add(t)) if sc == "key" else _ST["pcd"].__setitem__((t, m), time.time()+sec)
            _log(f"  ERR #{step} {t} | {m} -> HTTP {he.code} (scope={sc}, cd={int(sec)}s)")
            _persist_pauses()
        except Exception as exc:
            _ST["pcd"][(t, m)] = time.time() + 120.0
            _log(f"  ERR #{step} {t} | {m} -> {type(exc).__name__}: {exc}")
            _persist_pauses()
    raise RuntimeError("All carousel cells failed")
