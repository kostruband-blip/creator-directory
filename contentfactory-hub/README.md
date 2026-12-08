# ContentFactory Hub

Catalog of AI tools for faceless YouTube / Shorts / TikTok channels and content automation, sorted by pipeline stage
(ideas → script → voice → visuals → editing → publishing → monetization), in English, Russian and Ukrainian.

- `tools.json` — the tools (`stage`, `price`: free | oss | freemium | trial | paid | commission, `api`, `oss`, `desc_en/ru/uk`;
  optional `own` for our own products, `price_en/ru/uk`, `tg`). Own products are sorted with everything else and only get a label.
- `stacks.json` — ready-made stacks, one list of tool ids per stage.
- `collections.json` — rule-based collections (free, open source, API).
- `i18n.json` — UI texts, stage intros, monetization notes and the YouTube monetization rules guide.
- `site.json` — URL, Vercel name candidates and Metrika id (filled in automatically by the publish workflow).

Edit the data, then run:

```
python validate_tools.py && python build_site.py
```

and commit the generated pages. `research/make_tools.py` created the first `tools.json`; do not re-run it after manual edits.
