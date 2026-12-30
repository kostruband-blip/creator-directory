import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {
  buildAndWriteStaticSite,
  buildStaticSiteFromVerifiedRelease,
} from "../scripts/build-static-site.mjs";

test("buildAndWriteStaticSite writes deterministic bundle and refuses non-empty outDir", () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "stage14-build-"));
  const outDir = path.join(tmp, "site");
  try {
    const dataset = {
      items: [
        { id: "1", slug: "alpha-service", name: "Alpha", publishedVersionId: "v1", defaultLocale: "ru" },
        { id: "2", slug: "demo-item", name: "Demo", synthetic: true, publishedVersionId: "v2", defaultLocale: "ru" },
      ],
      cardVersions: [
        { id: "v1", itemId: "1", locale: "ru", summary: "Описание" },
        { id: "v1-en", itemId: "1", locale: "en", summary: "Summary" },
      ],
    };

    const res = buildAndWriteStaticSite({
      origin: "https://catalog.example",
      dataset,
      outDir,
    });

    // Контракт: на элемент одна опубликованная версия (publishedVersionId); en-версия не публикуется.
    assert.deepEqual(res.locales, ["ru"]);
    assert.equal(res.pageCount, 2);
    assert.ok(fs.existsSync(path.join(outDir, "ru", "items", "alpha-service", "index.html")));
    assert.equal(fs.existsSync(path.join(outDir, "en", "items", "alpha-service", "index.html")), false);
    assert.ok(fs.existsSync(path.join(outDir, "sitemap.xml")));
    assert.ok(fs.existsSync(path.join(outDir, "manifest.json")));

    assert.throws(
      () => buildAndWriteStaticSite({ origin: "https://catalog.example", dataset, outDir }),
      /Output directory must be empty/
    );
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test("buildStaticSiteFromVerifiedRelease rejects untrusted token fail-closed before creating outDir", () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "stage14-untrusted-"));
  const inputFilePath = path.join(tmp, "release-input.json");
  const outDir = path.join(tmp, "site");
  try {
    assert.throws(() =>
      buildStaticSiteFromVerifiedRelease({
        verifiedToken: {},
        inputFilePath,
        expectedRunDirId: "run-001",
        origin: "https://catalog.example",
        outDir,
      })
    );
    assert.equal(fs.existsSync(outDir), false);
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test("buildStaticSiteFromVerifiedRelease builds site from materialized release input", () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "stage14-verified-"));
  const inputFilePath = path.join(tmp, "release-input.json");
  const outDir = path.join(tmp, "site");
  const token = Symbol("verified");
  try {
    const dataset = {
      items: [
        { id: "10", slug: "pump-filter", name: "Pump Filter", publishedVersionId: "v1", defaultLocale: "uk" },
      ],
      cardVersions: [
        { id: "v1", itemId: "10", locale: "uk", summary: "Очищення фільтра" },
      ],
    };

    const res = buildStaticSiteFromVerifiedRelease({
      verifiedToken: token,
      inputFilePath,
      expectedRunDirId: "run-002",
      origin: "https://catalog.example",
      outDir,
      materializeFn: (t, target, runDirId) => {
        assert.equal(t, token);
        assert.equal(target, inputFilePath);
        assert.equal(runDirId, "run-002");
        fs.writeFileSync(target, JSON.stringify(dataset), "utf8");
        return { fileId: "file-002" };
      },
    });

    assert.deepEqual(res.locales, ["uk"]);
    assert.equal(res.pageCount, 2);
    assert.deepEqual(res.materialized, { fileId: "file-002" });
    assert.ok(fs.existsSync(path.join(outDir, "uk", "items", "pump-filter", "index.html")));
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test("parseCliArgs accepts either --input or --export-dir and rejects ambiguity", async () => {
  const { parseCliArgs } = await import("../scripts/build-static-site.mjs");
  assert.deepEqual(
    parseCliArgs(["--export-dir", "C:\\rel", "--origin", "https://catalog.example", "--out", "C:\\out"]),
    { input: null, exportDir: "C:\\rel", origin: "https://catalog.example", out: "C:\\out" }
  );
  assert.throws(
    () => parseCliArgs(["--input", "a.json", "--export-dir", "rel", "--origin", "https://catalog.example", "--out", "out"]),
    /Specify exactly one/
  );
  assert.throws(
    () => parseCliArgs(["--origin", "https://catalog.example", "--out", "out"]),
    /Specify exactly one/
  );
});
