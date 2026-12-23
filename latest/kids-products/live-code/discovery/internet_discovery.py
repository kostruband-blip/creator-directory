"""Gemini-based internet candidate discovery for MegaCatalog.

Discovery proposes candidates; it does not verify claims or publish cards.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from discovery.candidate_queue import CandidateQueue, canonicalize_url
from research.gemini_dispatcher import generate_content


CATEGORIES = {
    "editing": {
        "label": "video editing",
        "item_kind": "tool",
        "description": "Online and desktop video editing software for creators.",
    },
    "captions": {
        "label": "subtitles and transcription",
        "item_kind": "ai_service",
        "description": "Subtitle generation, transcription and captioning services.",
    },
    "translation": {
        "label": "translation and dubbing",
        "item_kind": "ai_service",
        "description": "AI video translation, dubbing and voiceover services.",
    },
    "thumbnails": {
        "label": "thumbnails and cover generation",
        "item_kind": "ai_service",
        "description": "AI thumbnail, cover and image generation tools for creators.",
    },
    "analytics": {
        "label": "creator analytics",
        "item_kind": "tool",
        "description": "YouTube and social media channel analytics tools.",
    },
    "publishing": {
        "label": "publishing and scheduling",
        "item_kind": "automation_platform",
        "description": "Social media scheduling and autopublishing platforms.",
    },
    "automation": {
        "label": "workflow automation",
        "item_kind": "automation_platform",
        "description": "No-code workflow automation platforms for creators and small teams.",
    },
    "storage": {
        "label": "media storage and file transfer",
        "item_kind": "tool",
        "description": "Cloud media storage and large-file transfer services.",
    },
}



NON_OFFICIAL_HOSTS = {
    "gumroad.com", "appsumo.com", "producthunt.com",
    "g2.com", "capterra.com", "trustradius.com",
    "getapp.com", "alternativeto.net", "futurepedia.io",
    "toolify.ai", "theresanaiforthat.com",
    "sourceforge.net", "softonic.com", "codecanyon.net",
    "themeforest.net", "envato.com", "creativemarket.com",
    "lemonsqueezy.com", "patreon.com", "ko-fi.com",
    "buymeacoffee.com", "itch.io",
}


def official_homepage_url(url):
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().removeprefix("www.")
        if parts.scheme.lower() != "https" or not host:
            return False, "HTTPS homepage required"
        for blocked in NON_OFFICIAL_HOSTS:
            if host == blocked or host.endswith("." + blocked):
                return False, "third-party marketplace or directory host"
        path = (parts.path or "/").lower()
        if any(x in path for x in (
            "/l/", "/marketplace/", "/reviews/", "/alternatives/"
        )):
            return False, "marketplace, review or listing path"
        return True, None
    except (TypeError, ValueError):
        return False, "invalid URL"

def normalize_name(value):
    return re.sub(r"[^a-z0-9а-яё]+", "", str(value or "").lower())


def domain_of(value):
    try:
        return (urlsplit(value).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def slugify(value):
    value = str(value or "").lower().strip()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")[:70] or "candidate"


def parse_candidates(text):
    """Parse Gemini JSON array/object; reject malformed or non-object entries."""
    if not isinstance(text, str) or not text.strip():
        return []

    value = text.strip()
    value = re.sub(r"^\s*```(?:json)?\s*", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\s*```\s*$", "", value)

    try:
        data = json.loads(value)
    except json.JSONDecodeError:
        start = value.find("[")
        end = value.rfind("]")
        if start < 0 or end <= start:
            start = value.find("{")
            end = value.rfind("}")
        if start < 0 or end <= start:
            return []
        try:
            data = json.loads(value[start:end + 1])
        except json.JSONDecodeError:
            return []

    if isinstance(data, dict):
        data = data.get("candidates", data.get("tools", data.get("items", [])))

    if not isinstance(data, list):
        return []

    return [item for item in data if isinstance(item, dict)]


def build_prompt(count, category, exclude_names, exclude_domains, custom_query=None):
    spec = CATEGORIES[category]
    names = sorted(exclude_names)[:250]
    domains = sorted(exclude_domains)[:250]

    focus = custom_query or spec["description"]

    return f"""
You are discovering real software products and online services for a
carefully researched directory for video creators and small teams.

Find {count} NEW and DISTINCT currently operating products.
Category: {spec["label"]}.
Research focus: {focus}

OFFICIAL WEBSITE REQUIREMENTS:
- Return only the primary website operated by the product's developer or company.
- Never return a marketplace, reseller, app store, product directory,
  review website, affiliate page, checkout page or purchase listing.
- Do not use Gumroad, AppSumo, Product Hunt, G2, Capterra or similar sites.
- Prefer the product's own root domain and its official product homepage.
- If you cannot identify the developer's primary domain with confidence,
  omit the candidate rather than guessing.
- A working URL alone does not prove that it is the official website.

Return ONLY a valid JSON array. Each element must have:
- name: official product name
- url: official product homepage, absolute HTTPS URL
- description: concise factual description
- pricing: short pricing model summary, or "unknown"
- tags: array of 3-8 short tags
- telegram: official Telegram URL if clearly known, otherwise empty string

Rules:
1. Suggest real products, not generic ideas, articles, directories or tutorials.
2. Use the product's own official homepage, not review sites or affiliate pages.
3. Do not invent URLs. If unsure about the official URL, omit that candidate.
4. Do not invent pricing. Use "unknown" if uncertain.
5. Do not include products from the exclusion lists.
6. Prefer distinct products, not alternate pages of the same service.
7. Do not claim that a product was independently verified.
8. Focus on products relevant to creators and small teams.
9. Return fewer candidates rather than padding the list with guesses.

Excluded product names:
{json.dumps(names, ensure_ascii=False)}

Excluded domains:
{json.dumps(domains, ensure_ascii=False)}

Expected JSON shape:
[
  {{
    "name": "Product",
    "url": "https://official.example/",
    "description": "What the product does",
    "pricing": "Free tier and paid plans, or unknown",
    "tags": ["video", "creator", "editing"],
    "telegram": ""
  }}
]
""".strip()


def check_url(url, timeout=15):
    """Check reachability only; this does not establish official ownership."""
    headers = {
        "User-Agent": "MegaCatalog-Discovery/1.0",
        "Accept": "text/html,application/xhtml+xml,*/*",
    }

    for method in ("HEAD", "GET"):
        request = Request(url, headers=headers, method=method)
        try:
            with urlopen(request, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                final_url = response.geturl()
                if status < 400 and urlsplit(final_url).scheme == "https":
                    return {
                        "ok": True,
                        "status": status,
                        "final_url": final_url,
                    }
                return {"ok": False, "status": status, "error": "HTTP status"}
        except HTTPError as exc:
            if method == "HEAD" and exc.code in (403, 405, 501):
                continue
            return {"ok": False, "status": exc.code, "error": str(exc)[:300]}
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            if method == "HEAD":
                continue
            return {"ok": False, "status": None, "error": str(exc)[:300]}

    return {"ok": False, "status": None, "error": "URL check failed"}


def existing_values(queue):
    names = set()
    domains = set()
    urls = set()

    for item in queue.list_items():
        name = normalize_name(item.get("name"))
        domain = domain_of(item.get("url", ""))
        try:
            canonical = canonicalize_url(item.get("url", ""))
        except (ValueError, TypeError):
            canonical = ""

        if name:
            names.add(name)
        if domain:
            domains.add(domain)
        if canonical:
            urls.add(canonical)

    return names, domains, urls


def discover(category, limit=1, custom_query=None, dry_run=False):
    if category not in CATEGORIES:
        raise ValueError("Unknown category: " + str(category))
    if not isinstance(limit, int) or limit < 1 or limit > 10:
        raise ValueError("limit must be between 1 and 10")

    queue = CandidateQueue()
    known_names, known_domains, known_urls = existing_values(queue)

    added = []
    rejected = []
    rounds = 0

    while len(added) < limit and rounds < 3:
        rounds += 1
        remaining = limit - len(added)

        prompt = build_prompt(
            remaining,
            category,
            known_names,
            known_domains,
            custom_query,
        )

        result = generate_content(
            prompt,
            system_instruction=(
                "Return only valid JSON. Do not fabricate products, URLs, "
                "pricing, or evidence. Prefer an empty result to guesses."
            ),
            temperature=0.2,
            max_output_tokens=4096,
        )

        candidates = parse_candidates(result.get("text", ""))
        if not candidates:
            rejected.append({
                "reason": "Gemini response contained no valid JSON candidates",
                "round": rounds,
                "model": result.get("model"),
            })
            continue

        for raw in candidates:
            if len(added) >= limit:
                break

            name = str(raw.get("name", "")).strip()
            url = str(raw.get("url", "")).strip()

            if not name or len(name) > 120:
                rejected.append({"name": name, "reason": "invalid name"})
                continue

            try:
                parts = urlsplit(url)
                if parts.username or parts.password:
                    raise ValueError("URL credentials are not allowed")
                canonical = canonicalize_url(url)
            except (ValueError, TypeError):
                rejected.append({"name": name, "reason": "invalid HTTPS URL"})
                continue

            official_ok, official_reason = official_homepage_url(url)
            if not official_ok:
                rejected.append({
                    "name": name,
                    "reason": official_reason,
                    "url": url,
                })
                continue

            name_key = normalize_name(name)
            domain = domain_of(url)

            if canonical in known_urls:
                rejected.append({"name": name, "reason": "duplicate URL"})
                continue
            if name_key in known_names:
                rejected.append({"name": name, "reason": "duplicate name"})
                continue
            if domain in known_domains:
                rejected.append({"name": name, "reason": "duplicate domain"})
                continue

            site_check = check_url(url)
            if not site_check["ok"]:
                rejected.append({
                    "name": name,
                    "reason": "homepage unavailable",
                    "details": site_check,
                })
                continue

            spec = CATEGORIES[category]
            description = str(raw.get("description", "")).strip()[:2000]
            pricing = str(raw.get("pricing", "unknown")).strip()[:500]
            tags = raw.get("tags", [])
            if not isinstance(tags, list):
                tags = []
            tags = [
                str(tag).strip()[:50]
                for tag in tags
                if str(tag).strip()
            ][:12]

            telegram = str(raw.get("telegram", "")).strip()
            if telegram and not (
                telegram.startswith("https://t.me/")
                or telegram.startswith("https://telegram.me/")
            ):
                telegram = ""

            item_id = slugify(name)
            source_record = {
                "id": item_id,
                "name": name,
                "url": url,
                "item_kind": spec["item_kind"],
                "category": category,
                "desc_ru": description,
                "pricing_ru": pricing,
                "tags": tags,
                "tg": telegram or None,
            }

            discovered_data = {
                "source_record": source_record,
                "discovery": {
                    "method": "gemini_generate_content",
                    "model": result.get("model"),
                    "category": category,
                    "suggested_description": description,
                    "suggested_pricing": pricing,
                    "suggested_tags": tags,
                    "homepage_check": site_check,
                    "discovered_at": int(time.time()),
                    "verification_status": "unverified",
                },
            }

            if dry_run:
                outcome = {
                    "created": False,
                    "dry_run": True,
                    "name": name,
                    "url": url,
                    "item_kind": spec["item_kind"],
                    "homepage_check": site_check,
                }
            else:
                outcome = queue.enqueue(
                    url=url,
                    name=name,
                    origin="gemini_internet_discovery",
                    discovered_data=discovered_data,
                )

            if outcome.get("created") or dry_run:
                added.append(outcome)
                known_names.add(name_key)
                known_domains.add(domain)
                known_urls.add(canonical)
            else:
                rejected.append({"name": name, "reason": "already in queue"})

    return {
        "category": category,
        "requested": limit,
        "added": len(added),
        "rounds": rounds,
        "dry_run": dry_run,
        "candidates": added,
        "rejected": rejected,
        "queue_stats": queue.stats(),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Discover new MegaCatalog candidates using the existing Gemini dispatcher"
    )
    parser.add_argument(
        "--category",
        required=True,
        choices=sorted(CATEGORIES),
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=1,
        help="Maximum candidates to enqueue (default: 1, maximum: 10)",
    )
    parser.add_argument("--query", default=None)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Discover and validate candidates without adding them to the queue",
    )
    args = parser.parse_args()

    try:
        result = discover(
            category=args.category,
            limit=args.limit,
            custom_query=args.query,
            dry_run=args.dry_run,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(
            json.dumps(
                {"ok": False, "error": str(exc)},
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
