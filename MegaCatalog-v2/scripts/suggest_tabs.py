#!/usr/bin/env python3
"""Лёгкий скрипт предложений новых вкладок витрины.

Запускается отдельно (не на каждом прогоне): условие — накопилось >= 8
новых одобренных карточек. Один запрос к Gemini по slug + title + lead
новых карточек. Результат — черновик предложений вкладок, сохраняемый в
MC_DATA (и публикуемый в server-status publish-run-report.py). Существующие
вкладки НЕ переименовываются автоматически — черновик требует ручного
применения в profiles/*.json (storefront.tabs).
"""
import datetime as dt
import json
import os
import pathlib
import sys

MC_ROOT = pathlib.Path(os.environ.get("MC_ROOT", "/opt/megacatalog"))
MC_DATA = pathlib.Path(os.environ.get("MC_DATA", "/var/lib/megacatalog"))
MC_EXPORTS_DIR = pathlib.Path(os.environ.get("MC_EXPORTS_DIR", str(MC_ROOT / "data" / "exports")))
MC_CATALOG = (os.environ.get("MC_CATALOG", "") or "").strip()

MIN_NEW_CARDS = 8
STATE_P = MC_DATA / ".tab-suggest-state.json"
OUT_DIR = MC_DATA / "tab-suggestions"


def _load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _dataset_items():
    ds_p = MC_EXPORTS_DIR / "auto-approved-dataset.json"
    if not ds_p.exists():
        return []
    ds = _load_json(ds_p, {})
    return ds if isinstance(ds, list) else (ds.get("items") or [])


def _profile_tabs():
    prof_id = os.environ.get("MC_PROFILE", "saas").strip() or "saas"
    prof_path = MC_ROOT / "profiles" / f"{prof_id}.json"
    if not prof_path.exists():
        return []
    prof = _load_json(prof_path, {})
    return (prof.get("storefront") or {}).get("tabs") or []


def main():
    items = _dataset_items()
    if not items:
        print("TAB_SUGGEST_IDLE: no dataset")
        return 0

    state = _load_json(STATE_P, {})
    # Old approved_count was a local cursor, never Publication Gate approval.
    last_count = int(state.get("automatic_candidate_cursor", state.get("approved_count", 0)) or 0)
    total = len(items)
    new_count = total - last_count
    if new_count < MIN_NEW_CARDS:
        print(f"TAB_SUGGEST_IDLE: new={new_count} < {MIN_NEW_CARDS}")
        return 0

    # Новые карточки — последние new_count по списку (dataset сортирован).
    new_items = items[-new_count:] if new_count > 0 else []
    payload = [
        {
            "slug": str(it.get("slug") or "").strip(),
            "title": str(it.get("name") or it.get("itemName") or "").strip(),
            "lead": str((it.get("editorial") or {}).get("lead") or "").strip(),
        }
        for it in new_items
        if str(it.get("slug") or "").strip()
    ]
    if not payload:
        print("TAB_SUGGEST_IDLE: no usable new cards")
        return 0

    existing_keys = {str(t.get("key") or "").strip() for t in _profile_tabs() if t.get("key")}
    prompt = (
        "These are automatically screened candidate cards, not publication approvals. "
        "Suggest NEW storefront tabs (grouping sections) that would help readers "
        "navigate these cards. Consider the slug, title and lead of each card. "
        "Existing tabs already in use: " + json.dumps(sorted(existing_keys), ensure_ascii=False) + ". "
        "Suggest at most 5 new tabs. For each tab provide: key (lowercase-hyphen), "
        "label_ru, label_uk, label_en, and a short list of keywords (lowercase) "
        "that would match the cards. Return JSON only: "
        '{"tabs":[{"key":"...","label_ru":"...","label_uk":"...","label_en":"...","keywords":["..."]}]}'
        "\nCards:\n" + json.dumps(payload, ensure_ascii=False)
    )

    sys.path.insert(0, str(MC_ROOT))
    try:
        from research.gemini_dispatcher import generate_content
        from scripts.pipeline_guards import parse_json_resilient
        res = generate_content(prompt, temperature=0.3, max_output_tokens=4096,
                               system_instruction="Return valid JSON only.")
        parsed = parse_json_resilient(res.get("text", ""))
        if isinstance(parsed, dict):
            tabs = parsed.get("tabs") or parsed.get("suggested_tabs") or []
        else:
            tabs = []
        if not isinstance(tabs, list):
            tabs = []
    except Exception as exc:
        print(f"TAB_SUGGEST_WARN: gemini call failed: {exc}")
        return 0

    draft = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "catalog": MC_CATALOG or "main",
        "new_cards_count": new_count,
        "new_card_slugs": [p["slug"] for p in payload],
        "existing_tabs": sorted(existing_keys),
        "suggested_tabs": tabs,
        "note": "Черновик предложений вкладок. Существующие вкладки не переименовываются автоматически. "
                "Применять вручную в profiles/*.json (storefront.tabs).",
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_p = OUT_DIR / "tab-suggestions.json"
    out_p.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    state.pop("approved_count", None)
    state["automatic_candidate_cursor"] = total
    state["last_run_at"] = draft["generated_at"]
    STATE_P.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"TAB_SUGGEST_OK: new={new_count} tabs={len(tabs)} -> {out_p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
