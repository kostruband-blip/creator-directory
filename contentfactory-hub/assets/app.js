/* ContentFactory Hub catalog: filters, search and the listing application form. No frameworks, no build step. */
(function () {
  "use strict";
  var CF = window.CF;
  if (!CF) return;
  var T = CF.t;
  var $ = function (s) { return document.querySelector(s); };
  var $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
  var EMPTY = { stage: "all", price: "all", api: false, oss: false, q: "" };
  var state = copy(EMPTY);

  function copy(o) { var r = {}; for (var k in o) r[k] = o[k]; return r; }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }
  function svg(name) {
    return '<svg class="ico ico--sm" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" ' +
      'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + CF.icons[name] + "</svg>";
  }
  function badges(t) {
    var out = "";
    if (t.top) out += '<span class="badge badge--top">' + svg("star") + esc(T.own) + "</span>";
    if (t.api) out += '<span class="flag">' + svg("plug") + esc(T.apiBadge) + "</span>";
    if (t.oss) out += '<span class="flag flag--oss">' + svg("code") + esc(T.ossBadge) + "</span>";
    return out ? '<span class="flags">' + out + "</span>" : "";
  }
  function card(t) {
    var href = CF.paths.tool + t.id + "/";
    var rel = t.rel || (t.own ? "noopener" : "noopener nofollow");
    return '<article class="card' + (t.top ? " card--top" : "") + '" data-stage="' + t.stage + '">' +
      '<div class="card__top"><a class="chip" href="' + CF.paths.stage + t.stage + '/">' + svg(CF.stageIcon[t.stage]) +
      esc(CF.stages[t.stage]) + "</a>" + badges(t) + "</div>" +
      '<h3 class="card__name"><a href="' + href + '">' + esc(t.name) + "</a></h3>" +
      '<p class="card__desc">' + esc(t.desc) + "</p>" +
      '<div class="card__foot"><span class="price">' + esc(t.priceText) + "</span></div>" +
      '<div class="card__actions"><a class="btn btn--primary" href="' + esc(t.go || t.url) + '" target="_blank" rel="' + esc(rel) + '">' + esc(t.req || T.visit) + "</a>" +
      '<a class="btn btn--ghost" href="' + href + '">' + esc(T.details) + "</a></div></article>";
  }
  function norm(s) { return String(s || "").toLowerCase().replace(/\u0451/g, "\u0435"); }
  function matches(t) {
    if (state.stage !== "all" && t.stage !== state.stage) return false;
    if (state.price !== "all" && t.price !== state.price) return false;
    if (state.api && !t.api) return false;
    if (state.oss && !t.oss) return false;
    if (state.q) {
      var hay = norm([t.name, t.desc, CF.stages[t.stage], t.priceText, T.prices[t.price], t.api ? "api" : "",
        t.oss ? "open source github" : "", (t.url || "").replace(/^https:\/\/(www\.)?/, "")].join(" "));
      var words = norm(state.q).split(/\s+/).filter(Boolean);
      for (var i = 0; i < words.length; i++) if (hay.indexOf(words[i]) < 0) return false;
    }
    return true;
  }
  function render() {
    var list = CF.tools.filter(matches);
    var label = list.length && list[0].top ? '<p class="grid__label">' + svg("star") + esc(T.leaders) + "</p>" : "";
    $("#grid").innerHTML = label + list.map(card).join("");
    $("#found").textContent = T.found.replace("{n}", list.length).replace("{total}", CF.tools.length);
    $("#empty").hidden = list.length > 0;
    $$(".fchip").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-stage") === state.stage)); });
    $("#fPriceSel").value = state.price;
    $("#fApi").checked = state.api;
    $("#fOss").checked = state.oss;
    syncUrl();
  }
  function syncUrl() {
    var p = new URLSearchParams(location.search);
    ["stage", "price", "q"].forEach(function (k) {
      if (state[k] && state[k] !== "all") p.set(k, state[k]); else p.delete(k);
    });
    ["api", "oss"].forEach(function (k) { if (state[k]) p.set(k, "1"); else p.delete(k); });
    p.delete("apply"); p.delete("claim");
    var qs = p.toString();
    try { history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash); } catch (e) { /* file:// */ }
  }
  function readUrl() {
    var p = new URLSearchParams(location.search);
    if (CF.stages[p.get("stage")]) state.stage = p.get("stage");
    if (T.prices[p.get("price")] && $('#fPriceSel option[value="' + p.get("price") + '"]')) state.price = p.get("price");
    state.api = p.get("api") === "1";
    state.oss = p.get("oss") === "1";
    if (p.get("q")) { state.q = p.get("q").slice(0, 80); $("#q").value = state.q; }
    return p;
  }

  /* ---------- listing application ---------- */
  var dlg = $("#applyDlg");
  function openApply(plan, claimId) {
    var sel = $("#fPlan");
    if (plan && sel.querySelector('option[value="' + plan + '"]')) sel.value = plan;
    else sel.selectedIndex = 0;
    $("#fClaim").value = claimId || "";
    if (claimId) {
      var t = CF.tools.filter(function (x) { return x.id === claimId; })[0];
      if (t) { $("#fName").value = t.name; $("#fStage").value = t.stage; $("#fUrl").value = t.url; }
    } else if (state.stage !== "all") {
      $("#fStage").value = state.stage;
    }
    $("#fHint").textContent = CF.config.email ? T.fHintMail : T.fHintGh;
    $("#fErr").textContent = "";
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
    setTimeout(function () { $(claimId ? "#fDesc" : "#fName").focus(); }, 30);
  }
  function closeApply() { if (dlg.close) dlg.close(); else dlg.removeAttribute("open"); }
  function formValues() {
    var g = function (id) { return $(id).value.trim(); };
    return { plan: g("#fPlan"), name: g("#fName"), stage: g("#fStage"), url: g("#fUrl"), desc: g("#fDesc"),
             email: g("#fEmail"), claim: g("#fClaim") };
  }
  function check(v) {
    if (!v.name || !v.url || !v.desc || !v.email) return T.errRequired;
    if (!/^https?:\/\/[^\s.]+\.[^\s]{2,}$/i.test(v.url)) return T.errUrl;
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v.email)) return T.errEmail;
    return "";
  }
  function planLabel(id) {
    var p = T.plans.filter(function (x) { return x.id === id; })[0];
    return p ? p.name + " (" + p.price + ")" : id;
  }
  function appText(v) {
    return [
      "Plan: " + planLabel(v.plan),
      "Tool: " + v.name,
      "Stage: " + (CF.stages[v.stage] || v.stage) + " [" + v.stage + "]",
      "Link: " + v.url,
      "Email: " + v.email,
      v.claim ? "Existing listing: " + v.claim : "",
      "Site language: " + CF.lang,
      "",
      "Description:",
      v.desc
    ].filter(function (l, i) { return l !== "" || i === 7; }).join("\n");
  }
  function submitApply(e) {
    e.preventDefault();
    var v = formValues(), err = check(v);
    $("#fErr").textContent = err;
    if (err) return;
    var title = "[ContentFactory Hub] " + (v.claim ? "Update" : "Listing") + ": " + v.name + " - " + v.plan;
    var body = appText(v);
    if (CF.config.email) {
      location.href = "mailto:" + CF.config.email + "?subject=" + encodeURIComponent(title) + "&body=" + encodeURIComponent(body);
    } else {
      var url = CF.config.issues + "?labels=contentfactory-tool&title=" + encodeURIComponent(title) + "&body=" + encodeURIComponent(body);
      window.open(url, "_blank", "noopener");
    }
  }
  function copyApply() {
    var v = formValues(), err = check(v);
    $("#fErr").textContent = err;
    if (err) return;
    var txt = appText(v), btn = $("#fCopy");
    var done = function () { btn.textContent = T.fCopied; setTimeout(function () { btn.textContent = T.fCopy; }, 1800); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(txt).then(done, function () { fallbackCopy(txt); done(); });
    else { fallbackCopy(txt); done(); }
  }
  function fallbackCopy(txt) {
    var ta = document.createElement("textarea");
    ta.value = txt; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); } catch (e) { /* ignore */ }
    document.body.removeChild(ta);
  }

  /* ---------- boot ---------- */
  function boot() {
    if (!$("#grid")) return; /* inner pages have no interactive catalog */
    var params = readUrl();
    var timer;
    $("#q").addEventListener("input", function (e) {
      clearTimeout(timer);
      timer = setTimeout(function () { state.q = e.target.value.trim(); render(); }, 120);
    });
    $("#q").addEventListener("keydown", function (e) {
      if (e.key === "Enter") { var el = document.getElementById("tools"); if (el) el.scrollIntoView({ behavior: "smooth" }); }
    });
    $$(".fchip").forEach(function (b) {
      b.addEventListener("click", function () { state.stage = b.getAttribute("data-stage"); render(); });
    });
    $("#fPriceSel").addEventListener("change", function (e) { state.price = e.target.value; render(); });
    $("#fApi").addEventListener("change", function (e) { state.api = e.target.checked; render(); });
    $("#fOss").addEventListener("change", function (e) { state.oss = e.target.checked; render(); });
    $("#resetBtn").addEventListener("click", function () { state = copy(EMPTY); $("#q").value = ""; render(); });
    $$(".tier__cta").forEach(function (b) {
      b.addEventListener("click", function () { openApply(b.getAttribute("data-plan")); });
    });
    if (dlg) {  // no form when submissions are off (site.json monetization.submissions = false)
      $("#applyForm").addEventListener("submit", submitApply);
      $("#fCancel").addEventListener("click", closeApply);
      $("#fCopy").addEventListener("click", copyApply);
    }
    if (params.toString().replace(/(^|&)(apply|claim)=[^&]*/g, "")) render();
    var plan = params.get("apply");
    if (dlg && plan && /^(free|fast|top)$/.test(plan)) openApply(plan, (params.get("claim") || "").replace(/[^a-z0-9-]/g, ""));
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
