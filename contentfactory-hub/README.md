# ContentFactory Hub → moved into CreatorDirectory

In December 2026 ContentFactory Hub (https://contentfactoryhub.vercel.app) became part of
CreatorDirectory (https://creator-directory-chi.vercel.app, the repository root):

| Old address | New address |
|---|---|
| `/t/<id>/` (+ `ru/`, `uk/`) | `/tools/<id>/` (+ `ru/`, `uk/`) |
| `/stage/<stage>/` | the matching category collection `/best/<slug>/` |
| `/stack/<id>/` | `/stacks/<id>/` |
| `/best/free-tools/`, `/best/open-source/`, `/best/api-automation/` | `/best/free-ai-tools-for-creators/`, `/best/open-source-ai-tools/`, `/best/api-automation-tools/` |
| `/youtube-monetization-rules/` | the same path |

This folder now only publishes the permanent (301/308) redirects in `vercel.json`, the search-engine
verification files, `robots.txt`, the IndexNow key and the old `sitemap.xml` (so crawlers revisit
the old addresses and pick up the redirects).

**Do not delete the folder or the Vercel project `contentfactoryhub`**: the old addresses would turn into 404s.
`core/test_moved_sites.py` checks that every address of the old sitemap lands on a real CreatorDirectory page.
