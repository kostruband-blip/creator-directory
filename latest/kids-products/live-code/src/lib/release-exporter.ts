import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import type { CatalogDataset } from "./contracts.ts";
import {
  isValidCalendarDate,
  isValidId,
  isValidIsoTimestamp,
  validateDataset
} from "./contracts.ts";
import type { CatalogReleaseSnapshot } from "./release-builder.ts";

export interface ReleaseManifest {
  schemaVersion: "catalog-release-manifest-v1";
  releaseId: string;
  builtAt: string;
  releaseFile: "release.json";
  sha256: string;
  byteLength: number;
  publishedCount: number;
}

export interface ExportReleaseResult {
  releasePath: string;
  manifestPath: string;
  manifest: ReleaseManifest;
}

interface StagedArtifact {
  tmpPath: string;
  dev: bigint;
  ino: bigint;
  content: string;
}

const SHA256_RE = /^[0-9a-f]{64}$/i;

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function assertValidSnapshot(snapshot: unknown): asserts snapshot is CatalogReleaseSnapshot {
  if (!isPlainObject(snapshot)) {
    throw new Error("Invalid release snapshot: expected plain object");
  }
  if (snapshot.schemaVersion !== "catalog-release-v1") {
    throw new Error("Unsupported release snapshot schemaVersion: " + String(snapshot.schemaVersion));
  }
  if (!isValidId(snapshot.releaseId)) {
    throw new Error("Invalid snapshot releaseId: " + String(snapshot.releaseId));
  }
  if (!isValidIsoTimestamp(snapshot.builtAt) || !isValidCalendarDate(snapshot.builtAt.slice(0, 10))) {
    throw new Error("Invalid snapshot builtAt timestamp: " + String(snapshot.builtAt));
  }
  const rawDataset: unknown = snapshot.dataset;
  if (!isPlainObject(rawDataset)) {
    throw new Error("Invalid snapshot dataset: expected plain object");
  }
  const dsErrors = validateDataset(rawDataset as unknown as CatalogDataset, { allowSynthetic: false });
  if (dsErrors.length > 0) {
    throw new Error("Snapshot dataset failed integrity check: " + dsErrors.join("; "));
  }
  const items = rawDataset.items;
  if (!Array.isArray(items) || snapshot.publishedCount !== items.length) {
    throw new Error("Snapshot publishedCount does not match dataset.items.length");
  }
}

function stageTempFile(dir: string, baseName: string, token: string, content: string): StagedArtifact {
  const tmpPath = path.join(dir, "." + baseName + "." + token + ".tmp");
  let fd: number | null = null;
  let created = false;
  try {
    fd = fs.openSync(tmpPath, "wx");
    created = true;
    fs.writeFileSync(fd, content, "utf8");
    fs.fsyncSync(fd);
    const stat = fs.fstatSync(fd, { bigint: true });
    fs.closeSync(fd);
    fd = null;
    return { tmpPath, dev: stat.dev, ino: stat.ino, content };
  } catch (err) {
    const cleanupErrors: string[] = [];
    if (fd !== null) {
      try { fs.closeSync(fd); } catch (closeErr) {
        cleanupErrors.push("close(" + tmpPath + "): " + (closeErr as Error).message);
      }
    }
    if (created) try {
      if (fs.existsSync(tmpPath)) fs.unlinkSync(tmpPath);
    } catch (unlinkErr) {
      cleanupErrors.push("cleanup(" + tmpPath + "): " + (unlinkErr as Error).message);
    }
    if (cleanupErrors.length > 0) {
      throw new Error(
        (err as Error).message + " | Rollback/cleanup errors: " + cleanupErrors.join("; "),
        { cause: err }
      );
    }
    throw err;
  }
}

function rollbackOwnedTarget(
  filePath: string,
  staged: StagedArtifact,
  rollbackErrors: string[]
): void {
  try {
    if (!fs.existsSync(filePath)) return;
    const current = fs.lstatSync(filePath, { bigint: true });
    if (current.dev !== staged.dev || current.ino !== staged.ino) {
      rollbackErrors.push(
        "Skipped rollback of " + filePath + ": file identity (dev/ino) does not match owned artifact"
      );
      return;
    }
    if (fs.readFileSync(filePath, "utf8") !== staged.content) {
      rollbackErrors.push(
        "Skipped rollback of " + filePath + ": file contents differ from owned artifact"
      );
      return;
    }
    fs.unlinkSync(filePath);
  } catch (rbErr) {
    rollbackErrors.push("Failed rollback of " + filePath + ": " + (rbErr as Error).message);
  }
}

function cleanupOwnedTemp(tmpPath: string | null, rollbackErrors: string[]): void {
  if (tmpPath === null) return;
  try {
    if (fs.existsSync(tmpPath)) {
      fs.unlinkSync(tmpPath);
    }
  } catch (clErr) {
    rollbackErrors.push("Failed cleanup of temp file " + tmpPath + ": " + (clErr as Error).message);
  }
}

export function exportCatalogRelease(
  targetDir: string,
  snapshot: CatalogReleaseSnapshot
): ExportReleaseResult {
  if (typeof targetDir !== "string" || targetDir.trim().length === 0) {
    throw new Error("Invalid targetDir: expected non-empty path string");
  }
  assertValidSnapshot(snapshot);

  const releasePath = path.join(targetDir, "release.json");
  const manifestPath = path.join(targetDir, "manifest.json");
  if (fs.existsSync(releasePath) || fs.existsSync(manifestPath)) {
    throw new Error("Release directory already contains exported artifacts: " + targetDir);
  }

  fs.mkdirSync(targetDir, { recursive: true });
  const releaseBytes = JSON.stringify(snapshot, null, 2) + "\n";
  const sha256 = crypto.createHash("sha256").update(releaseBytes, "utf8").digest("hex");
  const manifest: ReleaseManifest = {
    schemaVersion: "catalog-release-manifest-v1",
    releaseId: snapshot.releaseId,
    builtAt: snapshot.builtAt,
    releaseFile: "release.json",
    sha256,
    byteLength: Buffer.byteLength(releaseBytes, "utf8"),
    publishedCount: snapshot.publishedCount
  };
  const manifestBytes = JSON.stringify(manifest, null, 2) + "\n";

  const token = process.pid + "." + Date.now() + "." + crypto.randomBytes(6).toString("hex");
  let releaseStaged: StagedArtifact | null = null;
  let manifestStaged: StagedArtifact | null = null;
  let releaseTmpPending: string | null = null;
  let manifestTmpPending: string | null = null;
  let releaseLinked = false;
  let manifestLinked = false;

  try {
    releaseStaged = stageTempFile(targetDir, "release.json", token, releaseBytes);
    releaseTmpPending = releaseStaged.tmpPath;
    manifestStaged = stageTempFile(targetDir, "manifest.json", token, manifestBytes);
    manifestTmpPending = manifestStaged.tmpPath;

    fs.linkSync(releaseStaged.tmpPath, releasePath);
    releaseLinked = true;
    fs.unlinkSync(releaseStaged.tmpPath);
    releaseTmpPending = null;

    fs.linkSync(manifestStaged.tmpPath, manifestPath);
    manifestLinked = true;
    fs.unlinkSync(manifestStaged.tmpPath);
    manifestTmpPending = null;

    return { releasePath, manifestPath, manifest };
  } catch (err) {
    const rollbackErrors: string[] = [];
    if (manifestLinked && manifestStaged !== null) {
      rollbackOwnedTarget(manifestPath, manifestStaged, rollbackErrors);
    }
    if (releaseLinked && releaseStaged !== null) {
      rollbackOwnedTarget(releasePath, releaseStaged, rollbackErrors);
    }
    cleanupOwnedTemp(manifestTmpPending, rollbackErrors);
    cleanupOwnedTemp(releaseTmpPending, rollbackErrors);

    if (rollbackErrors.length > 0) {
      throw new Error(
        (err as Error).message + " | Rollback/cleanup errors: " + rollbackErrors.join("; "),
        { cause: err }
      );
    }
    throw err;
  }
}

export function verifyExportedRelease(targetDir: string): {
  snapshot: CatalogReleaseSnapshot;
  manifest: ReleaseManifest;
} {
  if (typeof targetDir !== "string" || targetDir.trim().length === 0) {
    throw new Error("Invalid targetDir: expected non-empty path string");
  }
  const releasePath = path.join(targetDir, "release.json");
  const manifestPath = path.join(targetDir, "manifest.json");
  const releaseBytes = fs.readFileSync(releasePath, "utf8");
  const manifestRaw: unknown = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  if (!isPlainObject(manifestRaw) || manifestRaw.schemaVersion !== "catalog-release-manifest-v1") {
    throw new Error("Invalid release manifest schemaVersion");
  }
  if (!isValidId(manifestRaw.releaseId)) {
    throw new Error("Invalid manifest releaseId: " + String(manifestRaw.releaseId));
  }
  if (!isValidIsoTimestamp(manifestRaw.builtAt) || !isValidCalendarDate(manifestRaw.builtAt.slice(0, 10))) {
    throw new Error("Invalid manifest builtAt timestamp: " + String(manifestRaw.builtAt));
  }
  if (manifestRaw.releaseFile !== "release.json") {
    throw new Error("Unexpected manifest releaseFile: " + String(manifestRaw.releaseFile));
  }
  if (typeof manifestRaw.sha256 !== "string" || !SHA256_RE.test(manifestRaw.sha256)) {
    throw new Error("Invalid manifest sha256 format");
  }
  if (typeof manifestRaw.byteLength !== "number" || !Number.isInteger(manifestRaw.byteLength) || manifestRaw.byteLength <= 0) {
    throw new Error("Invalid manifest byteLength: expected positive integer");
  }
  if (typeof manifestRaw.publishedCount !== "number" || !Number.isInteger(manifestRaw.publishedCount) || manifestRaw.publishedCount < 0) {
    throw new Error("Invalid manifest publishedCount: expected non-negative integer");
  }
  const actualSha = crypto.createHash("sha256").update(releaseBytes, "utf8").digest("hex");
  const actualBytes = Buffer.byteLength(releaseBytes, "utf8");
  if (manifestRaw.sha256.toLowerCase() !== actualSha) {
    throw new Error("Release SHA-256 mismatch: expected " + manifestRaw.sha256 + ", got " + actualSha);
  }
  if (manifestRaw.byteLength !== actualBytes) {
    throw new Error("Release byteLength mismatch: expected " + manifestRaw.byteLength + ", got " + actualBytes);
  }
  const parsedSnapshot: unknown = JSON.parse(releaseBytes);
  assertValidSnapshot(parsedSnapshot);
  if (
    manifestRaw.releaseId !== parsedSnapshot.releaseId ||
    manifestRaw.builtAt !== parsedSnapshot.builtAt ||
    manifestRaw.publishedCount !== parsedSnapshot.publishedCount
  ) {
    throw new Error("Release manifest metadata does not match release.json");
  }
  return {
    snapshot: parsedSnapshot,
    manifest: manifestRaw as unknown as ReleaseManifest
  };
}
