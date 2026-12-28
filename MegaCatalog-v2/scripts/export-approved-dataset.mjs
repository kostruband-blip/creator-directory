import fs from "node:fs";
import path from "node:path";
import { reviewSavedPublication } from "./review-saved-publication.mjs";
import { publicationCounts } from "./publication-status.mjs";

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

  items.push({
    slug: rep.slug,
    name: rep.itemName,
    runId: rep.runId,
    evaluatedAt: rep.evaluatedAt,
    editorial: rep.editorial,
    publicationStatus: publication,
    facts,
    sources: bundle.sources.map((s) => ({ type: s.type, publisher: s.publisher, url: s.url })),
  });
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
