# DATA-FLOW-MAP — Production data flow for MegaCatalog six-cards pipeline

**Corpus:** MegaCatalog Regression Data Corpus V1
**Source data:** real production run `20261224-155238Z` (six cards, 2026-12-24)
**Corpus location:** `MegaCatalog-v2/tests/regression_corpus/raw/kids-6/`

## Mermaid — full pipeline

```mermaid
flowchart TD
    subgraph S0["Stage 0 — Discovery / Research input"]
        P["profiles/*.json (discovery profiles)"]
        T["kids-6-raw.tar.gz<br/>fetch_results (URLs, statuses, text)"]
        P -->|select candidates| R
        T -->|fetched page text| R
    end

    subgraph S1["Stage 1 — Research (research_engine / gemini_pipeline)"]
        R["Research Engine<br/>source-materials.json<br/>(fetched full text per URL)"]
        GM["Gemini Pipeline<br/>(report.json: model, usage, claims returned)"]
        R --> GM
    end

    subgraph S2["Stage 2 — Evidence"]
        B["evidence-store-bundle.json<br/>sources[] / evidence[] / claims[]"]
        SM["source-materials.json"]
        R -->|raw_sources| B
        GM -->|candidate claims| B
        SM -->|full_text -> content_hash| B
    end

    subgraph S3["Stage 3 — Claims / Fact Check"]
        D["stage4-dossier.json<br/>sourceConflicts, candidateClaims, evidenceCoverage"]
        SA["semantic-assessments.json<br/>assessments (entailed/contradicted/inconclusive)"]
        B --> D
        B --> SA
        FC["fact-checker.verifyClaim (src/lib)"]
        D --> FC
    end

    subgraph S4["Stage 4 — Claim Gate / Editorial"]
        CG["claim-gate.splitSupportedClaims<br/>(scripts/claim-gate.mjs)"]
        EL["editorial-lint.checkEditorialLimits<br/>(scripts/editorial-lint.mjs)"]
        DR["draft-report.json<br/>supportedClaims, rejectedClaims, seoDecision, qualityGateDecision"]
        ED["editorial.json<br/>lead, pros, tradeoffs, verdict, faq, disclosure"]
        SA --> CG
        B --> CG
        CG --> DR
        ED --> EL
        DR --> EL
    end

    subgraph S5["Stage 5 — Gates / Publication"]
        QG["Quality Gate<br/>(qualityGateDecision, reasons)"]
        PG["Publication Gate<br/>(publishable, cardVersion)"]
        DR --> QG
        DR --> PG
    end

    TOP["report.json (top-level)<br/>per-slug stage + reasons"]
    QG --> TOP
    PG --> TOP

    B -.->|"evidenceIds / sourceId links"| D
    SA -.->|"assessment ids = claim ids"| DR
```

## Stage-by-stage map (per real file)

| Stage | Input (real corpus file) | Entry point (production) | Transformation | Output (real corpus file) | Validation |
|---|---|---|---|---|---|
| Discovery / input | `profiles/*.json`, fetch_results inside per-slug `report.json` | discovery profile selection | profile filtering + URL fetch | fetched page text stored in `source-materials.json` | fetch_results statuses (fetched / duplicate_text) |
| Research | `source-materials.json` | `research/research_engine.py`, `research/gemini_pipeline.py` | page text → candidate claims via Gemini | `report.json` (gemini_model, gemini_usage, gemini_claims_returned) | claims_accepted_after_exact_quote_check |
| Evidence | per-slug `report.json` + source text | evidence store assembly | sources[] + evidence[] + claims[] | `evidence-store-bundle.json` | every claim.evidenceIds resolves to evidence[].id |
| Source versions | bundle sources[] | `research/research_engine.py:build_source_record` | content_hash = sha256(normalized full_text); source_version_id = src-<hash12>-v | source records with content_hash_status=verified (in working copy; legacy raw has null) | content_hash_status must be verified or explicit unknown |
| Fact check | `stage4-dossier.json`, bundle claims | `src/lib/fact-checker.ts:verifyClaim` | claim + evidence + sources → FactCheckResult | evidence_records in enriched `semantic-assessments.json` | quote_validation, semantic_verification |
| Semantic verification | bundle claims | `research/semantic_verifier.py` | assessments per claim id | `semantic-assessments.json` | verdict in {entailed, contradicted, inconclusive} |
| Claim gate | enriched claims | `scripts/claim-gate.mjs:splitSupportedClaims` | split supported / rejected | `draft-report.json` supportedClaims / rejectedClaims | claim.status supported + no conflicts |
| Editorial | `editorial.json`, draft | `scripts/editorial-lint.mjs:checkEditorialLimits` | grounded assertions vs claims | draft editorial + warnings | ungrounded_assertion issues |
| Quality Gate | draft + evidence | Quality Gate contract (`src/lib`) | required sections + Claim coverage | `qualityGateDecision` + reasons | required section coverage |
| Publication Gate | draft | Publication Gate contract (`src/lib`) | publishable + cardVersion | `publishable`, `cardVersion` | publishable flag |
| Top report | all slug results | report aggregation | per-slug stage + reasons | top-level `report.json` | 6 entries, stage=quality_gate |

## Links verified on the real data (by stable IDs)

- **Source → SourceVersion:** legacy bundles have no `versions[]`; adapter recomputes
  `source_version_id` per source using the production algorithm (legacy_full_text
  resolution path in `_verify_evidence_records`).
- **Evidence → SourceVersion:** `evidence[].sourceId` → `sources[].id`;
  quote validation resolves the source text and computes `quote_hash` /
  `content_hash` per production rules.
- **Evidence → Claim:** `claim[].evidenceIds[]` → `evidence[].id`
  (verified: 102 claims, 0 broken links).
- **Claim → semantic/quote/editorial:** assessments keyed by claim id;
  quote validation per claim; editorial lint consumes claim ids for grounding.
- **Card → Claims / Quality Gate / Publication Gate:**
  `draft-report.cardVersion` composed from supportedClaims;
  `qualityGateDecision` / `seoDecision` recorded per card;
  `publishable` reflects Publication Gate on the draft.

## Determinism & reproducibility

- Raw corpus files are immutable (SHA-256 enforced, `checksums.sha256`).
- Runner modes: `integrity` (checksums only), `offline` (full pipeline,
  zero API/quota — semantic assessments are read from real stored data,
  claim gate + editorial lint are pure functions), `external`
  (only with explicit `--allow-external`).
- Re-running `--mode offline` reproduces the same baseline comparison
  (verified: all 6 slugs UNCHANGED).

## Error / limitation paths

- `dropped_claims.json` — claims dropped by research (present in 3 of 6 slugs);
  recorded in `report.json.dropped_claims_by_reason`.
- `use-cases.json` — evidence_status partial / insufficient, `missing_evidence`.
- Legacy limitation: no `versions[]` in raw bundles — sourceVersionId
  resolution falls back to legacy_full_text (documented in INVENTORY-REPORT.md).
