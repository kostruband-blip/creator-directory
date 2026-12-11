/* Shared catalog script (copied by core/catalog.py): filters, search and the listing form, driven by the
   field list in assets/data-<lang>.js. No frameworks, no build step. Keep card() in sync with CatalogSite.card(). */
(function () {
  "use strict";
  var C = window.CAT;
  if (!C) return;
  var T = C.t;
  var $ = function (s) { return document.querySelector(s); };
  var $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
  var byId = {};
  C.fields.forEach(function (f) {
    byId[f.id] = f;
    f.labels = {};
    (f.values || []).forEach(function (p) { f.labels[p[0]] = p[1]; });
  });
  var chips = C.fields.filter(function (f) { return f.filter === "chips"; })[0];
  var EMPTY = { q: "" };
  C.fields.forEach(function (f) { if (f.filter) EMPTY[f.id] = f.filter === "toggle" ? false : "all"; });
  var state = copy(EMPTY);

  function copy(o) { var r = {}; for (var k in o) r[k] = o[k]; return r; }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }
  function svg(name) {
    return '<svg class="ico ico--sm" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" ' +
      'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + C.icons[name] + "</svg>";
  }
  function text(f, x) {
    var v = x.f[f.id];
    if (f.kind === "text") return v || "";
    if (f.kind === "enum") return v == null ? "" : f.labels[v];
    if (f.kind === "tags") return (f.values || []).filter(function (p) { return (v || []).indexOf(p[0]) >= 0; })
      .map(function (p) { return p[1]; }).join(", ");
    return "";
  }
  function chip(x) {
    if (!chips || x.f[chips.id] == null) return "";
    var v = x.f[chips.id], ic = (chips.icons && chips.icons[v]) || chips.icon;
    return '<span class="chip">' + (ic ? svg(ic) : "") + esc(chips.labels[v]) + "</span>";
  }
  function card(x) {
    var cls = "card", badge = "";
    if (x.plan === "top" || x.featured) {
      cls += " card--top";
      badge = '<span class="badge badge--top">' + esc(x.plan === "top" ? T.top : T.featured) + "</span>";
    } else if (x.plan === "fast") {
      badge = '<span class="badge badge--ok">' + svg("check") + esc(T.verified) + "</span>";
    }
    var meta = "", price = "", flags = "";
    C.fields.forEach(function (f) {
      if (!f.card || f === chips) return;
      if (f.kind === "enum" || f.kind === "tags") {
        var t = text(f, x);
        if (t) meta += "<span>" + (f.icon ? svg(f.icon) : "") + esc(t) + "</span>";
      } else if (f.kind === "text") {
        if (x.f[f.id]) price += '<span class="price">' + esc(x.f[f.id]) + "</span>";
      } else if (x.f[f.id] === true) {
        flags += '<span class="flag">' + svg(f.icon || "check") + esc(f.label) + "</span>";
      }
    });
    var href = C.paths.item + x.id + "/", top = chip(x) + badge;
    return '<article class="' + cls + '">' + (top ? '<div class="card__top">' + top + "</div>" : "") +
      '<h3 class="card__name"><a href="' + href + '">' + esc(x.name) + "</a></h3>" +
      (meta ? '<p class="card__meta">' + meta + "</p>" : "") +
      '<p class="card__desc">' + esc(x.desc) + "</p>" +
      (price || flags ? '<div class="card__foot">' + price + (flags ? '<span class="flags">' + flags + "</span>" : "") + "</div>" : "") +
      '<div class="card__actions"><a class="btn btn--primary" href="' + esc(x.go || x.url) + '" target="_blank" rel="' +
      esc(x.rel || "noopener nofollow") + '">' + esc(x.req || T.visit) + "</a>" +
      '<a class="btn btn--ghost" href="' + href + '">' + esc(T.details) + "</a></div></article>";
  }
  function norm(s) { return String(s || "").toLowerCase().replace(/\u0451/g, "\u0435"); }
  function matches(x) {
    for (var k in state) {
      if (k === "q" || state[k] === "all" || state[k] === false) continue;
      var f = byId[k], v = x.f[k];
      if (f.kind === "flag" && v !== true) return false;
      if (f.kind === "enum" && v !== state[k]) return false;
      if (f.kind === "tags" && (v || []).indexOf(state[k]) < 0) return false;
    }
    if (state.q) {
      var parts = [x.name, x.alt, x.desc, (x.url || "").replace(/^https:\/\/(www\.)?/, "")];
      C.fields.forEach(function (f) { parts.push(text(f, x)); });
      var hay = norm(parts.join(" ")), words = norm(state.q).split(/\s+/).filter(Boolean);
      for (var i = 0; i < words.length; i++) if (hay.indexOf(words[i]) < 0) return false;
    }
    return true;
  }
  function render() {
    var list = C.items.filter(matches);
    $("#grid").innerHTML = list.map(card).join("");
    $("#found").textContent = T.found.replace("{n}", list.length).replace("{total}", C.items.length);
    $("#empty").hidden = list.length > 0;
    $$(".fchip").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-v") === state[b.getAttribute("data-f")]));
    });
    $$("select[data-f]").forEach(function (s) { s.value = state[s.getAttribute("data-f")]; });
    $$("input[data-f]").forEach(function (i) { i.checked = state[i.getAttribute("data-f")]; });
    syncUrl();
  }
  function syncUrl() {
    var p = new URLSearchParams(location.search);
    for (var k in state) {
      if (k === "q" ? state.q : state[k] !== "all" && state[k] !== false) p.set(k, state[k] === true ? "1" : state[k]);
      else p.delete(k);
    }
    p.delete("apply"); p.delete("claim");
    var qs = p.toString();
    try { history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash); } catch (e) { /* file:// */ }
  }
  function readUrl() {
    var p = new URLSearchParams(location.search);
    C.fields.forEach(function (f) {
      var v = p.get(f.id);
      if (!f.filter || v == null) return;
      if (f.filter === "toggle") state[f.id] = v === "1";
      else if (Object.prototype.hasOwnProperty.call(f.labels, v)) state[f.id] = v;
    });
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
    var cat = $("#fCat");
    if (claimId) {
      var x = C.items.filter(function (i) { return i.id === claimId; })[0];
      if (x) {
        $("#fName").value = x.name; $("#fUrl").value = x.url;
        if (cat && x.f[chips.id] != null) cat.value = x.f[chips.id];
      }
    } else if (cat && state[chips.id] !== "all") {
      cat.value = state[chips.id];
    }
    $("#fHint").textContent = C.config.email ? T.fHintMail : T.fHintGh;
    $("#fErr").textContent = "";
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
    setTimeout(function () { $(claimId ? "#fDesc" : "#fName").focus(); }, 30);
  }
  function closeApply() { if (dlg.close) dlg.close(); else dlg.removeAttribute("open"); }
  function formValues() {
    var g = function (id) { var el = $(id); return el ? el.value.trim() : ""; };
    return { plan: g("#fPlan"), name: g("#fName"), cat: g("#fCat"), url: g("#fUrl"), desc: g("#fDesc"),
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
      "Name: " + v.name,
      chips && v.cat ? chips.label + ": " + (chips.labels[v.cat] || v.cat) + " [" + v.cat + "]" : "",
      "Link: " + v.url,
      "Email: " + v.email,
      v.claim ? "Existing listing: " + v.claim : "",
      "Site language: " + C.lang,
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
    var title = "[" + C.brand + "] " + (v.claim ? "Update" : "Listing") + ": " + v.name + " - " + v.plan;
    var body = appText(v);
    if (C.config.email) {
      location.href = "mailto:" + C.config.email + "?subject=" + encodeURIComponent(title) + "&body=" + encodeURIComponent(body);
    } else {
      var url = C.config.issues + "?labels=" + encodeURIComponent(C.config.label) + "&title=" + encodeURIComponent(title) +
        "&body=" + encodeURIComponent(body);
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
    if (!$("#grid")) return;  // item and collection pages are static
    var params = readUrl();
    var timer;
    $("#q").addEventListener("input", function (e) {
      clearTimeout(timer);
      timer = setTimeout(function () { state.q = e.target.value.trim(); render(); }, 120);
    });
    $("#q").addEventListener("keydown", function (e) {
      if (e.key === "Enter") { var el = document.getElementById("items"); if (el) el.scrollIntoView({ behavior: "smooth" }); }
    });
    $$(".fchip").forEach(function (b) {
      b.addEventListener("click", function () { state[b.getAttribute("data-f")] = b.getAttribute("data-v"); render(); });
    });
    $$("select[data-f]").forEach(function (s) {
      s.addEventListener("change", function () { state[s.getAttribute("data-f")] = s.value; render(); });
    });
    $$("input[data-f]").forEach(function (i) {
      i.addEventListener("change", function () { state[i.getAttribute("data-f")] = i.checked; render(); });
    });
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
  if (typeof module !== "undefined" && module.exports) module.exports = { card: card };  // node tests
  if (typeof document !== "undefined") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
  }
})();
