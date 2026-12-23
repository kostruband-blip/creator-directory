# STAGE 13 — R13-16 Report

## 1. Full updated test 28
```js
test("28. R13-13: rolls back partial write while preserving foreign files and handling cleanup errors", () => {
  const exportRoot = makeTempDir("stage13-r13-13-rb-in-");
  const stageRoot = makeTempDir("stage13-r13-13-rb-out-");
  const exportDir = path.join(exportRoot, "release");
  const foreignFile = path.join(stageRoot, "foreign-keep.txt");
  fs.writeFileSync(foreignFile, "do-not-delete", "utf8");
  try {
    exportCatalogRelease(exportDir, {
      schemaVersion: "catalog-release-v1",
      releaseId: "rel-stage13-rollback",
      builtAt: "2026-06-01T12:00:00Z",
      publishedCount: 0,
      entries: [],
      dataset: buildValidDataset(),
    });
    const verifiedToken = verifyStage12Release(exportDir);
    assert.throws(() => stageVerifiedRelease({
      stagingRoot: stageRoot,
      nestedSubdir: "partial",
      verifiedToken,
      customOps: {
        writeFileSync: (fd, buf) => {
          fs.writeFileSync(fd, buf.subarray(0, 4));
          throw new Error("PARTIAL_WRITE_ABORT");
        },
        rmdirSync: () => { throw new Error("CLEANUP_RMDIR_FAILURE"); },
      },
    }), /PARTIAL_WRITE_ABORT/);
    const partialReleasePath = path.join(stageRoot, "rel-stage13-rollback", "partial", "release.json");
    assert.equal(fs.existsSync(partialReleasePath), false);
    assert.equal(fs.readFileSync(foreignFile, "utf8"), "do-not-delete");
  } finally {
    fs.rmSync(exportRoot, { recursive: true, force: true });
    fs.rmSync(stageRoot, { recursive: true, force: true });
  }
});
```

## 2. Diff (tests/deliver-release.test.mjs)
```diff

```

## 3. node --check scripts/deliver-release.mjs (exit 0)
```text
OK (no syntax errors)
```

## 4. npm run typecheck (exit 0)
```text

> mega-catalog-v2@0.1.0 typecheck
> tsc --noEmit
```

## 5. npm test (exit 0)
```text

> mega-catalog-v2@0.1.0 test
> node --test tests/*.test.mjs

тЬФ R6-01: validates editorialNotes strictly and defaults when omitted (7.0123ms)
тЬФ R6-02: checks volatile reviewAfter against calendar date(createdAt) without mutating inputs (0.7127ms)
тЬФ CardComposer: rejects cross-item claims, duplicate IDs, and invalid metadata (0.7588ms)
тЬФ Source and Evidence validators (7.8175ms)
тЬФ Claim statuses, duplicates, overlaps, and calendar date (6.5831ms)
тЬФ CatalogItem, CardVersion, Review, and Dataset integrity (8.3248ms)
тЬФ Audit hardening: nulls, dates, duplicates, broken links, and synthetic publish chain (2.2134ms)
тЬФ Follow-up audit fixes: latest human_review, cross-item publishedVersionId, and equal Source timestamps (0.8597ms)
тЬФ Stage 2 finalization: human_review ordering, tie conflict, invalid review, role, version, cross-item, Source timestamps (1.8382ms)
тЬФ Synthetic review guard: excludes synthetic reviews regardless of allowSynthetic (1.0151ms)
тЬФ 1. rejects forged verification result (4.6363ms)
тЬФ 2. mutating caller Buffer after verification does not affect staged output (15.0505ms)
тЬФ 3. modifying release.json on disk after verification does not affect staged bytes (9.8641ms)
тЬФ 4. modifying manifest.json on disk after verification does not affect staged bytes (9.1799ms)
тЬФ 5. rejects wrong sha256 (4.6946ms)
тЬФ 6. rejects wrong byteLength (6.6176ms)
тЬФ 7. rejects wrong schemaVersion in release.json and manifest.json (7.8153ms)
тЬФ 8. rejects releaseId and builtAt mismatch between release.json and manifest.json (8.2916ms)
тЬФ 9. rejects wrong publishedCount (4.5734ms)
тЬФ 10. rejects synthetic records in dataset via validateDataset({ allowSynthetic: false }) (5.0431ms)
тЬФ 11. rejects extra files and missing required files (6.3437ms)
тЬФ 12. rejects symlink and file identity mismatch between lstat and fstat (6.0049ms)
тЬФ 13. concurrent target creation fails with STAGING_TARGET_EXISTS (6.111ms)
тЬФ 14. real staging directory replacement (rename + recreate) aborts and preserves foreign dir (9.379ms)
тЬФ 15. failure writing second file triggers clean rollback of first file and directory (8.9119ms)
тЬФ 16 & 17. rollback error and temp unlink error propagate primary error without crashing (10.2444ms)
тЬФ 18. foreign file appearing during staging triggers FOREIGN_ARTIFACT_DETECTED and keeps foreign file (15.4571ms)
тЬФ 19. nested directory replacement is detected via per-directory identity verification (13.3879ms)
тЬФ 20. valid Stage 12 export delivers cleanly and all customOps stay isolated per call (11.7613ms)
тЬФ 21. R13-08-01: accepts fractional seconds in ISO timestamp and rejects non-dot separator (6.7785ms)
тЬФ 22. R13-08-02: rejects invalid UTF-8 bytes separately in release.json and manifest.json (7.1058ms)
тЬФ 23. R13-08-03: detects concurrent file modification during read via post-read fstat (3.6881ms)
тЬФ 24. R13-08-04: rejects foreign file appearing in inputDir during verification (4.5063ms)
тЬФ 25. R13-12: verifies and delivers genuine Stage 12 exportCatalogRelease() output byte-for-byte (19.6825ms)
тЬФ 26. R13-13: rejects missing input directory (ENOENT) and corrupted JSON inputs (DeliveryError) (5.1416ms)
тЬФ 27. R13-13: handles openSync, fstatSync, writeFileSync, closeSync faults and restores mocks in finally (29.1713ms)
тЬФ 28. R13-13: rolls back partial write while preserving foreign files and handling cleanup errors (26.7933ms)
тЬФ 29. R13-13: isolates customOps across consecutive calls without leaking overrides (28.4651ms)
тЬФ EvidenceStore: saves Source -> Evidence -> Claim and archives prior revisions (76.5448ms)
тЬФ EvidenceStore final: archive rollback on crash and safe retry (34.4663ms)
тЬФ EvidenceStore final: lock ownership, lock write failure, operation failure, and foreign lock preservation (14.8684ms)
тЬФ EvidenceStore final: domain contract validation in validIds and filesystem error propagation (7.2576ms)
тЬФ EvidenceStore final: real multi-process lock contention (563.6337ms)
тЬФ EvidenceStore crash recovery: resumes rev 2 after hard child process exit (539.8928ms)
тЬФ EvidenceStore lock release safety: preserves .release.* and foreign .writer.lock when restore fails (36.661ms)
тЬФ R5-01 & R5-04: without semantic assessment, neither supported nor contradicted is assigned (5.7163ms)
тЬФ R5-02: rejects duplicate Source and Evidence IDs including valid+invalid pairs (1.1529ms)
тЬФ R5-03 & R5-05: rejects invalid entries with entity type, index, and reasons; keeps stale transition (1.234ms)
тЬФ Pipeline: keeps prior publishedVersionId without Human Review and publishes only with ordered human_review APPROVE (10.0431ms)
тЬФ R10-01: enforces strict numeric timestamp chronology and valid calendar dates (2.1152ms)
тЬФ R10-02: validates humanReviews strictly and enforces Human Review ordering after Quality Gate (4.156ms)
тЬФ R11-03: PipelineRunResult exposes input publicationEvaluatedAt (1.9059ms)
тЬФ PublicationGate: authorizes publication only when seo_review, quality_gate, and human_review APPROVE without mutating input item (13.5317ms)
тЬФ PublicationGate: blocks missing stages, synthetic human_review, future approval, tie conflict, and synthetic records (42.938ms)
тЬФ R9-01..R9-03: preserves prior publishedVersionId on REVISE/REJECT and updates on APPROVE (2.0315ms)
тЬФ R9-02..R9-03: enforces strict approval order and ignores earlier APPROVE after later REJECT (1.7849ms)
тЬФ R8-01, R8-02 & R8-04: approves without Human Review at exact evaluatedAt, ignores future reviews, keeps humanApproved=false and readyForPublication=false (7.8545ms)
тЬФ R8-03: SEO review states, synthetic exclusion, wrong version, and invalid human_review role (5.02ms)
тЬФ R8-03: rejects duplicate/malformed entries, blocks empty/unsupported/unknown sections, synthetic records, and keeps inputs immutable (2.1379ms)
тЬФ R8-05: rejects input.reviewId colliding with any incoming Review regardless of stage or synthetic flag (0.6493ms)
тЬФ R8-05: blocks when two valid non-synthetic seo_review records conflict at the same latest createdAt (0.63ms)
тЬФ ReleaseBuilder: builds validated CatalogReleaseSnapshot from approved pipeline results (13.1392ms)
тЬФ ReleaseBuilder: rejects unapproved entries, duplicate slugs, and synthetic records (4.5628ms)
тЬФ R11-01: rejects forged flags, missing/wrong reviews, later REJECT, and equal-timestamp tie conflicts (9.4527ms)
тЬФ R11-02: rejects malformed structures with entry index, field name, and reason without mutating inputs (5.5875ms)
тЬФ R11-03: rejects late APPROVE created after publicationEvaluatedAt even when builtAt is later (1.2708ms)
тЬФ R11-05: rejects release entry when publicationEvaluatedAt is later than builtAt (0.9228ms)
тЬФ ReleaseExporter: exports exclusively, verifies SHA-256 and manifest rules, and preserves existing files (26.1587ms)
тЬФ R12-05: real FS faults on second linkSync, temp unlinks, rollback failure, and EEXIST race (60.3834ms)
тЬФ R12-06: verifies directory state on rollback EIO, stageTempFile double EIO, and EEXIST cleanup (25.9786ms)
тЬФ R12-07: does not delete pre-existing foreign temp file when openSync(wx) fails with EEXIST (3.836ms)
тЬФ R7-01..R7-04: boundary reviewAfter === date(reviewedAt) and non-volatile claims pass while publishable=false (7.7307ms)
тЬФ R7-04 & R7-05: expired volatile claim and synthetic supported claim do not cover sections (1.9487ms)
тЬФ R7-06 & R7-02: validates independent validEvidenceIds (support + contradicting), Claim consistency, and synthetic card REJECT (2.4415ms)
тЬФ R7-08 (R7-02): enforces all Claim reference integrity and malformed element checks (3.2665ms)
тЬФ R7-08: does not mutate deeply frozen item, cardVersion, or claims (1.4543ms)
тД╣ tests 76
тД╣ suites 0
тД╣ pass 76
тД╣ fail 0
тД╣ cancelled 0
тД╣ skipped 0
тД╣ todo 0
тД╣ duration_ms 1828.927
```

## 6. npm run build (exit 0)
```text

> mega-catalog-v2@0.1.0 build
> next build

   тЦ▓ Next.js 15.5.0

   Creating an optimized production build ...
 тЬУ Compiled successfully in 1885ms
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
```

## 7. git status --short (exit 0)
```text
?? STAGE13_ARCHITECT_PACKET.md
?? STAGE13_R13_15_PACKET.md
?? docs/RELEASE-DELIVERY.md
?? scripts/
?? tests/deliver-release.test.mjs
```