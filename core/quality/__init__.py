"""Human enrichment & quality control (docs/human-enrichment/).

core.quality.evidence - Evidence Store: sources, claims, conflicts and their history for every catalog card
                        (quality/evidence/<catalog>/<item_id>.json): storage + validator (stage 2).
core.quality.research - Research Engine: official pages -> sources, claims, conflicts and the research status of the
                        new cards (stage 3, observe mode: reported, does not decide publication yet).
core.quality.enrich   - Enrichment: EN/RU/UK card sections written by Gemini only from the supported claims, checked by
                        fixed rules (stage 4; stored in the record, not shown on the sites yet).
core.quality.factcheck - Fact Checker: an independent Gemini request (own prompt, quotes only) proposes, fixed rules
                        decide VERIFIED ... NEEDS_HUMAN_REVIEW per statement; result in reviews.fact_check (stage 5).
core.quality.seo      - SEO & Editorial Reviewer: 9 criteria by fixed rules (value, originality, depth, intent, editing,
                        templates, factual support, the built page, languages); result in reviews.seo (stage 6).
core.quality.controller - Quality Controller: one decision per card from all checks (APPROVE ... INSUFFICIENT_DATA),
                        blocking rules, score 0-100, limited revisions; result in quality.controller (stage 7).
core.quality.review   - Human Review: the queue of cards a person must decide (one pull request, a packet per card),
                        decisions by /review comments in quality/review/decisions/, next to the automatic result (stage 8).
core.quality.monitor  - Quality Monitoring: published cards checked again in the daily run (due facts re-read by the
                        Research Engine, older cards: address only, pages), report only - never unpublishes (stage 9).
core.quality.pipeline - the chain as one: run modes (AUDIT_ONLY ... PRODUCTION_APPROVED, default DRY_RUN), which stage
                        runs, PUBLISH_READY (automatic + human decision), manual runs; production only with the
                        owner's permission (stage 10).
core.quality.pilot    - pilot report: for a sample of real cards the old text against the new one, evidence, checks,
                        decision and the sample figures; read only (stage 13).
core/quality.json     - settings and the kill switch ("enabled": false).
"""
