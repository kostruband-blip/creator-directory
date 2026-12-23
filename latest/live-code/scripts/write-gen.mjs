import fs from "node:fs";
import { STYLE, CATS, PRICES, SCRIPT } from "./ui-template.mjs";

const raw = JSON.parse(fs.readFileSync("C:\\ClipFactory\\VERSEL\\creator-directory\\live\\tools.json", "utf8"));
const META = {};
for (const t of Array.isArray(raw) ? raw : raw.tools) {
  const slug = String(t.id).trim().toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-|-$/g, "");
  META[slug] = { cat: t.category || "shorts", pr: t.pricing_type || "freemium", url: t.url || t.tg || "" };
}
const rel = JSON.parse(fs.readFileSync("C:\\MegaCatalog-v2\\exported-release-full\\release.json", "utf8"));
const CLAIMS = {};
for (const c of rel?.dataset?.claims || []) (CLAIMS[c.itemId] ||= {})[c.category] ||= c.statement;

const lines = [
  'import crypto from "node:crypto";',
  'import { validateWindowsSegments } from "./stage14-path-matrix.mjs";',
  'import { derivePublishedLocales, sortPathsUtf8, validateExportedHtmlDocument } from "./stage14-report-and-html.mjs";',
  "const STYLE = " + JSON.stringify(STYLE) + ";",
  "const CATS = " + JSON.stringify(CATS) + ";",
  "const PRICES = " + JSON.stringify(PRICES) + ";",
  "const SCRIPT = " + JSON.stringify(SCRIPT) + ";",
  "const META = " + JSON.stringify(META) + ";",
  "const CLAIMS = " + JSON.stringify(CLAIMS) + ";",
  'const esc = (v) => String(v).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");',
  'export function buildSitemapXmlInMemory(o, rs) { return \'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://sitemaps.org">\' + sortPathsUtf8(rs).map((r) => "<url><loc>" + esc(o + r) + "</loc></url>").join("") + "</urlset>"; }',
  'export function buildInMemorySiteManifest(site) { const entries = sortPathsUtf8(site.pages.map((p) => p.route)).map((route) => { const page = site.pages.find((p) => p.route === route); const buf = Buffer.from(page.html, "utf8"); return { route, lang: page.lang, byteLength: buf.byteLength, sha256: crypto.createHash("sha256").update(buf).digest("hex") }; }); return { locales: site.locales.slice(), pageCount: entries.length, entries }; }',
  'export function buildStaticSiteInMemory({ origin, items }) {',
  '  const activeLocales = derivePublishedLocales(items.length, items.flatMap((it) => it.locales || []));',
  '  const routeList = sortPathsUtf8(activeLocales.flatMap((loc) => ["/" + loc + "/", ...items.filter((it) => it.locales?.includes(loc)).map((it) => "/" + loc + "/items/" + it.slug + "/")]));',
  '  const knownTargets = new Set(routeList);',
  '  const pages = routeList.map((route) => {',
  '    const loc = route.split("/")[1], canonical = origin + route, parts = route.split("/").filter(Boolean);',
  '    const item = parts.length === 3 ? items.find((it) => it.slug === parts[2]) : null;',
  '    const nav = \'<nav><a href="/\' + esc(loc) + \'/">← Каталог</a></nav>\';',
  '    const title = item ? item.name : "MegaCatalog — каталог AI-инструментов";',
  '    let main = "", script = "";',
  '    if (item) {',
  '      const m = META[item.slug] || { cat: "shorts", pr: "freemium", url: "" }, cm = CLAIMS[item.id] || {};',
  '      const box = (h, t) => t ? \'<div class="dbox"><h2>\' + h + "</h2><p>" + esc(t) + "</p></div>" : "";',
  '      main = \'<div class="top"><span class="b">\' + esc(CATS[m.cat] || m.cat) + \'</span><span class="b p-\' + esc(m.pr) + \'">\' + esc(PRICES[m.pr] || m.pr) + "</span></div><h1>" + esc(title) + \'</h1><p class="lead">\' + esc(item.summariesByLocale?.[loc] || "") + \'</p><div class="dgrid">\' + box("Тарифы", cm.pricing) + box("Ограничения", cm.limit) + box("Альтернативы", cm.alternative) + "</div>" + (m.url ? \'<a class="btn" href="\' + esc(m.url) + \'" target="_blank" rel="noopener">Открыть сайт ↗</a>\' : "");',
  '    } else {',
  '      const rs = routeList.filter((r) => r.startsWith("/" + loc + "/items/")), cnt = { all: rs.length };',
  '      rs.forEach((r) => { const c = (META[r.split("/")[3]] || {}).cat || "shorts"; cnt[c] = (cnt[c] || 0) + 1; });',
  '      const cb = Object.keys(CATS).filter((k) => k === "all" || cnt[k]).map((k) => \'<button type="button" class="chip\' + (k === "all" ? " active" : "") + \'" data-c="\' + k + \'">\' + esc(CATS[k]) + " (" + cnt[k] + ")</button>").join("");',
  '      const pb = \'<button type="button" class="chip active" data-p="all">Любая цена</button><button type="button" class="chip" data-p="free">Бесплатно / Freemium</button><button type="button" class="chip" data-p="paid">Платные</button>\';',
  '      const cards = rs.map((r) => { const s = r.split("/")[3], it = items.find((x) => x.slug === s), m = META[s] || { cat: "shorts", pr: "freemium" }; return \'<a class="card" data-cat="\' + esc(m.cat) + \'" data-price="\' + esc(m.pr) + \'" href="\' + esc(r) + \'"><div class="top"><span class="b">\' + esc(CATS[m.cat] || m.cat) + \'</span><span class="b p-\' + esc(m.pr) + \'">\' + esc(PRICES[m.pr] || m.pr) + \'</span></div><div class="ct">\' + esc(it?.name || s) + \'</div><div class="cd">\' + esc(it?.summariesByLocale?.[loc] || "") + \'</div><div class="cf">Подробнее →</div></a>\'; }).join("");',
  '      main = "<h1>" + esc(title) + \'</h1><p class="lead">Подборка AI-сервисов с категориями, поиском и фильтром по тарифам.</p><div class="bar"><input id="q" class="q" placeholder="Поиск по названию или описанию..."><div class="chips">\' + pb + \'</div><div class="chips">\' + cb + \'</div></div><div id="cnt" class="cnt"></div><div class="grid">\' + cards + "</div>";',
  '      script = "<script>" + SCRIPT + "</script>";',
  '    }',
  '    const html = \'<!doctype html><html lang="\' + esc(loc) + \'"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>\' + esc(title) + \'</title><meta name="robots" content="noindex, nofollow"><link rel="canonical" href="\' + esc(canonical) + \'"><style>\' + STYLE + "</style></head><body>" + nav + "<main>" + main + "</main>" + script + "</body></html>";',
  '    const check = validateExportedHtmlDocument(html, { expectedLang: loc, expectedCanonical: canonical, knownTargets });',
  '    if (check.errors.length || check.brokenInternalLinks.length) throw new Error("Invalid page: " + route);',
  '    return { route, lang: loc, canonical, html };',
  '  });',
  '  return { locales: activeLocales, routes: routeList, pages };',
  '}',
  'export function adaptDatasetToSiteItems(dataset) {',
  '  const vs = dataset.cardVersions || dataset.versions || [];',
  '  return (dataset.items || []).filter((it) => it && !it.synthetic && it.publishedVersionId).map((it) => {',
  '    const v = vs.find((x) => x.itemId === it.id && x.id === it.publishedVersionId);',
  '    const loc = v?.locale || it.defaultLocale || "ru";',
  '    return { id: it.id, slug: it.slug, name: it.name, locales: [loc], summariesByLocale: { [loc]: (CLAIMS[it.id] || {}).capability || v?.summary || "" } };',
  '  });',
  '}',
  'export function buildInMemoryArtifactBundle(origin, site) {',
  '  const b = new Map();',
  '  for (const p of site.pages) b.set(p.route.replace(/^\\//, "") + "index.html", Buffer.from(p.html, "utf8"));',
  '  b.set("manifest.json", Buffer.from(JSON.stringify(buildInMemorySiteManifest(site), null, 2), "utf8"));',
  '  b.set("sitemap.xml", Buffer.from(buildSitemapXmlInMemory(origin, site.routes), "utf8"));',
  '  return b;',
  '}',
];
fs.writeFileSync("C:\\MegaCatalog-v2\\src\\lib\\stage14-site-generator.mjs", lines.join("\n"), "utf8");
console.log("GEN_OK");
