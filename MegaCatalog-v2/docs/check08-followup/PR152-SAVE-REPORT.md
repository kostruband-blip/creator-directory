# PR #152 — scoped CHECK-08 / Sitemap save

## Scope and status at preparation time

- Base main: `ceb7d93b50ed26887e40c045f6df0e4abb6578c4`.
- Previous remote PR head (force-with-lease expectation): `3d313baf108909c1e701fa44f66fa98f60e3f7a4`.
- Only CHECK-08 and Sitemap + Navigation Discovery code, tests, and task-created audit/report files are included. The original initial-file hashes match base main for all modified existing source files.
- No AGENTS.md, deploy/batch-request.json, src/lib, dispatcher, build-full-cards, workflow, storefront or other out-of-scope changes. Existing unrelated working-tree bytes are preserved.
- Task result remains PARTIAL: official-service live Sitemap acceptance unavailable; final Fact Check-driven replan remains open. Publication readiness was not fabricated.
- Large raw HTTP bodies, downloaded historical inputs, SQLite databases, caches and old unrelated drafts are not committed. Selected task reports/manifests are committed; full run artifacts/logs remain local as described in the reports.
- MERGE/DEPLOY NOT PERFORMED at preparation time. An active Vercel deploy workflow runs on push to main and does not exclude MegaCatalog-v2; merge is pending a safe decision honoring the user's no-deploy requirement.

## Verification of the exact candidate source tree

Separate git-archive exports were tested, not the dirty original checkout. No second worktree or branch was created. Both test trees use identical installed dependencies.

| Suite | Actual main | Candidate | Comparison |
|---|---|---|---|
| Python unittest | 523 tests, 522 PASS / 1 FAIL | 577 tests, 576 PASS / 1 FAIL | Same failing test name; +54 passing tests |
| Node | 147 tests, 139 PASS / 8 FAIL | 154 tests, 146 PASS / 8 FAIL | Same 8 failing names; +7 passing tests |

Both full suites exit 1 on main and candidate. These are baseline failures, not a claim of green CI. New source/provenance/publication/Sitemap expectations were not weakened. The old uncommitted FAQ patch is not included, explaining the different total Node count versus historical dirty-checkout reports (166).

Credential-pattern scan and git diff --check passed for the scoped candidate. Protected file trees and deployment request are identical to base main.

## Complete file list (60)

```text
MegaCatalog-v2/docs/check08-fix/DATA-FLOW.md
MegaCatalog-v2/docs/check08-fix/FINAL-REPORT.md
MegaCatalog-v2/docs/check08-fix/baseline.json
MegaCatalog-v2/docs/check08-fix/test-results.json
MegaCatalog-v2/docs/check08-fix/verification.json
MegaCatalog-v2/docs/check08-followup/DATA-FLOW.md
MegaCatalog-v2/docs/check08-followup/FINAL-REPORT.md
MegaCatalog-v2/docs/check08-followup/PR152-SAVE-REPORT.md
MegaCatalog-v2/docs/check08-followup/SITEMAP-DISCOVERY-REPORT.md
MegaCatalog-v2/docs/check08-followup/baseline.json
MegaCatalog-v2/docs/check08-followup/download-inputs.py
MegaCatalog-v2/docs/check08-followup/exporter-real-data-result.json
MegaCatalog-v2/docs/check08-followup/input-manifest.json
MegaCatalog-v2/docs/check08-followup/observations.json
MegaCatalog-v2/docs/check08-followup/sitemap/DESIGN.md
MegaCatalog-v2/docs/check08-followup/sitemap/baseline.json
MegaCatalog-v2/docs/check08-followup/sitemap/check08-audit/bark-jr/comparison.json
MegaCatalog-v2/docs/check08-followup/sitemap/check08-audit/bitdegree/comparison.json
MegaCatalog-v2/docs/check08-followup/sitemap/check08-audit/busykid/comparison.json
MegaCatalog-v2/docs/check08-followup/sitemap/check08-audit/cosmic-kids-yoga/comparison.json
MegaCatalog-v2/docs/check08-followup/sitemap/check08-audit/dragonbox/comparison.json
MegaCatalog-v2/docs/check08-followup/sitemap/check08-audit/hopscotch/comparison.json
MegaCatalog-v2/docs/check08-followup/sitemap/check08-audit/index-audit.json
MegaCatalog-v2/docs/check08-followup/sitemap/check08-audit/summary.json
MegaCatalog-v2/docs/check08-followup/sitemap/existing-project-sitemap-result.json
MegaCatalog-v2/docs/check08-followup/sitemap/legacy-recheck-summary.json
MegaCatalog-v2/docs/check08-followup/sitemap/test-results.json
MegaCatalog-v2/docs/check08-followup/sitemap/verification.json
MegaCatalog-v2/docs/check08-followup/test-results.json
MegaCatalog-v2/docs/check08-followup/verification.json
MegaCatalog-v2/profiles/kids-products.json
MegaCatalog-v2/profiles/kids-stories.json
MegaCatalog-v2/profiles/music.json
MegaCatalog-v2/profiles/saas.json
MegaCatalog-v2/research/automatic_pipeline.py
MegaCatalog-v2/research/content_validator.py
MegaCatalog-v2/research/discovery_safety.py
MegaCatalog-v2/research/editorial_writer.py
MegaCatalog-v2/research/gemini_pipeline.py
MegaCatalog-v2/research/publication_reporting.py
MegaCatalog-v2/research/semantic_verifier.py
MegaCatalog-v2/research/sitemap_discovery.py
MegaCatalog-v2/research/source_materials.py
MegaCatalog-v2/research/use_case_agent.py
MegaCatalog-v2/scripts/audit-sitemap-snapshot.py
MegaCatalog-v2/scripts/batch_maintainer.py
MegaCatalog-v2/scripts/export-approved-dataset.mjs
MegaCatalog-v2/scripts/publication-status.mjs
MegaCatalog-v2/scripts/publish-run-report.py
MegaCatalog-v2/scripts/recheck-saved-snapshot.py
MegaCatalog-v2/scripts/review-saved-publication.mjs
MegaCatalog-v2/scripts/suggest_tabs.py
MegaCatalog-v2/tests/publication-status.test.mjs
MegaCatalog-v2/tests/test_automatic_pipeline_fetch.py
MegaCatalog-v2/tests/test_check08_flow.py
MegaCatalog-v2/tests/test_fix_evidence_01.py
MegaCatalog-v2/tests/test_publication_reporting.py
MegaCatalog-v2/tests/test_sections_and_report.py
MegaCatalog-v2/tests/test_sitemap_discovery.py
MegaCatalog-v2/tests/test_source_validation.py
```
