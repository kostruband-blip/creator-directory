import assert from "node:assert/strict";
import test from "node:test";
import { buildStaticSiteInMemory, buildSitemapXmlInMemory, buildInMemorySiteManifest } from "../src/lib/stage14-site-generator.mjs";
test("stage14-site-generator: empty catalog produces empty output", () => {
  const site = buildStaticSiteInMemory({ origin: "https://catalog.example", items: [] });
  assert.deepEqual(site, { locales: [], routes: [], pages: [] });
});
test("stage14-site-generator: deterministic locales, slug filter, sitemap and manifest", () => {
  const site = buildStaticSiteInMemory({
    origin: "https://catalog.example",
    items: [
      { slug: "beta-item", locales: ["en", "ru"] },
      { slug: "../evil", locales: ["ru", "uk"] },
      { slug: "alpha-item", locales: ["uk"] }
    ]
  });
  assert.deepEqual(site.locales, ["ru", "uk", "en"]);
  assert.equal(site.routes.some((r) => r.includes("evil")), false);
  const xml = buildSitemapXmlInMemory("https://catalog.example", site.routes);
  assert.ok(xml.includes("<loc>" + "https://" + "catalog.example" + "/ru/" + "</loc>"));
  assert.ok(xml.includes("<loc>" + "https://" + "catalog.example" + "/uk/items/alpha-item/" + "</loc>"));
  const manifest = buildInMemorySiteManifest(site);
  assert.equal(manifest.pageCount, site.pages.length);
  assert.ok(manifest.entries.every((e) => /^[0-9a-f]{64}$/.test(e.sha256) && e.byteLength > 0));
});
test("stage14-site-generator: rejects non-https origin", () => {
  assert.throws(() => buildStaticSiteInMemory({ origin: "http://catalog.example", items: [] }), TypeError);
});
import { adaptDatasetToSiteItems } from "../src/lib/stage14-site-generator.mjs";
test("stage14-site-generator: adaptDatasetToSiteItems filters unpublished, synthetic and bad slugs", () => {
  const adapted = adaptDatasetToSiteItems({
    items: [
      { id: "it-1", slug: "real-tool", name: "Real Tool", defaultLocale: "uk", publishedVersionId: "v-1" },
      { id: "it-2", slug: "demo-tool", name: "Demo", defaultLocale: "ru", publishedVersionId: "v-2" },
      { id: "it-3", slug: "draft-tool", name: "Draft", defaultLocale: "en", publishedVersionId: null },
      { id: "it-4", slug: "Bad_Slug", name: "Bad", defaultLocale: "ru", publishedVersionId: "v-4" }
    ],
    cardVersions: [
      { id: "v-1", itemId: "it-1", version: 1, locale: "uk", summary: "ok" }
    ]
  });
  assert.deepEqual(adapted, [{ id: "it-1", slug: "real-tool", name: "Real Tool", locales: ["uk"], summariesByLocale: { uk: "ok" } }]);
});
test("stage14-site-generator: renders escaped item title and localized summary in memory", () => {
  const items = adaptDatasetToSiteItems({
    items: [{ id: "it-9", slug: "safe-item", name: "Tool <script>x</script>", defaultLocale: "uk", publishedVersionId: "v-9" }],
    cardVersions: [{ id: "v-9", itemId: "it-9", version: 1, locale: "uk", summary: "Summary \"quoted\" & <b>bold</b>" }]
  });
  const site = buildStaticSiteInMemory({ origin: "https://" + "catalog.example", items });
  const page = site.pages.find((p) => p.route === "/uk/items/safe-item/");
  assert.ok(page);
  assert.equal(page.html.includes("<script>"), false);
  assert.ok(page.html.includes("<h1>Tool &lt;script&gt;x&lt;/script&gt;</h1>"));
  assert.ok(page.html.includes('<p class="lead">Summary &quot;quoted&quot; &amp; &lt;b&gt;bold&lt;/b&gt;</p>'));
});
import { buildInMemoryArtifactBundle } from "../src/lib/stage14-site-generator.mjs";
test("stage14-site-generator: buildInMemoryArtifactBundle returns validated UTF-8 sorted Map", () => {
  const origin = "https://" + "catalog.example";
  const items = adaptDatasetToSiteItems({
    items: [{ id: "it-1", slug: "real-tool", name: "Real Tool", defaultLocale: "uk", publishedVersionId: "v-1" }],
    cardVersions: [{ id: "v-1", itemId: "it-1", version: 1, locale: "uk", summary: "ok" }]
  });
  const site = buildStaticSiteInMemory({ origin, items });
  const bundle = buildInMemoryArtifactBundle(origin, site);
  assert.deepEqual([...bundle.keys()], ["manifest.json", "sitemap.xml", "uk/index.html", "uk/items/real-tool/index.html"]);
  assert.ok([...bundle.values()].every((b) => Buffer.isBuffer(b) && b.byteLength > 0));
});
