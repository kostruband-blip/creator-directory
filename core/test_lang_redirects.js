/* Ukrainian by default for visitors from Ukraine (owner's decision, 14.12.2026; language law art. 27):
     node core/test_lang_redirects.js
   Compiles every site's vercel.json redirects with Vercel's own @vercel/routing-utils and checks where a request
   lands: a visitor from Ukraine (x-vercel-ip-country: UA) without the cd_lang cookie gets a 307 to the Ukrainian
   page; with the cookie (a language picked by hand), from other countries, for files and for pages that already are
   Ukrainian / Russian nothing happens. Vercel evaluates `has` / `missing` only on deployments (not in `vercel dev`),
   so this is the closest offline check. Needs @vercel/routing-utils (SKIP otherwise). */
"use strict";
var fs = require("fs");
var path = require("path");
var utils;
try { utils = require("@vercel/routing-utils"); } catch (e) {
  console.log("SKIP: @vercel/routing-utils is not installed (npm i @vercel/routing-utils)"); process.exit(0);
}
var ROOT = path.join(__dirname, "..");

function load(site) {
  var cfg = JSON.parse(fs.readFileSync(path.join(ROOT, site, "vercel.json"), "utf8"));
  var r = utils.getTransformedRoutes({ redirects: cfg.redirects, rewrites: cfg.rewrites, trailingSlash: cfg.trailingSlash,
                                       cleanUrls: cfg.cleanUrls });
  if (r.error) throw new Error(site + ": " + JSON.stringify(r.error));
  return r.routes.filter(function (x) { return x.status && x.headers && x.headers.Location; });
}

function value(c, req) { return c.type === "header" ? req.headers[c.key] : c.type === "cookie" ? req.cookies[c.key] : undefined; }
function hit(c, req) {
  var v = value(c, req);
  return v !== undefined && (c.value === undefined || new RegExp("^(?:" + c.value + ")$").test(v));
}

// first redirect that applies -> "307 /uk/..." or "" (no redirect)
function route(routes, url, country, cookie) {
  var req = { headers: country ? { "x-vercel-ip-country": country } : {}, cookies: cookie ? { cd_lang: cookie } : {} };
  for (var i = 0; i < routes.length; i++) {
    var r = routes[i], m = new RegExp(r.src).exec(url);
    if (!m) continue;
    if ((r.has || []).some(function (c) { return !hit(c, req); })) continue;
    if ((r.missing || []).some(function (c) { return hit(c, req); })) continue;
    var loc = r.headers.Location.replace(/\$(\w+)/g, function (_, k) {
      return (m.groups && m.groups[k] !== undefined ? m.groups[k] : m[k]) || "";
    });
    return r.status + " " + loc;
  }
  return "";
}

var failed = 0;
function expect(site, routes, url, country, cookie, want) {
  var got = route(routes, url, country, cookie);
  if (got !== want) {
    failed++;
    console.log("FAIL " + site + " " + url + " [" + (country || "-") + (cookie ? ", cookie " + cookie : "") + "]: got '" + got +
                "', want '" + want + "'");
  }
}

var CASES = {
  "kids-directory": [   // TaleNook: /uk/ prefix, trailing slashes
    ["/", "UA", "", "307 /uk/"], ["/t/storynory/", "UA", "", "307 /uk/t/storynory/"],
    ["/best/lullabies/", "UA", "", "307 /uk/best/lullabies/"], ["/games/", "UA", "", "307 /uk/games/"],
    ["/classes/", "UA", "", "307 /uk/classes/"],
    ["/uk/", "UA", "", ""], ["/uk/t/storynory/", "UA", "", ""], ["/ru/t/storynory/", "UA", "", ""],
    ["/assets/data-en.js", "UA", "", ""], ["/sitemap.xml", "UA", "", ""], ["/robots.txt", "UA", "", ""],
    ["/", "US", "", ""], ["/", "", "", ""], ["/", "UA", "en", ""], ["/", "UA", "ru", ""], ["/t/storynory/", "PL", "", ""],
    ["/ua/", "UA", "", "308 /uk/"]],
  "wedding-directory": [  // WedWonders: same layout
    ["/", "UA", "", "307 /uk/"], ["/v/magfoto/", "UA", "", "307 /uk/v/magfoto/"], ["/ideas/magnets/", "UA", "", "307 /uk/ideas/magnets/"],
    ["/uk/v/magfoto/", "UA", "", ""], ["/", "DE", "", ""], ["/", "UA", "en", ""], ["/assets/app.js", "UA", "", ""]],
  ".": [                 // CreatorDirectory: the language is the last part of the address (/uk, /tools/<id>/uk/)
    ["/", "UA", "", "307 /uk"], ["/tools/opus-clip/", "UA", "", "307 /tools/opus-clip/uk/"],
    ["/tools/opus-clip", "UA", "", "307 /tools/opus-clip/uk/"], ["/best/", "UA", "", "307 /best/uk/"],
    ["/best/ai-video-editors/", "UA", "", "307 /best/ai-video-editors/uk/"], ["/stacks/", "UA", "", "307 /stacks/uk/"],
    ["/youtube-monetization-rules/", "UA", "", "307 /youtube-monetization-rules/uk/"],
    ["/uk", "UA", "", ""], ["/ru", "UA", "", ""], ["/tools/opus-clip/uk/", "UA", "", ""], ["/tools/opus-clip/ru/", "UA", "", ""],
    ["/best/uk/", "UA", "", ""], ["/tools.json", "UA", "", ""], ["/api/checkout", "UA", "", ""], ["/assets/app.js", "UA", "", ""],
    ["/", "UA", "en", ""], ["/tools/opus-clip/", "US", "", ""], ["/ua", "UA", "", "308 /uk"]],
  "landing": [           // KoShorts Hub: Russian at the root, Ukrainian in /uk/
    ["/", "UA", "", "307 /uk/"], ["/kids.html", "UA", "", "307 /uk/kids.html"], ["/tools.html", "UA", "", "307 /uk/tools.html"],
    ["/wedding.html", "UA", "", "307 /uk/wedding.html"], ["/index.html", "UA", "", "307 /uk/index.html"],
    ["/uk/", "UA", "", ""], ["/en/kids.html", "UA", "", ""], ["/robots.txt", "UA", "", ""], ["/", "DE", "", ""],
    ["/tools.html", "UA", "ru", ""]],
};

Object.keys(CASES).forEach(function (site) {
  var routes = load(site);
  CASES[site].forEach(function (c) { expect(site, routes, c[0], c[1], c[2], c[3]); });
  // every 307 points to a page that exists in the build
  CASES[site].forEach(function (c) {
    var got = route(routes, c[0], c[1], c[2]);
    if (got.indexOf("307 ") !== 0) return;
    var dest = got.slice(4), file = path.join(ROOT, site, dest);
    if (dest === "/uk" && site === ".") return;  // CreatorDirectory: /uk is rewritten to /index.html (vercel.json)
    if (!/\.html$/.test(dest)) file = path.join(file, "index.html");
    if (!fs.existsSync(file)) { failed++; console.log("FAIL " + site + ": " + dest + " does not exist"); }
  });
});

if (failed) { console.log(failed + " problem(s)"); process.exit(1); }
console.log("OK: visitors from Ukraine land on the Ukrainian pages; a picked language (cd_lang cookie), other countries and files are left alone");
