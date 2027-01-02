/* LANTERN's menus in other languages.

   English is the source. A catalog (static/i18n/<lang>.json) maps each English
   interface string to its translation, and this file swaps them in: the page's own
   text first, then everything the app draws later (menus, toasts, cards), as it
   appears. What players write — the chat, names, cards' own words — is never touched:
   those parts of the page carry translate="no" or match EXCLUDE below.

   Catalog keys:
     "Plain text"          an exact string (spaces collapsed)
     "{#} stories"         {#} = any number, put back in order
     "Edit {0}"            {0}, {1}… = any words, kept as they are
     "⚠️ {t0}"             {t0} = any words, translated too when the catalog knows them
   A line of parts joined by " · " that isn't listed whole is translated part by part.

   Loaded in <head>, before the page, so a saved language shows from the first paint.
   Testing aids: localStorage "rp-i18n-harvest" = "1" records every string on screen
   (LANTERN_I18N.harvest), in English, for building catalogs; "rp-i18n-misses" = "1"
   translates as usual and records what the catalog doesn't cover. */
(function () {
  "use strict";
  // The menu languages with a catalog (keep in step with static/i18n/*.json).
  var AVAILABLE = ["en", "es", "pt", "fr", "de", "ja", "ko", "zh", "th", "vi", "id"];
  var ATTRS = ["placeholder", "title", "aria-label", "alt"];
  var SKIP_TAGS = { SCRIPT: 1, STYLE: 1, TEXTAREA: 1, CODE: 1, PRE: 1, NOSCRIPT: 1, svg: 1, SVG: 1, use: 1 };
  // User content: never translated (plus anything with translate="no").
  // (In the chat, the messages' words and speakers' names; the buttons around them are menus.)
  var EXCLUDE = '[translate="no"], [data-no-i18n], .bubble, .speaker, #scene-caption, .call-captions';
  var I = window.LANTERN_I18N = {
    lang: "en", available: AVAILABLE, ready: false, harvest: null,
    map: null, nums: null, pats: [], tr: tr, apply: apply, choose: choose, setLang: setLang,
  };
  var ver = "";
  try {
    var me = document.currentScript && document.currentScript.src;
    ver = (me && new URL(me).searchParams.get("v")) || "";
  } catch (e) {}

  function norm(s) { return String(s).replace(/\s+/g, " ").trim(); }
  function escRx(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }

  // "Edit {0}" -> /^Edit (.+?)$/ with which captures to translate.
  function compilePattern(en, tx) {
    var parts = en.split(/(\{t?\d\})/), rx = "^", slots = [];
    for (var i = 0; i < parts.length; i++) {
      var p = parts[i];
      var m = /^\{(t?)(\d)\}$/.exec(p);
      if (m) { rx += "(.+?)"; slots.push({ n: +m[2], t: !!m[1] }); } else rx += escRx(p);
    }
    var lead = parts[0] || "";
    return { rx: new RegExp(rx + "$"), slots: slots, tx: tx, lead: lead };
  }
  function load(cat) {
    I.map = new Map(); I.nums = new Map(); I.pats = [];
    Object.keys(cat || {}).forEach(function (en) {
      var tx = cat[en];
      if (typeof tx !== "string" || !tx || en.charAt(0) === "_") return;
      if (/\{t?\d\}/.test(en)) I.pats.push(compilePattern(en, tx));
      else if (en.indexOf("{#}") >= 0) I.nums.set(en, tx);
      else I.map.set(en, tx);
    });
    I.pats.sort(function (a, b) { return b.lead.length - a.lead.length; });   // most specific first
  }

  // One string, translated (or as it was). Keeps the spaces around it.
  function tr(s) {
    if (s == null) return s;
    s = String(s);
    var core = norm(s);
    if (!core || !/[A-Za-z]/.test(core)) return s;
    var out = core && I.map ? lookup(core) : null;
    if (out == null) {
      if (I.harvest) I.harvest.add(core);
      return s;
    }
    var lead = /^\s*/.exec(s)[0], trail = /\s*$/.exec(s)[0];
    if (I.lang === "ja" || I.lang === "zh") {      // no spaces between words, so none beside a bold word either
      if (CJK.test(out.charAt(0))) lead = "";
      if (CJK.test(out.charAt(out.length - 1))) trail = "";
    }
    return lead + out + trail;
  }
  var CJK = /[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]/;
  function lookup(core) {
    var out = I.map.get(core);
    if (out != null) return out;
    if (/\d/.test(core) && I.nums.size) {
      var nums = [];
      var key = core.replace(/\d+(?:[.,]\d+)?k?/g, function (m) { nums.push(m); return "{#}"; });
      var tpl = I.nums.get(key);
      if (tpl != null) { var k = 0; return tpl.replace(/\{#\}/g, function () { return nums[k++] || ""; }); }
    }
    for (var i = 0; i < I.pats.length; i++) {
      var p = I.pats[i];
      if (p.lead && core.lastIndexOf(p.lead, 0) !== 0) continue;
      var m = p.rx.exec(core);
      if (!m) continue;
      var vals = {};
      for (var j = 0; j < p.slots.length; j++) {
        var v = m[j + 1], sl = p.slots[j];
        vals[sl.n] = sl.t ? (lookup(norm(v)) || v) : v;
      }
      return p.tx.replace(/\{t?(\d)\}/g, function (_, n) { return vals[n] != null ? vals[n] : ""; });
    }
    // "3 entries · 1 character · 2 stories": each part on its own, when the whole isn't listed.
    // A separator at either end stays put (a line that runs on into a link ends in " ·").
    var head = core.lastIndexOf("· ", 0) === 0 ? "· " : "", tail = / ·$/.test(core) ? " ·" : "";
    var body = core.slice(head.length, core.length - tail.length);
    if (body && (body.indexOf(" · ") > 0 || head || tail)) {
      var segs = body.split(" · "), any = false;
      for (var s = 0; s < segs.length; s++) {
        var t = lookup(segs[s]);
        if (t != null) { segs[s] = t; any = true; }
      }
      if (any) return head + segs.join(" · ") + tail;
    }
    return null;
  }

  function fixText(n) { var v = n.data, t = tr(v); if (t !== v) n.data = t; }
  // Attributes we translated, so their own change isn't translated again (a translation
  // can be another string's English: German "Start" for Home vs the English "Start").
  var mine = new WeakMap();
  function setAttr(el, a, t) {
    var m = mine.get(el);
    if (!m) { m = {}; mine.set(el, m); }
    m[a] = t;
    el.setAttribute(a, t);
  }
  function fixAttr(el, a) {
    var v = el.getAttribute(a);
    if (!v) return;
    var m = mine.get(el);
    if (m && m[a] === v) return;
    var t = tr(v);
    if (t !== v) setAttr(el, a, t);
  }
  function fixAttrs(el) { for (var i = 0; i < ATTRS.length; i++) fixAttr(el, ATTRS[i]); }
  function walk(node) {
    if (node.nodeType === 3) { fixText(node); return; }
    if (node.nodeType !== 1 || (node.matches && node.matches(EXCLUDE))) return;
    fixAttrs(node);
    if (SKIP_TAGS[node.tagName]) return;
    for (var c = node.firstChild; c; c = c.nextSibling) walk(c);
  }
  // forText: what's inside a textarea or a script is never ours; its attributes
  // (a textarea's placeholder) still are.
  function excluded(el, forText) {
    for (; el && el.nodeType === 1; el = el.parentNode) {
      if ((forText && SKIP_TAGS[el.tagName]) || (el.matches && el.matches(EXCLUDE))) return true;
    }
    return false;
  }
  // Everything the app draws later, as it appears.
  var observer = new MutationObserver(function (recs) {
    for (var i = 0; i < recs.length; i++) {
      var r = recs[i];
      if (r.type === "childList") {
        if (!r.addedNodes.length || excluded(r.target, true)) continue;
        for (var k = 0; k < r.addedNodes.length; k++) walk(r.addedNodes[k]);
      } else if (r.type === "attributes" && !excluded(r.target, false)) {
        fixAttr(r.target, r.attributeName);
      }
    }
  });
  function apply(root) { walk(root || document.documentElement); }

  // Which language: the one you picked (remembered on this device), else this device's.
  function choose(picked) {
    if (picked && AVAILABLE.indexOf(picked) >= 0) return picked;
    var wants = (navigator.languages && navigator.languages.length ? navigator.languages : [navigator.language || "en"]);
    for (var i = 0; i < wants.length; i++) {
      var c = String(wants[i] || "").slice(0, 2).toLowerCase();
      if (c === "en") return "en";
      if (AVAILABLE.indexOf(c) >= 0) return c;
    }
    return "en";
  }
  function setLang(code) {      // remember a choice on this device ("" = automatic)
    try { localStorage.setItem("rp-ui-lang", code || ""); } catch (e) {}
  }

  // Dialogs the app opens with plain strings.
  ["alert", "confirm"].forEach(function (fn) {
    var orig = window[fn];
    if (orig) window[fn] = function (m) { return orig.call(window, tr(m == null ? "" : String(m))); };
  });
  var origPrompt = window.prompt;
  if (origPrompt) window.prompt = function (m, d) { return origPrompt.call(window, tr(m == null ? "" : String(m)), d); };

  var harvesting = false, misses = false, picked = null;
  try {
    harvesting = localStorage.getItem("rp-i18n-harvest") === "1";
    misses = localStorage.getItem("rp-i18n-misses") === "1";      // translate, and note what the catalog lacks
    picked = localStorage.getItem("rp-ui-lang");
  } catch (e) {}
  var lang = choose(picked);
  if (harvesting) { I.harvest = new Set(); I.map = new Map(); I.nums = new Map(); lang = "en"; }
  else if (misses) I.harvest = new Set();
  I.lang = lang;
  var root = document.documentElement;
  function start() {
    apply(root);
    observer.observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ATTRS });
    I.ready = true;
    root.classList.remove("i18n-wait");
  }
  function whenParsed(fn) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn, { once: true });
    else fn();
  }
  if (harvesting) { whenParsed(start); return; }
  if (lang === "en") { I.ready = true; return; }
  root.classList.add("i18n-wait");                  // hidden for a moment: no flash of English
  root.setAttribute("lang", lang === "zh" ? "zh-Hant" : lang);    // our Chinese is Traditional (Taiwan, Hong Kong)
  var gaveUp = setTimeout(function () { root.classList.remove("i18n-wait"); }, 2500);
  fetch("/static/i18n/" + lang + ".json" + (ver ? "?v=" + encodeURIComponent(ver) : ""))
    .then(function (r) { if (!r.ok) throw new Error("no catalog"); return r.json(); })
    .then(function (cat) { load(cat); whenParsed(function () { clearTimeout(gaveUp); start(); }); })
    .catch(function () { I.lang = "en"; root.setAttribute("lang", "en"); clearTimeout(gaveUp); root.classList.remove("i18n-wait"); });
})();
