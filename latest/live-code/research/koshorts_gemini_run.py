from __future__ import annotations
import json
import os
import re
import urllib.request
from datetime import datetime, timezone, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse
from research.research_engine import build_dossier, export_store_bundle, write_dossier

MODEL = "gemini-3.5-flash-lite"
URLS = ["https://koshorts.vercel.app/", "https://t.me/remtex_shorts_ai_bot"]
ITEM_ID = "koshorts-ai-studio"
ITEM_NAME = "KoShorts AI Studio"
MAX_BYTES = 1_500_000

class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "svg"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            value = re.sub(r"\s+", " ", data).strip()
            if value:
                self.parts.append(value)

def fetch_page(url):
    request = urllib.request.Request(url, headers={
        "User-Agent": "MegaCatalog-v2-ResearchCollector/1.0",
        "Accept": "text/html,application/xhtml+xml,text/plain"
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        content_type = response.headers.get_content_type()
        if content_type not in {"text/html", "application/xhtml+xml", "text/plain"}:
            raise RuntimeError("Unsupported content type: " + content_type)
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise RuntimeError("Source exceeds 1.5 MB: " + url)
        body = data.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
        final_url = response.geturl()

    if content_type == "text/plain":
        text = re.sub(r"\s+", " ", body).strip()
    else:
        parser = TextExtractor()
        parser.feed(body)
        text = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()

    if not text:
        raise RuntimeError("No readable text extracted: " + final_url)

    return {
        "url": final_url,
        "text": text,
        "content_type": content_type,
        "bytes": len(data)
    }

def ask_gemini(material):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not available")

    prompt = """
Ты — исследовательский аналитик MegaCatalog.
Проанализируй все предоставленные материалы.
Извлекай только атомарные утверждения, прямо подтверждаемые текстом.
Не додумывай и не используй внешние знания.

Верни только JSON:
{"claims":[
 {"category":"capability|limit|pricing|audience|alternative|caveat",
  "statement":"Краткое точное утверждение на русском",
  "source_url":"полный URL источника",
  "quote":"дословная непрерывная цитата из текста источника",
  "volatile":true}
]}

У каждого утверждения должен быть один source_url и одна дословная quote.
Не создавай утверждения без прямой цитаты.
Не считай рекламные обещания доказательством фактической эффективности.
Не выдавай слова владельца за независимую проверку.
Если раздел не покрыт источниками, не заполняй его.
Не добавляй Markdown.

МАТЕРИАЛЫ:
""" + json.dumps(material, ensure_ascii=False)

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 8192,
            "responseMimeType": "application/json"
        }
    }

    request = urllib.request.Request(
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + MODEL + ":generateContent",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": key
        },
        method="POST"
    )

    with urllib.request.urlopen(request, timeout=180) as response:
        result = json.loads(response.read().decode("utf-8"))

    answer = result["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(answer), result.get("usageMetadata", {})


def main():
    fetched_at = (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )

    pages = [fetch_page(url) for url in URLS]
    material = [
        {
            "url": page["url"],
            "content_type": page["content_type"],
            "text": page["text"]
        }
        for page in pages
    ]

    ai_result, usage = ask_gemini(material)

    allowed = {
        "capability", "limit", "pricing",
        "audience", "alternative", "caveat"
    }
    by_url = {page["url"]: page for page in pages}
    snippets_by_url = {page["url"]: [] for page in pages}
    accepted = []

    for claim in ai_result.get("claims", []):
        if not isinstance(claim, dict):
            continue

        category = claim.get("category")
        url = claim.get("source_url")
        quote = claim.get("quote")
        statement = claim.get("statement")

        if category not in allowed or url not in by_url:
            continue
        if not isinstance(quote, str) or not isinstance(statement, str):
            continue

        quote = re.sub(r"\s+", " ", quote).strip()
        statement = statement.strip()

        if len(quote) < 10 or len(statement) < 5:
            continue
        if quote not in by_url[url]["text"]:
            continue

        if quote not in snippets_by_url[url]:
            snippets_by_url[url].append(quote)

        accepted.append({
            "category": category,
            "statement": statement,
            "source_url": url,
            "quote": quote,
            "volatile": bool(
                claim.get("volatile", category in {"pricing", "limit"})
            )
        })

    raw_sources = []
    for page in pages:
        host = urlparse(page["url"]).netloc.lower()
        excerpts = snippets_by_url[page["url"]]

        if not excerpts:
            excerpts = [page["text"][:12000]]

        raw_sources.append({
            "url": page["url"],
            "type": "official",
            "publisher": host,
            "publishedAt": None,
            "context": (
                "Public webpage fetched by MegaCatalog. "
                "AI-generated claims remain unverified."
            ),
            "snippets": [
                {
                    "excerpt": excerpt,
                    "locator": "Gemini-selected quote; exact substring of fetched page text"
                }
                for excerpt in excerpts if len(excerpt) >= 10
            ]
        })

    review_after = (
        datetime.now(timezone.utc).date() + timedelta(days=30)
    ).isoformat()

    base = build_dossier(
        item_id=ITEM_ID,
        item_name=ITEM_NAME,
        item_kind="ai_service",
        raw_sources=raw_sources,
        candidate_claims=[],
        fetched_at=fetched_at,
        review_after=review_after,
        ai_quota=0,
        ai_requested=False
    )

    evidence_by_pair = {
        (e["sourceId"], e["excerpt"]): e["id"]
        for e in base["evidence"]
    }
    source_by_url = {
        source["url"]: source["id"]
        for source in base["sources"]
    }

    candidate_claims = []
    for claim in accepted:
        source_id = source_by_url.get(claim["source_url"])
        evidence_id = evidence_by_pair.get(
            (source_id, claim["quote"])
        )
        if evidence_id:
            candidate_claims.append({
                "category": claim["category"],
                "statement": claim["statement"],
                "evidenceIds": [evidence_id],
                "volatile": claim["volatile"]
            })

    dossier = build_dossier(
        item_id=ITEM_ID,
        item_name=ITEM_NAME,
        item_kind="ai_service",
        raw_sources=raw_sources,
        candidate_claims=candidate_claims,
        fetched_at=fetched_at,
        review_after=review_after,
        ai_quota=0,
        ai_requested=False
    )

    bundle = export_store_bundle(dossier)

    root = (
        Path(os.environ["LOCALAPPDATA"])
        / "MegaCatalog-v2"
        / "research"
        / ITEM_ID
        / "gemini-runs"
        / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    )
    root.mkdir(parents=True, exist_ok=False)

    write_dossier(root / "stage4-dossier.json", dossier)

    (root / "evidence-store-bundle.json").write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8"
    )
    (root / "source-materials.json").write_text(
        json.dumps(material, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8"
    )

    claims = dossier["candidateClaims"]
    report = {
        "model": MODEL,
        "fetched_at": fetched_at,
        "sources": [
            {
                "url": page["url"],
                "characters": len(page["text"]),
                "bytes": page["bytes"]
            }
            for page in pages
        ],
        "gemini_usage": usage,
        "gemini_claims_returned": len(ai_result.get("claims", [])),
        "claims_accepted_after_exact_quote_check": len(claims),
        "evidence_count": len(dossier["evidence"]),
        "missing_sections": dossier["evidenceCoverage"]["missingSections"],
        "publishable": dossier["publishable"],
        "all_claims_pending": all(
            claim["status"] == "pending" for claim in claims
        ),
        "output": str(root)
    }

    (root / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
