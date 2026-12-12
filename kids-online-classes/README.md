# KiddoLearn Online → moved into TaleNook

In December 2026 KiddoLearn Online (https://kiddolearn-online.vercel.app) became the "Online classes" section of
TaleNook (https://talenook.vercel.app, folder `kids-directory/`, data in `kids-directory/classes.json`):

| Old address | New address |
|---|---|
| `/`, `/ru/`, `/uk/` | `/classes/`, `/ru/classes/`, `/uk/classes/` |
| `/t/<id>/` (+ `ru/`, `uk/`) | `/classes/<id>/` (+ `ru/`, `uk/`) |
| `/best/<collection>/` | the same path on TaleNook |
| `/t/logika/` | `/best/coding-future/` (Logika is part of Algorithmics, founded in Russia: no longer listed) |

This folder only publishes the permanent redirects in `vercel.json`, the search-engine verification files,
`robots.txt`, the IndexNow key and the old `sitemap.xml` (so crawlers revisit the old addresses).
`site.json` keeps its `factory` block so the catalog factory never starts this topic again.

**Do not delete the folder or the Vercel project `kiddolearn-online`**: the old addresses would turn into 404s.
`core/test_moved_sites.py` checks that every address of the old sitemap lands on a real TaleNook page.
