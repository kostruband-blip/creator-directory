# Regression Report — reg-20261227-073145Z

- **Run ID:** reg-20261227-073145Z
- **Date:** 2026-12-27T07:31:45Z
- **Git SHA:** 757128729e43bde0dcc9aceff842f369fa75ae77
- **Corpus version:** 1.0.0
- **Mode:** integrity
- **Environment:** Python 3.11.2

## INPUT
- raw files: 74 paths verified
- slugs processed: none

## OUTPUT

## COMPARISON (baseline → current)


## REGRESSIONS / IMPROVEMENTS

- Regressions/changes: none

## ERRORS

- 2 errors
  - archive/extracted mismatch: only_archive=['20261224-155238Z/abcmouse/gemini-runs/20261224-152002-285012/draft-report.json', '20261224-155238Z/abcmouse/gemini-runs/20261224-152002-285012/editorial.json', '20261224-155238Z/abcmouse/gemini-runs/20261224-152002-285012/evidence-store-bundle.json'] only_extracted=['20261224-155238Z/20261224-155238Z/abcmouse/gemini-runs/20261224-152002-285012/draft-report.json', '20261224-155238Z/20261224-155238Z/abcmouse/gemini-runs/20261224-152002-285012/editorial.json', '20261224-155238Z/20261224-155238Z/abcmouse/gemini-runs/20261224-152002-285012/evidence-store-bundle.json']
  - manifest total_files=52 but raw has 53 files

## LIMITATIONS

- Legacy bundles lack versions[]/source_hash fields: sourceVersionId mechanics
  are not validated on this corpus (covered by separate unit fixtures).
- Quote validation runs against fetched source text via working copy only.

## FINAL STATUS: **FAIL**

- Elapsed: 0.0s