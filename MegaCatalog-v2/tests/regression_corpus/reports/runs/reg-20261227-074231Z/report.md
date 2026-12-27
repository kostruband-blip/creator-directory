# Regression Report — reg-20261227-074231Z

- **Run ID:** reg-20261227-074231Z
- **Date:** 2026-12-27T07:42:32Z
- **Git SHA:** 757128729e43bde0dcc9aceff842f369fa75ae77
- **Corpus version:** 1.0.0
- **Mode:** offline
- **Environment:** Python 3.11.2

## INPUT
- raw files: 74 paths verified
- slugs processed: ['abcmouse', 'duolingo-abc', 'little-passports', 'minecraft', 'pbs-kids-games', 'qustodio']

## OUTPUT
- abcmouse: sources=5 evidence=20 claims=18 assessments=18 spans=18
- duolingo-abc: sources=3 evidence=19 claims=18 assessments=18 spans=18
- little-passports: sources=4 evidence=34 claims=32 assessments=32 spans=32
- minecraft: sources=7 evidence=20 claims=15 assessments=15 spans=15
- pbs-kids-games: sources=2 evidence=2 claims=1 assessments=1 spans=1
- qustodio: sources=8 evidence=24 claims=18 assessments=18 spans=18

## COMPARISON (baseline → current)

- abcmouse: UNCHANGED
- duolingo-abc: UNCHANGED
- little-passports: UNCHANGED
- minecraft: UNCHANGED
- pbs-kids-games: UNCHANGED
- qustodio: UNCHANGED

## REGRESSIONS / IMPROVEMENTS

- Regressions/changes: none

## ERRORS

- none

## LIMITATIONS

- Legacy bundles lack versions[]/source_hash fields: sourceVersionId mechanics
  are not validated on this corpus (covered by separate unit fixtures).
- Quote validation runs against fetched source text via working copy only.

## FINAL STATUS: **PASS**

- Elapsed: 0.7s