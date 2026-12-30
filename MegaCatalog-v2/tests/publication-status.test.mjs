import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { publicationStatus, publicationCounts } from "../scripts/publication-status.mjs";

function input(humanDecision = null, publishedVersionId = null) {
  const claims = ["capability", "limit", "pricing"].map((category, i) => ({
    id: `claim-${i}`, itemId: "item-report", category, statement: `Verified ${category} statement.`,
    volatile: false, reviewAfter: null, status: "supported", evidenceIds: [`evidence-${i}`], contradictingEvidenceIds: [],
  }));
  const reviews = ["seo_review", "quality_gate"].map((stage, i) => ({
    id: `review-${i}`, versionId: "version-report", stage, decision: "APPROVE", reviewer: "architect",
    reasons: ["Checked"], createdAt: `2026-11-25T12:${10 + i * 10}:00Z`,
  }));
  if (humanDecision) reviews.push({ id: "review-human", versionId: "version-report", stage: "human_review",
    decision: humanDecision, reviewer: "human", reasons: ["Real review fixture"], createdAt: "2026-11-25T12:30:00Z" });
  return { automaticApproved: true, indexabilityPassed: true, sourceMaterialsVerified: true,
    gateInput: { item: { id: "item-report", slug: "report-item", name: "Report Item", kind: "ai_service",
      defaultLocale: "ru", publishedVersionId },
    cardVersion: { id: "version-report", itemId: "item-report", version: 1, locale: "ru",
      summary: "Verified product information.", claimIds: claims.map(c => c.id), editorialNotes: [], unknownFields: [],
      createdAt: "2026-11-25T12:00:00Z" },
    claims, validEvidenceIds: claims.flatMap(c => c.evidenceIds), reviews, evaluatedAt: "2026-11-25T13:00:00Z" } };
}

test("automatic approval without Human Review never becomes final approval", () => {
  const status = publicationStatus(input());
  assert.equal(status.automaticApproved, true);
  assert.equal(status.readyForPublication, false);
  assert.equal(status.stage, "awaiting_human_review");
  assert.equal(status.humanReview, "pending");
  assert.equal(status.deploymentMeansPublicationApproval, false);
});

test("actual protected gate approval is counted only with Human Review and verified sources", () => {
  const status = { ...publicationStatus(input("APPROVE")), runId: "run-1" };
  assert.equal(status.readyForPublication, true);
  assert.equal(status.humanReview, "approved");
  assert.equal(status.stage, "ready_for_publication");
  assert.equal(status.published, false);
  assert.equal(publicationCounts([{ slug: "report-item", runId: "run-1", publicationStatus: status }]).approvedCount, 1);
  for (const flag of ["automaticApproved", "sourceMaterialsVerified", "indexabilityPassed"]) {
    const args = input("APPROVE"); args[flag] = false;
    assert.equal(publicationStatus(args).readyForPublication, false);
  }
});

for (const [decision, humanReview] of [["REJECT", "rejected"], ["REVISE", "revisions_requested"]]) {
  test(`Human ${decision} preserves the existing published version`, () => {
    const args = input(decision, "version-previous");
    const status = publicationStatus(args);
    assert.equal(status.readyForPublication, false);
    assert.equal(status.humanReview, humanReview);
    assert.equal(status.nextPublishedVersionId, "version-previous");
    assert.equal(args.gateInput.item.publishedVersionId, "version-previous");
    assert.equal(status.publicationGate.updatedItem.publishedVersionId, "version-previous");
  });
}

test("report distinguishes already published from ready to publish and never uses deployment as approval", () => {
  assert.equal(publicationStatus(input("APPROVE", "version-report")).stage, "published");
  assert.equal(publicationCounts([{ slug: "old-auto", readyForPublication: true,
    vercel_deploy_status: "READY", production_verified: true }]).approvedCount, 0);
});

test("Node and Python final counts share version-bound protected gate semantics", () => {
  const approved = { ...publicationStatus(input("APPROVE")), runId: "run-1" };
  const items = [{ slug: "approved", runId: "run-1", publicationStatus: approved },
    { slug: "stale", runId: "run-2", publicationStatus: approved },
    { slug: "pending", runId: "run-1", publicationStatus: { ...publicationStatus(input()), runId: "run-1" } }];
  const proc = spawnSync(process.env.MC_PYTHON || "python3", ["-c",
    "import json,sys;from research.publication_reporting import publication_summary;print(json.dumps(publication_summary(json.load(sys.stdin))))"],
    { cwd: new URL("..", import.meta.url), input: JSON.stringify(items), encoding: "utf8", env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1" } });
  assert.equal(proc.status, 0, proc.stderr);
  const python = JSON.parse(proc.stdout);
  assert.equal(python.approved_count, publicationCounts(items).approvedCount);
  assert.deepEqual(python.approved_slugs, ["approved"]);
  assert.equal(python.auto_approved_count, publicationCounts(items).autoApprovedCount);
});


test("real exporter does not resurrect cached entailed facts when raw source provenance is missing", () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "publication-export-"));
  try {
    const args = input();
    const run = path.join(tmp,"research","report-item","gemini-runs","run-1");
    fs.mkdirSync(run,{recursive:true});
    const time = "2026-11-25T12:00:00Z";
    const sources = [{ id:"source-report",url:"https://example.org",publisher:"Example",type:"official",
      publishedAt:null,fetchedAt:time,checkedAt:time,context:"Official product documentation" }];
    const claims = args.gateInput.claims;
    const evidence = claims.map((c,i) => ({ id:c.evidenceIds[0],sourceId:"source-report",
      excerpt:`Verified product evidence for ${c.category}.`,locator:"saved text",capturedAt:time }));
    const write = (name,value) => fs.writeFileSync(path.join(run,name),JSON.stringify(value));
    write("stage4-dossier.json",{item:args.gateInput.item});
    write("evidence-store-bundle.json",{sources,evidence,claims});
    write("draft-report.json",{slug:"report-item",itemName:"Report Item",runId:"run-1",category:"pricing",status:"AUTO_APPROVED",
      indexabilityPassed:true,cardVersion:args.gateInput.cardVersion});
    write("semantic-assessments.json",{assessments:Object.fromEntries(claims.map(c=>[c.id,{verdict:"entailed"}]))});
    const out = path.join(tmp,"exports");
    const proc = spawnSync(process.execPath,["scripts/export-approved-dataset.mjs"],{
      cwd:new URL("..",import.meta.url),encoding:"utf8",env:{...process.env,MC_DATA:tmp,MC_EXPORTS_DIR:out,
        MC_PYTHON:process.env.MC_PYTHON || "python3",PYTHONDONTWRITEBYTECODE:"1"} });
    assert.equal(proc.status,0,proc.stderr);
    const data=JSON.parse(fs.readFileSync(path.join(out,"auto-approved-dataset.json"),"utf8"));
    assert.equal(data.approvedCount,0);
    // Без повторно подтверждённых фактов карточка не экспортируется (карантин), факты не воскресают.
    assert.equal(data.items.length,0);
    assert.deepEqual(data.quarantined.map(q=>[q.slug,q.reasons]),[["report-item",["no_revalidated_facts"]]]);
  } finally { fs.rmSync(tmp,{recursive:true,force:true}); }
});
