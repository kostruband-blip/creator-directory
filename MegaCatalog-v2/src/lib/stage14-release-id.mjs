import { validateWindowsPathSegment } from "./stage14-path-matrix.mjs";
// Уровень 1: постоянное пересечение грамматик Stage 2 и Stage 13 для Stage 14.
const STAGE2_ID_RE = /^[a-zA-Z0-9][a-zA-Z0-9._-]{1,79}$/;
const STAGE13_RELEASE_ID_RE = /^[A-Za-z0-9._-]+$/;
const C0_OR_DEL_RE = /[\u0000-\u001F\u007F]/;

export function validateStage14ReleaseId(value) {
  if (typeof value !== "string") {
    return ["ReleaseId: must be a string"];
  }
  const errors = [];
  if (value.length < 2) {
    errors.push("ReleaseId: length must be at least 2");
  }
  if (value.length > 80) {
    errors.push("ReleaseId: length must be at most 80");
  }
  if (value.includes("\n") || value.includes("\r")) {
    errors.push("ReleaseId: LF and CR are forbidden");
  }
  if (C0_OR_DEL_RE.test(value)) {
    errors.push("ReleaseId: C0 (U+0000-U+001F) and DEL (U+007F) are forbidden");
  }
  if (!STAGE2_ID_RE.test(value) || !STAGE13_RELEASE_ID_RE.test(value)) {
    errors.push("ReleaseId: must match intersection of Stage 2 and Stage 13 grammars");
  }
  return errors;
}

export function isValidStage14ReleaseId(value) {
  return validateStage14ReleaseId(value).length === 0;
}

export { validateWindowsPathSegment };
