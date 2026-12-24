import fs from "node:fs";

const LOCALES = ["ru", "uk", "en"];

export const compareUtf8Bytes = (a, b) => Buffer.compare(Buffer.from(a, "utf8"), Buffer.from(b, "utf8"));
export const sortPathsUtf8 = (paths) => paths.slice().sort(compareUtf8Bytes);

export function derivePublishedLocales(publishedCount, cardLocales) {
  if (publishedCount === 0) return [];
  const present = new Set(cardLocales);
  return LOCALES.filter((l) => present.has(l));
}

export function validateExportedHtmlDocument(html, { expectedLang, expectedCanonical, knownTargets }) {
  const errors = [];
  const langs = [...html.matchAll(/<html\b[^>]*\blang\s*=\s*"([^"]*)"[^>]*>/gi)];
  if (langs.length !== 1 || langs[0][1] !== expectedLang) errors.push("lang mismatch");
  const robots = [...html.matchAll(/<meta\b[^>]*\bname\s*=\s*"robots"[^>]*>/gi)];
  if (robots.length !== 1 || !/\bcontent\s*=\s*"noindex, nofollow"/i.test(robots[0][0])) errors.push("robots mismatch");
  const links = [...html.matchAll(/<link\b[^>]*>/gi)].map((m) => m[0]);
  const canon = links.filter((t) => /\brel\s*=\s*(?:"[^"]*\bcanonical\b[^"]*"|'[^']*\bcanonical\b[^']*')/i.test(t));
  const canonHref = canon.length === 1 ? canon[0].match(/\bhref\s*=\s*(?:"([^"]*)"|'([^']*)')/i) : null;
  const canonVal = canonHref ? (canonHref[1] ?? canonHref[2]) : null;
  if (canon.length !== 1 || canonVal !== expectedCanonical) errors.push("canonical mismatch");
  const brokenInternalLinks = [];
  for (const m of html.matchAll(/<(?:a|area)\b[^>]*\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))/gi)) {
    const href = m[1] ?? m[2] ?? m[3] ?? "";
    if (href.startsWith("/\\")) {
      brokenInternalLinks.push(href);
    } else if (href.startsWith("/") && !href.startsWith("//") && !knownTargets.has(href.split("#")[0].split("?")[0])) {
      brokenInternalLinks.push(href);
    }
  }
  return { errors, brokenInternalLinks };
}

export function writeDeterministicReportExclusive(reportPath, expectedBytes) {
  if (!Buffer.isBuffer(expectedBytes)) throw new TypeError("expectedBytes must be a Buffer");
  const nf = fs.constants.O_NOFOLLOW; if (typeof nf !== "number" || nf === 0) throw new Error("O_NOFOLLOW guarantee is unavailable on this platform");
  try {
    const fd = fs.openSync(reportPath, fs.constants.O_WRONLY | fs.constants.O_CREAT | fs.constants.O_EXCL | nf, 0o600);
    try {
      if (fs.writeSync(fd, expectedBytes, 0, expectedBytes.length) !== expectedBytes.length) {
        throw new Error("Short write");
      }
    } finally {
      fs.closeSync(fd);
    }
    return { status: "created", byteLength: expectedBytes.length };
  } catch (err) {
    if (!err || err.code !== "EEXIST") throw err;
    const lst = fs.lstatSync(reportPath, { bigint: true });
    if (lst.isSymbolicLink() || !lst.isFile()) throw new Error("Not a regular file");
    const rfd = fs.openSync(reportPath, fs.constants.O_RDONLY | nf);
    let existing;
    try {
      const fst = fs.fstatSync(rfd, { bigint: true });
      if (!fst.isFile() || fst.dev !== lst.dev || fst.ino !== lst.ino) throw new Error("Identity changed");
      existing = fs.readFileSync(rfd);
      const after = fs.lstatSync(reportPath, { bigint: true });
      if (
        after.isSymbolicLink() || !after.isFile() ||
        after.dev !== fst.dev || after.ino !== fst.ino ||
        after.size !== fst.size || after.mtimeNs !== fst.mtimeNs || after.ctimeNs !== fst.ctimeNs
      ) {
        throw new Error("Identity changed during read");
      }
    } finally {
      fs.closeSync(rfd);
    }
    if (existing.length === expectedBytes.length && existing.equals(expectedBytes)) {
      return { status: "reused_identical", byteLength: existing.length };
    }
    throw new Error("Existing report bytes differ");
  }
}
