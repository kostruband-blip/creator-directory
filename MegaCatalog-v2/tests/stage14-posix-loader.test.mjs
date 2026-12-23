import assert from "node:assert/strict";
import test from "node:test";
import { loadVerifiedPosixNativeAdapter } from "../src/lib/stage14-posix-loader.mjs";
test("posix-loader: fails closed on win32 without calling requireFn", () => {
  let called = false;
  assert.throws(() => loadVerifiedPosixNativeAdapter({ runtimePlatform: "win32", requireFn: () => { called = true; } }), /POSIX_ADAPTER_UNSUPPORTED_ON_WIN32/);
  assert.equal(called, false);
});
test("posix-loader: binds validated addon on linux and rejects incomplete addon", () => {
  const good = {
    platform: "posix", hasOpenat: true, hasONoFollow: true, hasODirectory: true, hasOCloexec: true,
    openVerifiedRunDir: () => ({ fd: 3 }), createExclusiveFile: () => ({ handle: { fd: 4 }, fileId: "0x4" }),
    writeAll: (_h, b) => b.byteLength, closeFile: () => {}, closeDir: () => {}
  };
  const ops = loadVerifiedPosixNativeAdapter({ runtimePlatform: "linux", addonPath: "/tmp/a.node", requireFn: () => good });
  assert.equal(Object.isFrozen(ops), true);
  assert.throws(() => loadVerifiedPosixNativeAdapter({ runtimePlatform: "linux", addonPath: "/tmp/a.node", requireFn: () => ({ ...good, hasOCloexec: false }) }), /POSIX_ADAPTER_MISSING_CAPABILITY:hasOCloexec/);
});
