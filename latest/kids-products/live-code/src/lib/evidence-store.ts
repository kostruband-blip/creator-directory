import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import type { Claim, Evidence, Source } from "./contracts.ts";
import { isValidId, isValidIsoTimestamp, validateClaim, validateEvidence, validateSource } from "./contracts.ts";

export type StoreBucket = "sources" | "evidence" | "claims";
export interface StoredRecord<T> { id: string; revision: number; updatedAt: string; data: T; }
export interface StoreHooks {
  beforeActiveWrite?: (bucket: StoreBucket, id: string, revision: number) => void;
  onLockWrite?: (fd: number, lockPath: string) => void;
  beforeLockReleaseRename?: (lockPath: string) => void;
}

const VALID_BUCKETS = new Set<string>(["sources", "evidence", "claims"]);
const DATA_ERR_RE = /^(Corrupted JSON|Invalid StoredRecord|StoredRecord )/;

function assertBucket(bucket: unknown): asserts bucket is StoreBucket {
  if (typeof bucket !== "string" || !VALID_BUCKETS.has(bucket)) {
    throw new Error("Invalid bucket: " + String(bucket) + " (allowed: sources, evidence, claims)");
  }
}

function assertIsoTimestamp(value: unknown, label: string): asserts value is string {
  if (!isValidIsoTimestamp(value)) {
    throw new Error("Invalid " + label + " ISO timestamp: " + String(value));
  }
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function validateEnvelope<T>(raw: unknown, expectedId: string, filePath: string): StoredRecord<T> {
  if (!isPlainObject(raw)) throw new Error("Invalid StoredRecord in " + filePath + ": envelope must be an object");
  if (raw.id !== expectedId) throw new Error("StoredRecord id mismatch in " + filePath + ": expected " + expectedId + ", got " + String(raw.id));
  if (typeof raw.revision !== "number" || !Number.isInteger(raw.revision) || raw.revision < 1) {
    throw new Error("Invalid StoredRecord revision in " + filePath + ": must be a positive integer");
  }
  if (!isValidIsoTimestamp(raw.updatedAt)) throw new Error("Invalid StoredRecord updatedAt in " + filePath);
  if (!isPlainObject(raw.data)) throw new Error("Invalid StoredRecord data in " + filePath + ": must be an object");
  if (raw.data.id !== raw.id) {
    throw new Error("StoredRecord data.id mismatch in " + filePath + ": envelope " + raw.id + " vs data " + String(raw.data.id));
  }
  return raw as unknown as StoredRecord<T>;
}

function readEnvelopeStrict<T>(filePath: string, expectedId: string): StoredRecord<T> {
  const text = fs.readFileSync(filePath, "utf8");
  let parsed: unknown;
  try { parsed = JSON.parse(text); }
  catch (err) { throw new Error("Corrupted JSON in " + filePath + ": " + (err as Error).message); }
  return validateEnvelope<T>(parsed, expectedId, filePath);
}

function atomicWriteJson(filePath: string, payload: unknown, exclusive = false): void {
  const dir = path.dirname(filePath);
  fs.mkdirSync(dir, { recursive: true });
  if (exclusive && fs.existsSync(filePath)) {
    throw new Error("Immutable archive revision already exists: " + filePath);
  }
  const token = process.pid + "." + Date.now() + "." + crypto.randomBytes(6).toString("hex");
  const tmp = path.join(dir, "." + path.basename(filePath) + "." + token + ".tmp");
  let fd: number | null = null;
  try {
    fd = fs.openSync(tmp, "wx");
    fs.writeFileSync(fd, JSON.stringify(payload, null, 2) + "\n", "utf8");
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = null;
    if (exclusive) {
      fs.linkSync(tmp, filePath);
      fs.unlinkSync(tmp);
    } else {
      fs.renameSync(tmp, filePath);
    }
  } catch (err) {
    if (fd !== null) { try { fs.closeSync(fd); } catch {} }
    if (fs.existsSync(tmp)) { try { fs.unlinkSync(tmp); } catch {} }
    throw err;
  }
}
export class EvidenceStore {
  private readonly rootDir: string;
  private readonly lockPath: string;
  private readonly hooks: StoreHooks;

  constructor(rootDir: string, hooks: StoreHooks = {}) {
    this.rootDir = rootDir;
    this.lockPath = path.join(rootDir, ".writer.lock");
    this.hooks = hooks;
    for (const d of ["sources", "evidence", "claims", "history"]) {
      fs.mkdirSync(path.join(rootDir, d), { recursive: true });
    }
  }

  private withWriterLock<T>(fn: () => T): T {
    const ownerId = crypto.randomUUID();
    let fd: number | null = null;
    try {
      fd = fs.openSync(this.lockPath, "wx");
    } catch (err) {
      if ((err as NodeJS.ErrnoException).code === "EEXIST") {
        throw new Error("Store is locked by another writer or stale crash lock: " + this.lockPath);
      }
      throw err;
    }
    try {
      if (this.hooks.onLockWrite) this.hooks.onLockWrite(fd, this.lockPath);
      const payload = JSON.stringify({ ownerId, pid: process.pid, acquiredAt: new Date().toISOString() }) + "\n";
      fs.writeFileSync(fd, payload, "utf8");
      fs.fsyncSync(fd);
      fs.closeSync(fd);
      fd = null;
      return fn();
    } finally {
      if (fd !== null) { try { fs.closeSync(fd); } catch {} }
      let releaseError: Error | null = null;
      let releasePath: string | null = null;
      try {
        const current = JSON.parse(fs.readFileSync(this.lockPath, "utf8")) as { ownerId?: string };
        if (current && current.ownerId === ownerId) {
          if (this.hooks.beforeLockReleaseRename) this.hooks.beforeLockReleaseRename(this.lockPath);
          releasePath = this.lockPath + ".release." + ownerId;
          fs.renameSync(this.lockPath, releasePath);
          const moved = JSON.parse(fs.readFileSync(releasePath, "utf8")) as { ownerId?: string };
          if (moved && moved.ownerId === ownerId) {
            fs.unlinkSync(releasePath);
          } else {
            try {
              fs.linkSync(releasePath, this.lockPath);
              fs.unlinkSync(releasePath);
            } catch (restoreErr) {
              releaseError = new Error(
                "Lock ownership mismatch during release; failed to restore " +
                releasePath + " to " + this.lockPath + " (preserved for manual recovery): " +
                (restoreErr as Error).message
              );
            }
          }
        }
      } catch (err) {
        if (releasePath && fs.existsSync(releasePath)) {
          releaseError = new Error(
            "Lock release interrupted after rename; preserved " +
            releasePath + " for manual recovery: " + (err as Error).message
          );
        }
        // Never remove a foreign, corrupted, or recreated lock.
      }
      if (releaseError) throw releaseError;
    }
  }

  private recordPath(bucket: StoreBucket, id: string): string {
    assertBucket(bucket);
    if (!isValidId(id)) throw new Error("Invalid record id: " + id);
    return path.join(this.rootDir, bucket, id + ".json");
  }

  private validIds(bucket: "sources" | "evidence"): Set<string> {
    const valid = new Set<string>();
    const sourceIds = bucket === "evidence" ? this.validIds("sources") : new Set<string>();
    for (const id of this.listIds(bucket)) {
      const target = this.recordPath(bucket, id);
      try {
        const env = readEnvelopeStrict<Record<string, unknown>>(target, id);
        if (env.data.id !== id) continue;
        const errs = bucket === "sources" ? validateSource(env.data) : validateEvidence(env.data, sourceIds);
        if (errs.length === 0) valid.add(id);
      } catch (err) {
        if (err instanceof Error && DATA_ERR_RE.test(err.message)) continue;
        throw err;
      }
    }
    return valid;
  }

  private saveVersioned<T extends { id: string }>(bucket: StoreBucket, record: T, nowIso = new Date().toISOString()): StoredRecord<T> {
    assertBucket(bucket);
    assertIsoTimestamp(nowIso, "updatedAt");
    return this.withWriterLock(() => {
      const target = this.recordPath(bucket, record.id);
      let rev = 1;
      let createdArchive: string | null = null;
      let archiveBytes: string | null = null;
      if (fs.existsSync(target)) {
        const prev = readEnvelopeStrict<T>(target, record.id);
        const archivePath = path.join(this.rootDir, "history", bucket, record.id + ".rev-" + prev.revision + ".json");
        const expectedBytes = JSON.stringify(prev, null, 2) + "\n";
        if (!fs.existsSync(archivePath)) {
          atomicWriteJson(archivePath, prev, true);
          createdArchive = archivePath;
          archiveBytes = expectedBytes;
        } else {
          readEnvelopeStrict<T>(archivePath, record.id);
          const existingBytes = fs.readFileSync(archivePath, "utf8");
          if (existingBytes !== expectedBytes) {
            throw new Error("Immutable archive conflict with active revision: " + archivePath);
          }
        }
        rev = prev.revision + 1;
      }
      const wrapped: StoredRecord<T> = { id: record.id, revision: rev, updatedAt: nowIso, data: record };
      try {
        if (this.hooks.beforeActiveWrite) this.hooks.beforeActiveWrite(bucket, record.id, rev);
        atomicWriteJson(target, wrapped, false);
        return wrapped;
      } catch (err) {
        if (createdArchive && archiveBytes !== null) {
          try {
            if (fs.readFileSync(createdArchive, "utf8") === archiveBytes) fs.unlinkSync(createdArchive);
          } catch {}
        }
        throw err;
      }
    });
  }

  get<T>(bucket: StoreBucket, id: string): StoredRecord<T> | null {
    const target = this.recordPath(bucket, id);
    return fs.existsSync(target) ? readEnvelopeStrict<T>(target, id) : null;
  }

  listIds(bucket: StoreBucket): Set<string> {
    assertBucket(bucket);
    const dir = path.join(this.rootDir, bucket);
    if (!fs.existsSync(dir)) return new Set();
    return new Set(fs.readdirSync(dir).filter((n) => n.endsWith(".json") && !n.startsWith(".")).map((n) => n.slice(0, -5)));
  }

  putSource(source: Source, nowIso = new Date().toISOString()): StoredRecord<Source> {
    assertIsoTimestamp(nowIso, "updatedAt");
    const errs = validateSource(source);
    if (errs.length > 0) throw new Error(errs.join("; "));
    return this.saveVersioned("sources", source, nowIso);
  }

  putEvidence(ev: Evidence, nowIso = new Date().toISOString()): StoredRecord<Evidence> {
    assertIsoTimestamp(nowIso, "updatedAt");
    const errs = validateEvidence(ev, this.validIds("sources"));
    if (errs.length > 0) throw new Error(errs.join("; "));
    return this.saveVersioned("evidence", ev, nowIso);
  }

  putClaim(claim: Claim, nowIso = new Date().toISOString()): StoredRecord<Claim> {
    assertIsoTimestamp(nowIso, "updatedAt");
    const errs = validateClaim(claim, this.validIds("evidence"));
    if (errs.length > 0) throw new Error(errs.join("; "));
    return this.saveVersioned("claims", claim, nowIso);
  }
}
