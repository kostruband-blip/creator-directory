export const FIXED_PATH_NAMES = [
  "sourceProjectRoot", "stagingRoot", "stagedReleaseDir", "buildWorkDir",
  "runDir", "buildInputPath", "buildProjectRoot", "nextBuildDir",
  "outDir", "logsRoot", "executionLogPath", "reportsRoot", "buildReportPath"
];

export const REQUIRED_ANCESTOR_PAIRS = new Set([
  "stagingRoot->stagedReleaseDir",
  "buildWorkDir->runDir",
  "runDir->buildInputPath",
  "buildWorkDir->buildInputPath",
  "buildWorkDir->buildProjectRoot",
  "buildWorkDir->nextBuildDir",
  "buildWorkDir->outDir",
  "buildProjectRoot->nextBuildDir",
  "buildProjectRoot->outDir",
  "logsRoot->executionLogPath",
  "reportsRoot->buildReportPath"
]);

const RESERVED = new Set([
  "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$", "CLOCK$",
  "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
  "COM\u00B9", "COM\u00B2", "COM\u00B3",
  "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
  "LPT\u00B9", "LPT\u00B2", "LPT\u00B3",
]);

export function validateWindowsSegments(segments) {
  if (!Array.isArray(segments) || segments.length === 0) return false;
  for (const s of segments) {
    if (typeof s !== "string" || s.length === 0 || s === "." || s === "..") return false;
    if (!/^[\x20-\x7E]+$/.test(s) || /[<>:"\/\\|?*]/.test(s)) return false;
    if (s.endsWith(" ") || s.endsWith(".")) return false;
    if (RESERVED.has(s.split(".")[0].trimEnd().toUpperCase())) return false;
  }
  return true;
}

function validateChainAgainstSegments(chain, segments) {
  if (!Array.isArray(chain)) return false;
  if (chain.length === 0) return true;
  if (!chain[0] || typeof chain[0].name !== "string") return false;
  const offset = chain[0].name.toLowerCase() === "root" && segments[0].toLowerCase() !== "root" ? 1 : 0;
  if (chain.length - offset > segments.length) return false;
  for (let i = offset; i < chain.length; i++) {
    if (!chain[i] || typeof chain[i].name !== "string") return false;
    if (chain[i].name.toLowerCase() !== segments[i - offset].toLowerCase()) return false;
  }
  return true;
}

export function compareFixedNodes(a, b) {
  if (!a || !b || a.volumeSerial !== b.volumeSerial || !a.volumeSerial) return "fail_closed";
  if (!validateWindowsSegments(a.segments) || !validateWindowsSegments(b.segments)) return "fail_closed";
  const exA = a.existingChain ?? [], exB = b.existingChain ?? [];
  if (!validateChainAgainstSegments(exA, a.segments) || !validateChainAgainstSegments(exB, b.segments)) {
    return "fail_closed";
  }
  const minEx = Math.min(exA.length, exB.length);
  let shared = 0;
  for (let i = 0; i < minEx; i++) {
    if (exA[i].name.toLowerCase() !== exB[i].name.toLowerCase()) break;
    if (!exA[i].fileId || exA[i].fileId !== exB[i].fileId) return "fail_closed";
    shared = i + 1;
  }
  if (shared < minEx && a.segments[shared]?.toLowerCase() === b.segments[shared]?.toLowerCase()) {
    return "fail_closed";
  }
  const minLen = Math.min(a.segments.length, b.segments.length);
  for (let i = 0; i < minLen; i++) {
    if (a.segments[i].toLowerCase() !== b.segments[i].toLowerCase()) return "disjoint";
  }
  if (a.segments.length === b.segments.length) return "equal";
  return a.segments.length < b.segments.length ? "ancestor" : "descendant";
}

export function evaluateFixedPathMatrix(nodeMap) {
  if (!nodeMap || typeof nodeMap !== "object") {
    throw new TypeError("nodeMap must be an object");
  }
  const pairs = [];
  let ancestorCount = 0, disjointCount = 0, failClosedCount = 0;
  for (let i = 0; i < FIXED_PATH_NAMES.length; i++) {
    for (let j = i + 1; j < FIXED_PATH_NAMES.length; j++) {
      const na = FIXED_PATH_NAMES[i], nb = FIXED_PATH_NAMES[j];
      const rel = compareFixedNodes(nodeMap[na], nodeMap[nb]);
      const expAnc = REQUIRED_ANCESTOR_PAIRS.has(na + "->" + nb);
      const expDesc = REQUIRED_ANCESTOR_PAIRS.has(nb + "->" + na);
      const ok = (expAnc && rel === "ancestor") || (expDesc && rel === "descendant") || (!expAnc && !expDesc && rel === "disjoint");
      if (rel === "ancestor" || rel === "descendant") ancestorCount++;
      else if (rel === "disjoint") disjointCount++;
      else failClosedCount++;
      pairs.push({ a: na, b: nb, relation: rel, ok });
    }
  }
  return { totalPairs: pairs.length, ancestorCount, disjointCount, failClosedCount, allOk: pairs.every((p) => p.ok), pairs };
}

export function validateWindowsPathSegment(segment) { if (typeof segment !== "string" || segment.length === 0) return ["WindowsSegment: must be a non-empty string"]; if (segment === "." || segment === "..") return ["WindowsSegment: dot segments are forbidden"]; if (/[\u0000-\u001F\u007F]/.test(segment) || /[<>:"\/\\|?*]/.test(segment)) return ["WindowsSegment: forbidden Windows path character"]; if (segment.endsWith(" ") || segment.endsWith(".")) return ["WindowsSegment: trailing space or dot is forbidden"]; const i = segment.search(/[.:]/); const base = (i === -1 ? segment : segment.slice(0, i)).replace(/ +$/, "").toUpperCase(); if (RESERVED.has(base)) return ["WindowsSegment: reserved Windows device name (" + base + ") is forbidden"]; if (!/^[\x20-\x7E]+$/.test(segment)) return ["WindowsSegment: non-ASCII characters are forbidden"]; return []; }
