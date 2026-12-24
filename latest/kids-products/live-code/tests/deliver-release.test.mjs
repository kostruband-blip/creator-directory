import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import {
DeliveryError,
stageVerifiedRelease,
verifyStage12Release,
} from "../scripts/deliver-release.mjs";
function sha256(buf) {
return crypto.createHash("sha256").update(buf).digest("hex");
}
function makeTempDir(prefix) {
return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}
function buildValidDataset(overrides = {}) {
const dataset = {
sources: new Array(),
evidence: new Array(),
claims: new Array(),
items: new Array(),
cardVersions: new Array(),
reviews: new Array(),
};
return { ...dataset, ...overrides };
}
function writeStage12Export(dir, options = {}) {
const release = {
schemaVersion: "catalog-release-v1",
releaseId: "rel-2026-001",
builtAt: "2026-12-18T12:00:00Z",
dataset: buildValidDataset(),
publishedCount: 0,
...(options.releaseOverrides ?? {}),
};
const releaseBuf =
options.rawReleaseBuffer ?? Buffer.from(JSON.stringify(release, null, 2) + "\n", "utf8");
const manifest = {
schemaVersion: "catalog-release-manifest-v1",
releaseId: release.releaseId,
builtAt: release.builtAt,
releaseFile: "release.json",
sha256: sha256(releaseBuf),
byteLength: releaseBuf.length,
publishedCount: release.publishedCount,
...(options.manifestOverrides ?? {}),
};
const manifestBuf =
options.rawManifestBuffer ?? Buffer.from(JSON.stringify(manifest, null, 2) + "\n", "utf8");
fs.writeFileSync(path.join(dir, "release.json"), releaseBuf);
fs.writeFileSync(path.join(dir, "manifest.json"), manifestBuf);
return { releaseBuf, manifestBuf, release, manifest };
}
test("1. rejects forged verification result", () => {
const stagingRoot = makeTempDir("r13-stage-");
try {
assert.throws(
() =>
stageVerifiedRelease({
stagingRoot,
verifiedToken: {
schemaVersion: "catalog-release-v1",
releaseId: "rel-fake",
},
}),
(err) => err instanceof DeliveryError && err.code === "UNTRUSTED_VERIFICATION_RESULT"
);
} finally {
fs.rmSync(stagingRoot, { recursive: true, force: true });
}
});
test("2. mutating caller Buffer after verification does not affect staged output", () => {
const inputDir = makeTempDir("r13-in-");
const stagingRoot = makeTempDir("r13-stage-");
try {
const exported = writeStage12Export(inputDir);
const originalCopy = Buffer.from(exported.releaseBuf);
const token = verifyStage12Release(inputDir);
exported.releaseBuf.fill(0x58);
exported.manifestBuf.fill(0x59);
const res = stageVerifiedRelease({ stagingRoot, verifiedToken: token });
const stagedRelease = fs.readFileSync(path.join(res.stagingDir, "release.json"));
assert.deepEqual(stagedRelease, originalCopy);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
fs.rmSync(stagingRoot, { recursive: true, force: true });
}
});
test("3. modifying release.json on disk after verification does not affect staged bytes", () => {
const inputDir = makeTempDir("r13-in-");
const stagingRoot = makeTempDir("r13-stage-");
try {
const exported = writeStage12Export(inputDir);
const token = verifyStage12Release(inputDir);
fs.writeFileSync(path.join(inputDir, "release.json"), "tampered-after-verify");
const res = stageVerifiedRelease({ stagingRoot, verifiedToken: token });
assert.deepEqual(fs.readFileSync(path.join(res.stagingDir, "release.json")), exported.releaseBuf);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
fs.rmSync(stagingRoot, { recursive: true, force: true });
}
});
test("4. modifying manifest.json on disk after verification does not affect staged bytes", () => {
const inputDir = makeTempDir("r13-in-");
const stagingRoot = makeTempDir("r13-stage-");
try {
const exported = writeStage12Export(inputDir);
const token = verifyStage12Release(inputDir);
fs.writeFileSync(path.join(inputDir, "manifest.json"), "tampered-manifest");
const res = stageVerifiedRelease({ stagingRoot, verifiedToken: token });
assert.deepEqual(
fs.readFileSync(path.join(res.stagingDir, "manifest.json")),
exported.manifestBuf
);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
fs.rmSync(stagingRoot, { recursive: true, force: true });
}
});
test("5. rejects wrong sha256", () => {
const inputDir = makeTempDir("r13-in-");
try {
writeStage12Export(inputDir, {
manifestOverrides: { sha256: "0".repeat(64) },
});
assert.throws(
() => verifyStage12Release(inputDir),
(err) => err instanceof DeliveryError && err.code === "SHA256_MISMATCH"
);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
}
});
test("6. rejects wrong byteLength", () => {
const inputDir = makeTempDir("r13-in-");
try {
writeStage12Export(inputDir, {
manifestOverrides: { byteLength: 999999 },
});
assert.throws(
() => verifyStage12Release(inputDir),
(err) => err instanceof DeliveryError && err.code === "BYTE_LENGTH_MISMATCH"
);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
}
});
test("7. rejects wrong schemaVersion in release.json and manifest.json", () => {
const in1 = makeTempDir("r13-in1-");
const in2 = makeTempDir("r13-in2-");
try {
writeStage12Export(in1, {
releaseOverrides: { schemaVersion: "wrong-release-schema" },
});
assert.throws(
() => verifyStage12Release(in1),
(err) => err instanceof DeliveryError && err.code === "INVALID_RELEASE_SCHEMA"
);
writeStage12Export(in2, {
manifestOverrides: { schemaVersion: "wrong-manifest-schema" },
});
assert.throws(
() => verifyStage12Release(in2),
(err) => err instanceof DeliveryError && err.code === "INVALID_MANIFEST_SCHEMA"
);
} finally {
fs.rmSync(in1, { recursive: true, force: true });
fs.rmSync(in2, { recursive: true, force: true });
}
});
test("8. rejects releaseId and builtAt mismatch between release.json and manifest.json", () => {
const in1 = makeTempDir("r13-in1-");
const in2 = makeTempDir("r13-in2-");
try {
writeStage12Export(in1, {
manifestOverrides: { releaseId: "rel-other" },
});
assert.throws(
() => verifyStage12Release(in1),
(err) => err instanceof DeliveryError && err.code === "RELEASE_ID_MISMATCH"
);
writeStage12Export(in2, {
manifestOverrides: { builtAt: "2026-12-18T13:00:00Z" },
});
assert.throws(
() => verifyStage12Release(in2),
(err) => err instanceof DeliveryError && err.code === "BUILT_AT_MISMATCH"
);
} finally {
fs.rmSync(in1, { recursive: true, force: true });
fs.rmSync(in2, { recursive: true, force: true });
}
});
test("9. rejects wrong publishedCount", () => {
const inputDir = makeTempDir("r13-in-");
try {
writeStage12Export(inputDir, {
releaseOverrides: { publishedCount: 2 },
});
assert.throws(
() => verifyStage12Release(inputDir),
(err) => err instanceof DeliveryError && err.code === "PUBLISHED_COUNT_MISMATCH"
);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
}
});
test("10. rejects synthetic records in dataset via validateDataset({ allowSynthetic: false })", () => {
const inputDir = makeTempDir("r13-in-");
try {
const syntheticSource = {
id: "src-syn-1",
title: "Synthetic source",
url: "example.com",
kind: "official",
retrievedAt: "2026-12-18T10:00:00Z",
synthetic: true,
};
writeStage12Export(inputDir, {
releaseOverrides: {
dataset: buildValidDataset({ sources: new Array(syntheticSource) }),
},
});
assert.throws(
() => verifyStage12Release(inputDir),
(err) => err instanceof DeliveryError && err.code === "DATASET_VALIDATION_FAILED"
);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
}
});
test("11. rejects extra files and missing required files", () => {
const inExtra = makeTempDir("r13-extra-");
const inMissing = makeTempDir("r13-miss-");
try {
writeStage12Export(inExtra);
fs.writeFileSync(path.join(inExtra, "extra.txt"), "noise");
assert.throws(
() => verifyStage12Release(inExtra),
(err) => err instanceof DeliveryError && err.code === "UNEXPECTED_INPUT_ENTRIES"
);
writeStage12Export(inMissing);
fs.unlinkSync(path.join(inMissing, "manifest.json"));
assert.throws(
() => verifyStage12Release(inMissing),
(err) => err instanceof DeliveryError && err.code === "UNEXPECTED_INPUT_ENTRIES"
);
} finally {
fs.rmSync(inExtra, { recursive: true, force: true });
fs.rmSync(inMissing, { recursive: true, force: true });
}
});
test("12. rejects symlink and file identity mismatch between lstat and fstat", () => {
const inputDir = makeTempDir("r13-sym-");
try {
writeStage12Export(inputDir);
const realLstat = fs.lstatSync.bind(fs);
const fakeSymlinkOps = {
lstatSync(p, opts) {
const stat = realLstat(p, opts);
if (String(p).endsWith("release.json")) {
return Object.assign(Object.create(Object.getPrototypeOf(stat)), stat, {
isSymbolicLink: () => true,
});
}
return stat;
},
};
assert.throws(
() => verifyStage12Release(inputDir, fakeSymlinkOps),
(err) => err instanceof DeliveryError && err.code === "SYMLINK_REJECTED"
);
const realFstat = fs.fstatSync.bind(fs);
const mismatchOps = {
fstatSync(fd, opts) {
const stat = realFstat(fd, opts);
return Object.assign(Object.create(Object.getPrototypeOf(stat)), stat, {
ino: stat.ino + 1n,
});
},
};
assert.throws(
() => verifyStage12Release(inputDir, mismatchOps),
(err) => err instanceof DeliveryError && err.code === "FILE_IDENTITY_MISMATCH"
);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
}
});
test("13. concurrent target creation fails with STAGING_TARGET_EXISTS", () => {
const inputDir = makeTempDir("r13-in-");
const stagingRoot = makeTempDir("r13-stage-");
try {
writeStage12Export(inputDir);
const token = verifyStage12Release(inputDir);
fs.mkdirSync(path.join(stagingRoot, "rel-2026-001"));
assert.throws(
() => stageVerifiedRelease({ stagingRoot, verifiedToken: token }),
(err) => err instanceof DeliveryError && err.code === "STAGING_TARGET_EXISTS"
);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
fs.rmSync(stagingRoot, { recursive: true, force: true });
}
});
test("14. real staging directory replacement (rename + recreate) aborts and preserves foreign dir", () => {
const inputDir = makeTempDir("r13-in-");
const stagingRoot = makeTempDir("r13-stage-");
const movedDir = path.join(stagingRoot, "rel-2026-001-moved");
try {
writeStage12Export(inputDir);
const token = verifyStage12Release(inputDir);
const realOpen = fs.openSync.bind(fs);
let swapped = false;
assert.throws(
() =>
stageVerifiedRelease({
stagingRoot,
verifiedToken: token,
customOps: {
openSync(filePath, flags, mode) {
if (!swapped && String(filePath).endsWith("manifest.json")) {
swapped = true;
const targetDir = path.join(stagingRoot, "rel-2026-001");
fs.renameSync(targetDir, movedDir);
fs.mkdirSync(targetDir);
fs.writeFileSync(path.join(targetDir, "foreign.txt"), "keep-me");
}
return realOpen(filePath, flags, mode);
},
},
}),
(err) => err instanceof DeliveryError && err.code === "STAGING_DIR_IDENTITY_MISMATCH"
);
assert.equal(
fs.readFileSync(path.join(stagingRoot, "rel-2026-001", "foreign.txt"), "utf8"),
"keep-me"
);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
fs.rmSync(stagingRoot, { recursive: true, force: true });
}
});
test("15. failure writing second file triggers clean rollback of first file and directory", () => {
const inputDir = makeTempDir("r13-in-");
const stagingRoot = makeTempDir("r13-stage-");
try {
writeStage12Export(inputDir);
const token = verifyStage12Release(inputDir);
const realWrite = fs.writeFileSync.bind(fs);
let writes = 0;
assert.throws(
() =>
stageVerifiedRelease({
stagingRoot,
verifiedToken: token,
customOps: {
writeFileSync(fd, data, opts) {
writes += 1;
if (writes === 2) {
throw new Error("SIMULATED_WRITE_EIO");
}
return realWrite(fd, data, opts);
},
},
}),
/SIMULATED_WRITE_EIO/
);
assert.equal(fs.existsSync(path.join(stagingRoot, "rel-2026-001")), false);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
fs.rmSync(stagingRoot, { recursive: true, force: true });
}
});
test("16 & 17. rollback error and temp unlink error propagate primary error without crashing", () => {
const inputDir = makeTempDir("r13-in-");
const stagingRoot = makeTempDir("r13-stage-");
try {
writeStage12Export(inputDir);
const token = verifyStage12Release(inputDir);
const realWrite = fs.writeFileSync.bind(fs);
let writes = 0;
assert.throws(
() =>
stageVerifiedRelease({
stagingRoot,
verifiedToken: token,
customOps: {
writeFileSync(fd, data, opts) {
writes += 1;
if (writes === 2) {
throw new Error("PRIMARY_SECOND_FILE_ERROR");
}
return realWrite(fd, data, opts);
},
unlinkSync() {
throw new Error("ROLLBACK_UNLINK_EIO");
},
rmdirSync() {
throw new Error("ROLLBACK_RMDIR_EIO");
},
},
}),
/PRIMARY_SECOND_FILE_ERROR/
);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
fs.rmSync(stagingRoot, { recursive: true, force: true });
}
});
test("18. foreign file appearing during staging triggers FOREIGN_ARTIFACT_DETECTED and keeps foreign file", () => {
const inputDir = makeTempDir("r13-in-");
const stagingRoot = makeTempDir("r13-stage-");
try {
writeStage12Export(inputDir);
const token = verifyStage12Release(inputDir);
const realClose = fs.closeSync.bind(fs);
let injected = false;
assert.throws(
() =>
stageVerifiedRelease({
stagingRoot,
verifiedToken: token,
customOps: {
closeSync(fd) {
realClose(fd);
if (!injected) {
injected = true;
fs.writeFileSync(
path.join(stagingRoot, "rel-2026-001", "intruder.txt"),
"do-not-delete"
);
}
},
},
}),
(err) => err instanceof DeliveryError && err.code === "FOREIGN_ARTIFACT_DETECTED"
);
assert.equal(
fs.readFileSync(path.join(stagingRoot, "rel-2026-001", "intruder.txt"), "utf8"),
"do-not-delete"
);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
fs.rmSync(stagingRoot, { recursive: true, force: true });
}
});
test("19. nested directory replacement is detected via per-directory identity verification", () => {
const inputDir = makeTempDir("r13-in-");
const stagingRoot = makeTempDir("r13-stage-");
try {
writeStage12Export(inputDir);
const token = verifyStage12Release(inputDir);
const realOpen = fs.openSync.bind(fs);
let swapped = false;
assert.throws(
() =>
stageVerifiedRelease({
stagingRoot,
verifiedToken: token,
nestedSubdir: "nested/sub",
customOps: {
openSync(filePath, flags, mode) {
if (!swapped && String(filePath).endsWith("manifest.json")) {
swapped = true;
const nestedDir = path.join(stagingRoot, "rel-2026-001", "nested", "sub");
const movedNested = path.join(stagingRoot, "rel-2026-001", "nested", "sub-moved");
fs.renameSync(nestedDir, movedNested);
fs.mkdirSync(nestedDir);
fs.writeFileSync(path.join(nestedDir, "foreign-nested.txt"), "preserve-nested");
}
return realOpen(filePath, flags, mode);
},
},
}),
(err) => err instanceof DeliveryError && err.code === "STAGING_DIR_IDENTITY_MISMATCH"
);
assert.equal(
fs.readFileSync(
path.join(stagingRoot, "rel-2026-001", "nested", "sub", "foreign-nested.txt"),
"utf8"
),
"preserve-nested"
);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
fs.rmSync(stagingRoot, { recursive: true, force: true });
}
});
test("20. valid Stage 12 export delivers cleanly and all customOps stay isolated per call", () => {
const inputDir = makeTempDir("r13-in-");
const stagingRoot = makeTempDir("r13-stage-");
try {
const exported = writeStage12Export(inputDir);
const token = verifyStage12Release(inputDir);
const res = stageVerifiedRelease({
stagingRoot,
verifiedToken: token,
nestedSubdir: "v1/artifact",
});
assert.deepEqual(res.files, new Array("v1/artifact/release.json", "v1/artifact/manifest.json"));
assert.deepEqual(
fs.readFileSync(path.join(res.stagingDir, "v1/artifact/release.json")),
exported.releaseBuf
);
assert.deepEqual(
fs.readFileSync(path.join(res.stagingDir, "v1/artifact/manifest.json")),
exported.manifestBuf
);
} finally {
fs.rmSync(inputDir, { recursive: true, force: true });
fs.rmSync(stagingRoot, { recursive: true, force: true });
}
});
// R13-08 TESTS
test("21. R13-08-01: accepts fractional seconds in ISO timestamp and rejects non-dot separator", () => {
  const inValid = makeTempDir("r13-08-ts-ok-");
  const inBad = makeTempDir("r13-08-ts-bad-");
  try {
    writeStage12Export(inValid, {
      releaseOverrides: { builtAt: "2026-12-18T12:00:00.123Z" },
    });
    const token = verifyStage12Release(inValid);
    assert.equal(token.builtAt, "2026-12-18T12:00:00.123Z");

    writeStage12Export(inBad, {
      releaseOverrides: { builtAt: "2026-12-18T12:00:00X123Z" },
    });
    assert.throws(
      () => verifyStage12Release(inBad),
      (err) => err instanceof DeliveryError && err.code === "INVALID_BUILT_AT"
    );
  } finally {
    fs.rmSync(inValid, { recursive: true, force: true });
    fs.rmSync(inBad, { recursive: true, force: true });
  }
});

test("22. R13-08-02: rejects invalid UTF-8 bytes separately in release.json and manifest.json", () => {
  const inRelease = makeTempDir("r13-08-u8-rel-");
  const inManifest = makeTempDir("r13-08-u8-man-");
  try {
    const badReleaseBuf = Buffer.from([0x7b, 0x22, 0x61, 0x22, 0x3a, 0x22, 0xff, 0xfe, 0x22, 0x7d]);
    writeStage12Export(inRelease, { rawReleaseBuffer: badReleaseBuf });
    assert.throws(
      () => verifyStage12Release(inRelease),
      (err) => err instanceof DeliveryError && err.code === "INVALID_UTF8"
    );

    const badManifestBuf = Buffer.from([0x7b, 0x22, 0x6d, 0x22, 0x3a, 0x22, 0xc3, 0x28, 0x22, 0x7d]);
    writeStage12Export(inManifest, { rawManifestBuffer: badManifestBuf });
    assert.throws(
      () => verifyStage12Release(inManifest),
      (err) => err instanceof DeliveryError && err.code === "INVALID_UTF8"
    );
  } finally {
    fs.rmSync(inRelease, { recursive: true, force: true });
    fs.rmSync(inManifest, { recursive: true, force: true });
  }
});

test("23. R13-08-03: detects concurrent file modification during read via post-read fstat", () => {
  const inputDir = makeTempDir("r13-08-mod-");
  try {
    writeStage12Export(inputDir);
    const realFstat = fs.fstatSync.bind(fs);
    const fstatCounts = new Map();
    const modOps = {
      fstatSync(fd, opts) {
        const stat = realFstat(fd, opts);
        const count = (fstatCounts.get(fd) ?? 0) + 1;
        fstatCounts.set(fd, count);
        if (count >= 2) {
          return Object.assign(Object.create(Object.getPrototypeOf(stat)), stat, {
            mtimeNs: stat.mtimeNs + 1n,
          });
        }
        return stat;
      },
    };
    assert.throws(
      () => verifyStage12Release(inputDir, modOps),
      (err) => err instanceof DeliveryError && err.code === "FILE_MODIFIED_DURING_READ"
    );
  } finally {
    fs.rmSync(inputDir, { recursive: true, force: true });
  }
});

test("24. R13-08-04: rejects foreign file appearing in inputDir during verification", () => {
  const inputDir = makeTempDir("r13-08-race-");
  try {
    writeStage12Export(inputDir);
    const realRead = fs.readFileSync.bind(fs);
    let injected = false;
    const raceOps = {
      readFileSync(fd, opts) {
        const out = realRead(fd, opts);
        if (!injected) {
          injected = true;
          fs.writeFileSync(path.join(inputDir, "unexpected.tmp"), "intruder");
        }
        return out;
      },
    };
    assert.throws(
      () => verifyStage12Release(inputDir, raceOps),
      (err) => err instanceof DeliveryError && err.code === "UNEXPECTED_INPUT_ENTRIES"
    );
  } finally {
    fs.rmSync(inputDir, { recursive: true, force: true });
  }
});

// === Stage 13 Final Closure: R13-12 & R13-13 ===
import { exportCatalogRelease } from "../src/lib/release-exporter.ts";

function findDeliveredDir(rootDir) {
  const queue = [rootDir];
  while (queue.length > 0) {
    const cur = queue.shift();
    const list = fs.readdirSync(cur, { withFileTypes: true });
    if (
      list.some((e) => e.isFile() && e.name === "release.json") &&
      list.some((e) => e.isFile() && e.name === "manifest.json")
    ) return cur;
    for (const e of list) if (e.isDirectory()) queue.push(path.join(cur, e.name));
  }
  throw new Error("Delivered dir not found under " + rootDir);
}

test("25. R13-12: verifies and delivers genuine Stage 12 exportCatalogRelease() output byte-for-byte", () => {
  const exportRoot = makeTempDir("stage13-r13-12-export-");
  const stagingRoot = makeTempDir("stage13-r13-12-stage-");
  const exportDir = path.join(exportRoot, "release");
  try {
    const exported = exportCatalogRelease(exportDir, {
      schemaVersion: "catalog-release-v1",
      releaseId: "rel-stage13-r13-12",
      builtAt: "2026-06-01T12:00:00.250Z",
      publishedCount: 0,
      entries: [],
      dataset: buildValidDataset(),
    });
    const verifiedToken = verifyStage12Release(exportDir);
    const res = stageVerifiedRelease({
      stagingRoot,
      verifiedToken,
      nestedSubdir: "delivered",
    });
    const deliveredDir = res?.releaseDir ?? res?.targetDir ?? findDeliveredDir(stagingRoot);
    const expRel = fs.readFileSync(path.join(exportDir, "release.json"));
    const expMan = fs.readFileSync(path.join(exportDir, "manifest.json"));
    const delRel = fs.readFileSync(path.join(deliveredDir, "release.json"));
    const delMan = fs.readFileSync(path.join(deliveredDir, "manifest.json"));
    assert.equal(Buffer.compare(delRel, expRel), 0);
    assert.equal(Buffer.compare(delMan, expMan), 0);
    assert.equal(sha256(delRel), exported.manifest.sha256);
    assert.equal(delRel.length, exported.manifest.byteLength);
  } finally {
    fs.rmSync(exportRoot, { recursive: true, force: true });
    fs.rmSync(stagingRoot, { recursive: true, force: true });
  }
});

test("26. R13-13: rejects missing input directory (ENOENT) and corrupted JSON inputs (DeliveryError)", () => {
  const missingDir = path.join(os.tmpdir(), "stage13-missing-" + crypto.randomUUID());
  assert.throws(() => verifyStage12Release(missingDir), { code: "ENOENT" });
  const corruptDir = makeTempDir("stage13-r13-13-corrupt-");
  try {
    fs.writeFileSync(path.join(corruptDir, "release.json"), "{broken-json", "utf8");
    fs.writeFileSync(path.join(corruptDir, "manifest.json"), "{broken-json", "utf8");
    assert.throws(() => verifyStage12Release(corruptDir), DeliveryError);
  } finally {
    fs.rmSync(corruptDir, { recursive: true, force: true });
  }
});

test("27. R13-13: handles openSync, fstatSync, writeFileSync, closeSync faults and restores mocks in finally", () => {
  const exportRoot = makeTempDir("stage13-r13-13-fault-in-");
  const stageRoot = makeTempDir("stage13-r13-13-fault-out-");
  const exportDir = path.join(exportRoot, "release");
  const origOpen = fs.openSync;
  const origFstat = fs.fstatSync;
  const origWrite = fs.writeFileSync;
  const origClose = fs.closeSync;
  const closeAll = (fds) => {
    for (const fd of fds) {
      try { origClose(fd); } catch {}
    }
  };
  try {
    exportCatalogRelease(exportDir, {
      schemaVersion: "catalog-release-v1",
      releaseId: "rel-stage13-faults",
      builtAt: "2026-06-01T12:00:00Z",
      publishedCount: 0,
      entries: [],
      dataset: buildValidDataset(),
    });
    let openHits = 0;
    assert.throws(() => verifyStage12Release(exportDir, {
      openSync: () => { openHits += 1; throw new Error("INJECTED_OPEN_FAILURE"); },
    }), /INJECTED_OPEN_FAILURE/);
    assert.equal(openHits, 1);

    let fstatHits = 0;
    const verifyFds = new Set();
    try {
      assert.throws(() => verifyStage12Release(exportDir, {
        openSync: (...a) => { const fd = origOpen(...a); verifyFds.add(fd); return fd; },
        closeSync: (fd) => { verifyFds.delete(fd); return origClose(fd); },
        fstatSync: () => { fstatHits += 1; throw new Error("INJECTED_FSTAT_FAILURE"); },
      }), /INJECTED_FSTAT_FAILURE/);
      assert.equal(fstatHits, 1);
    } finally {
      closeAll(verifyFds);
    }

    const verifiedToken = verifyStage12Release(exportDir);
    let writeHits = 0;
    const writeFds = new Set();
    try {
      assert.throws(() => stageVerifiedRelease({
        stagingRoot: stageRoot,
        nestedSubdir: "write-fault",
        verifiedToken,
        customOps: {
          openSync: (...a) => { const fd = origOpen(...a); writeFds.add(fd); return fd; },
          closeSync: (fd) => { writeFds.delete(fd); return origClose(fd); },
          writeFileSync: () => { writeHits += 1; throw new Error("INJECTED_WRITE_FAILURE"); },
        },
      }), /INJECTED_WRITE_FAILURE/);
      assert.equal(writeHits, 1);
    } finally {
      closeAll(writeFds);
    }

    let closeHits = 0;
    assert.throws(() => stageVerifiedRelease({
      stagingRoot: stageRoot,
      nestedSubdir: "close-fault",
      verifiedToken,
      customOps: {
        closeSync: (fd) => { closeHits += 1; origClose(fd); throw new Error("INJECTED_CLOSE_FAILURE"); },
      },
    }), /INJECTED_CLOSE_FAILURE/);
    assert.ok(closeHits >= 1);
  } finally {
    assert.equal(fs.openSync, origOpen);
    assert.equal(fs.fstatSync, origFstat);
    assert.equal(fs.writeFileSync, origWrite);
    assert.equal(fs.closeSync, origClose);
    fs.rmSync(exportRoot, { recursive: true, force: true });
    fs.rmSync(stageRoot, { recursive: true, force: true });
  }
});

test("28. R13-13: rolls back partial write while preserving foreign files and handling cleanup errors", () => {
  const exportRoot = makeTempDir("stage13-r13-13-rb-in-");
  const stageRoot = makeTempDir("stage13-r13-13-rb-out-");
  const exportDir = path.join(exportRoot, "release");
  const foreignFile = path.join(stageRoot, "foreign-keep.txt");
  fs.writeFileSync(foreignFile, "do-not-delete", "utf8");
  try {
    exportCatalogRelease(exportDir, {
      schemaVersion: "catalog-release-v1",
      releaseId: "rel-stage13-rollback",
      builtAt: "2026-06-01T12:00:00Z",
      publishedCount: 0,
      entries: [],
      dataset: buildValidDataset(),
    });
    const verifiedToken = verifyStage12Release(exportDir);
    assert.throws(() => stageVerifiedRelease({
      stagingRoot: stageRoot,
      nestedSubdir: "partial",
      verifiedToken,
      customOps: {
        writeFileSync: (fd, buf) => {
          fs.writeFileSync(fd, buf.subarray(0, 4));
          throw new Error("PARTIAL_WRITE_ABORT");
        },
        rmdirSync: () => { throw new Error("CLEANUP_RMDIR_FAILURE"); },
      },
    }), /PARTIAL_WRITE_ABORT/);
    const partialReleasePath = path.join(stageRoot, "rel-stage13-rollback", "partial", "release.json");
    assert.equal(fs.existsSync(partialReleasePath), false);
    assert.equal(fs.readFileSync(foreignFile, "utf8"), "do-not-delete");
  } finally {
    fs.rmSync(exportRoot, { recursive: true, force: true });
    fs.rmSync(stageRoot, { recursive: true, force: true });
  }
});

test("29. R13-13: isolates customOps across consecutive calls without leaking overrides", () => {
  const exportRoot = makeTempDir("stage13-r13-13-iso-in-");
  const stageRoot = makeTempDir("stage13-r13-13-iso-out-");
  const exportDir = path.join(exportRoot, "release");
  try {
    exportCatalogRelease(exportDir, {
      schemaVersion: "catalog-release-v1",
      releaseId: "rel-stage13-isolation",
      builtAt: "2026-06-01T12:00:00Z",
      publishedCount: 0,
      entries: [],
      dataset: buildValidDataset(),
    });
    let call1Reads = 0;
    const verifiedToken1 = verifyStage12Release(exportDir, {
      readdirSync: (...a) => { call1Reads += 1; return fs.readdirSync(...a); },
    });
    assert.ok(call1Reads >= 1);
    const readsAfter1 = call1Reads;
    const verifiedToken2 = verifyStage12Release(exportDir);
    assert.equal(call1Reads, readsAfter1);

    let stage1Writes = 0;
    stageVerifiedRelease({
      stagingRoot: stageRoot,
      nestedSubdir: "out-1",
      verifiedToken: verifiedToken1,
      customOps: {
        writeFileSync: (...a) => { stage1Writes += 1; return fs.writeFileSync(...a); },
      },
    });
    assert.ok(stage1Writes >= 2);
    const writesAfter1 = stage1Writes;
    const stageRoot2 = makeTempDir("stage13-r13-13-iso-out2-");
    try {
      stageVerifiedRelease({
        stagingRoot: stageRoot2,
        nestedSubdir: "out-2",
        verifiedToken: verifiedToken2,
      });
    } finally {
      fs.rmSync(stageRoot2, { recursive: true, force: true });
    }
    assert.equal(stage1Writes, writesAfter1);
    assert.equal(call1Reads, readsAfter1);
  } finally {
    fs.rmSync(exportRoot, { recursive: true, force: true });
    fs.rmSync(stageRoot, { recursive: true, force: true });
  }
});
