"""Shared engine for the catalog sites (kids-directory, wedding-directory; contentfactory-hub moved into the root CreatorDirectory).

core.html      - escaping, SVG icons, JSON-LD, Yandex Metrika snippets
core.site      - BaseSite: config, <head>, language switch, sitemap, data-*.js, writing the files
core.monetize  - the single place that decides where an outbound link points (affiliate or plain),
                 which plan a card shows (paid placement) and what a payment link looks like.
                 Everything is OFF unless site.json has "monetization": {"enabled": true, ...}.

Stdlib only: the sites are built in GitHub Actions and on a laptop with plain `python build_site.py`.
See docs/core.md.
"""
