# Stage 14 — Audit Criteria for R14-B06 and R14-B07

**Document type:** Static audit and acceptance criteria  
**Prepared:** 2026-12-18  
**Scope:** Documentary audit of blockers R14-B06 and R14-B07  
**Repository:** `C:\MegaCatalog-v2`  
**Execution status:** Tests not executed. No source code or architecture specification changed.

---

## 1. Status and authority

| Item | Status |
|---|---|
| Stage 14 | `OPEN` |
| `R14-14-CLOSEOUT` documentary revision | `ACCEPTED` |
| `R14-B06` | `OPEN` |
| `R14-B07` | `OPEN` |
| Stage 14 implementation | Not authorized |
| Stage 13 changes | Not authorized |
| `next build` | Not authorized |
| Test execution | Not performed |

This document records audit findings and acceptance criteria only.

It does not:

- authorize implementation;
- close any blocker;
- modify or supersede the accepted `R14-14-CLOSEOUT`;
- authorize changes to Stage 13;
- authorize modifications to `docs/STATIC-SITE-BUILD-ARCHITECTURE.md`.

The existing project change-control requirements remain in force.

## 2. Evidence reviewed and limitations

### 2.1 Source files reviewed

The following source files were supplied and reviewed:

1. `scripts/deliver-release.mjs`
2. `src/lib/contracts.ts`

### 2.2 Test files reviewed in full

The following test files were reviewed in full:

1. `tests/contracts.test.mjs`
2. `tests/deliver-release.test.mjs`
3. `tests/release-builder.test.mjs`
4. `tests/release-exporter.test.mjs`

The test directory was reported to contain 12 files.

The remaining test files were searched for relevant terms, but were not all reviewed in full.

### 2.3 Evidence limitations

The following limitations must be considered when interpreting the findings:

1. `tests/contracts.test.mjs` imports `src/lib/contracts.mjs`, not the target `src/lib/contracts.ts`.
2. Existing `deliver-release.test.mjs` tests cover the current Stage 13/Stage 12 flow. They do not test the proposed `materializeVerifiedReleaseInput` API.
3. Keyword searches cannot rule out indirect test coverage implemented under unrelated names.
4. Tests were not executed. Their actual pass/fail status is unknown.
5. The conclusions below apply only to the inspected material.
6. This audit does not establish that every file in the repository has been exhaustively inspected.

Accordingly, findings use the formulation:

**"Dedicated B06/B07 checks were not identified in the reviewed or searched test files."**

They must not be interpreted as proof that no indirect checks exist anywhere in the repository.

---

# 3. R14-B06 — Verified Release Input Materialization

## 3.1. Target API contract

The proposed API is a narrowly scoped function in:

`scripts/deliver-release.mjs`

Proposed function name:

`materializeVerifiedReleaseInput`

The function must accept exactly three arguments:

1. `verifiedToken`
2. `targetFilePath`
3. `expectedRunDirId`

### Argument requirements

**verifiedToken**

Must be the original verification token returned by the trusted verification process.

A reconstructed object, copied object, serialized object, or arbitrary object must not be accepted.

**targetFilePath**

Must identify exactly:

`<runDir>/build-input.json`

No alternative basename or path structure is permitted.

**expectedRunDirId**

Must contain the expected physical identity of the run directory, previously established by the authorized Stage 14 caller.

The function must verify that the actual directory identity matches this expected identity.

### Return value

The function must return metadata only:

- `fileName: "build-input.json"`
- `byteLength`
- `sha256`
- physical file identifier

It must not return:

- Buffer;
- Uint8Array;
- private release JSON;
- serialized `release.json`;
- private WeakMap reference;
- internal trusted verification store;
- any object that exposes the private verification snapshot.

### Existing exports

The following existing export contracts must remain unchanged:

- `DeliveryError`
- `verifyStage12Release`
- `stageVerifiedRelease`
- `createExclusiveReleaseDirectory`

The new function must not silently change their public behavior or compatibility contracts.

## 3.2. B06 acceptance test matrix

| Test ID | Scenario | Required acceptance criterion |
|---|---|---|
| B06-T01 | Original verification token | Accept only the original token object registered in the private `trustedVerificationStore` WeakMap. |
| B06-T02 | Copied token | Reject `{ ...verifiedToken }`, even when all visible fields are identical. |
| B06-T03 | Forged or arbitrary token | Reject arbitrary objects, reconstructed objects, and serialized/deserialized token-like objects. |
| B06-T04 | Frozen token consistency | Compare frozen token fields (`releaseId`, `builtAt`, `publishedCount`, `sha256`, `byteLength`) against the private WeakMap record. Reject inconsistencies. |
| B06-T05 | Private buffer revalidation | Immediately before writing, recompute private buffer length and SHA-256 and compare them with the trusted private record. |
| B06-T06 | Exact basename | Accept only the basename `build-input.json`. Reject every other filename. |
| B06-T07 | Path component attacks | Reject `.` and `..` path components and any path that does not identify the exact required `<runDir>/build-input.json` target. |
| B06-T08 | Expected directory identity | Reject when the actual run directory identity differs from `expectedRunDirId`. |
| B06-T09 | Run directory symlink/reparse | Reject a run directory that is a symlink or reparse point. Identity verification must be bound to a safely opened directory handle rather than relying only on path-based checks. |
| B06-T10 | POSIX native directory/file safety | Use descriptor-relative operations (`openat`, `O_NOFOLLOW`, `fstat`, as applicable). Require valid nonzero device and inode identities. |
| B06-T11 | Windows native directory/file safety | Fail closed unless native handle checks establish the required fixed-drive and non-reparse conditions, including `FILE_ATTRIBUTE_TAG_INFO` and 128-bit `FILE_ID_INFO`. |
| B06-T12 | Exclusive target creation | Create the target exclusively (`O_EXCL` on POSIX and native `CREATE_NEW` equivalent on Windows). Do not follow a target symlink or reparse point. |
| B06-T13 | Existing target / EEXIST | If the target already exists or a creation race produces EEXIST, do not overwrite, truncate, unlink, or otherwise modify it. |
| B06-T14 | Exact write and close handling | Require `bytesWritten === expectedByteLength`. Treat write and close errors as failure. Partial writes and close failures must never be reported as success. |
| B06-T15 | No side effects / no private-data disclosure | Do not create temporary, backup, or service files in `runDir`. Do not recursively delete or remove foreign artifacts on failure. Return metadata only. Errors must not expose private buffers, release JSON, or WeakMap/store references. |

## 3.3. Required implementation review points

The following requirements must be checked during any future authorized implementation review.

### A. Filesystem identity

Filesystem operations must be bound to the verified directory handle and physical identity.

Path-based checks alone are insufficient when they leave a time-of-check/time-of-use race.

### B. POSIX behavior

The implementation must use appropriate descriptor-relative operations and no-follow semantics.

It must not treat an unavailable `O_NOFOLLOW` flag or a fallback value of zero as a security guarantee.

### C. Windows behavior

The implementation must not claim equivalent security merely because Node.js filesystem flags are available.

Native handle-based checks must establish the required directory and file identity.

If the necessary native guarantees cannot be established, the operation must fail closed.

### D. Exclusive creation

The target must be created exclusively.

An existing target must never be overwritten or truncated.

### E. Write completion

The implementation must verify the actual number of bytes written.

A successful call requires:

`bytesWritten === expectedByteLength`

Write errors, partial writes, and close errors must be handled as failures.

### F. Failure handling

The implementation must not reuse an unsafe rollback strategy that can recursively remove or unlink artifacts.

It must not delete foreign files or directories.

### G. Information disclosure

Returned metadata and errors must not expose:

- private buffers;
- private release JSON;
- internal WeakMap records;
- trusted verification store references.

### H. Compatibility

Existing exported API contracts must remain unchanged.

## 3.4. Current B06 source audit findings

The inspected `scripts/deliver-release.mjs` currently contains:

- `trustedVerificationStore` implemented as a WeakMap;
- a verification token created using `Object.freeze`;
- private verification records containing release identifiers, timestamps, counts, and private buffers;
- a `readTrustedSnapshot(token)` function;
- existing staging and rollback logic.

The following gaps were identified in the inspected source.

1. `materializeVerifiedReleaseInput` is absent.
2. The current trusted snapshot validation does not compare all frozen token fields against the corresponding private WeakMap fields.
3. Existing buffer integrity checks do not establish the complete proposed B06 contract.
4. Directory-chain validation relies on path-based `lstatSync` checks and does not establish a race-resistant opened-directory identity.
5. No required Windows-native `FILE_ATTRIBUTE_TAG_INFO` and `FILE_ID_INFO` verification was identified.
6. Existing no-follow flags use `O_NOFOLLOW` when available and otherwise may use zero.
7. The existing staging implementation does not establish the new API's exact byte-count requirement.
8. Existing rollback behavior can remove artifacts and is not automatically suitable for the proposed B06 function.
9. No `expectedRunDirId` parameter or corresponding identity check exists for this proposed function.
10. No dedicated tests for the new function were identified.

These findings describe the inspected implementation. They do not constitute permission to change it.

## 3.5. Existing test coverage and its limits

`tests/deliver-release.test.mjs` contains tests for the existing staging flow.

The reviewed tests include:

- forged verification result rejection;
- caller buffer mutation;
- release JSON mutation;
- manifest mutation;
- SHA-256 mismatch;
- byte-length mismatch;
- schema-version mismatch;
- release ID and timestamp mismatch;
- published count mismatch;
- synthetic record rejection;
- missing and extra input files;
- symlink and file identity checks;
- concurrent target creation;
- directory replacement;
- rollback behavior;
- rollback errors;
- preservation of foreign files;
- export-to-verify-to-stage flow;
- invalid UTF-8;
- concurrent file modification;
- injected open, fstat, write, and close faults;
- partial write rollback;
- custom operation isolation.

However:

**These tests concern existing Stage 12/Stage 13 functionality. They do not establish the proposed B06 materialization contract.**

No dedicated tests for `materializeVerifiedReleaseInput` were identified.

## 3.6. B06 closure requirements

R14-B06 must remain `OPEN` until all the following evidence is available:

1. Explicit Architect approval of the exact API and platform-specific security contract.
2. Authorized implementation of the new function.
3. Preservation of all existing exported API contracts.
4. Dedicated negative and boundary tests for B06-T01 through B06-T15.
5. Platform-specific verification for POSIX and Windows, or documented fail-closed behavior where required native guarantees cannot be established.
6. Actual test execution evidence showing successful results in the supported environments.
7. Independent Stage 13 audit confirming that no existing contract or security guarantee has regressed.

Passing adjacent Stage 12/Stage 13 tests alone is insufficient to close B06.

---

# 4. R14-B07 — Release ID Boundary and Platform-Safe Validation

## 4.1. Observed validator mismatch

The inspected source files contain two different release ID patterns.

### Stage 2

File:

`src/lib/contracts.ts`

Pattern:

`^[a-zA-Z0-9][a-zA-Z0-9._-]{1,79}$`

This pattern establishes:

- minimum length: 2;
- maximum length: 80;
- first character: ASCII alphanumeric;
- remaining characters: ASCII alphanumeric, period, underscore, or hyphen.

### Stage 13

File:

`scripts/deliver-release.mjs`

Pattern:

`^[A-Za-z0-9._-]+$`

This pattern:

- does not establish a minimum length of 2;
- does not establish a maximum length of 80;
- permits leading punctuation.

### Newline handling

Both patterns use JavaScript `$`.

JavaScript `$` can match before a final line terminator. Therefore, relying exclusively on these expressions is insufficient to establish rejection of all trailing newline cases.

An explicit newline/control-character guard is required by the interim Stage 14 acceptance criteria.

## 4.2. Interim Stage 14 acceptance rule

Until a separate Stage 13 change is explicitly approved, Stage 14 must accept only the intersection of the Stage 2 and Stage 13 identifier rules, together with explicit newline/control-character rejection.

A release ID is acceptable only if all the following conditions hold:

1. `typeof id === "string"`.
2. `id.length >= 2`.
3. `id.length <= 80`.
4. The ID contains no `\n` or `\r`.
5. The approved control-character policy is enforced.
6. The ID matches the Stage 2 pattern.
7. The ID matches the Stage 13 pattern.

This is an interim Stage 14 acceptance rule.

It does not authorize changing either existing validator.

## 4.3. Windows reserved device-name rule

Windows filesystem validation must apply a separate reserved-name check.

The check must be case-insensitive.

For the first dot-separated component of a path segment, trailing spaces must be trimmed before comparison.

Reject:

- `CON`
- `PRN`
- `AUX`
- `NUL`
- `COM1` through `COM9`
- `LPT1` through `LPT9`

Examples:

- `CON`
- `nul.1`
- `COM1.meta`
- `LPT9`

The filesystem validation must also reject path segments:

- `.`
- `..`

This rule is separate from the Stage 2 identifier grammar.

It must not be implemented by silently changing the Stage 2 `ID_RE`.

## 4.4. B07 acceptance test matrix

| Test ID | Input / scenario | Required acceptance criterion |
|---|---|---|
| B07-T01 | Empty string | Reject. |
| B07-T02 | One-character ID | Reject. |
| B07-T03 | Two-character valid ID, e.g. `a1` | Accept. |
| B07-T04 | Maximum-length valid ID: 80 characters | Accept. |
| B07-T05 | ID length 81 | Reject. |
| B07-T06 | Leading `.`, `_`, or `-` | Reject. |
| B07-T07 | Valid interior punctuation, e.g. `rel_2026.12-a` | Accept. |
| B07-T08 | Trailing LF and CRLF | Reject explicitly. Do not rely on JavaScript `$` behavior. |
| B07-T09 | Non-ASCII characters | Reject. Accepted identifier alphabet is ASCII only. |
| B07-T10 | Windows reserved device names and `.` / `..` path segments | Reject during Windows filesystem validation. Do not alter the Stage 2 `ID_RE`. |

## 4.5. Current B07 source audit findings

The inspected source establishes the following:

1. Stage 2 and Stage 13 use different regular expressions.
2. Stage 2 enforces a 2–80 character range and an alphanumeric first character.
3. Stage 13 permits a broader set of strings.
4. The inspected Stage 2 validator does not contain an explicit LF/CR guard.
5. The inspected Stage 13 validation does not establish the Stage 2 length and initial-character restrictions.
6. No Windows reserved device-name check was identified in the inspected implementation.

These findings establish a specification and validation mismatch requiring an explicit architectural decision.

They do not authorize modifying Stage 2 or Stage 13.

## 4.6. Existing test coverage and its limits

`tests/contracts.test.mjs` was reviewed in full.

It tests validators for:

- Source;
- Evidence;
- Claim;
- CatalogItem;
- CardVersion;
- Review;
- Dataset;
- duplicate and relationship constraints;
- synthetic records;
- review ordering.

However:

- it imports `src/lib/contracts.mjs`, not `src/lib/contracts.ts`;
- it does not contain dedicated release ID boundary tests;
- it does not establish the behavior of the target TypeScript validator.

`tests/release-builder.test.mjs` was also reviewed in full.

It tests release construction, approvals, duplicate slugs, synthetic records, reviews, roles, version links, ordering, malformed structures, and mutation behavior.

It does not contain dedicated release ID boundary tests.

`tests/release-exporter.test.mjs` contains Stage 12 export and verification tests, but no dedicated B07 boundary test matrix was identified.

A keyword search across the other test files identified ordinary valid release ID values, but did not identify dedicated tests for:

- minimum length;
- maximum length;
- leading punctuation;
- trailing LF;
- trailing CRLF;
- non-ASCII characters;
- Windows reserved device names.

These findings are limited to the reviewed and searched material.

## 4.7. B07 closure requirements

R14-B07 must remain `OPEN` until all the following evidence is available:

1. An explicit Architect decision determines whether Stage 13 `RELEASE_ID_RE` will be synchronized with Stage 2 `ID_RE`, or whether the intersection rule will be permanently adopted for Stage 14.
2. The decision is recorded in an authorized specification location.
3. Dedicated tests cover B07-T01 through B07-T10.
4. Tests explicitly cover trailing LF and CRLF.
5. Windows reserved-name behavior is tested on Windows.
6. Cross-platform identifier grammar and Windows filesystem restrictions remain separate concerns.
7. Actual test execution evidence is available.

Passing tests with ordinary valid release IDs is insufficient to close B07.

---

# 5. Consolidated audit findings

| Blocker | Finding | Dedicated coverage identified | Status |
|---|---|---|---|
| R14-B06 | Proposed `materializeVerifiedReleaseInput` API is absent from inspected source. | No dedicated tests identified. | `OPEN` |
| R14-B06 | Token identity and frozen-field consistency are not fully established by the inspected implementation. | No dedicated tests identified. | `OPEN` |
| R14-B06 | Expected physical run directory identity is not established by the proposed API. | No dedicated tests identified. | `OPEN` |
| R14-B06 | Required POSIX and Windows native filesystem guarantees are not established for the proposed API. | No dedicated tests identified. | `OPEN` |
| R14-B06 | Exact byte-count, close-error, and no-private-data-disclosure requirements are not established for the proposed API. | No dedicated tests identified. | `OPEN` |
| R14-B07 | Stage 2 and Stage 13 release ID grammars differ. | Dedicated boundary tests not identified. | `OPEN` |
| R14-B07 | Explicit LF/CRLF rejection is not established by the inspected validators. | Dedicated tests not identified. | `OPEN` |
| R14-B07 | Windows reserved device-name validation was not identified. | Dedicated tests not identified. | `OPEN` |

## 5.1. Overall conclusion

Based on the reviewed material:

**R14-B06:** Dedicated tests for the proposed `materializeVerifiedReleaseInput` function were not identified. Existing Stage 12/Stage 13 staging tests provide adjacent coverage but do not establish the B06 contract.

**R14-B07:** Dedicated boundary tests were not identified in the fully reviewed `contracts.test.mjs` and `release-builder.test.mjs`. The broader keyword search did not identify dedicated cases in the other test files. The `.mjs` import in `contracts.test.mjs` does not prove the behavior of `contracts.ts`.

These findings describe the inspected evidence only.

They do not prove that no indirect checks exist elsewhere in the repository.

No tests were executed. No pass/fail conclusions are made.

---

# 6. Change-control boundary

This document is an independent audit artifact.

It does not authorize:

- Stage 14 implementation;
- B06 implementation;
- B07 implementation;
- Stage 13 modifications;
- changes to `docs/STATIC-SITE-BUILD-ARCHITECTURE.md`;
- changes to source code;
- changes to dependencies;
- changes to configuration;
- changes to workflows;
- test execution;
- `next build`;
- deployment;
- Git commit, push, merge, or other repository history changes.

The accepted `R14-14-CLOSEOUT` documentary revision remains accepted and unchanged.

Stage 14 remains `OPEN`.

R14-B06 remains `OPEN`.

R14-B07 remains `OPEN`.

Any future implementation or test execution requires the applicable explicit approval and change-control authorization.

---

**End of audit artifact.**