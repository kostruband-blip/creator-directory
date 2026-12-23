import fs from "node:fs";
import path from "node:path";
import { verifyExportedRelease } from "./release-exporter.mjs";
import { buildAndWriteStaticSite } from "../../scripts/build-static-site.mjs";

export function normalizeReleaseToDataset(source) {
  if (!source || typeof source !== "object") {
    throw new TypeError("Release source must be an object");
  }
  if (Array.isArray(source.items)) {
    return {
      items: source.items,
      cardVersions: Array.isArray(source.cardVersions)
        ? source.cardVersions
        : Array.isArray(source.versions)
          ? source.versions
          : [],
    };
  }
  const dataset = source.dataset && typeof source.dataset === "object" ? source.dataset : null;
  if (dataset && Array.isArray(dataset.items)) {
    return {
      items: dataset.items,
      cardVersions: Array.isArray(dataset.cardVersions)
        ? dataset.cardVersions
        : Array.isArray(dataset.versions)
          ? dataset.versions
          : [],
    };
  }
  throw new TypeError("Release source does not contain a dataset with items");
}

export function buildStaticSiteFromExportDir({
  exportDir,
  origin,
  outDir,
  verifyFn = verifyExportedRelease,
}) {
  if (typeof exportDir !== "string" || exportDir.length === 0) {
    throw new TypeError("exportDir must be a non-empty string");
  }
  const resolvedExport = path.resolve(exportDir);
  const check = verifyFn(resolvedExport);
  if (!check || typeof check !== "object") {
    throw new Error("Release verification failed: Exported release failed integrity verification");
  }
  if (check.ok === false) {
    const reason = Array.isArray(check.errors) && check.errors.length > 0
      ? check.errors.join("; ")
      : "Exported release failed integrity verification";
    throw new Error("Release verification failed: " + reason);
  }
  let parsed = check.snapshot && typeof check.snapshot === "object" ? check.snapshot : null;
  if (!parsed) {
    if (check.ok !== true) {
      throw new Error("Release verification failed: missing verified snapshot");
    }
    const releaseFile = path.join(resolvedExport, "release.json");
    if (!fs.existsSync(releaseFile)) {
      throw new Error("Missing release.json in verified export directory: " + resolvedExport);
    }
    parsed = JSON.parse(fs.readFileSync(releaseFile, "utf8"));
  }
  const dataset = normalizeReleaseToDataset(parsed);
  return {
    exportDir: resolvedExport,
    ...buildAndWriteStaticSite({ origin, dataset, outDir }),
  };
}
