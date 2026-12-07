# WedWonders — unusual wedding ideas and vendors

A static catalog that lives in the `wedding-directory/` folder of this repo and is deployed as its own Vercel project.
CreatorDirectory (repo root) is not affected: the root project ignores this folder via the root `.vercelignore`.

## Files

| File | Purpose |
|---|---|
| `vendors.json` | Vendors (id, cat, country, city, url, price, desc_en/ru/uk, plan) |
| `ideas.json` | The 6 idea categories with descriptions, prices and tips in EN/RU/UK |
| `i18n.json` | UI strings, country names and city translations (`places`) |
| `site.json` | `site_url`, `contact_email`, `github_issues`, `metrika_id` |
| `validate_vendors.py` | Checks vendors.json (schema, duplicates, languages, translations) |
| `build_site.py` | Generates all pages: `/`, `/ru/`, `/uk/`, `/ideas/<cat>/`, `/v/<id>/`, sitemap, robots |
| `assets/` | `styles.css`, `app.js` (filters, search, application form), generated `data-<lang>.js` |
| `research/vendors_raw.tsv` | Raw research notes with sources |

## Update the catalog

```bash
cd wedding-directory
python3 validate_vendors.py
python3 build_site.py          # SITE_URL=https://your.domain python3 build_site.py to override site.json
```

Commit the generated files together with the data: Vercel serves them as static files (no build step).
Do not edit generated HTML by hand.

Rules: EN fields contain no Cyrillic; UK text contains no ы/э/ъ/ё; every vendor needs a working https URL
from the vendor's own site; any new country code or city needs a translation in `i18n.json`.

## Applications from vendors

The "Apply" buttons open a form. If `site.json` → `contact_email` is set, the application opens as an email;
otherwise it opens a prefilled GitHub issue (label `wedding-vendor`). Vendor pages link to
`/?apply=top&claim=<id>` so owners can claim or upgrade their listing.

## Vercel project

- New project → same GitHub repo → Root Directory `wedding-directory`, Framework Preset "Other",
  Build Command empty (or `python3 build_site.py`), Output Directory `.`
- Settings → Git → Ignored Build Step: `git diff --quiet HEAD^ HEAD -- .`
- After choosing a domain, set `site_url` in `site.json`, rebuild and commit.
- Analytics: put a new Yandex Metrika counter ID into `site.json` → `metrika_id`.
