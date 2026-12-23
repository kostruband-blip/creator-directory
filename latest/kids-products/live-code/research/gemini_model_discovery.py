import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from research.gemini_config import API_BASE, REGISTRY_FILE, MODEL_CACHE_SECONDS


# Исключаем специализированные семейства, не предназначенные
# для обычной текстовой генерации.
EXCLUDED_PATTERNS = [
    (r"image|imagen|nano[-_]?banana", "image"),
    (r"video|veo", "video"),
    (r"audio|tts|transcrib|lyria", "audio/speech/transcription"),
    (r"robotics|computer[-_]?use", "robotics/computer-use"),
    (r"deep[-_]?research", "deep-research"),
    (r"antigravity", "specialized/experimental"),
    (r"omni", "multimodal-specialized"),
]


def _get_json(url):
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            "Gemini models.list HTTP {}: {}".format(exc.code, body[:800])
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError("Gemini models.list connection error: {}".format(exc)) from exc


def _fetch_all_models(api_key):
    if not api_key:
        raise ValueError("Gemini API key is missing")

    result = []
    page_token = None
    seen_tokens = set()

    while True:
        params = {"key": api_key, "pageSize": "1000"}
        if page_token:
            params["pageToken"] = page_token

        url = API_BASE.rstrip("/") + "/models?" + urllib.parse.urlencode(params)
        data = _get_json(url)

        models = data.get("models", [])
        if not isinstance(models, list):
            raise RuntimeError("Unexpected Gemini models.list response: models is not a list")

        result.extend(x for x in models if isinstance(x, dict))

        page_token = data.get("nextPageToken")
        if not page_token:
            break
        if page_token in seen_tokens:
            raise RuntimeError("Gemini models.list returned a repeated page token")
        seen_tokens.add(page_token)

    return result


def _exclusion_reason(model):
    name = str(model.get("name", "")).lower()
    if not name.startswith("models/"):
        return "invalid model name"

    methods = model.get("supportedGenerationMethods") or []
    if "generateContent" not in methods:
        return "does not support generateContent"

    short_name = name.split("/", 1)[-1]
    for pattern, reason in EXCLUDED_PATTERNS:
        if re.search(pattern, short_name, flags=re.IGNORECASE):
            return reason

    return None


def _save_registry(models, excluded, fetched_at):
    path = Path(REGISTRY_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "fetched_at": fetched_at,
        "count": len(models),
        "text_models": models,
        "excluded_count": len(excluded),
        "excluded_models": excluded,
    }

    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temp_path.replace(path)


def discover_text_models(api_key, force_refresh=False):
    path = Path(REGISTRY_FILE)

    if not force_refresh and path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            age = time.time() - float(cached.get("fetched_at", 0))
            cached_models = cached.get("text_models", [])
            if age < MODEL_CACHE_SECONDS and isinstance(cached_models, list):
                return cached_models
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass

    raw_models = _fetch_all_models(api_key)

    accepted = []
    excluded = []
    seen_names = set()

    for model in raw_models:
        full_name = str(model.get("name", ""))
        if full_name in seen_names:
            continue
        seen_names.add(full_name)

        reason = _exclusion_reason(model)
        if reason:
            excluded.append({
                "name": full_name,
                "displayName": model.get("displayName"),
                "reason": reason,
            })
            continue

        accepted.append({
            "name": full_name.split("/", 1)[-1],
            "displayName": model.get("displayName"),
            "description": model.get("description"),
            "supportedGenerationMethods": model.get("supportedGenerationMethods", []),
            "inputTokenLimit": model.get("inputTokenLimit"),
            "outputTokenLimit": model.get("outputTokenLimit"),
        })

    accepted.sort(key=lambda item: item["name"].lower())
    excluded.sort(key=lambda item: item["name"].lower())

    fetched_at = time.time()
    _save_registry(accepted, excluded, fetched_at)

    print("GEMINI MODELS AUDIT")
    print("API_MODELS:", len(raw_models))
    print("TEXT_CANDIDATES:", len(accepted))
    print("EXCLUDED:", len(excluded))
    print("CACHE:", path)

    for item in excluded:
        print("EXCLUDED:", item["name"], "|", item["reason"])

    return accepted
