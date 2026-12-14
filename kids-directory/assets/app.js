/* TaleNook catalog: filters, search and the listing application form. No frameworks, no build step. */
(function () {
  "use strict";
  var TN = window.TN;
  if (!TN) return;
  var T = TN.t;
  var $ = function (s) { return document.querySelector(s); };
  var $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
  var EMPTY = { type: "all", age: "all", lang: "all", price: "all", noads: false, offline: false, q: "" };
  var state = copy(EMPTY);

  function copy(o) { var r = {}; for (var k in o) r[k] = o[k]; return r; }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }
  function svg(name) {
    return '<svg class="ico ico--sm" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" ' +
      'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + TN.icons[name] + "</svg>";
  }
  function langList(t) {
    return t.langs.slice().sort(function (a, b) { return TN.langOrder.indexOf(a) - TN.langOrder.indexOf(b); })
      .map(function (l) { return T.langs[l]; }).join(", ");
  }
  function flags(t) {
    var out = "";
    if (t.songs) out += '<span class="flag flag--song">' + svg("music") + esc(T.songsTag) + "</span>";
    if (t.ads === false) out += '<span class="flag">' + svg("check") + esc(T.adsNo) + "</span>";
    else if (t.ads === true) out += '<span class="flag flag--warn">' + esc(T.adsYes) + "</span>";
    if (t.offline) out += '<span class="flag">' + svg("download") + esc(T.offline) + "</span>";
    return out ? '<span class="flags">' + out + "</span>" : "";
  }
  function card(t) {
    var cls = "card", badge = "";
    if (t.plan === "top" || t.featured) {
      cls += " card--top";
      badge = '<span class="badge badge--top">' + esc(t.plan === "top" ? T.top : T.featured) + "</span>";
    } else if (t.plan === "fast") {
      badge = '<span class="badge badge--ok">' + svg("check") + esc(T.verified) + "</span>";
    }
    var href = TN.paths.tale + t.id + "/";
    return '<article class="' + cls + '" data-type="' + t.type + '">' +
      '<div class="card__top"><span class="chip">' + svg(TN.typeIcon[t.type]) + esc(T.types[t.type]) + "</span>" + badge + "</div>" +
      '<h3 class="card__name"><a href="' + href + '">' + esc(t.name) + "</a></h3>" +
      '<p class="card__meta"><span>' + svg("smile") + esc(t.agesText) + "</span><span>" + svg("globe") + esc(langList(t)) + "</span></p>" +
      '<p class="card__desc">' + esc(t.desc) + "</p>" +
      '<div class="card__foot"><span class="price">' + esc(t.price) + "</span>" + flags(t) + "</div>" +
      '<div class="card__actions"><a class="btn btn--primary" href="' + esc(t.go || t.url) + '" target="_blank" rel="' + esc(t.rel || "noopener nofollow") + '">' + esc(t.req || T.visit) + "</a>" +
      '<a class="btn btn--ghost" href="' + href + '">' + esc(T.details) + "</a></div></article>";
  }
  function norm(s) { return String(s || "").toLowerCase().replace(/\u0451/g, "\u0435"); }
  function matches(t) {
    if (state.type !== "all" && t.type !== state.type) return false;
    if (state.age !== "all" && t.ages.indexOf(state.age) < 0) return false;
    if (state.lang !== "all" && t.langs.indexOf(state.lang) < 0) return false;
    if (state.price !== "all" && t.pricing !== state.price) return false;
    if (state.noads && t.ads !== false) return false;
    if (state.offline && !t.offline) return false;
    if (state.q) {
      var hay = norm([t.name, t.alt, t.desc, T.types[t.type], langList(t), t.price, t.songs ? T.songsTag : "", (t.url || "").replace(/^https:\/\/(www\.)?/, "")].join(" "));
      var words = norm(state.q).split(/\s+/).filter(Boolean);
      for (var i = 0; i < words.length; i++) if (hay.indexOf(words[i]) < 0) return false;
    }
    return true;
  }
  function render() {
    var list = TN.tales.filter(matches);
    $("#grid").innerHTML = list.map(card).join("");
    $("#found").textContent = T.found.replace("{n}", list.length).replace("{total}", TN.tales.length);
    $("#empty").hidden = list.length > 0;
    $$(".fchip").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-type") === state.type)); });
    $("#fAgeSel").value = state.age;
    $("#fLangSel").value = state.lang;
    $("#fPriceSel").value = state.price;
    $("#fNoAds").checked = state.noads;
    $("#fOffline").checked = state.offline;
    syncUrl();
  }
  function syncUrl() {
    var p = new URLSearchParams(location.search);
    ["type", "age", "lang", "price", "q"].forEach(function (k) {
      if (state[k] && state[k] !== "all") p.set(k, state[k]); else p.delete(k);
    });
    ["noads", "offline"].forEach(function (k) { if (state[k]) p.set(k, "1"); else p.delete(k); });
    p.delete("apply"); p.delete("claim");
    var qs = p.toString();
    try { history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash); } catch (e) { /* file:// */ }
  }
  function readUrl() {
    var p = new URLSearchParams(location.search);
    if (T.types[p.get("type")]) state.type = p.get("type");
    if (TN.ageOrder.indexOf(p.get("age")) >= 0) state.age = p.get("age");
    if (T.langs[p.get("lang")]) state.lang = p.get("lang");
    if (T.pricing[p.get("price")]) state.price = p.get("price");
    state.noads = p.get("noads") === "1";
    state.offline = p.get("offline") === "1";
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
      var t = TN.tales.filter(function (x) { return x.id === claimId; })[0];
      if (t) {
        $("#fName").value = t.name; $("#fType").value = t.type; $("#fUrl").value = t.url;
        $("#fLang").value = langList(t); $("#fAge").value = t.agesText;
      }
    } else if (state.type !== "all") {
      $("#fType").value = state.type;
    }
    $("#fHint").textContent = TN.config.email ? T.fHintMail : T.fHintGh;
    $("#fErr").textContent = "";
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
    setTimeout(function () { $(claimId ? "#fDesc" : "#fName").focus(); }, 30);
  }
  function closeApply() { if (dlg.close) dlg.close(); else dlg.removeAttribute("open"); }
  function formValues() {
    var g = function (id) { return $(id).value.trim(); };
    return { plan: g("#fPlan"), name: g("#fName"), type: g("#fType"), langs: g("#fLang"), age: g("#fAge"),
             url: g("#fUrl"), desc: g("#fDesc"), email: g("#fEmail"), claim: g("#fClaim") };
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
      "Resource: " + v.name,
      "Format: " + (T.types[v.type] || $("#fType").selectedOptions[0].text) + " [" + v.type + "]",
      "Languages: " + (v.langs || "-"),
      "Age: " + (v.age || "-"),
      "Link: " + v.url,
      "Email: " + v.email,
      v.claim ? "Existing listing: " + v.claim : "",
      "Site language: " + TN.lang,
      "",
      "Description:",
      v.desc
    ].filter(function (l, i) { return l !== "" || i === 9; }).join("\n");
  }
  function submitApply(e) {
    e.preventDefault();
    var v = formValues(), err = check(v);
    $("#fErr").textContent = err;
    if (err) return;
    var title = "[TaleNook] " + (v.claim ? "Update" : "Listing") + ": " + v.name + " - " + v.plan;
    var body = appText(v);
    if (TN.config.email) {
      location.href = "mailto:" + TN.config.email + "?subject=" + encodeURIComponent(title) + "&body=" + encodeURIComponent(body);
    } else {
      var url = TN.config.issues + "?labels=kids-resource&title=" + encodeURIComponent(title) + "&body=" + encodeURIComponent(body);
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
    var params = readUrl();
    var timer;
    $("#q").addEventListener("input", function (e) {
      clearTimeout(timer);
      timer = setTimeout(function () { state.q = e.target.value.trim(); render(); }, 120);
    });
    $("#q").addEventListener("keydown", function (e) {
      if (e.key === "Enter") { var el = document.getElementById("tales"); if (el) el.scrollIntoView({ behavior: "smooth" }); }
    });
    $$(".fchip").forEach(function (b) {
      b.addEventListener("click", function () { state.type = b.getAttribute("data-type"); render(); });
    });
    $("#fAgeSel").addEventListener("change", function (e) { state.age = e.target.value; render(); });
    $("#fLangSel").addEventListener("change", function (e) { state.lang = e.target.value; render(); });
    $("#fPriceSel").addEventListener("change", function (e) { state.price = e.target.value; render(); });
    $("#fNoAds").addEventListener("change", function (e) { state.noads = e.target.checked; render(); });
    $("#fOffline").addEventListener("change", function (e) { state.offline = e.target.checked; render(); });
    $("#resetBtn").addEventListener("click", function () { state = copy(EMPTY); $("#q").value = ""; render(); });
    $$(".tier__cta").forEach(function (b) {
      b.addEventListener("click", function () { openApply(b.getAttribute("data-plan")); });
    });
    if (dlg) {  // no form when submissions are off (site.json monetization.submissions = false)
      $("#applyForm").addEventListener("submit", submitApply);
      $("#fCancel").addEventListener("click", closeApply);
      $("#fCopy").addEventListener("click", copyApply);
    }
    render();
    var plan = params.get("apply");
    if (dlg && plan && /^(free|fast|top)$/.test(plan)) openApply(plan, (params.get("claim") || "").replace(/[^a-z0-9-]/g, ""));
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
