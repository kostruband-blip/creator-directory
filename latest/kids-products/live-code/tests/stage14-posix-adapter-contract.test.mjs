import assert from "node:assert/strict";
import test from "node:test";
import { bindVerifiedPosixNativeAdapter } from "../src/lib/stage14-posix-adapter-contract.mjs";
const validBinding = {
  platform: "posix",
  hasOpenat: true,
  hasONoFollow: true,
  hasODirectory: true,
  hasOCloexec: true,
  openVerifiedRunDir: () => ({ fd: 10, dev: 1n, ino: 2n }),
  createExclusiveFile: () => ({ handle: { fd: 11 }, fileId: "0x2" }),
  writeAll: (_h, buf) => buf.byteLength,
  closeFile: () => {},
  closeDir: () => {}
};
test("posix-adapter: rejects win32 fail-closed even when binding looks complete", () => {
  assert.throws(() => bindVerifiedPosixNativeAdapter(validBinding, "win32"), /POSIX_ADAPTER_UNSUPPORTED_ON_WIN32/);
});
test("posix-adapter: rejects missing O_NOFOLLOW or missing descriptor method", () => {
  assert.throws(() => bindVerifiedPosixNativeAdapter({ ...validBinding, hasONoFollow: false }, "linux"), /POSIX_ADAPTER_MISSING_CAPABILITY:hasONoFollow/);
  assert.throws(() => bindVerifiedPosixNativeAdapter({ ...validBinding, closeDir: null }, "linux"), /POSIX_ADAPTER_MISSING_METHOD:closeDir/);
});
test("posix-adapter: returns frozen ops object on linux when all capabilities are confirmed", () => {
  const ops = bindVerifiedPosixNativeAdapter(validBinding, "linux");
  assert.equal(Object.isFrozen(ops), true);
  assert.equal(ops.writeAll({ fd: 11 }, Buffer.from("abc")), 3);
});
