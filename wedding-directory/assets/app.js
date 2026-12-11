/* WedWonders catalog: filters, search and the listing application form. No frameworks, no build step. */
(function () {
  "use strict";
  var WD = window.WD;
  if (!WD) return;
  var T = WD.t;
  var $ = function (s) { return document.querySelector(s); };
  var $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
  var state = { cat: "all", country: "all", price: "all", q: "" };
  var catById = {};
  WD.cats.forEach(function (c) { catById[c.id] = c; });

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }
  function svg(name, cls) {
    return '<svg class="' + (cls || "ico ico--sm") + '" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" ' +
      'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + WD.icons[name] + "</svg>";
  }
  function fmtNum(n) {
    var s;
    if (n % 1) s = n.toFixed(2); else s = String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    return WD.lang === "en" ? s : s.replace(/,/g, "\u00a0").replace(".", ",");
  }
  function fmtPrice(p) {
    if (!p) return T.onRequest;
    var num = fmtNum(p.amount), val;
    var sym = { USD: "$", GBP: "\u00a3", EUR: "\u20ac", AUD: "A$" };
    if (p.currency === "UAH") val = WD.lang === "en" ? "UAH " + num : num + "\u00a0\u0433\u0440\u043d";
    else if (sym[p.currency]) val = sym[p.currency] + num;
    else val = p.currency + " " + num;
    return T.from + " " + val + (p.unit ? " " + T.unit[p.unit] : "");
  }
  function place(v) {
    var c = T.country[v.country] || v.country;
    return v.city ? v.city + ", " + c : c;
  }
  function card(v) {
    var cat = catById[v.cat], cls = "card", badge = "";
    if (v.plan === "top" || v.featured) {
      cls += " card--top";
      badge = '<span class="badge badge--top">' + esc(v.plan === "top" ? T.top : T.featured) + "</span>";
    } else if (v.plan === "fast") {
      badge = '<span class="badge badge--ok">' + svg("check") + esc(T.verified) + "</span>";
    }
    var href = WD.paths.vendor + v.id + "/";
    var lvl = v.level ? '<span class="lvl" title="' + esc(T.level[String(v.level)]) + '">' + new Array(v.level + 1).join("$") + "</span>" : "";
    return '<article class="' + cls + '" data-cat="' + v.cat + '" data-country="' + v.country + '" data-level="' + v.level + '">' +
      '<div class="card__top"><span class="chip chip--' + v.cat + '">' + svg(cat.icon) + esc(cat.name) + "</span>" + badge + "</div>" +
      '<h3 class="card__name"><a href="' + href + '">' + esc(v.name) + "</a></h3>" +
      '<p class="card__place">' + svg("pin") + esc(place(v)) + "</p>" +
      '<p class="card__desc">' + esc(v.desc) + "</p>" +
      '<div class="card__foot"><span class="price">' + esc(fmtPrice(v.price)) + "</span>" + lvl + "</div>" +
      '<div class="card__actions"><a class="btn btn--primary" href="' + esc(v.go || v.url) + '" target="_blank" rel="' + esc(v.rel || "noopener nofollow") + '">' + esc(v.req || T.visit) + "</a>" +
      '<a class="btn btn--ghost" href="' + href + '">' + esc(T.details) + "</a></div></article>";
  }
  function norm(s) { return String(s || "").toLowerCase(); }
  function matches(v) {
    if (state.cat !== "all" && v.cat !== state.cat) return false;
    if (state.country !== "all" && v.country !== state.country) return false;
    if (state.price !== "all" && String(v.level) !== state.price) return false;
    if (state.q) {
      var hay = norm([v.name, v.city, v.city0, v.desc, catById[v.cat].name, T.country[v.country] || ""].join(" "));
      var words = norm(state.q).split(/\s+/).filter(Boolean);
      for (var i = 0; i < words.length; i++) if (hay.indexOf(words[i]) < 0) return false;
    }
    return true;
  }
  function render() {
    var list = WD.vendors.filter(matches);
    $("#grid").innerHTML = list.map(card).join("");
    $("#found").textContent = T.found.replace("{n}", list.length).replace("{total}", WD.vendors.length);
    $("#empty").hidden = list.length > 0;
    $$(".fchip").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-cat") === state.cat)); });
    $("#fCountrySel").value = state.country;
    $("#fPriceSel").value = state.price;
    syncUrl();
  }
  function syncUrl() {
    var p = new URLSearchParams(location.search);
    ["cat", "country", "price", "q"].forEach(function (k) {
      if (state[k] && state[k] !== "all") p.set(k, state[k]); else p.delete(k);
    });
    p.delete("apply"); p.delete("claim");
    var qs = p.toString();
    try { history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash); } catch (e) { /* file:// */ }
  }
  function readUrl() {
    var p = new URLSearchParams(location.search);
    if (p.get("cat") && catById[p.get("cat")]) state.cat = p.get("cat");
    if (p.get("country") && T.country[p.get("country")]) state.country = p.get("country");
    if (p.get("price") && /^[0-3]$/.test(p.get("price"))) state.price = p.get("price");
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
      var v = WD.vendors.filter(function (x) { return x.id === claimId; })[0];
      if (v) {
        $("#fName").value = v.name; $("#fCat").value = v.cat; $("#fUrl").value = v.url;
        $("#fCity").value = v.city; $("#fCountry").value = T.country[v.country] || v.country;
      }
    } else if (state.cat !== "all") {
      $("#fCat").value = state.cat;
    }
    $("#fHint").textContent = WD.config.email ? T.fHintMail : T.fHintGh;
    $("#fErr").textContent = "";
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
    setTimeout(function () { $(claimId ? "#fDesc" : "#fName").focus(); }, 30);
  }
  function closeApply() { if (dlg.close) dlg.close(); else dlg.removeAttribute("open"); }
  function formValues() {
    var g = function (id) { return $(id).value.trim(); };
    return { plan: g("#fPlan"), name: g("#fName"), cat: g("#fCat"), country: g("#fCountry"), city: g("#fCity"),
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
      "Business: " + v.name,
      "Idea category: " + (catById[v.cat] ? catById[v.cat].name + " [" + v.cat + "]" : v.cat),
      "Country / city: " + [v.country, v.city].filter(Boolean).join(", "),
      "Link: " + v.url,
      "Email: " + v.email,
      v.claim ? "Existing listing: " + v.claim : "",
      "Site language: " + WD.lang,
      "",
      "Description:",
      v.desc
    ].filter(function (l, i) { return l !== "" || i === 8; }).join("\n");
  }
  function submitApply(e) {
    e.preventDefault();
    var v = formValues(), err = check(v);
    $("#fErr").textContent = err;
    if (err) return;
    var title = "[WedWonders] " + (v.claim ? "Update" : "Listing") + ": " + v.name + " - " + v.plan;
    var body = appText(v);
    if (WD.config.email) {
      location.href = "mailto:" + WD.config.email + "?subject=" + encodeURIComponent(title) + "&body=" + encodeURIComponent(body);
    } else {
      var url = WD.config.issues + "?labels=wedding-vendor&title=" + encodeURIComponent(title) + "&body=" + encodeURIComponent(body);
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
      if (e.key === "Enter") { var el = document.getElementById("vendors"); if (el) el.scrollIntoView({ behavior: "smooth" }); }
    });
    $$(".fchip").forEach(function (b) {
      b.addEventListener("click", function () { state.cat = b.getAttribute("data-cat"); render(); });
    });
    $("#fCountrySel").addEventListener("change", function (e) { state.country = e.target.value; render(); });
    $("#fPriceSel").addEventListener("change", function (e) { state.price = e.target.value; render(); });
    $("#resetBtn").addEventListener("click", function () {
      state = { cat: "all", country: "all", price: "all", q: "" }; $("#q").value = ""; render();
    });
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
