import fs from "node:fs";
import path from "node:path";

const base = path.join(process.env.LOCALAPPDATA, "MegaCatalog-v2", "research");
const outDir = path.resolve("data", "exports");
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
  const supportedIds = new Set(Object.values(rep.cardVersion?.sections || {}).flatMap((s) => s.claimIds || []));
  const facts = [...supportedIds]
    .map((id) => claimMap.get(id))
    .filter(Boolean)
    .map((c) => {
      const ev = evMap.get(c.evidenceIds[0]);
      const src = ev ? srcMap.get(ev.sourceId) : null;
      return { id: c.id, category: c.category, statement: c.statement, excerpt: ev?.excerpt || "", url: src?.url || "" };
    });

  items.push({
    slug: rep.slug,
    name: rep.itemName,
    runId: rep.runId,
    evaluatedAt: rep.evaluatedAt,
    editorial: rep.editorial,
    facts,
    sources: bundle.sources.map((s) => ({ type: s.type, publisher: s.publisher, url: s.url })),
  });
}

const outPath = path.join(outDir, "auto-approved-dataset.json");
fs.writeFileSync(outPath, JSON.stringify({ generatedAt: new Date().toISOString(), approvedCount: items.length, quarantinedCount: quarantined.length, items, quarantined }, null, 2), "utf8");
console.log(`EXPORT_OK: approved=${items.length} quarantined=${quarantined.length} -> ${outPath}`);
;(() => {
  const outFile = path.join(process.cwd(), "data", "exports", "auto-approved-dataset.json");
  if (!fs.existsSync(outFile)) return;
  const payload = JSON.parse(fs.readFileSync(outFile, "utf8"));
  const list = Array.isArray(payload)
    ? payload
    : (payload && (payload.items || payload.cards || payload.approved)) || [];
  let changed = false;
  for (const card of list) {
    if (!card || !card.slug || !card.runId) continue;
    if (Array.isArray(card.facts) && card.facts.length > 0) continue;
    const base = path.join(
      process.env.LOCALAPPDATA || "",
      "MegaCatalog-v2",
      "research",
      card.slug,
      "gemini-runs",
      card.runId,
    );
    const bPath = path.join(base, "evidence-store-bundle.json");
    const sPath = path.join(base, "semantic-assessments.json");
    if (!fs.existsSync(bPath) || !fs.existsSync(sPath)) continue;
    const bundle = JSON.parse(fs.readFileSync(bPath, "utf8"));
    const semRaw = JSON.parse(fs.readFileSync(sPath, "utf8"));
    const assess = semRaw.assessments || semRaw;
    const evMap = new Map((bundle.evidence || []).map((e) => [e.id, e]));
    const srcMap = new Map((bundle.sources || []).map((s) => [s.id, s.url || ""]));
    const out = [];
    for (const c of bundle.claims || []) {
      const a = assess[c.id];
      const v = a && (a.verdict || a.status);
      if (v !== "entailed") continue;
      const ev = evMap.get((c.evidenceIds || [])[0]) || {};
      out.push({
        id: c.id,
        category: c.category,
        statement: c.statement,
        quote: ev.excerpt || "",
        sourceUrl: srcMap.get(ev.sourceId) || "",
      });
    }
    if (out.length > 0) {
      card.facts = out;
      changed = true;
    }
  }
  if (changed) {
    fs.writeFileSync(outFile, JSON.stringify(payload, null, 2) + "\n", "utf8");
  }
})();
