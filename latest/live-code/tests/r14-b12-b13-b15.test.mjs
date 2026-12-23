import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { sortPathsUtf8, derivePublishedLocales, validateExportedHtmlDocument, writeDeterministicReportExclusive } from "../src/lib/stage14-report-and-html.mjs";
test("R14-B12: UTF-8 byte order and locales", () => {
  assert.deepEqual(sortPathsUtf8(["b.html", "A.html", "a.html"]), ["A.html", "a.html", "b.html"]);
  assert.deepEqual(derivePublishedLocales(0, ["ru", "en"]), []);
  assert.deepEqual(derivePublishedLocales(2, ["en", "ru", "en"]), ["ru", "en"]);
});
test("R14-B13: HTML robots, canonical, lang and brokenInternalLinks", () => {
  const ok = "<!DOCTYPE html><html lang=\"ru\"><head><meta name=\"robots\" content=\"noindex, nofollow\"><link rel=\"canonical\" href=\"http://127.0.0.1\"></head><body><a href=\"/ru/catalog\">Catalog</a></body></html>";
  assert.deepEqual(validateExportedHtmlDocument(ok, { expectedLang: "ru", expectedCanonical: "http://127.0.0.1", knownTargets: new Set(["/ru/catalog"]) }), { errors: [], brokenInternalLinks: [] });
  assert.deepEqual(validateExportedHtmlDocument(ok.replace("/ru/catalog", "/missing"), { expectedLang: "ru", expectedCanonical: "http://127.0.0.1", knownTargets: new Set(["/ru/catalog"]) }).brokenInternalLinks, ["/missing"]);
});
test("R14-B15: exclusive write on POSIX or fail-closed without O_NOFOLLOW", () => { const dir = fs.mkdtempSync(path.join(os.tmpdir(), "r14-b15-")); const target = path.join(dir, "report.json"); const bytes = Buffer.from("{\"ok\":true}\n", "utf8"); try { if (typeof fs.constants.O_NOFOLLOW === "number" && fs.constants.O_NOFOLLOW !== 0) { assert.equal(writeDeterministicReportExclusive(target, bytes).status, "created"); assert.equal(writeDeterministicReportExclusive(target, bytes).status, "reused_identical"); } else { assert.throws(() => writeDeterministicReportExclusive(target, bytes), /O_NOFOLLOW guarantee is unavailable on this platform/); assert.deepEqual(fs.readdirSync(dir), []); } } finally { fs.rmSync(dir, { recursive: true, force: true }); } });
