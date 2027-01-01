import type { CardVersion, CatalogItem, Claim, GateDecision, Review, ReviewStage } from "./contracts.ts";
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

export interface QualityGateInput {
  reviewId: string;
  item: CatalogItem;
  cardVersion: CardVersion;
  claims: Claim[];
  validEvidenceIds: ReadonlySet<string> | string[];
  reviews: Review[];
  evaluatedAt: string;
}

/**
 * QualityGateResult semantics (Stage 8 runs after SEO Review and before Human Review):
 * - qualityGateApproved: true only when decision === "APPROVE".
 * - humanApproved: always false at Stage 8 (Human Review is a separate subsequent stage).
 * - readyForPublication: always strictly false at Stage 8 until Human Review completes.
 */
export interface QualityGateResult {
  review: Review;
  decision: GateDecision;
  qualityGateApproved: boolean;
  humanApproved: false;
  readyForPublication: false;
  blockingReasons: string[];
}

// Обязательное покрытие: только подтверждённое capability. pricing, limit, caveat и alternative
// необязательны: их отсутствие или unknownFields не блокируют APPROVE.
const REQUIRED_SECTIONS = ["capability"] as const;

/**
 * Обратная совместимость сигнатуры: оговорка `caveat` поддерживает `limit`.
 * Гейты больше не используют это правило: `limit` необязателен. Функция сохранена
 * с прежним входом (набор поддержанных категорий) и выходом (boolean).
 */
export function hasLimitCaveat(supportedCategories: ReadonlySet<string>): boolean {
  return supportedCategories.has("caveat");
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function normalizeEvidenceIdSet(raw: unknown): Set<string> {
  const out = new Set<string>();
  if (raw instanceof Set) {
    for (const id of raw) {
      if (!isValidId(id)) throw new Error("Invalid Evidence id in validEvidenceIds: " + String(id));
      out.add(id);
    }
    return out;
  }
  if (Array.isArray(raw)) {
    for (let i = 0; i < raw.length; i++) {
      const id: unknown = raw[i];
      if (!isValidId(id)) throw new Error("Invalid Evidence id at index " + i + ": " + String(id));
      out.add(id);
    }
    return out;
  }
  throw new Error("Invalid validEvidenceIds: expected Set or array");
}

function resolveLatestStageDecision(
  reviews: Review[],
  versionId: string,
  stage: ReviewStage,
  evaluatedAtMs: number
): { status: "missing" | "tie_conflict" | "decided"; decision?: GateDecision } {
  const matching = reviews.filter((rv) => {
    if (isSyntheticRecord(rv)) return false;
    if (rv.versionId !== versionId || rv.stage !== stage) return false;
    if (!isValidIsoTimestamp(rv.createdAt)) return false;
    if (!isValidCalendarDate(rv.createdAt.slice(0, 10))) return false;
    if (Date.parse(rv.createdAt) > evaluatedAtMs) return false;
    return validateReview(rv).length === 0;
  });
  if (matching.length === 0) return { status: "missing" };
  const latestTs = Math.max(...matching.map((rv) => Date.parse(rv.createdAt)));
  const atLatest = matching.filter((rv) => Date.parse(rv.createdAt) === latestTs);
  const decisions = new Set<GateDecision>(atLatest.map((rv) => rv.decision));
  if (decisions.size > 1) return { status: "tie_conflict" };
  const [only] = Array.from(decisions);
  return { status: "decided", decision: only };
}

export function evaluateQualityGate(input: QualityGateInput): QualityGateResult {
  if (!isPlainObject(input)) throw new Error("Invalid QualityGate input: expected plain object");
  if (!isValidId(input.reviewId)) throw new Error("Invalid reviewId: " + String(input.reviewId));
  if (!isValidIsoTimestamp(input.evaluatedAt)) throw new Error("Invalid evaluatedAt timestamp: " + String(input.evaluatedAt));
  const evalDate = input.evaluatedAt.slice(0, 10);
  if (!isValidCalendarDate(evalDate)) throw new Error("Invalid calendar date in evaluatedAt: " + evalDate);
  const evaluatedAtMs = Date.parse(input.evaluatedAt);

  const itemErrors = validateCatalogItem(input.item);
  if (itemErrors.length > 0) throw new Error("Invalid CatalogItem: " + itemErrors.join("; "));
  const cardErrors = validateCardVersion(input.cardVersion);
  if (cardErrors.length > 0) throw new Error("Invalid CardVersion: " + cardErrors.join("; "));
  if (input.cardVersion.itemId !== input.item.id) {
    throw new Error("CardVersion " + input.cardVersion.id + " belongs to item " + input.cardVersion.itemId + ", expected " + input.item.id);
  }
  if (!Array.isArray(input.claims)) throw new Error("Invalid claims: expected array");
  if (!Array.isArray(input.reviews)) throw new Error("Invalid reviews: expected array");

  const evIds = normalizeEvidenceIdSet(input.validEvidenceIds);

  const seenClaimIds = new Set<string>();
  const validatedClaims: Claim[] = [];
  for (let i = 0; i < input.claims.length; i++) {
    const raw: unknown = input.claims[i];
    if (!isPlainObject(raw) || !isValidId(raw.id)) throw new Error("Invalid Claim at index " + i);
    if (seenClaimIds.has(raw.id)) throw new Error("Duplicate Claim id: " + raw.id);
    seenClaimIds.add(raw.id);
    const errs = validateClaim(raw, evIds);
    if (errs.length > 0) throw new Error("Invalid Claim at index " + i + ": " + errs.join("; "));
    const typed = raw as unknown as Claim;
    if (typed.itemId !== input.item.id) {
      throw new Error("Claim " + typed.id + " belongs to item " + typed.itemId + ", expected " + input.item.id);
    }
    validatedClaims.push(typed);
  }

  const cardClaimSet = new Set<string>(input.cardVersion.claimIds);
  for (const cid of input.cardVersion.claimIds) {
    if (!seenClaimIds.has(cid)) throw new Error("CardVersion references missing Claim id: " + cid);
  }
  for (const clm of validatedClaims) {
    if (!cardClaimSet.has(clm.id)) throw new Error("Extra Claim not referenced by CardVersion: " + clm.id);
  }

  const seenReviewIds = new Set<string>();
  const validatedReviews: Review[] = [];
  for (let i = 0; i < input.reviews.length; i++) {
    const raw: unknown = input.reviews[i];
    if (!isPlainObject(raw) || !isValidId(raw.id)) throw new Error("Invalid Review at index " + i);
    if (seenReviewIds.has(raw.id)) throw new Error("Duplicate Review id: " + raw.id);
    seenReviewIds.add(raw.id);
    const errs = validateReview(raw);
    if (errs.length > 0) throw new Error("Invalid Review at index " + i + ": " + errs.join("; "));
    validatedReviews.push(raw as unknown as Review);
  }

  if (seenReviewIds.has(input.reviewId)) {
    throw new Error("Duplicate output Review id: " + input.reviewId);
  }

  const blockingReasons: string[] = [];
  let decision: GateDecision;

  const hasSynthetic =
    isSyntheticRecord(input.item) ||
    isSyntheticRecord(input.cardVersion) ||
    validatedClaims.some((c) => isSyntheticRecord(c));

  if (hasSynthetic) {
    decision = "REJECT";
    blockingReasons.push("Synthetic item, CardVersion, or Claim cannot pass Quality Gate");
  } else {
    const supportedCategories = new Set<string>();
    for (const clm of validatedClaims) {
      const expired = clm.volatile && clm.reviewAfter !== null && clm.reviewAfter < evalDate;
      if (expired) {
        blockingReasons.push("Expired volatile Claim: " + clm.id);
        continue;
      }
      if (clm.status === "supported") {
        supportedCategories.add(clm.category);
      } else {
        blockingReasons.push("Claim " + clm.id + " has non-supported status: " + clm.status);
      }
    }

    for (const section of REQUIRED_SECTIONS) {
      const hasUnknown = input.cardVersion.unknownFields.some(
        (u) => u.field === section || u.field.startsWith(section + ":")
      );
      if (!supportedCategories.has(section) || hasUnknown) {
        blockingReasons.push("Required section lacks current supported coverage: " + section);
      }
    }

    const seoState = resolveLatestStageDecision(validatedReviews, input.cardVersion.id, "seo_review", evaluatedAtMs);
    if (seoState.status === "missing") blockingReasons.push("Missing valid non-synthetic seo_review decision at or before evaluatedAt");
    else if (seoState.status === "tie_conflict") blockingReasons.push("Conflicting seo_review decisions at identical timestamp");
    else if (seoState.decision !== "APPROVE") blockingReasons.push("Latest seo_review decision is " + seoState.decision);

    decision = blockingReasons.length === 0 ? "APPROVE" : "REVISE";
  }

  const reviewReasons =
    blockingReasons.length > 0
      ? [...blockingReasons]
      : ["Quality Gate passed (awaiting subsequent Human Review; readyForPublication remains false)"];

  const review: Review = {
    id: input.reviewId,
    versionId: input.cardVersion.id,
    stage: "quality_gate",
    decision,
    reviewer: "architect",
    reasons: reviewReasons,
    createdAt: input.evaluatedAt
  };
  const revErrors = validateReview(review);
  if (revErrors.length > 0) throw new Error("Produced Quality Gate Review failed contract: " + revErrors.join("; "));

  return {
    review,
    decision,
    qualityGateApproved: decision === "APPROVE",
    humanApproved: false,
    readyForPublication: false,
    blockingReasons
  };
}
