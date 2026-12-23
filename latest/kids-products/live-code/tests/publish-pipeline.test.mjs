import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { runEndToEndPublish } from "../scripts/publish-pipeline.mjs";

test("runEndToEndPublish passes BuildReleaseInput and (targetDir, snapshot) in contract order", () => {
  const order = [];
  const res = runEndToEndPublish({
    candidates: [
      {
        pipelineInput: { source: "catalog" },
        claims: [{ id: "c1" }],
        evidenceList: [{ id: "e1" }],
        sources: [{ id: "s1" }],
      },
    ],
    releaseId: "rel-2026-12-19",
    builtAt: "2026-12-19T11:40:00.000Z",
    exportDir: "C:\\tmp\\export",
    origin: "https://catalog.example",
    outDir: "C:\\tmp\\site",
    deps: {
      pipelineFn: (input) => {
        order.push("pipeline");
        assert.deepEqual(input, { source: "catalog" });
        return { ok: true };
      },
      buildReleaseFn: ({ releaseId, builtAt, entries }) => {
        order.push("buildRelease");
        assert.equal(releaseId, "rel-2026-12-19");
        assert.equal(builtAt, "2026-12-19T11:40:00.000Z");
        assert.equal(entries.length, 1);
        assert.deepEqual(entries[0].claims, [{ id: "c1" }]);
        return { schemaVersion: "catalog-release-v1", releaseId, builtAt };
      },
      exportReleaseFn: (targetDir, snapshot) => {
        order.push("exportRelease");
        assert.equal(targetDir, "C:\\tmp\\export");
        assert.equal(snapshot.releaseId, "rel-2026-12-19");
        return { targetDir: targetDir + "\\rel-2026-12-19" };
      },
      buildSiteFn: ({ exportDir, origin, outDir }) => {
        order.push("buildSite");
        assert.equal(exportDir, "C:\\tmp\\export\\rel-2026-12-19");
        assert.equal(origin, "https://catalog.example");
        assert.equal(outDir, "C:\\tmp\\site");
        return { pageCount: 6, fileCount: 8 };
      },
    },
  });

  assert.deepEqual(order, ["pipeline", "buildRelease", "exportRelease", "buildSite"]);
  assert.equal(res.releaseId, "rel-2026-12-19");
  assert.equal(res.builtAt, "2026-12-19T11:40:00.000Z");
  assert.equal(res.exportDir, "C:\\tmp\\export\\rel-2026-12-19");
  assert.deepEqual(res.site, { pageCount: 6, fileCount: 8 });
});

test("runEndToEndPublish works with real exportCatalogRelease and verifyExportedRelease", () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "stage14-real-export-"));
  const exportDir = path.join(tmp, "exported");
  const outDir = path.join(tmp, "site");
  try {
    const res = runEndToEndPublish({
      candidates: [{ pipelineInput: {} }],
      releaseId: "rel-real-001",
      builtAt: "2026-12-19T11:40:00.000Z",
      exportDir,
      origin: "https://catalog.example",
      outDir,
      deps: {
        pipelineFn: () => ({ ok: true }),
        buildReleaseFn: ({ releaseId, builtAt }) => ({
          schemaVersion: "catalog-release-v1",
          releaseId,
          builtAt,
          publishedCount: 0,
          dataset: {
            sources: [],
            evidence: [],
            items: [],
            claims: [],
            cardVersions: [],
            reviews: [],
          },
        }),
      },
    });

    assert.equal(res.site.pageCount, 0);
    assert.ok(fs.existsSync(path.join(exportDir, "release.json")));
    assert.ok(fs.existsSync(path.join(exportDir, "manifest.json")));
    assert.ok(fs.existsSync(path.join(outDir, "sitemap.xml")));
    assert.ok(fs.existsSync(path.join(outDir, "manifest.json")));
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test("runEndToEndPublish stops before site build if export fails", () => {
  let siteCalled = false;
  assert.throws(
    () =>
      runEndToEndPublish({
        candidates: [{ pipelineInput: {} }],
        releaseId: "rel-fail",
        builtAt: "2026-12-19T11:40:00.000Z",
        exportDir: "C:\\tmp\\export",
        origin: "https://catalog.example",
        outDir: "C:\\tmp\\site",
        deps: {
          pipelineFn: () => ({}),
          buildReleaseFn: () => ({}),
          exportReleaseFn: () => {
            throw new Error("export failed");
          },
          buildSiteFn: () => {
            siteCalled = true;
            return {};
          },
        },
      }),
    /export failed/
  );
  assert.equal(siteCalled, false);
});

test("parsePublishCliArgs parses all required flags and rejects missing ones", async () => {
  const { parsePublishCliArgs } = await import("../scripts/publish-pipeline.mjs");
  assert.deepEqual(
    parsePublishCliArgs([
      "--candidates", "c.json",
      "--release-id", "rel-1",
      "--built-at", "2026-12-19T11:45:00.000Z",
      "--export-dir", "exp",
      "--origin", "https://catalog.example",
      "--out", "site",
    ]),
    {
      candidatesPath: "c.json",
      releaseId: "rel-1",
      builtAt: "2026-12-19T11:45:00.000Z",
      exportDir: "exp",
      origin: "https://catalog.example",
      outDir: "site",
    }
  );
  assert.throws(
    () => parsePublishCliArgs(["--candidates", "c.json"]),
    /Missing required flag/
  );
});
