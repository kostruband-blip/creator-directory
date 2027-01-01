import type { CardVersion, CatalogItem, Claim, GateDecision, Review } from "./contracts.ts";
import {
  isSyntheticRecord,
  isValidCalendarDate,
  isValidId,
  isValidIsoTimestamp,
  validateCardVersion,
  validateCatalogItem,
  validateClaim,
  validateReview
} from "./contracts.ts";

export interface SeoReviewInput {
  reviewId: string;
  item: CatalogItem;
  cardVersion: CardVersion;
  claims: Claim[];
  validEvidenceIds: ReadonlySet<string> | string[];
  reviewedAt: string;
}

/**
 * SeoReviewResult semantics:
 * - decision === "APPROVE" means only that SEO & Structure Review passed.
 * - indexable reflects SEO structural readiness ONLY; it does NOT authorize
 *   publication, live search-engine indexing, changing publishedVersionId,
 *   or bypassing Quality Gate and human_review.
 * - publishable is always strictly false.
 */
export interface SeoReviewResult {
  review: Review;
  decision: GateDecision;
  indexable: boolean;
  canonicalPath: string;
  missingSections: string[];
  publishable: false;
}

// Обязательное покрытие: только подтверждённое capability. pricing, limit, caveat и alternative
// необязательны: их отсутствие или unknownFields не дают REVISE.
const REQUIRED_SECTIONS = ["capability"] as const;
const MIN_SUMMARY_LENGTH = 30;
const MAX_SUMMARY_LENGTH = 240;

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function normalizeEvidenceIdSet(raw: unknown): Set<string> {
  const result = new Set<string>();
  if (raw instanceof Set) {
    for (const entry of raw) {
      if (!isValidId(entry)) {
        throw new Error("Invalid Evidence id in validEvidenceIds: " + String(entry));
      }
      result.add(entry);
    }
    return result;
  }
  if (Array.isArray(raw)) {
    for (let i = 0; i < raw.length; i++) {
      const entry: unknown = raw[i];
      if (!isValidId(entry)) {
        throw new Error("Invalid Evidence id in validEvidenceIds at index " + i + ": " + String(entry));
      }
      result.add(entry);
    }
    return result;
  }
  throw new Error("Invalid validEvidenceIds argument: expected array or Set of Evidence IDs");
}

export function reviewCardSeo(input: SeoReviewInput): SeoReviewResult {
  if (!isPlainObject(input)) {
    throw new Error("Invalid SEO review input: expected plain object");
  }
  if (!isValidId(input.reviewId)) {
    throw new Error("Invalid reviewId: " + String(input.reviewId));
  }
  if (!isValidIsoTimestamp(input.reviewedAt)) {
    throw new Error("Invalid reviewedAt ISO timestamp: " + String(input.reviewedAt));
  }
  const reviewedDate = input.reviewedAt.slice(0, 10);
  if (!isValidCalendarDate(reviewedDate)) {
    throw new Error("Invalid calendar date prefix in reviewedAt: " + reviewedDate);
  }
  const itemErrors = validateCatalogItem(input.item);
  if (itemErrors.length > 0) {
    throw new Error("Invalid CatalogItem: " + itemErrors.join("; "));
  }
  const cardErrors = validateCardVersion(input.cardVersion);
  if (cardErrors.length > 0) {
    throw new Error("Invalid CardVersion: " + cardErrors.join("; "));
  }
  if (input.cardVersion.itemId !== input.item.id) {
    throw new Error(
      "CardVersion " + input.cardVersion.id + " belongs to item " + input.cardVersion.itemId + ", expected " + input.item.id
    );
  }
  if (!Array.isArray(input.claims)) {
    throw new Error("Invalid claims argument: expected array");
  }
  const independentEvidenceIds = normalizeEvidenceIdSet(input.validEvidenceIds);

  const seenClaimIds = new Set<string>();
  const validatedClaims: Claim[] = [];
  for (let i = 0; i < input.claims.length; i++) {
    const raw: unknown = input.claims[i];
    if (!isPlainObject(raw)) {
      throw new Error("Invalid Claim at index " + i + ": expected plain object");
    }
    if (!isValidId(raw.id)) {
      throw new Error("Invalid Claim at index " + i + ": invalid id " + String(raw.id));
    }
    if (seenClaimIds.has(raw.id)) {
      throw new Error("Duplicate Claim id in claims: " + raw.id);
    }
    seenClaimIds.add(raw.id);

    const clmErrors = validateClaim(raw, independentEvidenceIds);
    if (clmErrors.length > 0) {
      throw new Error("Invalid Claim at index " + i + ": " + clmErrors.join("; "));
    }
    const typed = raw as unknown as Claim;
    if (typed.itemId !== input.item.id) {
      throw new Error(
        "Claim " + typed.id + " belongs to item " + typed.itemId + ", expected " + input.item.id
      );
    }
    validatedClaims.push(typed);
  }

  const cardClaimSet = new Set<string>(input.cardVersion.claimIds);
  for (const cid of input.cardVersion.claimIds) {
    if (!seenClaimIds.has(cid)) {
      throw new Error("CardVersion references missing Claim id: " + cid);
    }
  }
  for (const clm of validatedClaims) {
    if (!cardClaimSet.has(clm.id)) {
      throw new Error("Extra Claim not referenced by CardVersion: " + clm.id);
    }
  }

  const supportedCategories = new Set<string>();
  const expiredClaimIds: string[] = [];
  const syntheticClaimIds: string[] = [];
  for (const clm of validatedClaims) {
    const isSyntheticClaim = isSyntheticRecord(clm);
    const isExpiredVolatile =
      clm.volatile && clm.reviewAfter !== null && clm.reviewAfter < reviewedDate;
    if (isSyntheticClaim) {
      syntheticClaimIds.push(clm.id);
      continue;
    }
    if (isExpiredVolatile) {
      expiredClaimIds.push(clm.id);
      continue;
    }
    if (clm.status === "supported") {
      supportedCategories.add(clm.category);
    }
  }

  const missingSections: string[] = [];
  for (const section of REQUIRED_SECTIONS) {
    const hasGap = input.cardVersion.unknownFields.some(
      (u) => u.field === section || u.field.startsWith(section + ":")
    );
    if (!supportedCategories.has(section) || hasGap) {
      missingSections.push(section);
    }
  }

  const reasons: string[] = [];
  let decision: GateDecision;
  const synthetic =
    isSyntheticRecord(input.item) || isSyntheticRecord(input.cardVersion);

  if (synthetic) {
    decision = "REJECT";
    reasons.push("Synthetic item or CardVersion must never pass SEO & Structure Review");
  } else {
    const trimmedSummary = input.cardVersion.summary.trim();
    if (trimmedSummary.length < MIN_SUMMARY_LENGTH || trimmedSummary.length > MAX_SUMMARY_LENGTH) {
      reasons.push(
        "Summary length (" + trimmedSummary.length + ") must be between " + MIN_SUMMARY_LENGTH + " and " + MAX_SUMMARY_LENGTH + " characters"
      );
    }
    if (input.cardVersion.claimIds.length === 0) {
      reasons.push("CardVersion contains no linked factual Claims");
    }
    if (syntheticClaimIds.length > 0) {
      reasons.push("Synthetic Claim(s) excluded from section coverage: " + syntheticClaimIds.join(", "));
    }
    if (expiredClaimIds.length > 0) {
      reasons.push("Expired volatile Claim(s) excluded from section coverage: " + expiredClaimIds.join(", "));
    }
    if (missingSections.length > 0) {
      reasons.push("Required sections lacking supported Claim coverage: " + missingSections.join(", "));
    }
    if (reasons.length > 0) {
      decision = "REVISE";
    } else {
      decision = "APPROVE";
      reasons.push("SEO & Structure Review passed (does not authorize publication, live indexing, or bypassing Quality Gate / human_review)");
    }
  }

  const review: Review = {
    id: input.reviewId,
    versionId: input.cardVersion.id,
    stage: "seo_review",
    decision,
    reviewer: "developer",
    reasons,
    createdAt: input.reviewedAt
  };
  const revErrors = validateReview(review);
  if (revErrors.length > 0) {
    throw new Error("Produced Review failed contract: " + revErrors.join("; "));
  }

  return {
    review,
    decision,
    indexable: decision === "APPROVE",
    canonicalPath: "/" + input.cardVersion.locale + "/catalog/" + input.item.slug,
    missingSections,
    publishable: false
  };
}
