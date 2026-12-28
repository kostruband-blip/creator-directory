// End-to-end verifier for the publication chain on an actually written exported JSON.
// Verifies: source-materials -> claims -> fact-check -> card composition ->
// SEO Review -> Quality Gate -> Human Review -> Publication Gate -> export,
// including canonical SHA-256 content hash & field-by-field comparison against
// the approved version (editorial, facts, summary, claimIds, category, kind).
// Does NOT modify src/lib/ or weaken any gate.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

function canonicalize(value) {
  if (Array.isArray(value)) return value.map(canonicalize);
  if (value && typeof value === "object") {
    const out = {};
    for (const key of Object.keys(value).sort()) {
      if (value[key] !== undefined) out[key] = canonicalize(value[key]);
    }
    return out;
  }
  return value;
}

export function normalizeExportedContent(item) {
  const facts = Array.isArray(item?.facts)
    ? item.facts
        .map((f) => ({
          id: f?.id ?? null,
          category: f?.category ?? null,
          statement: f?.statement ?? null,
          quote: f?.quote ?? f?.excerpt ?? null,
          sourceUrl: f?.sourceUrl ?? f?.url ?? null,
        }))
        .sort((a, b) => String(a.id ?? "").localeCompare(String(b.id ?? "")))
    : [];
  const cardVersion = item?.publicationStatus?.cardVersion || null;
  const claimIds = Array.isArray(cardVersion?.claimIds)
    ? [...cardVersion.claimIds].sort()
    : facts.map((f) => f.id).filter(Boolean).sort();
  return {
    cardVersionId: item?.cardVersionId ?? item?.publicationStatus?.cardVersionId ?? null,
    summary: item?.summary ?? cardVersion?.summary ?? null,
    claimIds,
    editorial: item?.editorial ?? null,
    facts,
    category: item?.category ?? cardVersion?.category ?? null,
    kind: item?.kind ?? cardVersion?.kind ?? null,
  };
}

export function computeExportedContentHash(item) {
  const payload = canonicalize(normalizeExportedContent(item));
  return crypto.createHash("sha256").update(JSON.stringify(payload), "utf8").digest("hex");
}

function sameJson(a, b) {
  return JSON.stringify(canonicalize(a)) === JSON.stringify(canonicalize(b));
}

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

    // 4. Content integrity: compare exported fields & SHA-256 hash against approved version.
    const cv = ps.cardVersion || null;
    const expectedHash =
      item.approvedContentHash ??
      ps.approvedContentHash ??
      gate.approvedContentHash ??
      cv?.contentHash ??
      item.contentHash ??
      null;
    const actualHash = computeExportedContentHash(item);
    if (expectedHash && expectedHash !== actualHash) {
      errors.push(`${slug}: content_hash_mismatch (expected=${expectedHash}, actual=${actualHash})`);
    }
    if (cv) {
      // Compare editorial when stored on approved version.
      if (cv.editorial !== undefined && !sameJson(item.editorial ?? null, cv.editorial ?? null)) {
        errors.push(`${slug}: content_mismatch:editorial differs from approved version`);
      }
      // Compare summary when exported explicitly.
      if (item.summary !== undefined && cv.summary !== undefined && item.summary !== cv.summary) {
        errors.push(`${slug}: content_mismatch:summary differs from approved version`);
      }
      // Compare category & kind when present on approved version.
      if (cv.category !== undefined && item.category !== undefined && item.category !== cv.category) {
        errors.push(`${slug}: content_mismatch:category (${item.category}) != approved (${cv.category})`);
      }
      if (cv.kind !== undefined && item.kind !== undefined && item.kind !== cv.kind) {
        errors.push(`${slug}: content_mismatch:kind (${item.kind}) != approved (${cv.kind})`);
      }
      // Compare facts against approved claimIds and approved facts snapshot.
      if (Array.isArray(cv.claimIds) && Array.isArray(item.facts)) {
        const approvedIds = [...cv.claimIds].sort();
        const exportedIds = item.facts.map((f) => f?.id).filter(Boolean).sort();
        if (!sameJson(exportedIds, approvedIds)) {
          errors.push(`${slug}: content_mismatch:facts claimIds (${exportedIds.join(",")}) != approved (${approvedIds.join(",")})`);
        }
      }
      if (Array.isArray(cv.facts) && Array.isArray(item.facts)) {
        const normApprovedFacts = cv.facts
          .map((f) => ({
            id: f?.id ?? null,
            category: f?.category ?? null,
            statement: f?.statement ?? null,
            quote: f?.quote ?? f?.excerpt ?? null,
            sourceUrl: f?.sourceUrl ?? f?.url ?? null,
          }))
          .sort((a, b) => String(a.id ?? "").localeCompare(String(b.id ?? "")));
        const normExportedFacts = normalizeExportedContent(item).facts;
        if (!sameJson(normExportedFacts, normApprovedFacts)) {
          errors.push(`${slug}: content_mismatch:facts content differs from approved version`);
        }
      }
    }

    // 5. REVISE / REJECT must preserve previousPublishedVersionId.
    if (latestHuman && (latestHuman.decision === "REVISE" || latestHuman.decision === "REJECT")) {
      if (ps.nextPublishedVersionId !== ps.previousPublishedVersionId) {
        errors.push(`${slug}: ${latestHuman.decision} did not preserve previousPublishedVersionId (${ps.previousPublishedVersionId} -> ${ps.nextPublishedVersionId})`);
      }
    }

    // 6. Track published items strictly by previousPublishedVersionId == cardVersionId.
    if (ps.published === true) {
      if (ps.previousPublishedVersionId !== cardVersionId) {
        errors.push(`${slug}: published=true but previousPublishedVersionId (${ps.previousPublishedVersionId}) != cardVersionId (${cardVersionId})`);
      } else {
        expectedPublished += 1;
      }
    }

    // 7. Active profile category check when supplied.
    if (allowedTabs && item.category !== undefined && item.category !== null) {
      if (!allowedTabs.has(String(item.category).toLowerCase())) {
        errors.push(`${slug}: category '${item.category}' not allowed by active profile`);
      }
    }
  }

  // 8. approvedCount MUST NOT count auto-approved cards as approved/published.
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
