import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { loadTrustedClaimIds } from "./claim-selection.mjs";
import { composeCardDraft } from "../src/lib/card-composer.mjs";
import { verifyClaim } from "../src/lib/fact-checker.mjs";
import { reviewCardSeo } from "../src/lib/seo-reviewer.mjs";
import { evaluateQualityGate } from "../src/lib/quality-gate.mjs";
import { publicationStatus } from "./publication-status.mjs";
import { verdictForVerifyClaim } from "./semantic-verdict.mjs";

const read = (dir, name, fallback) => {
  const p = path.join(dir, name);
  return fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, "utf8")) : fallback;
};

// No model calls, mutations, network or approval fabrication. Reviews are read
// from the actual run; automatic reviews are recomputed by protected modules.
export function reviewSavedPublication(runDir, { trustedIds, evaluatedAt, recompose = false } = {}) {
  const draft = read(runDir, "draft-report.json", {});
  const dossier = read(runDir, "stage4-dossier.json", {});
  const bundle = read(runDir, "evidence-store-bundle.json", {});
  const sem = read(runDir, "semantic-assessments.json", { assessments: {} });
  const time = evaluatedAt ?? new Date().toISOString();
  if (trustedIds === undefined) {
    trustedIds = loadTrustedClaimIds(runDir, { python: process.env.MC_PYTHON || "python3" });
  }
  // Технический сбой проверки доверия: fail-closed до SEO/QG, автоодобрения нет, человеческого решения не синтезируем.
  if (trustedIds === null) {
    return {
      runId: path.basename(runDir), cardVersionId: draft.cardVersion?.id ?? null,
      automaticApproved: false, readyForPublication: false, published: false,
      sourceMaterialsVerified: false, stage: "awaiting_corrections", humanReview: "not_verified",
      deploymentMeansPublicationApproval: false, reason: "trust_check_failed",
    };
  }
  const trusted = new Set(trustedIds);
  const item = { ...dossier.item, slug: dossier.item?.slug ?? dossier.item?.id,
    defaultLocale: dossier.item?.defaultLocale ?? "ru", publishedVersionId: dossier.item?.publishedVersionId ?? null };
  const sources = bundle.sources || [], evidence = bundle.evidence || [];
  const checked = (bundle.claims || []).map(c => verifyClaim(c, evidence, sources, time.slice(0, 10),
    trusted.has(c.id) ? verdictForVerifyClaim(sem, runDir, c.id) : "not_provided"));
  const claims = checked.map(x => x.claim);
  let card = draft.cardVersion;
  if (recompose) {
    const supported = claims.filter(c => c.status === "supported");
    card = composeCardDraft({ versionId: "recheck-" + item.id, version: 1, locale: "ru", item,
      claims: supported, evidenceList: evidence, sources, createdAt: time }).cardVersion;
  }
  const ids = new Set(card?.claimIds || []);
  const referenced = claims.filter(c => ids.has(c.id));
  const validEvidenceIds = evidence.map(e => e.id);
  const base = { runId: path.basename(runDir), cardVersionId: card?.id ?? null,
    automaticApproved: draft.status === "AUTO_APPROVED", readyForPublication: false, published: false,
    sourceMaterialsVerified: false, stage: "awaiting_corrections", humanReview: "not_verified",
    deploymentMeansPublicationApproval: false };
  try {
    const seo = reviewCardSeo({ reviewId: "report-seo", cardVersion: card, item, claims: referenced,
      validEvidenceIds, reviewedAt: time });
    const seoReview = seo.review ?? seo;
    // Sequencing is diagnostic only; a human review is never synthesized.
    const qgTime = new Date(Date.parse(time) + 1).toISOString();
    const qg = evaluateQualityGate({ reviewId: "report-qg", cardVersion: card, item, claims: referenced,
      validEvidenceIds, evidenceList: evidence, sources, reviews: [seoReview],
      asOfDate: time.slice(0, 10), evaluatedAt: qgTime });
    // For real Human Review use the saved automatic review chain when present;
    // freshly recomputed QG cannot retrospectively precede an old human approval.
    const saved = read(runDir, "reviews.json", []);
    const human = read(runDir, "human-reviews.json", []);
    const reviews = saved.length ? [...saved, ...human] : [seoReview, qg.review ?? qg, ...human];
    const sourcesVerified = [...ids].every(id => trusted.has(id)) && ids.size > 0;
    const status = publicationStatus({ gateInput: { item, cardVersion: card, claims: referenced,
      validEvidenceIds, reviews, evaluatedAt: saved.length ? time : qgTime },
      automaticApproved: draft.status === "AUTO_APPROVED" && (seo.review ?? seo).decision === "APPROVE"
        && (qg.review ?? qg).decision === "APPROVE",
      indexabilityPassed: draft.indexabilityPassed === true, sourceMaterialsVerified: sourcesVerified });
    return { ...base, ...status, cardVersion: card, seo: seoReview, qualityGate: qg, checkedClaims: checked,
      reviews, historicalDraftStatus: draft.status };
  } catch (error) {
    return { ...base, reason: "publication_input_invalid", errorType: error.name };
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  process.stdout.write(JSON.stringify(reviewSavedPublication(path.resolve(process.argv[2]), { recompose: process.argv.includes("--recompose"),
    evaluatedAt: process.argv.includes("--snapshot-time") ? read(path.resolve(process.argv[2]),"draft-report.json",{}).evaluatedAt : undefined })) + "\n");
}
