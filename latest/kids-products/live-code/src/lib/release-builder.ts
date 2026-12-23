import type {
  CardVersion,
  CatalogDataset,
  CatalogItem,
  Claim,
  Evidence,
  Review,
  Source
} from "./contracts.ts";
import {
  isSyntheticRecord,
  isValidCalendarDate,
  isValidId,
  isValidIsoTimestamp,
  validateDataset,
  validateEvidence,
  validateReview,
  validateSource
} from "./contracts.ts";
import type { PipelineRunResult } from "./pipeline.ts";
import { evaluatePublicationGate } from "./publication-gate.ts";

export interface ReleaseCandidateEntry {
  pipelineResult: PipelineRunResult;
  claims: Claim[];
  evidenceList: Evidence[];
  sources: Source[];
}

export interface BuildReleaseInput {
  releaseId: string;
  builtAt: string;
  entries: ReleaseCandidateEntry[];
}

export interface CatalogReleaseSnapshot {
  schemaVersion: "catalog-release-v1";
  releaseId: string;
  builtAt: string;
  dataset: CatalogDataset;
  publishedCount: number;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function entryErr(index: number, field: string, reason: string): Error {
  return new Error("Release entry[" + index + "]." + field + ": " + reason);
}

function addUniqueById<T extends { id: string }>(
  target: T[],
  seen: Set<string>,
  record: T,
  entityName: string,
  entryIndex: number,
  field: string
): void {
  if (!isPlainObject(record) || !isValidId(record.id)) {
    throw entryErr(entryIndex, field, "invalid " + entityName + " record or id");
  }
  if (isSyntheticRecord(record)) {
    throw entryErr(entryIndex, field, "synthetic " + entityName + " record forbidden: " + record.id);
  }
  if (seen.has(record.id)) {
    throw entryErr(entryIndex, field, "duplicate " + entityName + " id across release entries: " + record.id);
  }
  seen.add(record.id);
  target.push(record);
}

export function buildCatalogRelease(input: BuildReleaseInput): CatalogReleaseSnapshot {
  if (!isPlainObject(input)) {
    throw new Error("Invalid release input: expected plain object");
  }
  if (!isValidId(input.releaseId)) {
    throw new Error("Invalid releaseId: " + String(input.releaseId));
  }
  if (!isValidIsoTimestamp(input.builtAt) || !isValidCalendarDate(input.builtAt.slice(0, 10))) {
    throw new Error("Invalid builtAt ISO timestamp: " + String(input.builtAt));
  }
  if (!Array.isArray(input.entries) || input.entries.length === 0) {
    throw new Error("Release entries must be a non-empty array");
  }

  const sources: Source[] = [];
  const evidence: Evidence[] = [];
  const claims: Claim[] = [];
  const items: CatalogItem[] = [];
  const cardVersions: CardVersion[] = [];
  const reviews: Review[] = [];

  const seenSources = new Set<string>();
  const seenEvidence = new Set<string>();
  const seenClaims = new Set<string>();
  const seenItems = new Set<string>();
  const seenSlugs = new Set<string>();
  const seenVersions = new Set<string>();
  const seenReviews = new Set<string>();

  for (let i = 0; i < input.entries.length; i++) {
    const entry: unknown = input.entries[i];
    if (!isPlainObject(entry)) {
      throw entryErr(i, "entry", "expected plain object");
    }
    const pr: unknown = entry.pipelineResult;
    if (!isPlainObject(pr)) {
      throw entryErr(i, "pipelineResult", "expected plain object");
    }
    const pub: unknown = pr.publication;
    if (!isPlainObject(pub)) {
      throw entryErr(i, "pipelineResult.publication", "expected plain object");
    }
    const draft: unknown = pr.draft;
    if (!isPlainObject(draft)) {
      throw entryErr(i, "pipelineResult.draft", "expected plain object");
    }
    const pubItem: unknown = pub.updatedItem;
    if (!isPlainObject(pubItem)) {
      throw entryErr(i, "pipelineResult.publication.updatedItem", "expected plain object");
    }
    const cardVer: unknown = draft.cardVersion;
    if (!isPlainObject(cardVer)) {
      throw entryErr(i, "pipelineResult.draft.cardVersion", "expected plain object");
    }
    const pubEvalAt: unknown = pr.publicationEvaluatedAt;
    if (!isValidIsoTimestamp(pubEvalAt) || !isValidCalendarDate(pubEvalAt.slice(0, 10))) {
      throw entryErr(i, "pipelineResult.publicationEvaluatedAt", "expected valid ISO timestamp and calendar date");
    }
    if (Date.parse(pubEvalAt) > Date.parse(input.builtAt)) {
      throw entryErr(i, "pipelineResult.publicationEvaluatedAt", "must not be later than builtAt");
    }
    const allReviews: unknown = pr.allReviews;
    if (!Array.isArray(allReviews)) {
      throw entryErr(i, "pipelineResult.allReviews", "expected array");
    }
    const rawClaims: unknown = entry.claims;
    if (!Array.isArray(rawClaims)) {
      throw entryErr(i, "claims", "expected array");
    }
    const rawEvidence: unknown = entry.evidenceList;
    if (!Array.isArray(rawEvidence)) {
      throw entryErr(i, "evidenceList", "expected array");
    }
    const rawSources: unknown = entry.sources;
    if (!Array.isArray(rawSources)) {
      throw entryErr(i, "sources", "expected array");
    }

    if (
      pub.decision !== "APPROVE" ||
      pub.readyForPublication !== true ||
      pub.seoApproved !== true ||
      pub.qualityGateApproved !== true ||
      pub.humanApproved !== true
    ) {
      throw entryErr(i, "pipelineResult.publication", "publication approval flags are not all approved");
    }

    const validSourceIds = new Set<string>();
    for (let s = 0; s < rawSources.length; s++) {
      const src: unknown = rawSources[s];
      if (!isPlainObject(src)) {
        throw entryErr(i, "sources[" + s + "]", "expected plain object");
      }
      const sErrs = validateSource(src);
      if (sErrs.length > 0) {
        throw entryErr(i, "sources[" + s + "]", sErrs.join("; "));
      }
      validSourceIds.add((src as unknown as Source).id);
    }

    const validEvidenceIds = new Set<string>();
    for (let e = 0; e < rawEvidence.length; e++) {
      const ev: unknown = rawEvidence[e];
      if (!isPlainObject(ev)) {
        throw entryErr(i, "evidenceList[" + e + "]", "expected plain object");
      }
      const eErrs = validateEvidence(ev, validSourceIds);
      if (eErrs.length > 0) {
        throw entryErr(i, "evidenceList[" + e + "]", eErrs.join("; "));
      }
      validEvidenceIds.add((ev as unknown as Evidence).id);
    }

    for (let r = 0; r < allReviews.length; r++) {
      const rv: unknown = allReviews[r];
      if (!isPlainObject(rv)) {
        throw entryErr(i, "pipelineResult.allReviews[" + r + "]", "expected plain object");
      }
      const rErrs = validateReview(rv);
      if (rErrs.length > 0) {
        throw entryErr(i, "pipelineResult.allReviews[" + r + "]", rErrs.join("; "));
      }
      if (rv.versionId !== cardVer.id) {
        throw entryErr(i, "pipelineResult.allReviews[" + r + "]", "review versionId does not match cardVersion.id");
      }
    }

    let recheck;
    try {
      recheck = evaluatePublicationGate({
        item: pubItem as unknown as CatalogItem,
        cardVersion: cardVer as unknown as CardVersion,
        claims: rawClaims as unknown as Claim[],
        validEvidenceIds,
        reviews: allReviews as unknown as Review[],
        evaluatedAt: pubEvalAt
      });
    } catch (err) {
      throw entryErr(i, "pipelineResult", (err as Error).message);
    }

    if (
      recheck.decision !== "APPROVE" ||
      recheck.readyForPublication !== true ||
      recheck.seoApproved !== true ||
      recheck.qualityGateApproved !== true ||
      recheck.humanApproved !== true
    ) {
      throw entryErr(
        i,
        "pipelineResult.allReviews",
        "independent Publication Gate verification failed: " + recheck.blockingReasons.join("; ")
      );
    }

    const typedItem = pubItem as unknown as CatalogItem;
    const typedCard = cardVer as unknown as CardVersion;
    if (typedItem.publishedVersionId !== typedCard.id) {
      throw entryErr(i, "pipelineResult.publication.updatedItem", "publishedVersionId does not match approved CardVersion");
    }
    if (seenSlugs.has(typedItem.slug)) {
      throw entryErr(i, "pipelineResult.publication.updatedItem", "duplicate CatalogItem slug: " + typedItem.slug);
    }
    seenSlugs.add(typedItem.slug);

    for (let s = 0; s < rawSources.length; s++) {
      addUniqueById(sources, seenSources, rawSources[s] as Source, "Source", i, "sources[" + s + "]");
    }
    for (let e = 0; e < rawEvidence.length; e++) {
      addUniqueById(evidence, seenEvidence, rawEvidence[e] as Evidence, "Evidence", i, "evidenceList[" + e + "]");
    }
    for (let c = 0; c < rawClaims.length; c++) {
      addUniqueById(claims, seenClaims, rawClaims[c] as Claim, "Claim", i, "claims[" + c + "]");
    }
    addUniqueById(items, seenItems, typedItem, "CatalogItem", i, "pipelineResult.publication.updatedItem");
    addUniqueById(cardVersions, seenVersions, typedCard, "CardVersion", i, "pipelineResult.draft.cardVersion");
    for (let r = 0; r < allReviews.length; r++) {
      addUniqueById(reviews, seenReviews, allReviews[r] as Review, "Review", i, "pipelineResult.allReviews[" + r + "]");
    }
  }

  const dataset: CatalogDataset = {
    sources,
    evidence,
    claims,
    items,
    cardVersions,
    reviews
  };
  const errors = validateDataset(dataset, { allowSynthetic: false });
  if (errors.length > 0) {
    throw new Error("Catalog release failed dataset integrity check: " + errors.join("; "));
  }

  return {
    schemaVersion: "catalog-release-v1",
    releaseId: input.releaseId,
    builtAt: input.builtAt,
    dataset,
    publishedCount: items.length
  };
}
