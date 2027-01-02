import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { computeExportedContentHash } from "./verify-publication-chain.mjs";
import { reviewSavedPublication } from "./review-saved-publication.mjs";
import { publicationCounts } from "./publication-status.mjs";
import { selectRevalidatedFacts } from "./claim-selection.mjs";
import { loadCanonicalVerdicts, semanticFactFields } from "./semantic-verdict.mjs";
import { selectForExport, trustRejection } from "./publication-selection.mjs";
import { checkRunIdentity } from "./run-identity.mjs";
// PR-3: атомарная замена файла (временный файл в том же каталоге, fsync, rename) — в export-cache.mjs.
import { writeFileAtomic, readExportCache, diffExportCache, writeExportCache } from "./export-cache.mjs";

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
  if (proc.error) {
    return {
      ok: false,
      error: "classifier_execution_failed",
      detail: proc.error.message || String(proc.error),
    };
  }
  if (proc.status !== 0) {
    return {
      ok: false,
      error: "classifier_execution_failed",
      status: proc.status,
      detail: String(proc.stderr || proc.stdout || "").trim().slice(0, 300),
    };
  }
  let parsed;
  try {
    const lastLine = (proc.stdout || "").trim().split("\n").at(-1) || "";
    if (!lastLine) {
      return { ok: false, error: "classifier_invalid_json", detail: "empty_stdout" };
    }
    parsed = JSON.parse(lastLine);
  } catch (err) {
    return {
      ok: false,
      error: "classifier_invalid_json",
      detail: err?.message || String(err),
    };
  }
  if (
    !parsed ||
    typeof parsed !== "object" ||
    typeof parsed.ok !== "boolean" ||
    typeof parsed.kind !== "string" ||
    !parsed.kind ||
    typeof parsed.product_type !== "string" ||
    typeof parsed.price !== "string" ||
    !parsed.category_check ||
    typeof parsed.category_check !== "object"
  ) {
    return { ok: false, error: "classifier_invalid_output" };
  }
  return parsed;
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
  // Карантин доверия, записанный пайплайном (trust_check_failed), — до любой другой проверки.
  const trustEarly = trustRejection(rep, null);
  if (trustEarly) {
    quarantined.push({ slug: rep.slug, reasons: trustEarly.reasons });
    continue;
  }
  // Единая точка принятия решения — selectForExport. Здесь режим Publication Gate выключен:
  // это ранний выход до чтения bundle, повторной ревизии и классификатора. Итоговый отбор с gate — ниже.
  const early = selectForExport(rep, null, { requirePublicationGate: false });
  if (!early.accepted) {
    quarantined.push({ slug: rep.slug, reasons: early.reasons });
    continue;
  }
  const bundle = JSON.parse(fs.readFileSync(path.join(runDir, "evidence-store-bundle.json"), "utf8"));
  // Идентичность запуска: rep.runId и run_id в bundle не должны расходиться с именем каталога запуска.
  // Только этот кандидат уходит в карантин; остальные карточки экспорта продолжают обрабатываться.
  const identity = checkRunIdentity({ rep, bundle, runDirName: path.basename(runDir) });
  if (!identity.ok) {
    console.log(`EXPORT_RUN_IDENTITY_QUARANTINE: ${rep.slug} reasons=${identity.reasons.join(";")}`);
    quarantined.push({ slug: rep.slug, reasons: identity.reasons });
    continue;
  }
  const evMap = new Map(bundle.evidence.map((e) => [e.id, e]));
  const srcMap = new Map(bundle.sources.map((s) => [s.id, s]));
  const claimMap = new Map(bundle.claims.map((c) => [c.id, c]));
  const supportedIds = new Set(rep.cardVersion?.claimIds
    ?? Object.values(rep.cardVersion?.sections || {}).flatMap((s) => s.claimIds || []));
  const publication = reviewSavedPublication(runDir);
  // Сбой проверки доверия при пересчёте отклоняет кандидата независимо от режима Publication Gate.
  const trustLate = trustRejection(rep, publication);
  if (trustLate) {
    quarantined.push({ slug: rep.slug, reasons: trustLate.reasons });
    continue;
  }
  // Явный контракт режима Publication Gate (MC_REQUIRE_PUBLICATION_GATE=1 требует readyForPublication === true).
  const selection = selectForExport(rep, publication);
  if (!selection.accepted) {
    quarantined.push({ slug: rep.slug, reasons: selection.reasons });
    continue;
  }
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
  // Только claims, повторно проверенные в publication gate и имеющие статус supported.
  // Сохранённые вердикты текущего run (канонический semantic-assessments.json) — без новой оценки.
  const canonicalVerdicts = loadCanonicalVerdicts(runDir);
  const facts = selectRevalidatedFacts({ supportedIds, claimMap, revalidatedIds })
    .map((c) => {
      const ev = evMap.get(c.evidenceIds[0]);
      const src = ev ? srcMap.get(ev.sourceId) : null;
      return { id: c.id, category: c.category, statement: c.statement, evidenceClass: c.evidenceClass || "",
        excerpt: ev?.excerpt || "", url: src?.url || "", quote: ev?.excerpt || "", sourceUrl: src?.url || "",
        evidence: c.evidenceIds.map(id => ({ id, sourceId: evMap.get(id)?.sourceId,
          materialFragments: evMap.get(id)?.material_fragments ?? [] })),
        ...semanticFactFields(c.id, canonicalVerdicts, c.semanticAssessment ?? c.semantic_verdict) };
    });

  // Run ordered 6-stage product classification (product_type -> kind -> price -> profile category -> check).
  // Fail-closed: if classifier fails to execute, emits invalid JSON/output, or returns ok !== true,
  // quarantine the item with diagnostic reasons. Never fall back to legacy kind/category values.
  const dossierPath = path.join(runDir, "stage4-dossier.json");
  const dossier = fs.existsSync(dossierPath) ? JSON.parse(fs.readFileSync(dossierPath, "utf8")) : {};
  const classification = runProductClassifier(
    { slug: rep.slug, name: rep.itemName, editorial: rep.editorial, kind: dossier.item?.kind ?? rep.cardVersion?.kind ?? null, category: rawCategory },
    facts,
    profileTabs,
    rawCategory,
  );
  if (!classification || classification.ok !== true) {
    const reasons = [];
    if (classification?.error) {
      reasons.push(classification.detail ? `${classification.error}:${classification.detail}` : classification.error);
    } else if (classification?.category_check && classification.category_check.valid === false) {
      reasons.push(classification.category_check.reason || `category_not_in_active_profile:${classification.category ?? ""}`);
    } else if (classification?.product_type === "physical_product" && classification?.kind === "ai_service") {
      reasons.push("physical_product_cannot_be_ai_service");
    } else {
      reasons.push("classifier_failed_or_not_ok");
    }
    quarantined.push({ slug: rep.slug, reasons });
    continue;
  }

  // Карточка без единого повторно подтверждённого факта не экспортируется:
  // решение о выпуске не опирается на неподтверждённые claims. Проверка стоит
  // после классификатора, чтобы его отказ сохранял собственную причину.
  if (facts.length === 0) {
    quarantined.push({ slug: rep.slug, reasons: ["no_revalidated_facts"] });
    continue;
  }

  const itemPayload = {
    slug: rep.slug,
    name: rep.itemName,
    runId: rep.runId,
    cardVersionId: versionId,
    product_type: classification.product_type,
    price: classification.price,
    category: classification.category,
    kind: classification.kind,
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

// PR 10: кэш — только диагностика (EXPORT_NEW / EXPORT_CACHE). Состав items и одобрение от него
// не зависят. Битый, пустой или несовместимый кэш игнорируется. Запись кэша — после основного датасета.
const _cacheFile = path.join(outDir, ".export-cache.json");
const _cacheRead = readExportCache(_cacheFile);
console.log(`EXPORT_CACHE_READ: status=${_cacheRead.status}`);
const _diff = diffExportCache(_cacheRead.entries, items);
for (const _n of _diff.newSlugs) {
  console.log(`EXPORT_NEW: ${_n.slug} (runId=${_n.runId}, facts=${_n.facts})`);
}
const outPath = path.join(outDir, "auto-approved-dataset.json");
writeFileAtomic(outPath, JSON.stringify({ generatedAt: new Date().toISOString(), ...publicationCounts(items), datasetStage: "automatic_review_candidates_not_publication_release", quarantinedCount: quarantined.length, items, quarantined }, null, 2), "utf8");
// Кэш пишется только после успешной записи датасета. Сбой записи кэша не меняет датасет.
try {
  writeExportCache(_cacheFile, _diff.nextEntries);
  console.log(`EXPORT_CACHE: cached=${_diff.cached} new_or_updated=${_diff.fresh}`);
} catch (err) {
  console.warn(`EXPORT_CACHE_WRITE_FAILED: ${err?.code || err?.message || String(err)} (dataset unaffected)`);
}
console.log(`EXPORT_OK: auto_approved=${items.length} publication_approved=${publicationCounts(items).approvedCount} quarantined=${quarantined.length} -> ${outPath}`);
// Do not repopulate facts from cached entailed assessments here. Every fact
// above has passed current-run source/quote revalidation through the adapter.
