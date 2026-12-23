import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { validateDataset } from "../src/lib/contracts.ts";
const RELEASE_SCHEMA = "catalog-release-v1";
const MANIFEST_SCHEMA = "catalog-release-manifest-v1";
const EXPECTED_ENTRY_NAMES = ["manifest.json", "release.json"];
const RELEASE_ID_RE = /^[A-Za-z0-9._-]+$/;
const SHA256_RE = /^[0-9a-f]{64}$/;
const ISO_TIMESTAMP_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;
const STRICT_UTF8_DECODER = new TextDecoder("utf-8", { fatal: true });
const trustedVerificationStore = new WeakMap();
export class DeliveryError extends Error {
constructor(code, message, cause) {
super(message, cause ? { cause } : undefined);
this.name = "DeliveryError";
this.code = code;
}
}
function sha256Hex(buffer) {
return crypto.createHash("sha256").update(buffer).digest("hex");
}
function isPlainObject(value) {
return typeof value === "object" && value !== null && !Array.isArray(value);
}
function isValidCalendarDate(dateStr) {
if (!/^\d{4}-\d{2}-\d{2}$/.test(dateStr)) {
return false;
}
const parts = dateStr.split("-").map(Number);
const year = parts[0];
const month = parts[1];
const day = parts[2];
const d = new Date(Date.UTC(year, month - 1, day));
return d.getUTCFullYear() === year && d.getUTCMonth() === month - 1 && d.getUTCDate() === day;
}
function isValidTimestamp(value) {
return (
typeof value === "string" &&
ISO_TIMESTAMP_RE.test(value) &&
isValidCalendarDate(value.slice(0, 10)) &&
!Number.isNaN(Date.parse(value))
);
}
function sameIdentity(a, b) {
return a.dev === b.dev && a.ino === b.ino;
}
function readFlagsNoFollow() {
const noFollow = typeof fs.constants.O_NOFOLLOW === "number" ? fs.constants.O_NOFOLLOW : 0;
return fs.constants.O_RDONLY | noFollow;
}
function writeFlagsExclusiveNoFollow() {
const noFollow = typeof fs.constants.O_NOFOLLOW === "number" ? fs.constants.O_NOFOLLOW : 0;
return fs.constants.O_WRONLY | fs.constants.O_CREAT | fs.constants.O_EXCL | noFollow;
}
function defaultOps() {
return {
lstatSync: fs.lstatSync.bind(fs),
readdirSync: fs.readdirSync.bind(fs),
openSync: fs.openSync.bind(fs),
fstatSync: fs.fstatSync.bind(fs),
readFileSync: fs.readFileSync.bind(fs),
writeFileSync: fs.writeFileSync.bind(fs),
closeSync: fs.closeSync.bind(fs),
mkdirSync: fs.mkdirSync.bind(fs),
unlinkSync: fs.unlinkSync.bind(fs),
rmdirSync: fs.rmdirSync.bind(fs),
};
}
function normalizeRelativeSegments(relativePath) {
if (typeof relativePath !== "string" || relativePath.length === 0) {
throw new DeliveryError("INVALID_RELATIVE_PATH", "Relative path must be a non-empty string.");
}
if (path.isAbsolute(relativePath) || relativePath.includes("\0")) {
throw new DeliveryError("INVALID_RELATIVE_PATH", "Unsafe relative path: " + relativePath);
}
const normalized = path.posix.normalize(relativePath.replaceAll(String.fromCharCode(92), "/"));
if (
normalized === "." ||
normalized === ".." ||
normalized.startsWith("../") ||
normalized.includes("/../")
) {
throw new DeliveryError("INVALID_RELATIVE_PATH", "Path escapes directory: " + relativePath);
}
return normalized.split("/").filter((part) => part.length > 0 && part !== ".");
}
function assertDirectoryChainNoSymlink(targetDir, ops) {
if (typeof targetDir !== "string" || targetDir.length === 0) {
throw new DeliveryError("INVALID_DIRECTORY", "Directory path must be a non-empty string.");
}
const resolved = path.resolve(targetDir);
const parsed = path.parse(resolved);
const remainder = resolved.slice(parsed.root.length);
const segments = remainder.length > 0 ? remainder.split(path.sep).filter(Boolean) : new Array();
let current = parsed.root;
const rootStat = ops.lstatSync(current, { bigint: true });
if (!rootStat.isDirectory() || rootStat.isSymbolicLink()) {
throw new DeliveryError("SYMLINK_REJECTED", "Root path is not a real directory: " + current);
}
let lastStat = rootStat;
for (const segment of segments) {
current = path.join(current, segment);
const stat = ops.lstatSync(current, { bigint: true });
if (stat.isSymbolicLink()) {
throw new DeliveryError("SYMLINK_REJECTED", "Symbolic link rejected in path chain: " + current);
}
if (!stat.isDirectory()) {
throw new DeliveryError("NOT_A_DIRECTORY", "Path component is not a directory: " + current);
}
lastStat = stat;
}
return {
path: resolved,
dev: lastStat.dev,
ino: lastStat.ino,
};
}
function readRegularFileVerified(filePath, ops) {
let pathStat;
try {
pathStat = ops.lstatSync(filePath, { bigint: true });
} catch (err) {
throw new DeliveryError("MISSING_RELEASE_FILE", "Required file is missing: " + filePath, err);
}
if (pathStat.isSymbolicLink()) {
throw new DeliveryError("SYMLINK_REJECTED", "Symbolic link rejected for file: " + filePath);
}
if (!pathStat.isFile()) {
throw new DeliveryError("NOT_A_REGULAR_FILE", "Expected regular file: " + filePath);
}
let fd;
try {
fd = ops.openSync(filePath, readFlagsNoFollow());
const fdStat = ops.fstatSync(fd, { bigint: true });
if (!fdStat.isFile() || !sameIdentity(pathStat, fdStat)) {
throw new DeliveryError(
"FILE_IDENTITY_MISMATCH",
"File identity changed between lstat and open: " + filePath
);
}
const raw = ops.readFileSync(fd);
    const buffer = Buffer.isBuffer(raw) ? Buffer.from(raw) : Buffer.from(String(raw), "utf8");
    const afterFdStat = ops.fstatSync(fd, { bigint: true });
    const sameMeta =
      sameIdentity(fdStat, afterFdStat) &&
      afterFdStat.isFile() &&
      afterFdStat.size === fdStat.size &&
      afterFdStat.mtimeNs === fdStat.mtimeNs &&
      afterFdStat.ctimeNs === fdStat.ctimeNs;
    if (!sameMeta || BigInt(buffer.length) !== afterFdStat.size) {
      throw new DeliveryError("FILE_MODIFIED_DURING_READ", "File metadata or size changed during read: " + filePath);
    }
    const afterReadStat = ops.lstatSync(filePath, { bigint: true });
    if (afterReadStat.isSymbolicLink() || !afterReadStat.isFile() || !sameIdentity(afterFdStat, afterReadStat) || afterReadStat.size !== afterFdStat.size || afterReadStat.mtimeNs !== afterFdStat.mtimeNs || afterReadStat.ctimeNs !== afterFdStat.ctimeNs || (afterReadStat.birthtimeNs !== undefined && afterFdStat.birthtimeNs !== undefined && afterReadStat.birthtimeNs !== afterFdStat.birthtimeNs)) {
      throw new DeliveryError("FILE_IDENTITY_MISMATCH", "File replaced or modified during read: " + filePath);
    }
    return { buffer, dev: afterFdStat.dev, ino: afterFdStat.ino, size: buffer.length, sha256: sha256Hex(buffer) };
} finally {
if (fd !== undefined) {
try {
ops.closeSync(fd);
} catch {
// Ignore close failure during read cleanup.
}
}
}
}
function parseJsonStrict(buffer, label) {
  let decoded;
  try {
    decoded = STRICT_UTF8_DECODER.decode(buffer);
  } catch (err) {
    throw new DeliveryError("INVALID_UTF8", label + " contains invalid UTF-8 bytes.", err);
  }
  let parsed;
  try {
    parsed = JSON.parse(decoded);
  } catch (err) {
    throw new DeliveryError("INVALID_JSON", label + " is not valid JSON.", err);
  }
  if (!isPlainObject(parsed)) {
    throw new DeliveryError("INVALID_JSON", label + " must be a JSON object.");
  }
  return parsed;
}
export function verifyStage12Release(inputDir, customOps) {
const ops = { ...defaultOps(), ...(customOps ?? {}) };
const dirRecord = assertDirectoryChainNoSymlink(inputDir, ops);
const entries = ops.readdirSync(dirRecord.path).slice().sort();
if (
entries.length !== EXPECTED_ENTRY_NAMES.length ||
entries[0] !== EXPECTED_ENTRY_NAMES[0] ||
entries[1] !== EXPECTED_ENTRY_NAMES[1]
) {
throw new DeliveryError(
"UNEXPECTED_INPUT_ENTRIES",
"Input directory must contain exact files [manifest.json, release.json], got: " +
JSON.stringify(entries)
);
}
const releaseFileRecord = readRegularFileVerified(path.join(dirRecord.path, "release.json"), ops);
const manifestFileRecord = readRegularFileVerified(path.join(dirRecord.path, "manifest.json"), ops);
const entriesAfterRead = ops.readdirSync(dirRecord.path).slice().sort();
  if (entriesAfterRead.length !== EXPECTED_ENTRY_NAMES.length || entriesAfterRead[0] !== EXPECTED_ENTRY_NAMES[0] || entriesAfterRead[1] !== EXPECTED_ENTRY_NAMES[1]) {
    throw new DeliveryError("UNEXPECTED_INPUT_ENTRIES", "Input directory entries changed during verification: " + JSON.stringify(entriesAfterRead));
  }
  const afterDirStat = ops.lstatSync(dirRecord.path, { bigint: true });
if (afterDirStat.isSymbolicLink() || !afterDirStat.isDirectory() || !sameIdentity(dirRecord, afterDirStat)) {
throw new DeliveryError(
"INPUT_DIR_IDENTITY_MISMATCH",
"Input directory identity changed during verification: " + dirRecord.path
);
}
const manifest = parseJsonStrict(manifestFileRecord.buffer, "manifest.json");
if (manifest.schemaVersion !== MANIFEST_SCHEMA) {
throw new DeliveryError(
"INVALID_MANIFEST_SCHEMA",
"Unsupported manifest schemaVersion: " + String(manifest.schemaVersion)
);
}
if (manifest.releaseFile !== "release.json") {
throw new DeliveryError(
"INVALID_MANIFEST_RELEASE_FILE",
"Unexpected manifest releaseFile: " + String(manifest.releaseFile)
);
}
if (typeof manifest.releaseId !== "string" || !RELEASE_ID_RE.test(manifest.releaseId)) {
throw new DeliveryError(
"INVALID_RELEASE_ID",
"Invalid manifest releaseId: " + String(manifest.releaseId)
);
}
if (!isValidTimestamp(manifest.builtAt)) {
throw new DeliveryError(
"INVALID_BUILT_AT",
"Invalid manifest builtAt: " + String(manifest.builtAt)
);
}
if (typeof manifest.sha256 !== "string" || !SHA256_RE.test(manifest.sha256)) {
throw new DeliveryError(
"INVALID_MANIFEST_SHA256",
"Invalid manifest sha256: " + String(manifest.sha256)
);
}
if (
typeof manifest.byteLength !== "number" ||
!Number.isInteger(manifest.byteLength) ||
manifest.byteLength < 0
) {
throw new DeliveryError(
"INVALID_MANIFEST_BYTE_LENGTH",
"Invalid manifest byteLength: " + String(manifest.byteLength)
);
}
if (
typeof manifest.publishedCount !== "number" ||
!Number.isInteger(manifest.publishedCount) ||
manifest.publishedCount < 0
) {
throw new DeliveryError(
"INVALID_PUBLISHED_COUNT",
"Invalid manifest publishedCount: " + String(manifest.publishedCount)
);
}
if (releaseFileRecord.size !== manifest.byteLength) {
throw new DeliveryError(
"BYTE_LENGTH_MISMATCH",
"release.json byteLength mismatch: expected " +
manifest.byteLength +
", got " +
releaseFileRecord.size
);
}
if (releaseFileRecord.sha256 !== manifest.sha256) {
throw new DeliveryError(
"SHA256_MISMATCH",
"release.json sha256 mismatch: expected " +
manifest.sha256 +
", got " +
releaseFileRecord.sha256
);
}
const release = parseJsonStrict(releaseFileRecord.buffer, "release.json");
if (release.schemaVersion !== RELEASE_SCHEMA) {
throw new DeliveryError(
"INVALID_RELEASE_SCHEMA",
"Unsupported release schemaVersion: " + String(release.schemaVersion)
);
}
if (release.releaseId !== manifest.releaseId) {
throw new DeliveryError(
"RELEASE_ID_MISMATCH",
"releaseId mismatch between release.json and manifest.json."
);
}
if (release.builtAt !== manifest.builtAt) {
throw new DeliveryError(
"BUILT_AT_MISMATCH",
"builtAt mismatch between release.json and manifest.json."
);
}
if (!isPlainObject(release.dataset)) {
throw new DeliveryError("INVALID_DATASET", "release.json dataset must be a plain object.");
}
const dsErrors = validateDataset(release.dataset, { allowSynthetic: false });
if (dsErrors.length > 0) {
throw new DeliveryError(
"DATASET_VALIDATION_FAILED",
"Dataset failed integrity check: " + dsErrors.join("; ")
);
}
if (
!Array.isArray(release.dataset.items) ||
release.publishedCount !== manifest.publishedCount ||
release.publishedCount !== release.dataset.items.length
) {
throw new DeliveryError(
"PUBLISHED_COUNT_MISMATCH",
"publishedCount does not match manifest.json and dataset.items.length."
);
}
const privateReleaseBuffer = Buffer.from(releaseFileRecord.buffer);
const privateManifestBuffer = Buffer.from(manifestFileRecord.buffer);
const token = Object.freeze({
schemaVersion: RELEASE_SCHEMA,
manifestSchemaVersion: MANIFEST_SCHEMA,
releaseId: release.releaseId,
builtAt: release.builtAt,
publishedCount: release.publishedCount,
sha256: releaseFileRecord.sha256,
byteLength: releaseFileRecord.size,
});
trustedVerificationStore.set(token, {
releaseId: release.releaseId,
builtAt: release.builtAt,
publishedCount: release.publishedCount,
files: new Array(
{
name: "release.json",
buffer: privateReleaseBuffer,
size: privateReleaseBuffer.length,
sha256: sha256Hex(privateReleaseBuffer),
},
{
name: "manifest.json",
buffer: privateManifestBuffer,
size: privateManifestBuffer.length,
sha256: sha256Hex(privateManifestBuffer),
}
),
});
return token;
}
function readTrustedSnapshot(token) {
if (!token || typeof token !== "object" || !trustedVerificationStore.has(token)) {
throw new DeliveryError(
"UNTRUSTED_VERIFICATION_RESULT",
"Delivery requires a verified token returned by verifyStage12Release()."
);
}
const snapshot = trustedVerificationStore.get(token);
for (const item of snapshot.files) {
if (item.buffer.length !== item.size || sha256Hex(item.buffer) !== item.sha256) {
throw new DeliveryError(
"VERIFICATION_INTEGRITY_FAILED",
"Private buffer integrity check failed for " + item.name
);
}
}
return snapshot;
}
function assertDirIdentity(dirRecord, ops) {
const current = ops.lstatSync(dirRecord.path, { bigint: true });
if (current.isSymbolicLink() || !current.isDirectory() || !sameIdentity(current, dirRecord)) {
throw new DeliveryError(
"STAGING_DIR_IDENTITY_MISMATCH",
"Staging directory identity changed: " + dirRecord.path
);
}
}
export function createExclusiveReleaseDirectory(targetDir, ops = defaultOps()) {
const parentDir = path.dirname(targetDir);
assertDirectoryChainNoSymlink(parentDir, ops);
try {
ops.mkdirSync(targetDir, { recursive: false, mode: 0o700 });
} catch (err) {
if (err && err.code === "EEXIST") {
throw new DeliveryError(
"STAGING_TARGET_EXISTS",
"Staging target already exists: " + targetDir,
err
);
}
throw err;
}
// R13-06 boundary: Node.js cannot atomically return directory dev/ino from mkdirSync.
// staging-root, its full parent chain, and the delivery process/runtime must be ACL-protected.
const stat = ops.lstatSync(targetDir, { bigint: true });
if (stat.isSymbolicLink() || !stat.isDirectory()) {
throw new DeliveryError(
"STAGING_DIR_IDENTITY_MISMATCH",
"Created target is not a real directory: " + targetDir
);
}
return {
path: path.resolve(targetDir),
dev: stat.dev,
ino: stat.ino,
};
}
function ensureNestedDirectories(rootRecord, nestedRelativeDir, createdDirs, ops) {
if (!nestedRelativeDir) {
return rootRecord;
}
const segments = normalizeRelativeSegments(nestedRelativeDir);
let currentPath = rootRecord.path;
let currentRecord = rootRecord;
for (const segment of segments) {
assertDirIdentity(currentRecord, ops);
currentPath = path.join(currentPath, segment);
const existing = createdDirs.find((d) => d.path === currentPath);
if (existing) {
assertDirIdentity(existing, ops);
currentRecord = existing;
continue;
}
const dirRecord = createExclusiveReleaseDirectory(currentPath, ops);
createdDirs.push(dirRecord);
currentRecord = dirRecord;
}
return currentRecord;
}
function safeRollback(rootRecord, createdDirs, writtenFiles, ops) {
const allDirs = [rootRecord, ...createdDirs];
for (const dirRecord of allDirs) {
try {
assertDirIdentity(dirRecord, ops);
} catch {
return;
}
}
for (let i = writtenFiles.length - 1; i >= 0; i -= 1) {
const file = writtenFiles[i];
let fd;
try {
assertDirIdentity(file.parentDirRecord, ops);
const pathStat = ops.lstatSync(file.path, { bigint: true });
if (pathStat.isSymbolicLink() || !pathStat.isFile() || !sameIdentity(pathStat, file)) {
continue;
}
fd = ops.openSync(file.path, readFlagsNoFollow());
const fdStat = ops.fstatSync(fd, { bigint: true });
if (!fdStat.isFile() || !sameIdentity(fdStat, file)) {
continue;
}
const content = ops.readFileSync(fd);
if (!file.incompleteWrite && (content.length !== file.size || sha256Hex(content) !== file.sha256)) {
continue;
}
ops.closeSync(fd);
fd = undefined;
assertDirIdentity(file.parentDirRecord, ops);
const beforeUnlink = ops.lstatSync(file.path, { bigint: true });
if (
!beforeUnlink.isSymbolicLink() &&
beforeUnlink.isFile() &&
sameIdentity(beforeUnlink, file)
) {
ops.unlinkSync(file.path);
}
} catch {
// Preserve foreign, modified, or locked artifacts on rollback errors.
} finally {
if (fd !== undefined) {
try {
ops.closeSync(fd);
} catch {
// Ignore close error during rollback.
}
}
}
}
for (let i = createdDirs.length - 1; i >= 0; i -= 1) {
const nestedDir = createdDirs[i];
try {
assertDirIdentity(nestedDir, ops);
ops.rmdirSync(nestedDir.path);
} catch {
// Do not remove replaced or non-empty nested directories.
}
}
try {
assertDirIdentity(rootRecord, ops);
ops.rmdirSync(rootRecord.path);
} catch {
// Do not remove replaced or non-empty root directory.
}
}
export function stageVerifiedRelease({
stagingRoot,
verifiedToken,
nestedSubdir = "",
customOps,
}) {
const ops = { ...defaultOps(), ...(customOps ?? {}) };
const snapshot = readTrustedSnapshot(verifiedToken);
const resolvedStagingRoot = assertDirectoryChainNoSymlink(stagingRoot, ops);
const releaseTargetDir = path.join(resolvedStagingRoot.path, snapshot.releaseId);
const rootRecord = createExclusiveReleaseDirectory(releaseTargetDir, ops);
const createdDirs = new Array();
const writtenFiles = new Array();
try {
const destinationDirRecord = ensureNestedDirectories(
rootRecord,
nestedSubdir,
createdDirs,
ops
);
for (const item of snapshot.files) {
if (item.buffer.length !== item.size || sha256Hex(item.buffer) !== item.sha256) {
throw new DeliveryError(
"VERIFICATION_INTEGRITY_FAILED",
"Digest or size check failed before write: " + item.name
);
}
assertDirIdentity(rootRecord, ops);
for (const nested of createdDirs) {
assertDirIdentity(nested, ops);
}
const targetFile = path.join(destinationDirRecord.path, item.name);
const fd = ops.openSync(targetFile, writeFlagsExclusiveNoFollow(), 0o600);
      let fileRecord;
      try {
        const createdStat = ops.fstatSync(fd, { bigint: true });
        fileRecord = {
          path: targetFile,
          parentDirRecord: destinationDirRecord,
          dev: createdStat.dev,
          ino: createdStat.ino,
          size: 0,
          sha256: sha256Hex(Buffer.alloc(0)),
          incompleteWrite: true,
        };
        writtenFiles.push(fileRecord);
        ops.writeFileSync(fd, item.buffer);
        fileRecord.size = item.size;
        fileRecord.sha256 = item.sha256;
        fileRecord.incompleteWrite = false;
      } finally {
        ops.closeSync(fd);
      }
assertDirIdentity(rootRecord, ops);
for (const nested of createdDirs) {
assertDirIdentity(nested, ops);
}
}
const expectedNames = snapshot.files.map((f) => f.name).sort();
const actualNames = ops.readdirSync(destinationDirRecord.path).slice().sort();
if (
actualNames.length !== expectedNames.length ||
actualNames.some((name, idx) => name !== expectedNames[idx])
) {
throw new DeliveryError(
"FOREIGN_ARTIFACT_DETECTED",
"Unexpected entries detected in staging destination: " + JSON.stringify(actualNames)
);
}
} catch (err) {
safeRollback(rootRecord, createdDirs, writtenFiles, ops);
throw err;
}
return {
releaseId: snapshot.releaseId,
builtAt: snapshot.builtAt,
publishedCount: snapshot.publishedCount,
stagingDir: releaseTargetDir,
files: writtenFiles.map((f) =>
path.relative(releaseTargetDir, f.path).replaceAll(String.fromCharCode(92), "/")
),
};
}
const B06_TOKEN_FIELDS = ["releaseId", "builtAt", "publishedCount", "sha256", "byteLength"];
const b06Reject = (code, msg) => new DeliveryError(code, msg);

function parseExactBuildInputTarget(targetFilePath) {
  if (typeof targetFilePath !== "string" || !targetFilePath.length) {
    throw b06Reject("B06_INVALID_TARGET", "Target path must be a non-empty string");
  }
  if (/[\u0000-\u001F\u007F]/.test(targetFilePath)) {
    throw b06Reject("B06_INVALID_TARGET", "Target path contains forbidden control characters");
  }
  const segs = targetFilePath.replace(/\\/g, "/").split("/");
  if (segs.includes(".") || segs.includes("..")) {
    throw b06Reject("B06_INVALID_TARGET", "Dot segments are forbidden in target path");
  }
  if (segs[segs.length - 1] !== "build-input.json") {
    throw b06Reject("B06_INVALID_BASENAME", "Target basename must be exactly build-input.json");
  }
  const sep = Math.max(targetFilePath.lastIndexOf("/"), targetFilePath.lastIndexOf("\\"));
  if (sep <= 0) throw b06Reject("B06_INVALID_TARGET", "Target path must specify <runDir>/build-input.json");
  return { runDir: targetFilePath.slice(0, sep), fileName: "build-input.json" };
}

function readB06TrustedReleaseRecord(verifiedToken) {
  if (!verifiedToken || typeof verifiedToken !== "object" || !trustedVerificationStore.has(verifiedToken)) {
    throw b06Reject("B06_UNTRUSTED_TOKEN", "Verification token is not registered in trusted store");
  }
  if (!Object.isFrozen(verifiedToken)) throw b06Reject("B06_UNFROZEN_TOKEN", "Verification token must be frozen");
  const record = trustedVerificationStore.get(verifiedToken);
  const releaseEntry = Array.isArray(record.files)
    ? record.files.find((e) => e && e.name === "release.json")
    : undefined;
  if (!releaseEntry || !Buffer.isBuffer(releaseEntry.buffer)) {
    throw b06Reject("B06_INVALID_PRIVATE_BUFFER", "Trusted record lacks valid release.json buffer");
  }
  const exp = {
    releaseId: record.releaseId,
    builtAt: record.builtAt,
    publishedCount: record.publishedCount,
    sha256: releaseEntry.sha256,
    byteLength: releaseEntry.size,
  };
  for (const f of B06_TOKEN_FIELDS) {
    if (verifiedToken[f] !== exp[f]) throw b06Reject("B06_TOKEN_MISMATCH", `Token mismatch: ${f}`);
  }
  return { record, releaseEntry };
}

export function materializeVerifiedReleaseInput(verifiedToken, targetFilePath, expectedRunDirId) {
  if (arguments.length !== 3) throw b06Reject("B06_INVALID_ARITY", "Expected exactly 3 arguments");
  const { record, releaseEntry } = readB06TrustedReleaseRecord(verifiedToken);
  const { runDir, fileName } = parseExactBuildInputTarget(targetFilePath);
  const buf = releaseEntry.buffer;
  const len = buf.byteLength;
  const digest = sha256Hex(buf);
  if (len !== releaseEntry.size || digest !== releaseEntry.sha256) {
    throw b06Reject("B06_DIGEST_MISMATCH", "Private buffer failed integrity revalidation");
  }
  const ops = record.nativeMaterializeOps;
  if (!ops || !ops.openVerifiedRunDir || !ops.createExclusiveFile || !ops.writeAll || !ops.closeFile) {
    throw b06Reject("B06_PLATFORM_GUARANTEE_UNAVAILABLE", "Native POSIX/Windows guarantees are unavailable");
  }
if (
  record.releaseId === "." ||
  record.releaseId === ".." ||
  record.releaseId.includes("/") ||
  record.releaseId.includes("\\")
) {
  throw new DeliveryError("INVALID_RELEASE_ID", "Unsafe releaseId for staging directory.");
}

  if (typeof expectedRunDirId !== "string" || expectedRunDirId.length === 0) {
    throw b06Reject("B06_INVALID_RUN_DIR_ID", "expectedRunDirId must be a non-empty string");
  }

  const dirHandle = ops.openVerifiedRunDir(runDir, expectedRunDirId);
  let fileHandle = null, writeError = null, closeError = null, fileId = null;
  try {
    const created = ops.createExclusiveFile(dirHandle, fileName);
    if (!created || created.handle === undefined || created.handle === null || typeof created.fileId !== "string" || !created.fileId.length) {
      throw b06Reject("B06_INVALID_CREATED_FILE", "createExclusiveFile must return valid handle and fileId");
    }

    fileHandle = created.handle;
    fileId = created.fileId;
    if (ops.writeAll(fileHandle, buf) !== len) throw b06Reject("B06_PARTIAL_WRITE", "Written byte count mismatch");
  } catch (err) {
    writeError = err && err.code === "EEXIST" ? b06Reject("EEXIST", "Target file already exists") : err;
  } finally {
    if (fileHandle !== null) {
      try { ops.closeFile(fileHandle); } catch (err) { closeError = err; }
    }
    if (dirHandle !== null && typeof ops.closeDir === "function") {
      try { ops.closeDir(dirHandle); } catch (err) { if (!closeError) closeError = err; }
    }
  }
  if (writeError) throw b06Reject(writeError.code || "B06_WRITE_FAILED", "Failed to write build-input.json");
  if (closeError) throw b06Reject("B06_CLOSE_FAILED", "Failed to close file handle");
  return Object.freeze({ fileName: "build-input.json", byteLength: len, sha256: digest, fileId });
}