import os
from pathlib import Path

API_BASE = "https://generativelanguage.googleapis.com/v1beta"
MODEL_CACHE_SECONDS = 21600
MIN_REQUEST_INTERVAL = 7.0

STATE_DIR = Path(os.getenv(
    "MEGACATALOG_STATE_DIR",
    str(Path.home() / "AppData/Local/MegaCatalog-v2/gemini")
))
STATE_FILE = STATE_DIR / "dispatcher-state.json"
REGISTRY_FILE = STATE_DIR / "model-registry.json"

def load_api_keys():
    names = [
        "GEMINI_API_KEY",
        "GEMINI_API_KEY_2",
        "GEMINI_API_KEY_3",
        "GEMINI_API_KEY_4",
        "GEMINI_API_KEY_5",
    ]
    result = []
    for name in names:
        value = os.getenv(name, "").strip()
        if value and value not in result:
            result.append(value)
    return result
