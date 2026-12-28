// Reporting adapter only: the protected Publication Gate owns admission rules.
import { evaluatePublicationGate } from "../src/lib/publication-gate.mjs";

export function publicationStatus({ gateInput, automaticApproved, indexabilityPassed, sourceMaterialsVerified }) {
  const gate = evaluatePublicationGate(gateInput);
  const ready = gate.readyForPublication === true && automaticApproved === true
    && indexabilityPassed === true && sourceMaterialsVerified === true;
  const currentPublished = gateInput.item.publishedVersionId === gateInput.cardVersion.id;
  const reasons = gate.blockingReasons.join("\n");
  const humanReview = gate.humanApproved ? "approved"
    : reasons.includes("Latest human_review decision is REJECT") ? "rejected"
    : reasons.includes("Latest human_review decision is REVISE") ? "revisions_requested"
    : reasons.includes("Conflicting human_review") ? "conflicting" : "pending";
  let stage = "awaiting_human_review";
  if (!automaticApproved || !indexabilityPassed || !sourceMaterialsVerified) stage = "awaiting_corrections";
  else if (gate.decision === "REJECT" || humanReview === "rejected") stage = "rejected";
  else if (humanReview === "revisions_requested" || humanReview === "conflicting") stage = "awaiting_corrections";
  else if (gate.humanApproved && !ready) stage = "awaiting_corrections";
  else if (ready) stage = currentPublished ? "published" : "ready_for_publication";
  return {
    automaticApproved: automaticApproved === true,
    automaticApprovalMeaning: "SEO, Quality Gate and indexability only; not publication approval",
    humanReview,
    stage,
    readyForPublication: ready,
    published: currentPublished,
    cardVersionId: gateInput.cardVersion.id,
    previousPublishedVersionId: gateInput.item.publishedVersionId,
    nextPublishedVersionId: ready ? gate.nextPublishedVersionId : gateInput.item.publishedVersionId,
    publicationGate: gate,
    sourceMaterialsVerified: sourceMaterialsVerified === true,
    indexabilityPassed: indexabilityPassed === true,
    deploymentMeansPublicationApproval: false,
  };
}

export function publicationCounts(items) {
  items = items.filter(x => x && typeof x === "object" && x.slug);
  const uniqueSlugs = rows => [...new Set(rows.map(x => x.slug))].sort();
  const automatic = items.filter(x => x.publicationStatus?.automaticApproved === true);
  const approved = items.filter(x => {
    const p = x.publicationStatus;
    return Boolean(p) && p.runId === x.runId && Boolean(p.cardVersionId) && p.readyForPublication === true
      && p.sourceMaterialsVerified === true && p.indexabilityPassed === true && p.automaticApproved === true
      && p.publicationGate?.decision === "APPROVE" && p.publicationGate?.seoApproved === true
      && p.publicationGate?.qualityGateApproved === true && p.publicationGate?.readyForPublication === true
      && p.publicationGate?.humanApproved === true && p.publicationGate?.nextPublishedVersionId === p.cardVersionId;
  });
  return {
    autoApprovedCount: uniqueSlugs(automatic).length,
    approvedCount: uniqueSlugs(approved).length,
    approvedSlugs: uniqueSlugs(approved),
    awaitingHumanReviewCount: uniqueSlugs(items.filter(x => x.publicationStatus?.stage === "awaiting_human_review")).length,
    publishedCount: uniqueSlugs(items.filter(x => x.publicationStatus?.runId === x.runId
      && x.publicationStatus?.published === true
      && x.publicationStatus?.previousPublishedVersionId === x.publicationStatus?.cardVersionId)).length,
  };
}
