#!/usr/bin/env python3
"""Rebuild the CreatorDirectory SEO layer - kept under its old name for workflows, scripts and habits.

    python build_seo.py
    SITE_URL=https://your-domain.com python build_seo.py

The build itself lives in build_site.py (CreatorDirectory on the shared core/, step 8 of docs/core.md):
index.html blocks, /tools/<id>/ + /best/<slug>/ pages in EN/RU/UA, sitemap.xml, robots.txt.
Texts: i18n.json, collections: collections.json, settings + monetization: site.json.
"""
import build_site


def main() -> None:
    build_site.main()


if __name__ == "__main__":
    main()
