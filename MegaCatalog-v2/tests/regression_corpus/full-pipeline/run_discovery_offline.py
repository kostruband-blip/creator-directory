"""Offline-прогон Discovery на реальных данных Corpus V1 (§9 ТЗ).

Для каждой из 6 kids-products-карточек:
1. Загружает сохранённые сырые данные (source-materials.json).
2. Запускает DiscoveryEngine с fetch-mock, реплицирующим saved pages.
3. Сохраняет отчёт Discovery (inventory, attempts, sources, report).

Не выполняет новых HTTP-запросов и Gemini-вызовов: используется только
сохранённые сырые данные corpus.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "MegaCatalog-v2"))

from discovery.discovery_engine import DiscoveryEngine
from discovery.page_classifier import classify_page
from discovery.fetch_attempts import AttemptLog
from discovery.url_inventory import UrlInventory

CORPUS_RAW = ROOT / "MegaCatalog-v2/tests/regression_corpus/raw/kids-6/20261224-155238Z"
OUT_DIR = ROOT / "MegaCatalog-v2/tests/regression_corpus/reports/discovery"

CARDS = ["abcmouse", "duolingo-abc", "minecraft", "little-passports",
         "pbs-kids-games", "qustodio"]


def load_saved_pages(card: str) -> dict:
    """Загрузить сохранённые страницы карточки (source-materials.json)."""
    card_dir = CORPUS_RAW / card
    run_dirs = sorted(card_dir.glob("gemini-runs/*"))
    pages: dict = {}
    for run_dir in run_dirs:
        sm = run_dir / "source-materials.json"
        if not sm.exists():
            continue
        for item in json.loads(sm.read_text(encoding="utf-8")):
            url = item.get("url")
            if url and url not in pages:
                pages[url] = {
                    "url": url, "final_url": url,
                    "content_type": item.get("content_type", ""),
                    "http_status": 200, "target_http_status": 200,
                    "text": item.get("text", ""), "html": "",
                }
    return pages


def run_card(card: str) -> dict:
    pages = load_saved_pages(card)
    if not pages:
        return {"card": card, "status": "BLOCKED_MISSING_RAW_DATA",
                "error": "no saved source-materials.json"}

    def fetch(url):
        return pages.get(url)

    # Доменная homepage — первый URL карточки.
    homepage = next(iter(pages), "")
    engine = DiscoveryEngine(homepage, fetch, max_pages=30)
    report = engine.run()

    # Replay-проверка сохранённых страниц (§9.4/§9.5): классификация
    # по содержимому и attempt-log — это реальная offline-проверка на
    # реальных данных, не подмена fixture'ами.
    log = AttemptLog()
    classified = []
    for url, page in pages.items():
        attempt = log.add_from_page(
            request_id="req-%s" % url[:24],
            requested_url=url, page=page,
        )
        cls = classify_page(url=url, text=page.get("text", ""))
        classified.append({
            "url": url,
            "category": cls["categories"][0],
            "categories": cls["categories"],
            "content_hash": attempt.content_hash,
            "text_length": len(page.get("text", "")),
        })

    # Saved corpus содержит только text страниц — без robots.txt,
    # sitemap.xml и HTML. Каналы discovery (A/B/C) не могут работать
    # offline без этих данных: по ТЗ §9 явно обозначаем
    # BLOCKED_MISSING_RAW_DATA вместо ложного PASS.
    missing = []
    if not any("robots.txt" in c or "sitemap" in c.lower()
               for c in pages):
        missing.append("robots.txt/sitemap (не сохранён в corpus)")
    if not any(p.get("html") for p in pages.values()):
        missing.append("HTML страниц (в corpus сохранён только text)")

    status = "BLOCKED_MISSING_RAW_DATA" if missing else "PASS"
    return {
        "card": card,
        "homepage": homepage,
        "status": status,
        "report": {
            k: v for k, v in report.__dict__.items()
            if not isinstance(v, list)
        },
        "inventory": engine.inventory.stats(),
        "attempts": engine.attempts.stats(),
        "sources": [
            {
                "source_id": s.source_id, "url": s.url,
                "category": s.category,
                "discovery_source": s.discovery_source,
                "content_hash": s.content_hash,
                "text_length": s.text_length,
            }
            for s in engine.sources
        ],
        "classified": classified,
        "attempt_log": log.stats(),
        "missing_raw_data": missing,
        "note": "offline replay на сохранённых сырых данных corpus V1; "
                "новые HTTP/Gemini-запросы не выполнялись; каналы "
                "discovery ограничены сохранившимися данными",
    }


def main() -> int:
    run_id = datetime.now(timezone.utc).strftime("discovery-%Y%m%d-%H%M%SZ")
    out_dir = OUT_DIR / run_id
    out_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for card in CARDS:
        result = run_card(card)
        results.append(result)
        (out_dir / f"{card}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        print("%-16s %-28s sources=%d unique=%d" % (
            card, result["status"],
            result.get("inventory", {}).get("unique_urls", 0),
            len(result.get("sources", []))))

    summary = {
        "run_id": run_id,
        "mode": "offline",
        "source": "Corpus V1 raw kids-6",
        "cards": results,
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    print("\nreport:", out_dir / "summary.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
