const REQUIRED_METHODS = ["openVerifiedRunDir", "createExclusiveFile", "writeAll", "closeFile", "closeDir"];
const REQUIRED_CAPS = ["hasOpenat", "hasONoFollow", "hasODirectory", "hasOCloexec"];
export function bindVerifiedPosixNativeAdapter(nativeBinding, runtimePlatform = process.platform) {
  if (runtimePlatform === "win32") {
    throw new Error("POSIX_ADAPTER_UNSUPPORTED_ON_WIN32");
  }
  if (!nativeBinding || typeof nativeBinding !== "object" || nativeBinding.platform !== "posix") {
    throw new Error("POSIX_ADAPTER_MISSING_OR_INVALID_PLATFORM");
  }
  for (const cap of REQUIRED_CAPS) {
    if (nativeBinding[cap] !== true) {
      throw new Error("POSIX_ADAPTER_MISSING_CAPABILITY:" + cap);
    }
  }
  for (const fn of REQUIRED_METHODS) {
    if (typeof nativeBinding[fn] !== "function") {
      throw new Error("POSIX_ADAPTER_MISSING_METHOD:" + fn);
    }
  }
  return Object.freeze({
    openVerifiedRunDir: (runDir, expectedRunDirId) => nativeBinding.openVerifiedRunDir(runDir, expectedRunDirId),
    createExclusiveFile: (dirHandle, fileName) => nativeBinding.createExclusiveFile(dirHandle, fileName),
    writeAll: (fileHandle, buf) => nativeBinding.writeAll(fileHandle, buf),
    closeFile: (fileHandle) => nativeBinding.closeFile(fileHandle),
    closeDir: (dirHandle) => nativeBinding.closeDir(dirHandle)
  });
}
