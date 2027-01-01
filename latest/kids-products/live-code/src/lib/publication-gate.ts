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

export interface PublicationGateInput {
  item: CatalogItem;
  cardVersion: CardVersion;
  claims: Claim[];
  validEvidenceIds: ReadonlySet<string> | string[];
  reviews: Review[];
  evaluatedAt: string;
}

export interface PublicationGateResult {
  decision: GateDecision;
  seoApproved: boolean;
  qualityGateApproved: boolean;
  humanApproved: boolean;
  readyForPublication: boolean;
  nextPublishedVersionId: string | null;
  updatedItem: CatalogItem;
  blockingReasons: string[];
}

// Обязательное покрытие: только подтверждённое capability. pricing, limit, caveat и alternative
// необязательны: их отсутствие или unknownFields не блокируют публикацию.
const REQUIRED_SECTIONS = ["capability"] as const;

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

function resolveLatestDecision(
  reviews: Review[],
  versionId: string,
  stage: ReviewStage,
  evaluatedAtMs: number,
  requireHumanRole: boolean
): { status: "missing" | "tie_conflict" | "decided"; decision?: GateDecision; timestampMs?: number } {
  const matching = reviews.filter((rv) => {
    if (isSyntheticRecord(rv)) return false;
    if (rv.versionId !== versionId || rv.stage !== stage) return false;
    if (requireHumanRole && rv.reviewer !== "human") return false;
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
  return { status: "decided", decision: only, timestampMs: latestTs };
}

export function evaluatePublicationGate(input: PublicationGateInput): PublicationGateResult {
  if (!isPlainObject(input)) throw new Error("Invalid PublicationGate input: expected plain object");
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
  for (let i = 0; i < input.claims.length; i++) {
    const raw: unknown = input.claims[i];
    if (!isPlainObject(raw) || !isValidId(raw.id)) throw new Error("Invalid Claim at index " + i);
    if (seenClaimIds.has(raw.id)) throw new Error("Duplicate Claim id: " + raw.id);
    seenClaimIds.add(raw.id);
  }
  const validatedClaims: Claim[] = [];
  for (let i = 0; i < input.claims.length; i++) {
    const raw: unknown = input.claims[i];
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
  for (let i = 0; i < input.reviews.length; i++) {
    const raw: unknown = input.reviews[i];
    if (!isPlainObject(raw) || !isValidId(raw.id)) throw new Error("Invalid Review at index " + i);
    if (seenReviewIds.has(raw.id)) throw new Error("Duplicate Review id: " + raw.id);
    seenReviewIds.add(raw.id);
  }
  const validatedReviews: Review[] = [];
  for (let i = 0; i < input.reviews.length; i++) {
    const raw: unknown = input.reviews[i];
    const errs = validateReview(raw);
    if (errs.length > 0) throw new Error("Invalid Review at index " + i + ": " + errs.join("; "));
    validatedReviews.push(raw as unknown as Review);
  }

  const blockingReasons: string[] = [];
  let seoApproved = false;
  let qualityGateApproved = false;
  let humanApproved = false;
  let decision: GateDecision;

  const hasSynthetic =
    isSyntheticRecord(input.item) ||
    isSyntheticRecord(input.cardVersion) ||
    validatedClaims.some((c) => isSyntheticRecord(c));

  if (hasSynthetic) {
    decision = "REJECT";
    blockingReasons.push("Synthetic item, CardVersion, or Claim can never be published");
  } else {
    const supportedCategories = new Set<string>();
    for (const clm of validatedClaims) {
      const expired = clm.volatile && clm.reviewAfter !== null && clm.reviewAfter < evalDate;
      if (expired) {
        blockingReasons.push("Expired volatile Claim: " + clm.id);
        continue;
      }
      if (clm.status === "supported") supportedCategories.add(clm.category);
      else blockingReasons.push("Claim " + clm.id + " has non-supported status: " + clm.status);
    }

    for (const section of REQUIRED_SECTIONS) {
      const hasUnknown = input.cardVersion.unknownFields.some(
        (u) => u.field === section || u.field.startsWith(section + ":")
      );
      if (!supportedCategories.has(section) || hasUnknown) {
        blockingReasons.push("Required section lacks current supported coverage: " + section);
      }
    }

    const seoState = resolveLatestDecision(validatedReviews, input.cardVersion.id, "seo_review", evaluatedAtMs, false);
    if (seoState.status === "missing") blockingReasons.push("Missing valid non-synthetic seo_review APPROVE");
    else if (seoState.status === "tie_conflict") blockingReasons.push("Conflicting seo_review decisions at identical timestamp");
    else if (seoState.decision !== "APPROVE") blockingReasons.push("Latest seo_review decision is " + seoState.decision);
    else seoApproved = true;

    const qgState = resolveLatestDecision(validatedReviews, input.cardVersion.id, "quality_gate", evaluatedAtMs, false);
    if (qgState.status === "missing") blockingReasons.push("Missing valid non-synthetic quality_gate APPROVE");
    else if (qgState.status === "tie_conflict") blockingReasons.push("Conflicting quality_gate decisions at identical timestamp");
    else if (qgState.decision !== "APPROVE") blockingReasons.push("Latest quality_gate decision is " + qgState.decision);
    else qualityGateApproved = true;

    const humState = resolveLatestDecision(validatedReviews, input.cardVersion.id, "human_review", evaluatedAtMs, true);
    if (humState.status === "missing") blockingReasons.push("Missing valid non-synthetic human_review APPROVE");
    else if (humState.status === "tie_conflict") blockingReasons.push("Conflicting human_review decisions at identical timestamp");
    else if (humState.decision !== "APPROVE") blockingReasons.push("Latest human_review decision is " + humState.decision);
    else humanApproved = true;

    if (seoApproved && qualityGateApproved && qgState.timestampMs! <= seoState.timestampMs!) {
      blockingReasons.push("Approval sequence violated: quality_gate APPROVE must be strictly later than seo_review APPROVE");
    }
    if (qualityGateApproved && humanApproved && humState.timestampMs! <= qgState.timestampMs!) {
      blockingReasons.push("Approval sequence violated: human_review APPROVE must be strictly later than quality_gate APPROVE");
    }
    decision = blockingReasons.length === 0 ? "APPROVE" : "REVISE";
  }

  const readyForPublication =
    decision === "APPROVE" && seoApproved && qualityGateApproved && humanApproved;
  const nextPublishedVersionId = readyForPublication ? input.cardVersion.id : input.item.publishedVersionId;
  const updatedItem: CatalogItem = {
    ...input.item,
    publishedVersionId: nextPublishedVersionId
  };

  return {
    decision,
    seoApproved,
    qualityGateApproved,
    humanApproved,
    readyForPublication,
    nextPublishedVersionId,
    updatedItem,
    blockingReasons
  };
}
