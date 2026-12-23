import type { CatalogItem, Claim, Evidence, Locale, Review, Source } from "./contracts.ts";
import { isValidCalendarDate, isValidId, isValidIsoTimestamp, validateEvidence, validateSource } from "./contracts.ts";
import type { ComposedCardDraft } from "./card-composer.ts";
import { composeCardDraft } from "./card-composer.ts";
import type { SeoReviewResult } from "./seo-reviewer.ts";
import { reviewCardSeo } from "./seo-reviewer.ts";
import type { QualityGateResult } from "./quality-gate.ts";
import { evaluateQualityGate } from "./quality-gate.ts";
import type { PublicationGateResult } from "./publication-gate.ts";
import { evaluatePublicationGate } from "./publication-gate.ts";

export interface RunPipelineInput {
  versionId: string;
  version: number;
  locale: Locale;
  item: CatalogItem;
  claims: Claim[];
  evidenceList: Evidence[];
  sources: Source[];
  editorialNotes?: string[];
  humanReviews?: Review[];
  seoReviewId: string;
  qualityGateReviewId: string;
  composedAt: string;
  seoReviewedAt: string;
  qualityGateEvaluatedAt: string;
  publicationEvaluatedAt: string;
}

export interface PipelineRunResult {
  draft: ComposedCardDraft;
  seo: SeoReviewResult;
  qualityGate: QualityGateResult;
  publication: PublicationGateResult;
  publicationEvaluatedAt: string;
  allReviews: Review[];
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function parseCheckedTimestamp(value: unknown, fieldName: string): number {
  if (!isValidIsoTimestamp(value) || !isValidCalendarDate(value.slice(0, 10))) {
    throw new Error("Invalid ISO timestamp or calendar date for " + fieldName + ": " + String(value));
  }
  const ms = Date.parse(value);
  if (!Number.isFinite(ms)) {
    throw new Error("Unparseable timestamp for " + fieldName + ": " + String(value));
  }
  return ms;
}

export function runCatalogPipeline(input: RunPipelineInput): PipelineRunResult {
  if (!isPlainObject(input)) {
    throw new Error("Invalid pipeline input: expected plain object");
  }
  const composedMs = parseCheckedTimestamp(input.composedAt, "composedAt");
  const seoMs = parseCheckedTimestamp(input.seoReviewedAt, "seoReviewedAt");
  const qualityGateMs = parseCheckedTimestamp(input.qualityGateEvaluatedAt, "qualityGateEvaluatedAt");
  const publicationMs = parseCheckedTimestamp(input.publicationEvaluatedAt, "publicationEvaluatedAt");

  if (!(composedMs <= seoMs)) {
    throw new Error("Pipeline chronology violated: expected composedAt <= seoReviewedAt");
  }
  if (!(seoMs < qualityGateMs)) {
    throw new Error("Pipeline chronology violated: expected seoReviewedAt < qualityGateEvaluatedAt");
  }
  if (!(qualityGateMs <= publicationMs)) {
    throw new Error("Pipeline chronology violated: expected qualityGateEvaluatedAt <= publicationEvaluatedAt");
  }

  if (!Array.isArray(input.sources) || !Array.isArray(input.evidenceList)) {
    throw new Error("sources and evidenceList must be arrays");
  }

  let externalReviews: Review[];
  if (input.humanReviews === undefined) {
    externalReviews = [];
  } else if (Array.isArray(input.humanReviews)) {
    externalReviews = input.humanReviews;
  } else {
    throw new Error("Invalid humanReviews: expected undefined or array (null and other types are rejected)");
  }

  const seenSourceIds = new Set<string>();
  for (let i = 0; i < input.sources.length; i++) {
    const raw: unknown = input.sources[i];
    if (!isPlainObject(raw) || !isValidId(raw.id)) {
      throw new Error("Invalid Source at index " + i);
    }
    if (seenSourceIds.has(raw.id)) throw new Error("Duplicate Source id: " + raw.id);
    seenSourceIds.add(raw.id);
  }
  const validSourceIds = new Set<string>();
  for (let i = 0; i < input.sources.length; i++) {
    const raw: unknown = input.sources[i];
    const errs = validateSource(raw);
    if (errs.length > 0) throw new Error("Invalid Source at index " + i + ": " + errs.join("; "));
    validSourceIds.add((raw as Source).id);
  }

  const seenEvIds = new Set<string>();
  for (let i = 0; i < input.evidenceList.length; i++) {
    const raw: unknown = input.evidenceList[i];
    if (!isPlainObject(raw) || !isValidId(raw.id)) {
      throw new Error("Invalid Evidence at index " + i);
    }
    if (seenEvIds.has(raw.id)) throw new Error("Duplicate Evidence id: " + raw.id);
    seenEvIds.add(raw.id);
  }
  const validEvidenceIds = new Set<string>();
  for (let i = 0; i < input.evidenceList.length; i++) {
    const raw: unknown = input.evidenceList[i];
    const errs = validateEvidence(raw, validSourceIds);
    if (errs.length > 0) throw new Error("Invalid Evidence at index " + i + ": " + errs.join("; "));
    validEvidenceIds.add((raw as Evidence).id);
  }

  const draft = composeCardDraft({
    versionId: input.versionId,
    version: input.version,
    locale: input.locale,
    item: input.item,
    claims: input.claims,
    evidenceList: input.evidenceList,
    sources: input.sources,
    editorialNotes: input.editorialNotes,
    createdAt: input.composedAt
  });

  const seo = reviewCardSeo({
    reviewId: input.seoReviewId,
    item: input.item,
    cardVersion: draft.cardVersion,
    claims: input.claims,
    validEvidenceIds,
    reviewedAt: input.seoReviewedAt
  });

  const reviewsAfterSeo: Review[] = [...externalReviews, seo.review];

  const qualityGate = evaluateQualityGate({
    reviewId: input.qualityGateReviewId,
    item: input.item,
    cardVersion: draft.cardVersion,
    claims: input.claims,
    validEvidenceIds,
    reviews: reviewsAfterSeo,
    evaluatedAt: input.qualityGateEvaluatedAt
  });

  const allReviews: Review[] = [...reviewsAfterSeo, qualityGate.review];

  const publication = evaluatePublicationGate({
    item: input.item,
    cardVersion: draft.cardVersion,
    claims: input.claims,
    validEvidenceIds,
    reviews: allReviews,
    evaluatedAt: input.publicationEvaluatedAt
  });

  return {
    draft,
    seo,
    qualityGate,
    publication,
    publicationEvaluatedAt: input.publicationEvaluatedAt,
    allReviews
  };
}
