import json
import time
from .gemini_config import STATE_FILE

def load_state():
    default = {
        "last_model": None,
        "cursor": 0,
        "pair_blocks": {},
        "key_blocks": {},
        "global_stop_until": 0,
        "last_request_at": 0,
    }
    if not STATE_FILE.exists():
        return default
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return default
        default.update(data)
        return default
    except (OSError, ValueError):
        return default

def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE_FILE.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    temporary.replace(STATE_FILE)

def is_active(until):
    return float(until or 0) > time.time()
