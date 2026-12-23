import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { runCatalogPipeline } from "../src/lib/pipeline.mjs";
import { buildCatalogRelease } from "../src/lib/release-builder.mjs";
import { exportCatalogRelease } from "../src/lib/release-exporter.mjs";
import { buildStaticSiteFromExportDir } from "../src/lib/release-to-site.mjs";

export function runEndToEndPublish({
  candidates,
  releaseId,
  builtAt,
  exportDir,
  origin,
  outDir,
  deps = {},
}) {
  if (!Array.isArray(candidates) || candidates.length === 0) {
    throw new TypeError("candidates must be a non-empty array");
  }
  if (typeof releaseId !== "string" || releaseId.length === 0) {
    throw new TypeError("releaseId must be a non-empty string");
  }
  if (typeof builtAt !== "string" || builtAt.length === 0) {
    throw new TypeError("builtAt must be a non-empty string");
  }
  if (typeof exportDir !== "string" || exportDir.length === 0) {
    throw new TypeError("exportDir must be a non-empty string");
  }
  if (typeof origin !== "string" || origin.length === 0) {
    throw new TypeError("origin must be a non-empty string");
  }
  if (typeof outDir !== "string" || outDir.length === 0) {
    throw new TypeError("outDir must be a non-empty string");
  }

  const pipelineFn = deps.pipelineFn ?? runCatalogPipeline;
  const buildReleaseFn = deps.buildReleaseFn ?? buildCatalogRelease;
  const exportReleaseFn = deps.exportReleaseFn ?? exportCatalogRelease;
  const buildSiteFn = deps.buildSiteFn ?? buildStaticSiteFromExportDir;

  const entries = candidates.map((candidate, index) => {
    if (!candidate || typeof candidate !== "object") {
      throw new TypeError("candidates[" + index + "] must be an object");
    }
    const pipelineResult = pipelineFn(candidate.pipelineInput);
    return {
      pipelineResult,
      claims: Array.isArray(candidate.claims) ? candidate.claims : [],
      evidenceList: Array.isArray(candidate.evidenceList) ? candidate.evidenceList : [],
      sources: Array.isArray(candidate.sources) ? candidate.sources : [],
    };
  });

  const releaseSnapshot = buildReleaseFn({
    releaseId,
    builtAt,
    entries,
  });
  const exportResult = exportReleaseFn(exportDir, releaseSnapshot);
  const resolvedExportDir =
    exportResult && typeof exportResult.targetDir === "string" && exportResult.targetDir.length > 0
      ? exportResult.targetDir
      : exportDir;
  const siteResult = buildSiteFn({
    exportDir: resolvedExportDir,
    origin,
    outDir,
  });

  return {
    releaseId,
    builtAt,
    exportDir: resolvedExportDir,
    site: siteResult,
  };
}

export function parsePublishCliArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i += 2) {
    const key = argv[i];
    const val = argv[i + 1];
    if (!key || !key.startsWith("--") || typeof val !== "string") {
      throw new Error(
        "Usage: node scripts/publish-pipeline.mjs --candidates <file.json> --release-id <id> --built-at <iso> --export-dir <dir> --origin <https://host> --out <dir>"
      );
    }
    args[key.slice(2)] = val;
  }
  const required = ["candidates", "release-id", "built-at", "export-dir", "origin", "out"];
  for (const name of required) {
    if (!args[name]) {
      throw new Error("Missing required flag: --" + name);
    }
  }
  return {
    candidatesPath: args.candidates,
    releaseId: args["release-id"],
    builtAt: args["built-at"],
    exportDir: args["export-dir"],
    origin: args.origin,
    outDir: args.out,
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const opts = parsePublishCliArgs(process.argv.slice(2));
  const raw = fs.readFileSync(path.resolve(opts.candidatesPath), "utf8");
  const parsed = JSON.parse(raw);
  const candidates = Array.isArray(parsed) ? parsed : parsed.candidates;
  const summary = runEndToEndPublish({
    candidates,
    releaseId: opts.releaseId,
    builtAt: opts.builtAt,
    exportDir: opts.exportDir,
    origin: opts.origin,
    outDir: opts.outDir,
  });
  process.stdout.write(JSON.stringify(summary, null, 2) + "\n");
}
