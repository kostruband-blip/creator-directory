# IMPLEMENTATION-REPORT.md - Stage 12 R12-07
Status: READY FOR ARCHITECT RE-AUDIT
Date: 2026-12-18
Commit: NOT CREATED

## R12-07 Fix
- Tracked temp file ownership with created=true set only after openSync(tmpPath, 'wx') succeeds; catch block skips unlinkSync when openSync fails (e.g. EEXIST), preserving closeSync/unlinkSync cleanup error reporting and Error.cause.

## Changed files
 M IMPLEMENTATION-REPORT.md
?? src/lib/release-exporter.mjs
?? src/lib/release-exporter.ts
?? tests/release-exporter.test.mjs

## npm run typecheck (exit code: 0)

> mega-catalog-v2@0.1.0 typecheck
> tsc --noEmit


## npm test (exit code: 0)

> mega-catalog-v2@0.1.0 test
> node --test tests/*.test.mjs

тЬФ R6-01: validates editorialNotes strictly and defaults when omitted (6.9268ms)
тЬФ R6-02: checks volatile reviewAfter against calendar date(createdAt) without mutating inputs (0.914ms)
тЬФ CardComposer: rejects cross-item claims, duplicate IDs, and invalid metadata (0.7911ms)
тЬФ Source and Evidence validators (4.2956ms)
тЬФ Claim statuses, duplicates, overlaps, and calendar date (0.8641ms)
тЬФ CatalogItem, CardVersion, Review, and Dataset integrity (8.1712ms)
тЬФ Audit hardening: nulls, dates, duplicates, broken links, and synthetic publish chain (8.416ms)
тЬФ Follow-up audit fixes: latest human_review, cross-item publishedVersionId, and equal Source timestamps (1.042ms)
тЬФ Stage 2 finalization: human_review ordering, tie conflict, invalid review, role, version, cross-item, Source timestamps (2.1004ms)
тЬФ Synthetic review guard: excludes synthetic reviews regardless of allowSynthetic (1.4731ms)
тЬФ EvidenceStore: saves Source -> Evidence -> Claim and archives prior revisions (56.1165ms)
тЬФ EvidenceStore final: archive rollback on crash and safe retry (31.7437ms)
тЬФ EvidenceStore final: lock ownership, lock write failure, operation failure, and foreign lock preservation (12.9844ms)
тЬФ EvidenceStore final: domain contract validation in validIds and filesystem error propagation (7.7431ms)
тЬФ EvidenceStore final: real multi-process lock contention (555.484ms)
тЬФ EvidenceStore crash recovery: resumes rev 2 after hard child process exit (551.6831ms)
тЬФ EvidenceStore lock release safety: preserves .release.* and foreign .writer.lock when restore fails (10.7764ms)
тЬФ R5-01 & R5-04: without semantic assessment, neither supported nor contradicted is assigned (5.2013ms)
тЬФ R5-02: rejects duplicate Source and Evidence IDs including valid+invalid pairs (1.4394ms)
тЬФ R5-03 & R5-05: rejects invalid entries with entity type, index, and reasons; keeps stale transition (1.4822ms)
тЬФ Pipeline: keeps prior publishedVersionId without Human Review and publishes only with ordered human_review APPROVE (10.0436ms)
тЬФ R10-01: enforces strict numeric timestamp chronology and valid calendar dates (2.5369ms)
тЬФ R10-02: validates humanReviews strictly and enforces Human Review ordering after Quality Gate (5.8714ms)
тЬФ R11-03: PipelineRunResult exposes input publicationEvaluatedAt (1.8988ms)
тЬФ PublicationGate: authorizes publication only when seo_review, quality_gate, and human_review APPROVE without mutating input item (7.105ms)
тЬФ PublicationGate: blocks missing stages, synthetic human_review, future approval, tie conflict, and synthetic records (10.6953ms)
тЬФ R9-01..R9-03: preserves prior publishedVersionId on REVISE/REJECT and updates on APPROVE (0.9486ms)
тЬФ R9-02..R9-03: enforces strict approval order and ignores earlier APPROVE after later REJECT (1.1302ms)
тЬФ R8-01, R8-02 & R8-04: approves without Human Review at exact evaluatedAt, ignores future reviews, keeps humanApproved=false and readyForPublication=false (8.2063ms)
тЬФ R8-03: SEO review states, synthetic exclusion, wrong version, and invalid human_review role (5.6131ms)
тЬФ R8-03: rejects duplicate/malformed entries, blocks empty/unsupported/unknown sections, synthetic records, and keeps inputs immutable (2.4588ms)
тЬФ R8-05: rejects input.reviewId colliding with any incoming Review regardless of stage or synthetic flag (0.6583ms)
тЬФ R8-05: blocks when two valid non-synthetic seo_review records conflict at the same latest createdAt (0.622ms)
тЬФ ReleaseBuilder: builds validated CatalogReleaseSnapshot from approved pipeline results (13.0135ms)
тЬФ ReleaseBuilder: rejects unapproved entries, duplicate slugs, and synthetic records (5.5297ms)
тЬФ R11-01: rejects forged flags, missing/wrong reviews, later REJECT, and equal-timestamp tie conflicts (10.8192ms)
тЬФ R11-02: rejects malformed structures with entry index, field name, and reason without mutating inputs (5.1354ms)
тЬФ R11-03: rejects late APPROVE created after publicationEvaluatedAt even when builtAt is later (1.1605ms)
тЬФ R11-05: rejects release entry when publicationEvaluatedAt is later than builtAt (0.8501ms)
тЬФ ReleaseExporter: exports exclusively, verifies SHA-256 and manifest rules, and preserves existing files (25.9905ms)
тЬФ R12-05: real FS faults on second linkSync, temp unlinks, rollback failure, and EEXIST race (54.2658ms)
тЬФ R12-06: verifies directory state on rollback EIO, stageTempFile double EIO, and EEXIST cleanup (28.0976ms)
тЬФ R12-07: does not delete pre-existing foreign temp file when openSync(wx) fails with EEXIST (4.0283ms)
тЬФ R7-01..R7-04: boundary reviewAfter === date(reviewedAt) and non-volatile claims pass while publishable=false (19.6276ms)
тЬФ R7-04 & R7-05: expired volatile claim and synthetic supported claim do not cover sections (1.4026ms)
тЬФ R7-06 & R7-02: validates independent validEvidenceIds (support + contradicting), Claim consistency, and synthetic card REJECT (1.7564ms)
тЬФ R7-08 (R7-02): enforces all Claim reference integrity and malformed element checks (3.2224ms)
тЬФ R7-08: does not mutate deeply frozen item, cardVersion, or claims (0.8351ms)
тД╣ tests 48
тД╣ suites 0
тД╣ pass 48
тД╣ fail 0
тД╣ cancelled 0
тД╣ skipped 0
тД╣ todo 0
тД╣ duration_ms 1554.0074

## npm run build (exit code: 0)

> mega-catalog-v2@0.1.0 build
> next build

   тЦ▓ Next.js 15.5.0

   Creating an optimized production build ...
 тЬУ Compiled successfully in 1946ms
   Linting and checking validity of types ...
   Collecting page data ...
   Generating static pages (0/4) ...
   Generating static pages (1/4) 
   Generating static pages (2/4) 
   Generating static pages (3/4) 
 тЬУ Generating static pages (4/4)
   Finalizing page optimization ...
   Collecting build traces ...
   Exporting (0/2) ...
 тЬУ Exporting (2/2)

Route (app)                                 Size  First Load JS
тФМ тЧЛ /                                      127 B         102 kB
тФФ тЧЛ /_not-found                            994 B         103 kB
+ First Load JS shared by all             102 kB
  тФЬ chunks/255-e2f794a071b5ab87.js       45.7 kB
  тФЬ chunks/4bd1b696-c023c6e3521b1417.js  54.2 kB
  тФФ other shared chunks (total)          1.95 kB


тЧЛ  (Static)  prerendered as static content

