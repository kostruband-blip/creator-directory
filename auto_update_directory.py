#!/usr/bin/env python3
"""
Auto-expands tools.json with new real AI tools / Telegram bots for video creators.

Pipeline:
  1. read tools.json, collect existing domains + names (duplicate protection)
  2. ask Gemini for candidates via core/gemini.py (models read from the API, ring of key x model cells, pauses)
  3. validate schema, drop duplicates, open every link (answers, HTML, not parked, mentions the name:
     core/factory.py open_page - the same check as the catalog factory)
  4. append to tools.json, rebuild SEO layer (index.html prerender, sitemap.xml)
  5. send a report to Telegram

Standard library only — no pip install needed.

Env:
  GEMINI_API_KEY, GEMINI_API_KEY_2, GEMINI_API_KEY_3   at least one is required
  COUNT                how many tools to add (default 6)
  TARGET_CATEGORY      any | shorts | captions | dubbing | thumbnails | analytics | telegram |
                       ideas | script | visuals | editing | publish | money
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID                 optional report
  SITE_URL             used by build_seo.py

CLI:
  python auto_update_directory.py --count 6 --category any [--dry-run] [--no-notify] [--no-outreach]
The workflow (auto_update.yml) opens a pull request with the result; nothing is published before it is merged.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

from validate_tools import (
    CATEGORIES, load_catalog, normalize_domain, normalize_name,
    save_catalog, slugify, validate_catalog, validate_tool,
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36 CreatorDirectoryBot/1.0"
)
MAX_ROUNDS = 4


def log(msg: str) -> None:
    print(msg, flush=True)


def _post_json(url: str, payload: dict, headers: dict, timeout: int = 90) -> tuple[int, str]:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        return 0, str(err)


# --------------------------------------------------------------------------- Gemini (core/gemini.py)

class GeminiError(RuntimeError):
    pass


_GEMINI = None


def gemini_keys() -> list[str]:
    from core.gemini import keys_from_env
    return keys_from_env()


def ask_gemini(prompt: str) -> str:
    """One answer from the shared Gemini ring: no static model list, paused cells are skipped (core/gemini.py)."""
    global _GEMINI
    from core.gemini import Gemini
    try:
        if _GEMINI is None:
            _GEMINI = Gemini()
        text = _GEMINI.generate(prompt, temperature=0.7)
        log(f"  gemini: OK via {_GEMINI.used[-1] if _GEMINI.used else '?'}")
        return text
    except Exception as err:  # core.gemini.GeminiError: no keys, every cell paused, no answer
        raise GeminiError(str(err)) from err


def build_prompt(n: int, category: str, exclude_names: list[str], exclude_domains: list[str]) -> str:
    cat_rule = (
        f'All tools MUST have category "{category}".' if category != "any"
        else f"Spread tools across categories: {', '.join(CATEGORIES)}."
    )
    return f"""You are a researcher for CreatorDirectory, a curated catalog of AI tools and Telegram bots
for YouTube, TikTok, Instagram Reels and Telegram channel creators.

Return {n} REAL, currently operating products that are NOT in the exclusion lists.
Only include products you are confident exist, with their official https homepage.
Never invent products or URLs. Prefer well-known, actively maintained tools.

Category meanings:
- shorts: AI clipping / repurposing long videos into Shorts, Reels, TikToks; short-form editors
- captions: automatic subtitles and caption styling
- dubbing: AI dubbing, voice cloning, voiceover, video translation
- thumbnails: thumbnail / cover generation, image editing for thumbnails, A/B tests
- analytics: YouTube / TikTok / Instagram analytics, SEO, research, scheduling with analytics
- telegram: Telegram bots and services for channel owners (analytics, ads, posting, monetization)
- ideas: video ideas, niche and trend research, keyword research for YouTube
- script: AI writing assistants for research, outlines, hooks, scripts, translation and editing
- visuals: AI video and image generators, stock footage, images and music libraries for b-roll
- editing: video editors and script-to-video generators (assemble voice, visuals and captions)
- publish: scheduling, cross-posting and pipeline automation (n8n, Make, Zapier style tools, content tables)
- money: monetization platforms: affiliate networks, sponsorship marketplaces, memberships, tips, digital products
{cat_rule}
Never include products or companies from Russia or Belarus, and never sites on .ru, .by or .su domains.

Exclude these names: {json.dumps(exclude_names, ensure_ascii=False)}
Exclude these domains: {json.dumps(exclude_domains)}

Output ONLY a JSON array. Each item must have exactly these keys:
{{
  "name": "Product name (latin)",
  "category": "one of {list(CATEGORIES)}",
  "pricing_type": "free | freemium | paid",
  "pricing_en": "short price line in English, max 60 chars",
  "pricing_ru": "the same in Russian",
  "pricing_uk": "the same in Ukrainian",
  "desc_en": "2-3 sentences in English: what pain it solves and who it is for (120-380 chars, no Cyrillic)",
  "desc_ru": "the same description in natural Russian",
  "desc_uk": "the same description in natural Ukrainian",
  "tags": ["3-7 lowercase english keywords"],
  "url": "https://official-site",
  "tg": "https://t.me/BotName or empty string if there is no official Telegram bot"
}}"""


# never added: Russian / Belarusian sites (the products themselves are excluded in the prompt)
BLOCKED_TLDS = (".ru", ".by", ".su", ".xn--p1ai")


def parse_candidates(text: str) -> list[dict]:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\[.*\]", text, re.S)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []
    if isinstance(data, dict):
        data = data.get("tools") or data.get("items") or []
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


# --------------------------------------------------------------------------- URL checks

def check_url(url: str, name: str = "") -> tuple[bool, str]:
    """The catalog factory check: the page answers, is HTML, is not parked / for sale and mentions the name."""
    from core.factory import check_url as page_check
    ok, final, why = page_check(url, name or url)
    return ok, (final if ok else why)


def check_tg(url: str) -> bool:
    """t.me answers 200 even for unknown names; a real bot/channel page has a title block."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read(200_000).decode("utf-8", "replace")
            return resp.status < 400 and "tgme_page_title" in body
    except Exception:  # noqa: BLE001
        return False


# --------------------------------------------------------------------------- Telegram report

def notify_telegram(text: str) -> None:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        log("telegram: TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set, report skipped")
        return
    status, body = _post_json(
        f"https://api.telegram.org/bot{token}/sendMessage",
        {"chat_id": chat, "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": True},
        {}, timeout=20,
    )
    log("telegram: report sent" if status == 200 else f"telegram: failed {status} {body[:200]}")


def html_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# --------------------------------------------------------------------------- main logic

def prepare(raw: dict, category: str, used_ids: set[str]) -> dict:
    """Map a Gemini candidate to our strict schema."""
    name = str(raw.get("name", "")).strip()
    tool = {
        "id": "",
        "name": name,
        "category": str(raw.get("category", "")).strip().lower(),
        "featured": False,
        "pricing_type": str(raw.get("pricing_type", "")).strip().lower(),
        "pricing_en": str(raw.get("pricing_en", "")).strip(),
        "pricing_ru": str(raw.get("pricing_ru", "")).strip(),
        "pricing_uk": str(raw.get("pricing_uk", "")).strip(),
        "desc_en": str(raw.get("desc_en", "")).strip(),
        "desc_ru": str(raw.get("desc_ru", "")).strip(),
        "desc_uk": str(raw.get("desc_uk", "")).strip(),
        "tags": [],
        "url": str(raw.get("url", "")).strip(),
        "added_at": date.today().isoformat(),
    }
    tags = raw.get("tags") if isinstance(raw.get("tags"), list) else []
    clean_tags: list[str] = []
    for tag in tags:
        tg = re.sub(r"[^a-z0-9 ./+#-]", "", str(tag).lower()).strip()[:31]
        if tg and tg not in clean_tags:
            clean_tags.append(tg)
    tool["tags"] = clean_tags[:7]
    tg_link = str(raw.get("tg") or "").strip()
    if tg_link.startswith("https://t.me/"):
        tool["tg"] = tg_link
    if category != "any":
        tool["category"] = tool["category"] if tool["category"] == category else ""

    base = slugify(name)
    slug, i = base, 2
    while slug in used_ids:
        slug, i = f"{base}-{i}", i + 1
    tool["id"] = slug
    return tool


def run(count: int, category: str, dry_run: bool) -> tuple[list[dict], list[str]]:
    data = load_catalog()
    tools = data["tools"]
    domains = {normalize_domain(t["url"]) for t in tools}
    domains |= {normalize_domain(t["tg"]) for t in tools if t.get("tg")}
    names = {normalize_name(t["name"]) for t in tools}
    ids = {t["id"] for t in tools}
    added: list[dict] = []
    rejected: list[str] = []
    rejected_names: list[str] = []

    for rnd in range(1, MAX_ROUNDS + 1):
        need = count - len(added)
        if need <= 0:
            break
        ask = min(10, need * 2 + 1)  # ask for extra candidates: some will fail checks
        log(f"\nRound {rnd}: requesting {ask} candidates (category={category})")
        prompt = build_prompt(
            ask, category,
            sorted({t["name"] for t in tools} | {t["name"] for t in added} | set(rejected_names)),
            sorted(domains),
        )
        try:
            candidates = parse_candidates(ask_gemini(prompt))
        except GeminiError as err:
            log(f"  {err}")
            break
        log(f"  got {len(candidates)} candidates")

        for raw in candidates:
            if len(added) >= count:
                break
            tool = prepare(raw, category, ids)
            label = tool["name"] or "<no name>"
            if tool["name"]:
                rejected_names.append(tool["name"])  # never ask for the same candidate twice
            if not tool["url"].startswith("https://"):
                rejected.append(f"{label}: no https url")
                continue
            dom = normalize_domain(tool["url"])
            if dom.split("/")[0].endswith(BLOCKED_TLDS):
                rejected.append(f"{label}: blocked domain ({dom})")
                continue
            if dom in domains or normalize_name(tool["name"]) in names:
                rejected.append(f"{label}: duplicate ({dom})")
                continue
            errs = validate_tool(tool)
            if errs:
                rejected.append(f"{label}: schema - {errs[0]}")
                continue
            ok, info = check_url(tool["url"], tool["name"])
            if not ok:
                rejected.append(f"{label}: url check failed ({info})")
                continue
            if tool.get("tg") and not check_tg(tool["tg"]):
                log(f"  {label}: tg link not verified, dropping tg field")
                tool.pop("tg")
            log(f"  + {label} [{tool['category']}] {tool['url']} ({info})")
            added.append(tool)
            domains.add(dom)
            names.add(normalize_name(tool["name"]))
            ids.add(tool["id"])

    for r in rejected:
        log(f"  - rejected {r}")

    if added and not dry_run:
        data["tools"] = tools + added  # appended after existing items -> KoShorts stays #1
        data["updated_at"] = date.today().isoformat()
        errs = validate_catalog(data)
        if errs:
            raise SystemExit("Catalog became invalid, nothing saved:\n" + "\n".join(errs))
        save_catalog(data)
        import build_seo  # local module
        build_seo.main()
        log(f"\nSaved {len(added)} new tool(s) to tools.json (total {len(data['tools'])})")
    elif dry_run:
        log("\nDry run: tools.json not modified")
        log(json.dumps(added, ensure_ascii=False, indent=2))
    return added, rejected


def report(added: list[dict], rejected: list[str], category: str, total_before: int) -> str:
    lines = [f"<b>CreatorDirectory auto-update</b> ({date.today().isoformat()})", f"Category: {html_escape(category)}"]
    if added:
        lines.append(f"Added {len(added)} tool(s), catalog size: {total_before + len(added)}")
        for t in added:
            lines.append(f"• <b>{html_escape(t['name'])}</b> [{t['category']}, {t['pricing_type']}]\n  {html_escape(t['url'])}")
    else:
        lines.append("No new tools were added this run.")
    if rejected:
        lines.append(f"Rejected candidates: {len(rejected)}")
        lines += [f"  – {html_escape(r)}" for r in rejected[:8]]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--count", type=int, default=int(os.environ.get("COUNT") or 6))
    parser.add_argument("--category", default=(os.environ.get("TARGET_CATEGORY") or "any").lower())
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-notify", action="store_true")
    parser.add_argument("--no-outreach", action="store_true",
                        help="do not prepare outreach now (the PR is not merged yet; Thursday's outreach run picks them up)")
    args = parser.parse_args()

    count = max(1, min(args.count, 20))
    category = args.category if args.category in CATEGORIES else "any"
    if not gemini_keys():
        log("ERROR: set at least GEMINI_API_KEY (GitHub -> Settings -> Secrets and variables -> Actions)")
        return 1

    total_before = len(load_catalog()["tools"])
    added, rejected = run(count, category, args.dry_run)
    text = report(added, rejected, category, total_before)

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(re.sub(r"<[^>]+>", "", text).replace("\n", "  \n") + "\n")
    if not args.no_notify and not args.dry_run:
        notify_telegram(text)
        # Semi-automatic outreach: contacts + ready message for every new tool -> your Telegram
        if added and not args.no_outreach:
            try:
                import outreach
                outreach.cmd_prepare(argparse.Namespace(ids=",".join(t["id"] for t in added), next=None,
                                                        new=False, dry_run=False))
            except Exception as exc:  # noqa: BLE001 - outreach must never break the catalog update
                log(f"outreach: skipped ({exc})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
