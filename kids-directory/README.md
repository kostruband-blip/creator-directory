# TaleNook: tales, classes and growing up

Static catalog for parents: fairy tale apps, audio stories, podcasts, websites, YouTube and Telegram channels for kids aged 0-10, in English, Ukrainian and Russian, plus online classes (coding, math, English, chess, art). The classes came from KiddoLearn Online in December 2026; its old site only redirects here (`kids-online-classes/vercel.json`, checked by `core/test_moved_sites.py`). Site languages: EN (`/`), RU (`/ru/`), UA (`/uk/`).

No frameworks and no build step on the hosting side: the generated pages are committed.

## Files

| Path | What it is |
| --- | --- |
| `tales.json` | Source data: one entry per resource (type, ages, languages, platforms, price, ads, offline, descriptions in 3 languages) |
| `classes.json` | Online classes: `classes` (id, name, url, desc_en/ru/uk, subject, learning_lang, added_at, optional featured / plan) and their `collections` (rule on subject / learning_lang). Pages: `/classes/`, `/classes/<id>/`, collections under `/best/<id>/` |
| `collections.json` | Collections such as "Fairy tales in Ukrainian", each defined by a filter rule |
| `i18n.json` | UI strings for en / ru / uk |
| `site.json` | `site_url`, `contact_email`, `github_issues`, `metrika_id` |
| `validate_tales.py` | Checks `tales.json`, `collections.json` and `classes.json` (no .ru / .by / .su sites, unique collection ids) (fields, enums, translations, every collection has 3+ resources) |
| `build_site.py` | Generates `index.html`, `ru/`, `uk/`, `best/<id>/`, `t/<id>/`, `classes/`, `classes/<id>/`, `assets/data-*.js`, `sitemap.xml`, `robots.txt` |
| `assets/` | `styles.css`, `app.js` (filters, search, application form), `favicon.svg` |
| `research/make_tales.py` | One-off script that created the first `tales.json`. Do not re-run it: it overwrites manual edits |

## Update the catalog

```bash
cd kids-directory
# edit tales.json / collections.json / i18n.json
python3 validate_tales.py && python3 build_site.py
git add -A . && git commit -m "kids: update catalog"
```

Fields in `tales.json`:

- `type`: `app`, `audio`, `website`, `youtube`, `telegram`, `podcast`
- `ages`: any of `0-3`, `3-5`, `5-7`, `7-10`
- `langs`: any of `en`, `uk`, `ru`, `multi`
- `platforms`: any of `web`, `ios`, `android`, `podcast`, `youtube`, `telegram`, `device`
- `pricing`: `free`, `freemium`, `paid`, plus the human-readable `price_en` / `price_ru` / `price_uk`
- `ads`: `true`, `false` or `null` (not checked). Only `false` appears under the "No ads" filter.
- `offline`: `true` if stories can be downloaded
- `name` is the original name; `name_en` (Latin) is used on English pages
- `featured` shows the "Editor's pick" badge; `plan` `fast` / `top` is for paid listings
- `plan: "top"` (catalog leader) pins the card above everything else, in a frame with the "Catalog pick" badge. Own products, such as Moonlit Tales, use it too; paid $49 listings join the same group

Listing applications open as GitHub issues with the `kids-resource` label (or an email if `contact_email` is set). Claim link for an existing card: `/<lang>/?apply=top&claim=<id>#add`.

URL filters: `type`, `age`, `lang`, `price`, `noads=1`, `offline=1`, `q`.

## Vercel

Create a separate project from this repository:

- Root Directory: `kids-directory`
- Framework Preset: Other, Build Command empty, Output Directory empty
- Ignored Build Step: `git diff --quiet HEAD^ HEAD -- .`

If the domain differs from `https://talenook.vercel.app`, change `site_url` in `site.json` and rebuild (canonical links, hreflang and the sitemap use it).
