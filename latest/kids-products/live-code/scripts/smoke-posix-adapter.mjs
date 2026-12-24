import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { loadVerifiedPosixNativeAdapter } from "../src/lib/stage14-posix-loader.mjs";
const ops = loadVerifiedPosixNativeAdapter();
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "b06-posix-"));
const sym = dir + "-sym";
try {
  fs.symlinkSync(dir, sym);
  const st = fs.statSync(dir, { bigint: true });
  const id = st.dev + ":" + st.ino;
  assert.throws(() => ops.openVerifiedRunDir(sym, id));
  const dh = ops.openVerifiedRunDir(dir, id);
  const created = ops.createExclusiveFile(dh, "build-input.json");
  const payload = Buffer.from("{\"ok\":true}\n");
  assert.equal(ops.writeAll(created.handle, payload), payload.byteLength);
  ops.closeFile(created.handle);
  assert.throws(() => ops.createExclusiveFile(dh, "build-input.json"));
  ops.closeDir(dh);
  assert.deepEqual(fs.readFileSync(path.join(dir, "build-input.json")), payload);
  console.log("POSIX_NATIVE_SMOKE_OK");
} finally {
  if (fs.existsSync(sym)) fs.unlinkSync(sym);
  fs.rmSync(dir, { recursive: true, force: true });
}
