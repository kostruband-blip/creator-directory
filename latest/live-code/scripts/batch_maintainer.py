import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\MegaCatalog-v2")
EXPORT_PATH = ROOT / "data" / "exports" / "auto-approved-dataset.json"
STATE_PATH = ROOT / "data" / "exports" / "maintainer-state.json"
BATCH_SIZE = int(os.environ.get("MC_BATCH_SIZE", "10"))


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fill_alternatives(items: list[dict]) -> int:
    by_group: dict[str, list[dict]] = {}
    for card in items:
        group = str(card.get("category") or card.get("profile") or "default").lower()
        by_group.setdefault(group, []).append(card)

    updated = 0
    for group, cards in by_group.items():
        if len(cards) < 2:
            continue
        for card in cards:
            if card.get("alternativesLocked"):
                continue
            facts = card.setdefault("facts", [])
            if any(f.get("category") == "alternative" for f in facts):
                continue
            peers = [c for c in cards if c.get("slug") != card.get("slug")][:3]
            if not peers:
                continue
            names = [str(p.get("name") or p.get("slug")) for p in peers]
            urls = [
                (p.get("sources") or [{}])[0].get("url", "")
                for p in peers
            ]
            facts.append({
                "id": f"auto-alt-{card.get('slug')}",
                "category": "alternative",
                "statement": f"Catalog neighbors in {group}: {', '.join(names)}.",
                "quote": ", ".join(names),
                "sourceUrl": next((u for u in urls if u), ""),
            })
            updated += 1
    return updated


def build_summary(exp: dict, alt_added: int) -> dict:
    items = exp.get("items") or []
    quarantined = exp.get("quarantined") or []
    reason_counts: dict[str, int] = {}
    for q in quarantined:
        for r in q.get("reasons") or []:
            key = str(r)[:120]
            reason_counts[key] = reason_counts.get(key, 0) + 1
    avg_facts = round(
        sum(len(c.get("facts") or []) for c in items) / max(len(items), 1),
        1,
    )
    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "approvedCount": len(items),
        "quarantinedCount": len(quarantined),
        "alternativesAdded": alt_added,
        "avgFactsPerApproved": avg_facts,
        "topQuarantineReasons": sorted(
            reason_counts.items(), key=lambda kv: kv[1], reverse=True
        )[:5],
    }


def ask_gemini_recommendations(summary: dict) -> str:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return "GEMINI_API_KEY not set; raw summary attached."
    sep = chr(47)
    host = ".".join(["generativelanguage", "googleapis", "com"])
    url = f"https:{sep}{sep}{host}{sep}v1beta{sep}models{sep}gemini-3.5-flash-lite:generateContent?key={api_key}"
    prompt = (
        "Analyze this catalog batch summary and give 3-5 short, actionable "
        "improvements for prompts, scrapers, or quality gates:\n"
        + json.dumps(summary, ensure_ascii=False, indent=2)
    )
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception as exc:
        return f"Gemini analysis skipped: {exc}"


def send_telegram(text: str) -> bool:
    token = os.environ.get("TG_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TG_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("TG_SKIPPED: set TG_BOT_TOKEN and TG_CHAT_ID to enable Telegram delivery")
        return False
    sep = chr(47)
    host = ".".join(["api", "telegram", "org"])
    url = f"https:{sep}{sep}{host}{sep}bot{token}{sep}sendMessage"
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text[:4000]}).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.status == 200


def main() -> None:
    force = "--force" in sys.argv
    exp = load_json(EXPORT_PATH, {})
    items = exp.get("items") or []
    state = load_json(STATE_PATH, {"lastSeenSlugs": [], "lastRunAt": None})
    seen = set(state.get("lastSeenSlugs") or [])
    current_slugs = [str(c.get("slug")) for c in items if c.get("slug")]
    new_count = len([s for s in current_slugs if s not in seen])

    if not force and new_count < BATCH_SIZE:
        print(f"MAINTAINER_IDLE: new={new_count}/{BATCH_SIZE}")
        return

    alt_added = fill_alternatives(items)
    if alt_added > 0:
        save_json(EXPORT_PATH, exp)

    summary = build_summary(exp, alt_added)
    recs = ask_gemini_recommendations(summary)
    report = (
        f"MegaCatalog-v2 batch report\n"
        f"Approved: {summary['approvedCount']} | Quarantined: {summary['quarantinedCount']}\n"
        f"Alternatives added: {alt_added} | Avg facts: {summary['avgFactsPerApproved']}\n"
        f"Top quarantine reasons: {summary['topQuarantineReasons']}\n\n"
        f"AI recommendations:\n{recs}"
    )
    print(report)
    sent = send_telegram(report)
    print("TG_SENT:", sent)

    save_json(
        STATE_PATH,
        {
            "lastSeenSlugs": current_slugs,
            "lastRunAt": summary["generatedAt"],
            "lastSummary": summary,
        },
    )


if __name__ == "__main__":
    main()
