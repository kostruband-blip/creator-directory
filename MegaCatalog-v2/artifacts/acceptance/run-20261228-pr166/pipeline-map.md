# Pipeline map — фактический production flow (по коду HEAD `67cd2e3`)

Карта построена по фактическому коду; искусственные этапы не добавлялись.

## Производственная цепочка

| # | Этап | Фактический код | Данные |
|---|------|-----------------|--------|
| 1 | Discovery | `scripts/enqueue_one.py` (`probe_candidate_url`), `data/discovery/queue.json` | candidate: slug/name/url/source_record |
| 2 | CandidateQueue | `research/*` `CandidateQueue` (`claim_next`, атомарный `quarantine_item` AUD-01) | очередь, статусы queued/processing/quarantined |
| 3 | HTTP acquisition | `research/automatic_pipeline.py` `process_one` → `fetch_page` (`_fetch_page_direct` → `_jina_fallback_raw`), `write_raw_http` | страницы (text/html), response headers, request_id |
| 4 | Research / Fact Extraction | `research/gemini_pipeline.py` (claims, evidence spans, `_match_claim_spans`/`_match_span`) | claims + evidence + sources |
| 5 | Evidence Store | `export_store_bundle` → `evidence-store-bundle.json` (schema gate AUD-09) | sources/evidence/claims |
| 6 | Semantic Verification | `research/semantic_verifier.py` — **платный Gemini** (`generate_content`) + детерминированный numeric gate `_assess_one`; при replay — независимая перепроверка `scripts/independent_semantic_recheck.py` | semantic-assessments.json |
| 7 | Dossier | `research/research_engine.py` `build_dossier` (publishable=False до проверки) | stage4-dossier.json |
| 8 | Use-cases | `research/use_case_agent.py` `validate_use_case` | use-cases.json |
| 9 | Human Enrichment / Editorial | `gemini-runs/<run>/editorial.json` (+ run-draft-pipeline) | editorial: lead/pros/tradeoffs/verdict/faq |
| 10 | Quality Gate + SEO review | `scripts/run-draft-pipeline.mjs` (`seoDecision`, `qualityGateDecision`, `indexabilityPassed`) | причины REVISE (pricing coverage) |
| 11 | Publication Gate | там же: `AUTO_APPROVED` ⇔ seo=APPROVE ∧ qg=APPROVE ∧ indexability; иначе `QUARANTINED` | draft-report.json status |
| 12 | Dataset export | `scripts/export-approved-dataset.mjs` — только `AUTO_APPROVED` → items; QUARANTINED → список причин | auto-approved-dataset.json |
| 13 | Cards build | `scripts/build-full-cards.py` (schema gate AUD-09, site-live) | ru/uk/en index, sitemap, robots |

## Соответствие replay-этапов (`scripts/replay_run_check.py`, изолированная сеть)

source-materials → raw-http (data-driven) → schema-gates → claims →
evidence-matching → **semantic-verification (независимая перепроверка AUD-08)** →
use-case-research → price-classification → approved-dataset → build-full-cards →
network-isolation.

## Статусы replay на реальном корпусе (kids-6, commit `67cd2e3`)

- semantic-verification: **PASS ×6** (независимо, 102/102 claims);
- raw-http: **NOT_REPLAYABLE ×6** (в корпусе нет bodies — kids-6 предшествует write_raw_http);
- approved-dataset: MISSING в run-директориях корпуса (dataset собран отдельно от production-экспортера, см. approved-dataset-manifest.json);
- build-full-cards: воспроизведён ×2 на реальном dataset (byte-identical);
- use-case-research: ERROR ×6 — baseline-поведение (см. findings F3).
