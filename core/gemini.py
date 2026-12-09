#!/usr/bin/env python3
"""Gemini client used by the catalog factory (step 7): model list from the API, rings of cells, pauses.

Rules (the "Gemini method" of the project):
  * no static model list: the models are read from the API (GET /v1beta/models) for every key and cached 6 hours;
  * two separate stacks: "text" (gemini-* models that generate text) and "image" (gemini-*-image models);
    a picture is generated only when one is really needed, text calls never touch image models;
  * a cell = one key x one model. The cells of a stack form a ring that is walked round-robin, keys interleaved,
    so consecutive calls hit different projects and models. A ring should have 10+ cells (a warning otherwise:
    add GEMINI_API_KEY_2 / _3 from other Google projects);
  * pauses instead of hammering:
      - 429 with "limit: 0" (model not available on this key's tier)  -> the cell sleeps 24 hours;
      - 429 per-day quota (quotaId ...PerDay...)                       -> the cell sleeps until Pacific midnight,
        when Google resets requests-per-day;
      - 429 per-minute quota                                           -> the cell sleeps retryDelay (default 60 s);
      - 404 / model not supported                                      -> the cell sleeps 6 hours;
      - 401 / 403 (key rejected)                                       -> every cell of that key sleeps 24 hours;
      - 5xx / network error                                            -> the cell sleeps 2 minutes;
    and a cell is never called more often than MIN_GAP seconds (free tier RPM);
  * the state (model cache, pauses, ring position) is kept in GEMINI_STATE (default ~/.cache/gemini-ring.json),
    which the workflows keep between runs with actions/cache; keys are stored only as short hashes.

Environment: GEMINI_API_KEY, GEMINI_API_KEY_2, GEMINI_API_KEY_3 (at least one), GEMINI_STATE (optional).

    from core.gemini import Gemini
    g = Gemini()                      # keys from the environment
    data = g.ask_json(prompt)         # text stack, JSON answer
    python3 core/gemini.py models     # print both rings (needs the keys)
"""
import datetime
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

API = os.environ.get("GEMINI_API", "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
KEY_NAMES = ["GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "GEMINI_API_KEY_4", "GEMINI_API_KEY_5"]
MODELS_TTL = 6 * 3600
MIN_RING = 10
MIN_GAP = float(os.environ.get("GEMINI_MIN_GAP", "7"))     # seconds between two calls of one cell (~8 RPM)
MAX_WAIT = float(os.environ.get("GEMINI_MAX_WAIT", "150"))  # longest sleep when every cell is busy
NOT_TEXT = ("image", "tts", "embed", "live", "audio", "veo", "imagen", "aqa", "robotics", "computer-use",
            "learnlm", "banana", "gemma", "vision")


class GeminiError(Exception):
    pass


def log(msg):
    print("  gemini: " + msg, file=sys.stderr, flush=True)


def keys_from_env():
    out = []
    for n in KEY_NAMES:
        k = os.environ.get(n, "").strip()
        if k and k not in out:
            out.append(k)
    return out


def key_id(key):
    return hashlib.sha256(key.encode()).hexdigest()[:10]


def next_pacific_midnight(now):
    """Unix time of the next 00:00 in America/Los_Angeles (Google resets per-day quotas then)."""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/Los_Angeles")
    except Exception:  # no tz database: PST, at most an hour late in summer
        tz = datetime.timezone(datetime.timedelta(hours=-8))
    local = datetime.datetime.fromtimestamp(now, tz)
    nxt = (local + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0)
    return nxt.timestamp()


def classify(models):
    """API model list -> {"text": [...], "image": [...]} of model ids, best first."""
    text, image = [], []
    for m in models:
        mid = str(m.get("name", "")).split("/")[-1]
        if not mid.startswith("gemini") or "generateContent" not in (m.get("supportedGenerationMethods") or []):
            continue
        if "image" in mid and "tts" not in mid:
            image.append(mid)
        elif not any(x in mid for x in NOT_TEXT):
            text.append(mid)

    def rank(mid):
        ver = re.search(r"gemini-(\d+(?:\.\d+)?)", mid)
        v = float(ver.group(1)) if ver else 0.0
        return (
            "-latest" in mid,          # aliases last: they share quota with a versioned model
            "preview" in mid or "exp" in mid,
            "pro" in mid,              # pro: tiny free quota, often limit 0
            "lite" in mid,
            -v, mid)
    return {"text": sorted(set(text), key=rank), "image": sorted(set(image), key=rank)}


def http_json(method, url, body=None, headers=None, timeout=120):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if data else {}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # network, timeout
        return 0, str(e)


def pause_for(status, body, now):
    """(seconds to sleep the cell, scope "cell"/"key", reason) for a failed call."""
    low = body.lower()
    if status == 429:
        if re.search(r"limit:\s*0\b", low):
            return 24 * 3600, "cell", "429 limit 0 (no quota on this tier)"
        if "perday" in low or "per_day" in low or "per day" in low:
            return max(60, next_pacific_midnight(now) - now), "cell", "429 daily quota (until Pacific midnight)"
        m = re.search(r'"retrydelay":\s*"(\d+(?:\.\d+)?)s"', low)
        return (float(m.group(1)) + 1 if m else 60), "cell", "429 per-minute quota"
    if status in (401, 403):
        return 24 * 3600, "key", "key rejected (%s)" % status
    if status == 404 or (status == 400 and ("not supported" in low or "not found" in low or "not enabled" in low)):
        return 6 * 3600, "cell", "model unavailable (%s)" % status
    if status == 400:
        return 600, "cell", "bad request (400)"
    return 120, "cell", "HTTP %s" % (status or "network error")


class Gemini:
    def __init__(self, keys=None, state_path=None, transport=http_json, clock=time.time, sleep=time.sleep):
        self.keys = keys if keys is not None else keys_from_env()
        if not self.keys:
            raise GeminiError("no GEMINI_API_KEY in the environment (GitHub -> Settings -> Secrets -> Actions)")
        self.path = state_path or os.environ.get("GEMINI_STATE") or os.path.expanduser("~/.cache/gemini-ring.json")
        self.transport, self.clock, self.sleep = transport, clock, sleep
        self.state = self._load()
        self.used = []  # cells that answered, for the report
        self.warned = set()

    # ---------- state ----------
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                s = json.load(f)
        except (OSError, ValueError):
            s = {}
        for k in ("models", "pauses", "last", "cursor"):
            s.setdefault(k, {})
        return s

    def save(self):
        now = self.clock()
        self.state["pauses"] = {c: t for c, t in self.state["pauses"].items() if t > now}
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.state, f, indent=1, sort_keys=True)
        except OSError as e:
            log("cannot save the state: %s" % e)

    # ---------- rings ----------
    def models(self, key):
        kid, now = key_id(key), self.clock()
        cached = self.state["models"].get(kid)
        if cached and now - cached.get("ts", 0) < MODELS_TTL:
            return cached
        status, body = self.transport("GET", API + "/models?pageSize=1000", None, {"x-goog-api-key": key}, 60)
        if status != 200:
            log("model list for key %s: HTTP %s %s" % (kid, status, body[:160]))
            if status in (401, 403):
                for m in (cached or {}).get("text", []) + (cached or {}).get("image", []):
                    self.state["pauses"]["%s|%s" % (kid, m)] = now + 24 * 3600
            return cached or {"text": [], "image": []}
        out = classify(json.loads(body).get("models", []))
        out["ts"] = now
        self.state["models"][kid] = out
        return out

    def ring(self, stack="text"):
        """[(key, model)] - keys interleaved: k1m1, k2m1, k1m2, k2m2, ..."""
        per_key = [(k, self.models(k).get(stack, [])) for k in self.keys]
        cells = []
        for i in range(max((len(ms) for _, ms in per_key), default=0)):
            for k, ms in per_key:
                if i < len(ms):
                    cells.append((k, ms[i]))
        if len(cells) < MIN_RING and (stack, len(cells)) not in self.warned:
            self.warned.add((stack, len(cells)))
            log("%s ring has %d cells (< %d): add GEMINI_API_KEY_2 / _3 from other Google projects"
                % (stack, len(cells), MIN_RING))
        return cells

    # ---------- calls ----------
    def generate(self, prompt, stack="text", json_mode=True, temperature=0.4, max_attempts=None):
        cells = self.ring(stack)
        if not cells:
            raise GeminiError("no %s models are available for the keys" % stack)
        attempts = 0
        limit = max_attempts or len(cells) * 2
        while attempts < limit:
            now = self.clock()
            start = int(self.state["cursor"].get(stack, 0)) % len(cells)
            order = cells[start:] + cells[:start]
            ready, wake = None, None
            for idx, (k, m) in enumerate(order):
                cid = "%s|%s" % (key_id(k), m)
                t = max(self.state["pauses"].get(cid, 0), self.state["last"].get(cid, 0) + MIN_GAP)
                if t <= now:
                    ready = (idx, k, m, cid)
                    break
                wake = t if wake is None else min(wake, t)
            if ready is None:
                if wake - now > MAX_WAIT:
                    self.save()
                    raise GeminiError("every %s cell is paused; the first one resumes at %s UTC" % (
                        stack, datetime.datetime.fromtimestamp(wake, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M")))
                self.sleep(wake - now + 0.1)
                continue
            idx, k, m, cid = ready
            self.state["cursor"][stack] = (start + idx + 1) % len(cells)
            self.state["last"][cid] = now
            attempts += 1
            body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": temperature}}
            if json_mode:
                body["generationConfig"]["responseMimeType"] = "application/json"
            status, raw = self.transport("POST", "%s/models/%s:generateContent" % (API, m), body,
                                         {"x-goog-api-key": k}, 180)
            if status == 200:
                try:
                    data = json.loads(raw)
                    text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"]
                                   if not p.get("thought"))
                except (ValueError, KeyError, IndexError, TypeError):
                    text = ""
                if text.strip():
                    self.used.append(m)
                    self.save()
                    return text
                log("%s: empty answer, next cell" % m)
                continue
            secs, scope, why = pause_for(status, raw, now)
            log("%s (key %s): %s -> pause %s" % (m, key_id(k), why, human(secs)))
            if scope == "key":
                for kk, mm in cells:
                    if kk == k:
                        self.state["pauses"]["%s|%s" % (key_id(kk), mm)] = now + secs
            else:
                self.state["pauses"][cid] = now + secs
        self.save()
        raise GeminiError("no answer after %d attempts" % attempts)

    def ask_json(self, prompt, retries=2, **kw):
        """Text stack, JSON answer (```json fences tolerated). A broken answer is asked again (next cell)."""
        last = ""
        for _ in range(retries + 1):
            text = self.generate(prompt, **kw)
            try:
                return parse_json(text)
            except ValueError as e:
                last = str(e)
                log("answer is not valid JSON (%s), asking the next cell" % last)
        raise GeminiError("no valid JSON: %s" % last)


def parse_json(text):
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    for o, c in (("{", "}"), ("[", "]")):
        i, j = t.find(o), t.rfind(c)
        if 0 <= i < j:
            try:
                return json.loads(t[i:j + 1])
            except ValueError:
                continue
    raise ValueError("cannot parse JSON from: %s" % t[:120])


def human(secs):
    return "%ds" % secs if secs < 120 else ("%dm" % (secs // 60) if secs < 7200 else "%.1fh" % (secs / 3600))


def main(argv):
    if argv[:1] != ["models"]:
        print(__doc__)
        return 2
    g = Gemini()
    for stack in ("text", "image"):
        cells = g.ring(stack)
        print("%s ring: %d cells" % (stack, len(cells)))
        for k, m in cells:
            print("  key %s  %s" % (key_id(k), m))
    g.save()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
