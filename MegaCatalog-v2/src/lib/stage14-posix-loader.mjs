import { createRequire } from "node:module";
import path from "node:path";
import { bindVerifiedPosixNativeAdapter } from "./stage14-posix-adapter-contract.mjs";
export function loadVerifiedPosixNativeAdapter(options = {}) {
  const runtimePlatform = options.runtimePlatform ?? process.platform;
  if (runtimePlatform === "win32") {
    throw new Error("POSIX_ADAPTER_UNSUPPORTED_ON_WIN32");
  }
  const addonPath = options.addonPath ?? path.resolve(process.cwd(), "native", "build", "Release", "stage14_posix_adapter.node");
  const loader = options.requireFn ?? createRequire(import.meta.url);
  const raw = loader(addonPath);
  return bindVerifiedPosixNativeAdapter(raw, runtimePlatform);
}
