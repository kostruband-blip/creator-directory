import type { Claim, ClaimStatus, Evidence, Source } from "./contracts.ts";
import { isValidCalendarDate, isValidId, validateClaim, validateEvidence, validateSource } from "./contracts.ts";

export type SemanticAssessment = "not_provided" | "entailed" | "contradicted" | "inconclusive";

export interface FactCheckResult {
  claim: Claim;
  previousStatus: ClaimStatus;
  nextStatus: ClaimStatus;
  structuralChainValid: boolean;
  semanticAssessment: SemanticAssessment;
  validEvidenceIds: string[];
  validContradictingEvidenceIds: string[];
  invalidReferenceIds: string[];
  reasons: string[];
  checkedAsOf: string;
  publishable: false;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function verifyClaim(
  claim: Claim,
  evidenceList: Evidence[],
  sources: Source[],
  asOfDate: string,
  semanticAssessment: SemanticAssessment = "not_provided"
): FactCheckResult {
  if (!isPlainObject(claim)) {
    throw new Error("Invalid claim argument: expected plain object");
  }
  if (!Array.isArray(evidenceList)) {
    throw new Error("Invalid evidenceList argument: expected array");
  }
  if (!Array.isArray(sources)) {
    throw new Error("Invalid sources argument: expected array");
  }
  if (!isValidCalendarDate(asOfDate)) {
    throw new Error("Invalid asOfDate calendar date: " + String(asOfDate));
  }

  const seenSourceIds = new Set<string>();
  for (let i = 0; i < sources.length; i++) {
    const src: unknown = sources[i];
    if (!isPlainObject(src)) {
      throw new Error("Invalid Source at index " + i + ": expected plain object");
    }
    if (!isValidId(src.id)) {
      throw new Error("Invalid Source at index " + i + ": invalid id " + String(src.id));
    }
    if (seenSourceIds.has(src.id)) {
      throw new Error("Duplicate Source id: " + src.id);
    }
    seenSourceIds.add(src.id);
  }
  const validatedSources: Source[] = [];
  for (let i = 0; i < sources.length; i++) {
    const src: unknown = sources[i];
    const srcErrors = validateSource(src);
    if (srcErrors.length > 0) {
      throw new Error("Invalid Source at index " + i + ": " + srcErrors.join("; "));
    }
    validatedSources.push(src as unknown as Source);
  }

  const sourceById = new Map<string, Source>();
  const validSourceIds = new Set<string>();
  for (const src of validatedSources) {
    sourceById.set(src.id, src);
    validSourceIds.add(src.id);
  }

  const seenEvidenceIds = new Set<string>();
  for (let i = 0; i < evidenceList.length; i++) {
    const ev: unknown = evidenceList[i];
    if (!isPlainObject(ev)) {
      throw new Error("Invalid Evidence at index " + i + ": expected plain object");
    }
    if (!isValidId(ev.id)) {
      throw new Error("Invalid Evidence at index " + i + ": invalid id " + String(ev.id));
    }
    if (seenEvidenceIds.has(ev.id)) {
      throw new Error("Duplicate Evidence id: " + ev.id);
    }
    seenEvidenceIds.add(ev.id);
  }
  const validatedEvidence: Evidence[] = [];
  for (let i = 0; i < evidenceList.length; i++) {
    const ev: unknown = evidenceList[i];
    const evErrors = validateEvidence(ev, validSourceIds);
    if (evErrors.length > 0) {
      throw new Error("Invalid Evidence at index " + i + ": " + evErrors.join("; "));
    }
    validatedEvidence.push(ev as unknown as Evidence);
  }

  const evidenceById = new Map<string, Evidence>();
  const allEvidenceIds = new Set<string>();
  for (const ev of validatedEvidence) {
    if (sourceById.has(ev.sourceId)) {
      evidenceById.set(ev.id, ev);
      allEvidenceIds.add(ev.id);
    }
  }

  const baseErrors = validateClaim(claim, allEvidenceIds);
  if (baseErrors.length > 0) {
    throw new Error("Invalid input Claim: " + baseErrors.join("; "));
  }

  const validSupport: string[] = [];
  const validContra: string[] = [];
  const invalidRefs: string[] = [];
  const reasons: string[] = [];

  for (const eid of claim.evidenceIds) {
    if (evidenceById.has(eid)) validSupport.push(eid);
    else invalidRefs.push(eid);
  }
  for (const cid of claim.contradictingEvidenceIds) {
    if (evidenceById.has(cid)) validContra.push(cid);
    else invalidRefs.push(cid);
  }
  if (invalidRefs.length > 0) {
    reasons.push("Unverified or invalid Evidence references: " + invalidRefs.join(", "));
  }
  if (validContra.length > 0) {
    reasons.push(
      "Candidate contradicting Evidence reference(s) preserved (" +
      validContra.join(", ") +
      "), but reference presence alone does not prove semantic contradiction"
    );
  }

  const structuralChainValid =
    (validSupport.length > 0 || validContra.length > 0) && invalidRefs.length === 0;
  if (!["not_provided", "entailed", "contradicted", "inconclusive"].includes(semanticAssessment)) {
    throw new Error("Invalid semanticAssessment argument: " + String(semanticAssessment));
  }
  const isExpiredVolatile =
    claim.volatile && claim.reviewAfter !== null && claim.reviewAfter < asOfDate;

  let nextStatus: ClaimStatus;
  if (isExpiredVolatile && (claim.evidenceIds.length > 0 || claim.contradictingEvidenceIds.length > 0)) {
    nextStatus = "stale";
    reasons.push("Volatile Claim expired after reviewAfter=" + String(claim.reviewAfter));
  } else if (structuralChainValid && semanticAssessment === "entailed" && validSupport.length > 0) {
    nextStatus = "supported";
    reasons.push("Structural Evidence chain is valid and semantic assessment entailed the Claim");
  } else if (structuralChainValid && semanticAssessment === "contradicted") {
    nextStatus = "contradicted";
    reasons.push("Semantic assessment contradicted the Claim against Evidence");
  } else {
    nextStatus = "insufficient";
    if (structuralChainValid) {
      reasons.push(
        "Structural Evidence chain is valid, semantic assessment is " + semanticAssessment + "; Claim cannot become supported or contradicted"
      );
    } else {
      reasons.push("Insufficient valid Evidence to substantiate Claim");
    }
  }

  const movedToContra =
    nextStatus === "contradicted" && claim.contradictingEvidenceIds.length === 0
      ? [...validSupport]
      : [];
  const nextContra = movedToContra.length > 0 ? movedToContra : [...claim.contradictingEvidenceIds];
  const contraSet = new Set(nextContra);
  const updated: Claim = {
    ...claim,
    status: nextStatus,
    evidenceIds: claim.evidenceIds.filter((id) => !contraSet.has(id)),
    contradictingEvidenceIds: nextContra
  };
  const postErrors = validateClaim(updated, allEvidenceIds);
  if (postErrors.length > 0) {
    throw new Error("FactCheck output failed Claim contract: " + postErrors.join("; "));
  }

  return {
    claim: updated,
    previousStatus: claim.status,
    nextStatus,
    structuralChainValid,
    semanticAssessment,
    validEvidenceIds: validSupport,
    validContradictingEvidenceIds: validContra,
    invalidReferenceIds: invalidRefs,
    reasons,
    checkedAsOf: asOfDate,
    publishable: false
  };
}
