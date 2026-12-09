// Checks that each catalog's assets/app.js renders the affiliate link from data-*.js fields go/rel
// (written by core/monetize.py) and the plain link otherwise. Run: node core/test_app_js.js
const fs = require("fs"), vm = require("vm"), path = require("path");
const REPO = path.dirname(__dirname);
let failed = 0;
function extract(src, name) {
  const i = src.indexOf("function " + name + "(");
  if (i < 0) return "";
  let j = src.indexOf("{", i), depth = 0;
  for (let k = j; k < src.length; k++) {
    if (src[k] === "{") depth++;
    else if (src[k] === "}" && --depth === 0) return src.slice(i, k + 1);
  }
}
for (const [dir, v] of [["kids-directory", "TN"], ["wedding-directory", "WD"], ["contentfactory-hub", "CF"]]) {
  const ctx = { window: {} }; vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(REPO, dir, "assets/data-en.js"), "utf8"), ctx);
  const app = fs.readFileSync(path.join(REPO, dir, "assets/app.js"), "utf8");
  const D = ctx.window[v];
  const fns = ["esc", "svg", "langList", "flags", "badges", "place", "fmtPrice", "fmtNum", "card"].map(n => extract(app, n)).join("\n");
  const list = D.tales || D.vendors || D.tools;
  const item = Object.assign({}, list[list.length - 1], { go: "https://aff.example/x", rel: "sponsored nofollow noopener" });
  const plain = list[list.length - 1];
  const code = "var " + v + " = D; var T = D.t; var catById = {}; (D.cats||[]).forEach(function(c){catById[c.id]=c;});\n" + fns +
    "\nout = [card(item), card(plain)];";
  const c2 = { D, item, plain, out: null }; vm.createContext(c2);
  try { vm.runInContext(code, c2); } catch (e) { console.log(dir, "ERROR", e.message); failed++; continue; }
  const ok1 = c2.out[0].includes('href="https://aff.example/x" target="_blank" rel="sponsored nofollow noopener"');
  const ok2 = c2.out[1].includes('href="' + plain.url.replace(/&/g, "&amp;") + '" target="_blank" rel="noopener');
  console.log(dir, ok1 && ok2 ? "OK" : "FAIL (affiliate=" + ok1 + ", plain=" + ok2 + ")");
  if (!(ok1 && ok2)) failed++;
}
process.exit(failed ? 1 : 0);
