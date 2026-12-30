import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {
  normalizeReleaseToDataset,
  buildStaticSiteFromExportDir,
} from "../src/lib/release-to-site.mjs";

test("normalizeReleaseToDataset supports direct and nested dataset snapshots", () => {
  const nested = normalizeReleaseToDataset({
    dataset: {
      items: [{ id: "1", slug: "pump-check" }],
      versions: [{ id: "v1", itemId: "1", locale: "ru", summary: "Проверка" }],
    },
  });
  assert.equal(nested.items.length, 1);
  assert.equal(nested.cardVersions.length, 1);
  assert.throws(() => normalizeReleaseToDataset({}), TypeError);
});

test("buildStaticSiteFromExportDir verifies export directory before building site", () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "stage14-e2e-"));
  const exportDir = path.join(tmp, "export");
  const outDir = path.join(tmp, "site");
  fs.mkdirSync(exportDir, { recursive: true });
  try {
    fs.writeFileSync(
      path.join(exportDir, "release.json"),
      JSON.stringify({
        dataset: {
          items: [
            { id: "1", slug: "drain-pump", name: "Drain Pump", publishedVersionId: "v1", defaultLocale: "ru" },
          ],
          cardVersions: [
            { id: "v1", itemId: "1", locale: "ru", summary: "Сливной насос" },
            { id: "v1-en", itemId: "1", locale: "en", summary: "Drain pump" },
          ],
        },
      }),
      "utf8"
    );

    assert.throws(
      () =>
        buildStaticSiteFromExportDir({
          exportDir,
          origin: "https://catalog.example",
          outDir,
          verifyFn: () => ({ ok: false, errors: ["manifest mismatch"] }),
        }),
      /manifest mismatch/
    );
    assert.equal(fs.existsSync(outDir), false);

    const built = buildStaticSiteFromExportDir({
      exportDir,
      origin: "https://catalog.example",
      outDir,
      verifyFn: () => ({ ok: true, errors: [] }),
    });
    // Контракт: на элемент одна опубликованная версия (publishedVersionId).
    assert.deepEqual(built.locales, ["ru"]);
    assert.equal(built.pageCount, 2);
    assert.ok(fs.existsSync(path.join(outDir, "ru", "items", "drain-pump", "index.html")));
    assert.ok(fs.existsSync(path.join(outDir, "sitemap.xml")));
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});
