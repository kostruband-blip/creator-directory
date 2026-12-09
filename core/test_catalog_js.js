/* Browser test of core/assets/app.js on a built config-driven catalog (needs jsdom):
     node core/test_catalog_js.js <built catalog folder>
   - the cards app.js renders are identical to the prerendered HTML of CatalogSite.card();
   - chips, selects, toggles, search, reset and URL parameters filter as expected;
   - ?apply=top&claim=<id> opens the form prefilled. */
"use strict";
var fs = require("fs");
var path = require("path");
var JSDOM;
try { JSDOM = require("jsdom").JSDOM; } catch (e) {
  console.log("SKIP: jsdom is not installed (npm i jsdom)"); process.exit(0);
}
var dir = process.argv[2];
var html = fs.readFileSync(path.join(dir, "index.html"), "utf8");
var data = fs.readFileSync(path.join(dir, "assets", "data-en.js"), "utf8");
var app = fs.readFileSync(path.join(dir, "assets", "app.js"), "utf8");

function page(query) {  // resolves after DOMContentLoaded, when app.js has booted
  var dom = new JSDOM(html, { url: "https://example.test/" + (query || ""), runScripts: "outside-only" });
  var w = dom.window;
  w.HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", ""); };
  var pre = w.document.querySelector("#grid").innerHTML;
  w.eval(data);
  w.eval(app);
  return new Promise(function (resolve) {
    w.document.addEventListener("DOMContentLoaded", function () {
      setTimeout(function () { resolve({ w: w, d: w.document, pre: pre }); }, 0);
    });
  });
}
function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
function check(cond, msg) { if (!cond) { console.error("FAIL: " + msg); process.exit(1); } }
function count(d) { return d.querySelectorAll("#grid .card").length; }

async function main() {
var p = await page();
var C = p.w.CAT;
check(p.d.querySelector("#grid").innerHTML === p.pre, "app.js cards must equal the prerendered cards");
check(count(p.d) === C.items.length, "all items shown");

var chipsField = C.fields.filter(function (f) { return f.filter === "chips"; })[0];
if (chipsField) {
  var v = chipsField.values[0][0];
  var want = C.items.filter(function (x) { return x.f[chipsField.id] === v; }).length;
  p.d.querySelector('.fchip[data-v="' + v + '"]').click();
  check(count(p.d) === want, "chip filter " + v + ": " + count(p.d) + " != " + want);
  check(p.w.location.search.indexOf(chipsField.id + "=" + v) >= 0, "chip filter written to the URL");
  check(p.d.querySelector('.fchip[data-v="' + v + '"]').getAttribute("aria-pressed") === "true", "pressed chip");
  p.d.querySelector("#resetBtn").click();
  check(count(p.d) === C.items.length, "reset");
}
C.fields.filter(function (f) { return f.filter === "select"; }).forEach(function (f) {
  var sel = p.d.querySelector('select[data-f="' + f.id + '"]');
  var v = sel.options[1].value;
  var want = C.items.filter(function (x) { var y = x.f[f.id]; return f.kind === "tags" ? (y || []).indexOf(v) >= 0 : y === v; }).length;
  sel.value = v;
  sel.dispatchEvent(new p.w.Event("change"));
  check(count(p.d) === want, "select " + f.id + "=" + v + ": " + count(p.d) + " != " + want);
  sel.value = "all";
  sel.dispatchEvent(new p.w.Event("change"));
});
C.fields.filter(function (f) { return f.filter === "toggle"; }).forEach(function (f) {
  var box = p.d.querySelector('input[data-f="' + f.id + '"]');
  box.checked = true;
  box.dispatchEvent(new p.w.Event("change"));
  var want = C.items.filter(function (x) { return x.f[f.id] === true; }).length;
  check(count(p.d) === want, "toggle " + f.id + ": " + count(p.d) + " != " + want);
  box.checked = false;
  box.dispatchEvent(new p.w.Event("change"));
});
var first = C.items[C.items.length - 1];
var q = p.d.querySelector("#q");
q.value = first.name;
q.dispatchEvent(new p.w.Event("input"));
await wait(200);
{
  check(count(p.d) >= 1 && p.d.querySelector("#grid").textContent.indexOf(first.name) >= 0, "search finds " + first.name);
  q.value = "zzzz-no-such-thing";
  q.dispatchEvent(new p.w.Event("input"));
  await wait(200);
  {
    check(count(p.d) === 0 && !p.d.querySelector("#empty").hidden, "empty state");

    // URL parameters on load + claim form
    var f0 = chipsField ? chipsField.id + "=" + chipsField.values[0][0] + "&" : "";
    var p2 = await page("?" + f0 + "apply=top&claim=" + first.id);
    var dlg = p2.d.querySelector("#applyDlg");
    if (dlg) {
      check(dlg.hasAttribute("open"), "?apply opens the form");
      check(p2.d.querySelector("#fName").value === first.name && p2.d.querySelector("#fUrl").value === first.url, "claim prefills the form");
      check(p2.w.location.search.indexOf("apply") < 0, "apply/claim removed from the URL");
    }
    if (chipsField) {
      check(p2.d.querySelector('.fchip[data-v="' + chipsField.values[0][0] + '"]').getAttribute("aria-pressed") === "true", "filter read from the URL");
    }
    var p3 = await page("?" + (chipsField ? chipsField.id : "x") + "=__proto__");
    check(count(p3.d) === C.items.length, "unknown URL values are ignored");
    console.log("OK: app.js renders the same cards, filters, search, URL state and the claim form work (" + dir + ")");
  }
}
}
main().catch(function (e) { console.error(e); process.exit(1); });
