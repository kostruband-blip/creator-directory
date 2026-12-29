# CHECK-10 Audit & Remediation Report (`b51bca7b0ec0f3414fc37851093b5d7383c2164b`)

## 1. `exact_fold` Contract Audit (before edits)

All production references to `exact_fold` across `MegaCatalog-v2/`:

| File & Line | Role | Detail |
|---|---|---|
| `research/gemini_pipeline.py:276` (`_match_span`) | Producer | Returns dict `{"mode": "exact_fold", "matched": ..., "start_offset": ..., "end_offset": ..., "heading": ...}` when folded text matches after punctuation drift (`_fold_text`). |
| `research/gemini_pipeline.py:346,350` (`_count_occurrences_for_mode`) | Consumer | Counts occurrences in folded representation when `mode == "exact_fold"`. |
| `research/gemini_pipeline.py:480` (`_match_claim_spans`) | Consumer | Checks folded slice equality (`_fold_text(_pg_text[_s:_e]) == _fold_text(_txt)`). (Redundant `"exact"` removed from `elif _mode in ("exact_fold", "exact")`.) |
| `research/gemini_pipeline.py:698` (`_MATCH_TYPES`) | Schema tuple | **Defect:** `"exact_fold"` was omitted from `_MATCH_TYPES`. |
| `research/gemini_pipeline.py:1478,1592` (`quote_match_types`) | Consumer / Crash | **Crash:** `quote_match_types = {k: 0 for k in _MATCH_TYPES}` followed by `quote_match_types[claim_match_type] += 1` raised `KeyError('exact_fold')` on `Sago Mini World` (17 real materials contain smart quotes `’`). |
| `research/gemini_pipeline.py:340` (`_is_evidence_match`) | Evidence gate | Does **not** include `"exact_fold"`; `exact_fold` remains non-evidence (dropped, not promoted to `supported`). |
| `scripts/replay_run_check.py:428` | Consumer | Accepts `exact_fold` in replay match-type check tuple. |

Contract properties:
- **Type & allowed values:** `str`, one of `("exact", "normalized_exact", "exact_fold", "multi_span", "fuzzy", "not_found")`.
- **Serialization / deserialization:** Serialized as `span_records[].match_type` and `accepted[].match_type` and aggregated in `report.json -> quote_match_types`. Deserialized directly in `replay_run_check.py`.
- **Requiredness:** Mandatory for `quote_match_types` accounting in `process_one()`. Missing or unknown values now raise a controlled `ValueError` via `_require_match_type()` naming `producer` and `consumer` instead of coercing to `False`, `""`, or `None`.
- **Legacy artifacts missing key:** Not silently defaulted to `False`/`""`/`None`; callers checking historical artifacts must report missing explicitly.
- **Distinction between `False` and missing:** `False` is never a valid `match_type` (must be a non-empty `str` in `_MATCH_TYPES`); a missing key is strictly distinct from boolean `False`.
- **Evidence semantics:** `_is_evidence_match("exact_fold")` remains `False`.

## 2. Controlled `profile_paths` Fallback, `url-registry.json`, `provenance`, Manifest
- `profile_paths` are no longer added blindly before `discovery.discover()`. After `discover()` populates the registry, `Discovery.apply_profile_path_fallback()` checks coverage of the 6 required categories (`capability`, `pricing`, `limit`, `audience`, `alternative`, `caveat`). Only suffixes targeting uncovered categories are enqueued, excluding already-discovered normalized URLs, with full diagnostics in `discovery-events.jsonl`, `discovery-config.json`, and `url-registry.json`.
- Deterministic `url_id = sha256(run_id + ":" + normalized_url)` independent of discovery order; all discovery origins and `redirect_chain` are preserved.
- `url-registry.json` exports `discovery_sources[]` with `discovery_method`, `discovery_source_url`, `source_sitemap_url` (`null` when inapplicable), `discovered_at`, `discovery_seq`, and `requested_url`.
- Unified `provenance` object (`url_id`, `source_type`, `discovery_method`, `discovery_sources`, `source_sitemap_url`, `source_origin`, `request_id`, `run_id`, `final_url`, `target_http_status`, `proxy_http_status`, `content_status`) added alongside flat fields in `source-materials.json`, `rejected-source-materials.json`, and `report.fetch_results`.
- `audit_provenance_fields()` strictly distinguishes JSON `null` (inapplicable / stage not run) from `"MISSING"` (absent historical field).
- `discovery-manifest.json` and `scripts/publish-run-report.py` track `robots.txt`, `discovery-files.json`, `url-registry.json`, and parsed Sitemap XML / Sitemap Index entries.

## 3. Daily `raw-http/<date>/index.jsonl`, `empty_content`, `robots.txt` State Table
- `append_daily_http_index()` writes full 64-char `sha256`, `request_id`, `parent_request_id`, `attempt_request_id`, `run_id`, `target_http_status`, `proxy_http_status`, `content_status`, and allowlisted/filtered `headers` (no `Set-Cookie`, `Cookie`, `Authorization`, or tokens). Historical lines are never rewritten.
- `publish-run-report.py` performs a non-destructive `daily_http_index_audit` inside `raw-manifest.json`.
- `proxy_error_404()` rejects `Warning: Target URL returned error 404` preambles even when `via` is unset; `target_http_status == 404` remains unconditionally excluded.
- `detect_empty_content()` evaluates byte length, HTML structure (`script`/`noscript`), substantive text length, JS-only shell markers (`loading...`, `enable javascript`, `id="root"`, `__next_data__`), and metadata (`<title>`, meta description). Confirmed `empty_content` triggers bounded fallback using existing `fetch_page()` with distinct `attempt_request_id` + explicit `parent_request_id`, separate body files, and proxy prefix unwrap guard (preventing `r.jina.ai/https://r.jina.ai/...` double wrapping).
- `Robots` / `load_robots()` state table:
  - `parsed` → apply recognized rules
  - `partial` → apply recognized rules (incl. all recognized `Disallow`), preserve `warnings`
  - `unknown_directives` → ignore unknown directives (neither allow nor deny), preserve recognized `Disallow`
  - `malformed` → do not treat as fully parsed, preserve recognized `Disallow`
  - `missing_no_rules` (HTTP 404/410) → apply crawler policy (`allowed = True`)
  - `network_error` → record error explicitly, never masquerade as missing

## 4. Ordered Classification Stages (`scripts/price_classifier.py`, `research/gemini_pipeline.py`, `scripts/build-full-cards.py`)
Stages:
1. **Actual product type** (`classify_product_type`): counts evidence signals from item name/lead and verified facts (`physical_product`, `ai_service`, `digital_app`). Contradictory equal signals or material `physical_product` vs `ai_service` conflict fail closed to `unknown`.
2. **`kind`** (`resolve_item_kind`): maps to contract-valid `ItemKind` (`{"tool", "ai_service", "automation_platform"}` — `src/lib/contracts.ts` untouched). Physical products map to `"tool"`, never `"ai_service"`.
3. **Price classification** (`detect_price`): `free giveaways`, `giveaway`, `free express shipping`, `free delivery`, and `newsletter` are treated as non-product mentions and never yield `free`.
4. **Profile category** (`detect_cat` + `validate_category_for_profile`): when active profile defines `storefront.tabs` (e.g. `kids-products`), fallback to SaaS `"shorts"` (`"Shorts и нарезка"`) is prohibited and disallowed explicit categories are rejected on both intermediate export (`export-approved-dataset.mjs`) and card generation (`build-full-cards.py`).
5. **Card and badges** (`build-full-cards.py` — hooks, `_site_origin()`, and `MC_SITE_TITLE` untouched).
6. **Pre-export check** (`classify_product_pipeline` + `validate_category_for_profile`).

## 5. Evidence-Based `alternative` Verification (`research/use_case_agent.py`, `research/gemini_pipeline.py`)
- Zero hardcoded brand lists (`Piknik`, `Sago Mini`, `Toca Boca`, `Originator`, etc.).
- Shared integration, subscription, or partnership never yields `same_company_product`.
- Each candidate emits: `source_url`, `checked_at` (actual source check timestamp, not card creation date), `relationship_evidence`, `established_entity`, `relationship_type`, `diagnostic_basis` (`same_company_product`, `same_brand_product`, `own_feature`, `white_label`, `partner_program`, `independence_unverified`), and separate `final_decision` (`include` / `exclude` / `pending_review`) not auto-derived exclusively from `diagnostic_basis`.
- `independence_unverified` denotes only insufficient evidence — neither independence nor ownership.

## 6. End-to-End Publication Chain Verification
- `scripts/export-approved-dataset.mjs` enforces `cardVersionId` equality between `draft-report.json` and `reviewSavedPublication()` and checks active profile category constraints.
- `scripts/verify-publication-chain.mjs` reads an actually written exported JSON and verifies: `AUTO_APPROVED` does not replace Human Review; `pending` Human Review blocks publication; `approvedCount` excludes auto-approved items; `REVISE`/`REJECT` preserve `previousPublishedVersionId`; exported JSON matches Publication Gate version ID.
- Protected paths untouched: `src/lib/`, `hasLimitCaveat`, hooks in `scripts/build-full-cards.py`, `_site_origin()`, `MC_SITE_TITLE`, `research/gemini_dispatcher.py`, `deploy/batch-request.json`, repo root, and `server-status`.
