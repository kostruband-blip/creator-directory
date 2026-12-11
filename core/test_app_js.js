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
for (const [dir, v] of [["kids-directory", "TN"], ["wedding-directory", "WD"]]) {
  const ctx = { window: {} }; vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(REPO, dir, "assets/data-en.js"), "utf8"), ctx);
  const app = fs.readFileSync(path.join(REPO, dir, "assets/app.js"), "utf8");
  const D = ctx.window[v];
  const fns = ["esc", "svg", "langList", "flags", "badges", "place", "fmtPrice", "fmtNum", "card"].map(n => extract(app, n)).join("\n");
  const list = D.tales || D.vendors || D.tools;
  const item = Object.assign({}, list[list.length - 1], { go: "https://aff.example/x", rel: "sponsored nofollow noopener" });
  const plain = list[list.length - 1];
  // an entry without a link: core/monetize.py writes go = the request bot, rel = noopener, req = the button text
  const req = Object.assign({}, plain, { url: "", go: "https://t.me/remtex_shorts_ai_bot?start=req-x", rel: "noopener", req: "Request on Telegram" });
  const code = "var " + v + " = D; var T = D.t; var catById = {}; (D.cats||[]).forEach(function(c){catById[c.id]=c;});\n" + fns +
    "\nout = [card(item), card(plain), card(req)];";
  const c2 = { D, item, plain, req, out: null }; vm.createContext(c2);
  try { vm.runInContext(code, c2); } catch (e) { console.log(dir, "ERROR", e.message); failed++; continue; }
  const ok1 = c2.out[0].includes('href="https://aff.example/x" target="_blank" rel="sponsored nofollow noopener"');
  const ok2 = c2.out[1].includes('href="' + plain.url.replace(/&/g, "&amp;") + '" target="_blank" rel="noopener');
  const ok3 = c2.out[2].includes('href="https://t.me/remtex_shorts_ai_bot?start=req-x" target="_blank" rel="noopener">Request on Telegram</a>') &&
    !c2.out[2].includes(">" + D.t.visit + "</a>");
  console.log(dir, ok1 && ok2 && ok3 ? "OK" : "FAIL (affiliate=" + ok1 + ", plain=" + ok2 + ", request=" + ok3 + ")");
  if (!(ok1 && ok2 && ok3)) failed++;
}

// CreatorDirectory (repository root): the home grid comes from /tools.json; affiliate links and paid plans arrive in
// window.CD_MONEY (written into index.html by build_site.py only while monetization is on).
{
  const app = fs.readFileSync(path.join(REPO, "assets/app.js"), "utf8");
  const v = app.indexOf("var I18N = {"), open = app.indexOf("{", v);
  let depth = 0, end = open;
  for (; end < app.length; end++) {
    if (app[end] === "{") depth++;
    else if (app[end] === "}" && --depth === 0) break;
  }
  const i18n = app.slice(v, end + 1) + ";";
  const fns = ["esc", "toolPath", "safeUrl", "t", "field", "catsOf", "initials", "money", "planRank", "sortTools", "card"]
    .map(n => extract(app, n)).join("\n");
  const tools = JSON.parse(fs.readFileSync(path.join(REPO, "tools.json"), "utf8")).tools;
  const paid = tools[tools.length - 1], plain = tools[tools.length - 2];
  const run = (money, list) => {
    const ctx = { window: { CD_MONEY: money }, tools: list || tools, out: null }; vm.createContext(ctx);
    vm.runInContext("var state = { lang: 'en' }; var CATS = ['shorts', 'captions', 'dubbing', 'thumbnails', 'analytics', 'telegram', 'ideas', 'script', 'visuals', 'editing', 'publish', 'money']; var PLAN_RANK = { top: 0, fast: 1 };\n" + i18n + "\n" + fns +
      "\nvar s = sortTools(tools); out = { order: s.map(function (x) { return x.id; }), cards: s.map(card) };", ctx);
    return ctx.out;
  };
  let ok = true;
  try {
    const off = run(undefined);
    const firstPlain = off.order.findIndex(id => !tools.find(x => x.id === id).pinned);
    const cardOf = (r, id) => r.cards[r.order.indexOf(id)];
    const on = run({ [paid.id]: { go: "https://aff.example/p", rel: "sponsored nofollow noopener", plan: "top" } });
    const checks = {
      "off: plain link": cardOf(off, plain.id).includes('href="' + plain.url + '" target="_blank" rel="noopener nofollow"'),
      "off: no plan pill": !off.cards.join("").includes("pill--top"),
      "on: affiliate link": cardOf(on, paid.id).includes('href="https://aff.example/p" target="_blank" rel="sponsored nofollow noopener"'),
      "on: Top pill": cardOf(on, paid.id).includes('pill--top">Top<'),
      "on: paid tool right after pinned": on.order[firstPlain] === paid.id,
      "on: other tools unchanged": cardOf(on, plain.id) === cardOf(off, plain.id),
    };
    // an entry without a link (and without a Telegram button): build_site.py marks it in CD_MONEY with req
    const bare = tools.map(x => x.id === plain.id ? Object.assign({}, x, { url: "", tg: undefined }) : x);
    const reqUrl = "https://t.me/remtex_shorts_ai_bot?start=req-" + plain.id;
    const rq = run({ [plain.id]: { go: reqUrl, rel: "noopener", req: 1 } }, bare);
    checks["request: bot link + Request on Telegram"] = cardOf(rq, plain.id).includes('href="' + reqUrl + '" target="_blank" rel="noopener">Request on Telegram');
    const both = tools.map(x => x.id === plain.id ? Object.assign({}, x, { url: "", tg: "https://t.me/some_bot" }) : x);
    checks["request: no extra button when the tool has its Telegram button"] = !cardOf(run({}, both), plain.id).includes("Visit website");
    for (const [k, val] of Object.entries(checks)) if (!val) { console.log("creator-directory FAIL", k); ok = false; }
  } catch (e) { console.log("creator-directory ERROR", e.message); ok = false; }
  console.log("creator-directory", ok ? "OK" : "FAIL");
  if (!ok) failed++;
}
process.exit(failed ? 1 : 0);
