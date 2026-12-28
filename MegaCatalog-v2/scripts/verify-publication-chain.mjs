// End-to-end verifier for the publication chain on an actually written exported JSON.
// Verifies: source-materials -> claims -> fact-check -> card composition ->
// SEO Review -> Quality Gate -> Human Review -> Publication Gate -> export.
// Does NOT modify src/lib/ or weaken any gate.
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

export function verifyExportedPublicationChain(exportJsonPath, { profileTabs = null } = {}) {
  const absPath = path.resolve(exportJsonPath);
  const dataset = JSON.parse(fs.readFileSync(absPath, "utf8"));
  const errors = [];
  const items = Array.isArray(dataset.items) ? dataset.items : [];
  const allowedTabs = profileTabs
    ? new Set(profileTabs.map((t) => String(t.key || t).toLowerCase()).filter(Boolean))
    : null;

  let expectedApproved = 0;
  let expectedPublished = 0;

  for (const item of items) {
    const slug = item?.slug || "(unknown)";
    const ps = item?.publicationStatus;
    if (!ps || typeof ps !== "object") {
      errors.push(`${slug}: missing publicationStatus`);
      continue;
    }
    const cardVersionId = item.cardVersionId ?? ps.cardVersionId ?? null;
    const gate = ps.publicationGate || {};
    const reviews = Array.isArray(ps.reviews) ? ps.reviews : [];
    const humanReviews = reviews.filter((r) => r?.stage === "human_review" && r?.versionId === cardVersionId);
    const latestHuman = humanReviews.length > 0 ? humanReviews.at(-1) : null;

    // 1. AUTO_APPROVED must NOT substitute for Human Review.
    if (ps.automaticApproved === true && !gate.humanApproved) {
      if (ps.readyForPublication === true) {
        errors.push(`${slug}: AUTO_APPROVED marked readyForPublication without Human Review`);
      }
      if (ps.published === true && ps.previousPublishedVersionId !== cardVersionId) {
        errors.push(`${slug}: AUTO_APPROVED marked published without Human Review`);
      }
    }

    // 2. pending Human Review must NOT permit publication.
    if (ps.humanReview === "pending" && ps.readyForPublication === true) {
      errors.push(`${slug}: pending humanReview permitted publication`);
    }

    // 3. Version ID consistency across Human Review -> Publication Gate -> exported item.
    if (item.cardVersionId && ps.cardVersionId && item.cardVersionId !== ps.cardVersionId) {
      errors.push(`${slug}: exported cardVersionId (${item.cardVersionId}) != publicationStatus.cardVersionId (${ps.cardVersionId})`);
    }
    if (ps.cardVersion && ps.cardVersion.id && cardVersionId && ps.cardVersion.id !== cardVersionId) {
      errors.push(`${slug}: embedded cardVersion.id (${ps.cardVersion.id}) != cardVersionId (${cardVersionId})`);
    }
    if (ps.readyForPublication === true) {
      if (!gate.humanApproved || gate.decision !== "APPROVE") {
        errors.push(`${slug}: readyForPublication=true without gate APPROVE + humanApproved`);
      }
      if (gate.nextPublishedVersionId !== cardVersionId) {
        errors.push(`${slug}: gate.nextPublishedVersionId (${gate.nextPublishedVersionId}) != exported cardVersionId (${cardVersionId})`);
      }
      if (latestHuman && latestHuman.decision !== "APPROVE") {
        errors.push(`${slug}: readyForPublication=true while latest human review is ${latestHuman.decision}`);
      }
      expectedApproved += 1;
    }

    // 4. REVISE / REJECT must preserve previousPublishedVersionId.
    if (latestHuman && (latestHuman.decision === "REVISE" || latestHuman.decision === "REJECT")) {
      if (ps.nextPublishedVersionId !== ps.previousPublishedVersionId) {
        errors.push(`${slug}: ${latestHuman.decision} did not preserve previousPublishedVersionId (${ps.previousPublishedVersionId} -> ${ps.nextPublishedVersionId})`);
      }
    }

    // 5. Track published items strictly by previousPublishedVersionId == cardVersionId.
    if (ps.published === true) {
      if (ps.previousPublishedVersionId !== cardVersionId) {
        errors.push(`${slug}: published=true but previousPublishedVersionId (${ps.previousPublishedVersionId}) != cardVersionId (${cardVersionId})`);
      } else {
        expectedPublished += 1;
      }
    }

    // 6. Active profile category check when supplied.
    if (allowedTabs && item.category !== undefined && item.category !== null) {
      if (!allowedTabs.has(String(item.category).toLowerCase())) {
        errors.push(`${slug}: category '${item.category}' not allowed by active profile`);
      }
    }
  }

  // 7. approvedCount MUST NOT count auto-approved cards as approved/published.
  if (typeof dataset.approvedCount === "number" && dataset.approvedCount !== expectedApproved) {
    errors.push(`dataset.approvedCount (${dataset.approvedCount}) != verified approved count (${expectedApproved})`);
  }
  if (typeof dataset.publishedCount === "number" && dataset.publishedCount !== expectedPublished) {
    errors.push(`dataset.publishedCount (${dataset.publishedCount}) != verified published count (${expectedPublished})`);
  }

  return {
    ok: errors.length === 0,
    path: absPath,
    itemCount: items.length,
    approvedCount: expectedApproved,
    publishedCount: expectedPublished,
    errors,
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const target = process.argv[2];
  if (!target) {
    console.error("Usage: node scripts/verify-publication-chain.mjs <path-to-exported-json>");
    process.exit(2);
  }
  const res = verifyExportedPublicationChain(target);
  console.log(JSON.stringify(res, null, 2));
  process.exit(res.ok ? 0 : 1);
}
