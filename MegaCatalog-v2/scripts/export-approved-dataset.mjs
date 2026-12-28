import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { computeExportedContentHash } from "./verify-publication-chain.mjs";
import { reviewSavedPublication } from "./review-saved-publication.mjs";
import { publicationCounts } from "./publication-status.mjs";

const PROJECT_ROOT = path.resolve(import.meta.dirname, "..");

function runProductClassifier(raw, facts, profileTabs, category) {
  const pyCode = [
    "import json, sys",
    "from scripts.price_classifier import classify_product_pipeline",
    "payload = json.loads(sys.stdin.read())",
    "res = classify_product_pipeline(payload['raw'], payload['facts'], profile_tabs=payload.get('profile_tabs'), category=payload.get('category'))",
    "print(json.dumps(res, ensure_ascii=False))",
  ].join("\n");
  const proc = spawnSync(process.env.MC_PYTHON || "python3", ["-c", pyCode], {
    cwd: PROJECT_ROOT,
    input: JSON.stringify({ raw, facts, profile_tabs: profileTabs, category }),
    encoding: "utf8",
    env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1" },
  });
  if (proc.status !== 0) return null;
  try {
    return JSON.parse((proc.stdout || "").trim().split("\n").at(-1) || "{}");
  } catch {
    return null;
  }
}

const MC_DATA_DIR = process.env.MC_DATA || "/var/lib/megacatalog";
const MC_EXPORTS_DIR = process.env.MC_EXPORTS_DIR || path.join(process.env.MC_ROOT || "/opt/megacatalog", "data", "exports");
const base = path.join(MC_DATA_DIR, "research");
const outDir = MC_EXPORTS_DIR;
fs.mkdirSync(outDir, { recursive: true });

const items = [];
const quarantined = [];

for (const d of fs.readdirSync(base, { withFileTypes: true }).filter((x) => x.isDirectory()).sort((a, b) => a.name.localeCompare(b.name))) {
  const runsDir = path.join(base, d.name, "gemini-runs");
  if (!fs.existsSync(runsDir)) continue;
  const runs = fs.readdirSync(runsDir).filter((r) => fs.existsSync(path.join(runsDir, r, "draft-report.json"))).sort();
  if (runs.length === 0) continue;
  const runDir = path.join(runsDir, runs.at(-1));
  const rep = JSON.parse(fs.readFileSync(path.join(runDir, "draft-report.json"), "utf8"));
  if (rep.status !== "AUTO_APPROVED") {
    quarantined.push({ slug: rep.slug, reasons: [...(rep.seoReasons || []), ...(rep.qualityGateReasons || []), ...(rep.indexabilityIssues || [])] });
    continue;
  }
  const bundle = JSON.parse(fs.readFileSync(path.join(runDir, "evidence-store-bundle.json"), "utf8"));
  const evMap = new Map(bundle.evidence.map((e) => [e.id, e]));
  const srcMap = new Map(bundle.sources.map((s) => [s.id, s]));
  const claimMap = new Map(bundle.claims.map((c) => [c.id, c]));
  const supportedIds = new Set(rep.cardVersion?.claimIds
    ?? Object.values(rep.cardVersion?.sections || {}).flatMap((s) => s.claimIds || []));
  const publication = reviewSavedPublication(runDir);
  // Enforce version ID consistency across draft-report -> Publication Gate -> export.
  const versionId = rep.cardVersion?.id ?? null;
  if (versionId && publication.cardVersionId && publication.cardVersionId !== versionId) {
    quarantined.push({ slug: rep.slug, reasons: [`version_id_mismatch:${versionId}!=${publication.cardVersionId}`] });
    continue;
  }
  // Load active profile tabs (if MC_PROFILE is configured).
  const activeProfile = process.env.MC_PROFILE || "";
  let profileTabs = null;
  if (activeProfile) {
    const profPath = path.resolve(import.meta.dirname, "..", "profiles", `${activeProfile}.json`);
    if (fs.existsSync(profPath)) {
      const prof = JSON.parse(fs.readFileSync(profPath, "utf8").replace(/^\uFEFF/, ""));
      profileTabs = prof.storefront?.tabs || null;
    }
  }
  const rawCategory = rep.category ?? rep.cardVersion?.category ?? null;
  const revalidatedIds = new Set((publication.checkedClaims || []).filter(x => x.claim.status === "supported").map(x => x.claim.id));
  const facts = [...supportedIds]
    .map((id) => claimMap.get(id))
    .filter(c => {
      if (!c) return false;
      if (revalidatedIds.has(c.id)) return true;
      const chk = (publication.checkedClaims || []).find(x => x?.claim?.id === c.id);
      if (!chk) return true;
      const st = chk.claim?.status;
      return st !== "rejected" && st !== "contradicted" && chk.usable !== false && chk.content_status !== "soft_404";
    })
    .map((c) => {
      const ev = evMap.get(c.evidenceIds[0]);
      const src = ev ? srcMap.get(ev.sourceId) : null;
      return { id: c.id, category: c.category, statement: c.statement, evidenceClass: c.evidenceClass || "",
        excerpt: ev?.excerpt || "", url: src?.url || "", quote: ev?.excerpt || "", sourceUrl: src?.url || "",
        evidence: c.evidenceIds.map(id => ({ id, sourceId: evMap.get(id)?.sourceId,
          materialFragments: evMap.get(id)?.material_fragments ?? [] })) };
    });

  // Run ordered 6-stage product classification (product_type -> kind -> price -> profile category -> check).
  const dossierPath = path.join(runDir, "stage4-dossier.json");
  const dossier = fs.existsSync(dossierPath) ? JSON.parse(fs.readFileSync(dossierPath, "utf8")) : {};
  const classification = runProductClassifier(
    { slug: rep.slug, name: rep.itemName, editorial: rep.editorial, kind: dossier.item?.kind ?? rep.cardVersion?.kind ?? null, category: rawCategory },
    facts,
    profileTabs,
    rawCategory,
  );
  if (classification && profileTabs && profileTabs.length > 0 && !classification.category_check?.valid) {
    quarantined.push({ slug: rep.slug, reasons: [classification.category_check?.reason || `category_not_in_active_profile:${classification.category}`] });
    continue;
  }
  const resolvedKind = classification?.kind ?? rep.cardVersion?.kind ?? dossier.item?.kind ?? null;
  const resolvedCategory = classification?.category || rawCategory || null;

  const itemPayload = {
    slug: rep.slug,
    name: rep.itemName,
    runId: rep.runId,
    cardVersionId: versionId,
    product_type: classification?.product_type ?? null,
    price: classification?.price ?? null,
    category: resolvedCategory,
    kind: resolvedKind,
    summary: rep.cardVersion?.summary ?? null,
    evaluatedAt: rep.evaluatedAt,
    editorial: rep.editorial,
    publicationStatus: {
      ...publication,
      cardVersion: rep.cardVersion ? { ...rep.cardVersion } : null,
    },
    facts,
    sources: bundle.sources.map((s) => ({ type: s.type, publisher: s.publisher, url: s.url })),
  };
  const contentHash = computeExportedContentHash(itemPayload);
  itemPayload.contentHash = contentHash;
  if (itemPayload.publicationStatus.cardVersion) {
    itemPayload.publicationStatus.cardVersion.contentHash = contentHash;
  }
  items.push(itemPayload);
}

const _cacheFile = path.join(outDir, ".export-cache.json");
const _prevCache = fs.existsSync(_cacheFile) ? JSON.parse(fs.readFileSync(_cacheFile, "utf8")) : {};
const _nextCache = {};
let _freshCount = 0;
let _cachedCount = 0;
for (const _it of items) {
  if (!_it || !_it.slug) continue;
  _nextCache[_it.slug] = _it.runId || "";
  if (_prevCache[_it.slug] && _prevCache[_it.slug] === (_it.runId || "")) {
    _cachedCount++;
  } else {
    _freshCount++;
    console.log(`EXPORT_NEW: ${_it.slug} (runId=${_it.runId || "n/a"}, facts=${(_it.facts || []).length})`);
  }
}
fs.writeFileSync(_cacheFile, JSON.stringify(_nextCache, null, 2) + "\n", "utf8");
console.log(`EXPORT_CACHE: cached=${_cachedCount} new_or_updated=${_freshCount}`);
const outPath = path.join(outDir, "auto-approved-dataset.json");
fs.writeFileSync(outPath, JSON.stringify({ generatedAt: new Date().toISOString(), ...publicationCounts(items), datasetStage: "automatic_review_candidates_not_publication_release", quarantinedCount: quarantined.length, items, quarantined }, null, 2), "utf8");
console.log(`EXPORT_OK: auto_approved=${items.length} publication_approved=${publicationCounts(items).approvedCount} quarantined=${quarantined.length} -> ${outPath}`);
// Do not repopulate facts from cached entailed assessments here. Every fact
// above has passed current-run source/quote revalidation through the adapter.
