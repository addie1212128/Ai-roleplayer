#!/usr/bin/env node
/* Patreon tier cover images in LANTERN's look: 460×200 (Patreon's recommended size) plus @2x.
     node scripts/patreon_covers.js [out-folder]          (docs/patreon/ by default)
   Needs Playwright with Chromium. The fonts come from Google Fonts, as in the app. */
"use strict";
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const OUT = path.resolve(process.argv[2] || path.join(__dirname, "..", "docs", "patreon"));
const FONTS = "https://fonts.googleapis.com/css2?family=Cinzel:wght@600;700" +
              "&family=Cormorant+Garamond:ital,wght@1,500;1,600&display=swap";
const LINE = "#cdbbf7";                                  // line art: the app's soft violet
const WOOD = ["#7d68a3", "#68548f", "#5a4880"];
const ICON = { x: 28, y: 30, size: 140 };                // the art's 120×120 box, on the card
const K = ICON.size / 120;
const toCard = ([x, y]) => [ICON.x + x * K, ICON.y + y * K];

// More light with every tier: glow strength and how far it reaches across the card.
const TIERS = [
  { slug: "candle", name: "Candle", tag: "a warm candle in the window", glow: 0.46, reach: 120, art: candle },
  { slug: "lantern-keeper", name: "Lantern Keeper", tag: "keeps a light on", glow: 0.52, reach: 150, art: lantern },
  { slug: "hearth", name: "Hearth", tag: "a fire on the hearth", glow: 0.58, reach: 178, art: hearth },
  { slug: "bonfire", name: "Bonfire", tag: "fuels the fire", glow: 0.65, reach: 214, art: bonfire },
  { slug: "lighthouse", name: "Lighthouse", tag: "the light everyone steers by", glow: 0.58, reach: 250, art: lighthouse },
];

const f2 = (n) => n.toFixed(2);
// A teardrop flame: pointed tip at the top, round bottom resting on (cx, by).
function flamePath(cx, by, h, w, tilt = 0) {
  const r = w / 2, y1 = by - r, tx = cx + tilt, ty = by - h, k = h - r;
  return `M${f2(tx)} ${f2(ty)} C${f2(tx + w * 0.12)} ${f2(by - h * 0.72)} ${f2(cx + r)} ${f2(y1 - k * 0.4)} ${f2(cx + r)} ${f2(y1)} ` +
         `A${f2(r)} ${f2(r)} 0 0 1 ${f2(cx - r)} ${f2(y1)} ` +
         `C${f2(cx - r)} ${f2(y1 - k * 0.4)} ${f2(tx - w * 0.12)} ${f2(by - h * 0.72)} ${f2(tx)} ${f2(ty)} Z`;
}
const flame = (cx, by, h, w, tilt = 0) =>
  `<g filter="url(#glow)"><path d="${flamePath(cx, by, h, w, tilt)}" fill="url(#flame)"/>` +
  `<path d="${flamePath(cx, by - w * 0.08, h * 0.52, w * 0.48, tilt * 0.5)}" fill="#fffbe8" opacity=".92"/></g>`;
const stroke = (w = 2.6) => `fill="none" stroke="${LINE}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"`;

function candle() {
  return { light: [60, 40], svg: `
    <ellipse cx="60" cy="99" rx="30" ry="6.5" fill="rgba(205,187,247,.08)" stroke="${LINE}" stroke-width="2.6"/>
    <path d="M48 61 V93 a3 3 0 0 0 3 3 H69 a3 3 0 0 0 3 -3 V61" fill="rgba(205,187,247,.10)" stroke="${LINE}" stroke-width="2.6" stroke-linejoin="round"/>
    <path d="M48 61 C52 58.5 56 58.5 59 60.5 C61.5 62 63.5 62.2 65 59.8 C66.8 57.6 70 58.2 72 61" ${stroke()}/>
    <path d="M53.5 60.6 V69 a2.2 2.2 0 0 0 4.4 0 V61.4" ${stroke(2.2)}/>
    <path d="M60 60 V53" stroke="#4c3d63" stroke-width="2.2" stroke-linecap="round"/>
    ${flame(60, 54, 27, 12.5, 1.2)}` };
}

function lantern() {
  return { light: [60, 64], svg: `
    <circle cx="60" cy="14" r="5" ${stroke()}/>
    <path d="M60 19 V25" ${stroke()}/>
    <path d="M45 33 C46 27 74 27 75 33 Z" fill="rgba(205,187,247,.14)" stroke="${LINE}" stroke-width="2.6" stroke-linejoin="round"/>
    <path d="M41 33 H79" ${stroke(3)}/>
    <path d="M43 42 C43 37 51 35 60 35 S77 37 77 42 V84 C77 89 69 91 60 91 S43 89 43 84 Z" fill="rgba(205,187,247,.07)" stroke="${LINE}" stroke-width="2.8" stroke-linejoin="round"/>
    <path d="M51 40 V86 M69 40 V86" stroke="${LINE}" stroke-width="1.4" opacity=".35"/>
    <path d="M44 95 H76" ${stroke()}/>
    <path d="M40 100 H80" ${stroke(3)}/>
    ${flame(60, 78, 30, 14, -1.2)}` };
}

function hearth() {
  return { light: [60, 78], svg: `
    <rect x="13" y="25" width="94" height="9" rx="2" fill="rgba(205,187,247,.12)" stroke="${LINE}" stroke-width="2.6"/>
    <path d="M21 34 V99 M99 34 V99" ${stroke()}/>
    <path d="M35 99 V67 A25 25 0 0 1 85 67 V99" fill="rgba(10,6,18,.35)" stroke="${LINE}" stroke-width="2.6" stroke-linejoin="round"/>
    <path d="M27 44 H33 M27 56 H31 M89 48 H93 M87 60 H93 M27 72 H31 M89 76 H93 M27 88 H33 M87 90 H93" stroke="${LINE}" stroke-width="1.6" opacity=".4" stroke-linecap="round"/>
    ${flame(48, 92, 20, 10.5, -2)}
    ${flame(72, 92, 22, 10.5, 2.4)}
    ${flame(60, 91, 34, 15, 1)}
    <path d="M42 95 L76 87" stroke="${WOOD[0]}" stroke-width="7" stroke-linecap="round"/>
    <path d="M45 87 L79 95" stroke="${WOOD[1]}" stroke-width="7" stroke-linecap="round"/>
    <path d="M9 99.5 H111" ${stroke(3)}/>` };
}

function bonfire() {
  return { light: [60, 66], svg: `
    <ellipse cx="60" cy="101" rx="42" ry="6.5" fill="rgba(240,150,80,.16)"/>
    ${flame(44, 92, 30, 14, -5)}
    ${flame(77, 92, 33, 14, 5)}
    ${flame(60, 92, 56, 24, 2.5)}
    <path d="M28 101 L86 82" stroke="${WOOD[0]}" stroke-width="8.5" stroke-linecap="round"/>
    <path d="M34 82 L92 101" stroke="${WOOD[1]}" stroke-width="8.5" stroke-linecap="round"/>
    <path d="M40 103 H80" stroke="${WOOD[2]}" stroke-width="7.5" stroke-linecap="round"/>
    ${flame(60, 95, 18, 10, 0)}`,
    // sparks drifting up out of the fire, across the card
    fx: ([lx, ly], rnd) => {
      let dots = "";
      for (let n = 0; n < 14; n++) {
        const x = lx - 46 + rnd() * 110, y = 12 + rnd() * (ly - 52);
        dots += `<circle cx="${f2(x)}" cy="${f2(y)}" r="${f2(0.7 + rnd() * 1.3)}" opacity="${f2(0.35 + rnd() * 0.6)}"/>`;
      }
      return `<g fill="#ffd690">${dots}</g>`;
    } };
}

function lighthouse() {
  return { light: [60, 37], svg: `
    <path d="M47 98 L52 50 H68 L73 98 Z" fill="rgba(205,187,247,.10)" stroke="${LINE}" stroke-width="2.6" stroke-linejoin="round"/>
    <path d="M50.75 62 H69.25 L70.08 70 H49.92 Z M48.88 80 H71.12 L71.96 88 H48.04 Z" fill="rgba(232,176,106,.38)"/>
    <path d="M57 98 V92 a3 3 0 0 1 6 0 V98" fill="rgba(10,6,18,.4)" stroke="${LINE}" stroke-width="2"/>
    <rect x="47" y="45" width="26" height="5" rx="1" fill="rgba(205,187,247,.14)" stroke="${LINE}" stroke-width="2.4"/>
    <rect x="52.5" y="29" width="15" height="16" rx="2" fill="url(#lamp)" stroke="${LINE}" stroke-width="2.4"/>
    <path d="M50 29 L60 18 L70 29 Z" fill="rgba(205,187,247,.16)" stroke="${LINE}" stroke-width="2.4" stroke-linejoin="round"/>
    <circle cx="60" cy="15.5" r="2" fill="${LINE}"/>
    <circle cx="60" cy="37" r="4.5" fill="#fff4d2" filter="url(#glow)"/>
    <path d="M30 101 C36 93 46 94 50 98 C55 93 64 93 70 98 C76 94 86 95 90 101 Z" fill="rgba(205,187,247,.12)" stroke="${LINE}" stroke-width="2.2" stroke-linejoin="round"/>
    <path d="M10 106 q7 -4.5 14 0 t14 0 t14 0 t14 0 t14 0 t14 0 t14 0" ${stroke(2)} opacity=".55"/>
    <path d="M17 113 q7 -4.5 14 0 t14 0 t14 0 t14 0 t14 0 t14 0" ${stroke(1.8)} opacity=".3"/>`,
    // the lamp's beams sweep across the whole card, behind the words
    fx: ([lx, ly]) => `<defs>
      <linearGradient id="beamR" x1="${f2(lx)}" y1="0" x2="460" y2="0" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#ffe2a8" stop-opacity=".5"/><stop offset=".55" stop-color="#ffd38a" stop-opacity=".12"/><stop offset="1" stop-color="#ffd38a" stop-opacity="0"/></linearGradient>
      <linearGradient id="beamL" x1="${f2(lx)}" y1="0" x2="0" y2="0" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#ffe2a8" stop-opacity=".42"/><stop offset="1" stop-color="#ffd38a" stop-opacity="0"/></linearGradient></defs>
      <polygon points="${f2(lx)},${f2(ly - 4)} 470,${f2(ly - 78)} 470,${f2(ly + 30)} ${f2(lx)},${f2(ly + 4)}" fill="url(#beamR)"/>
      <polygon points="${f2(lx)},${f2(ly - 4)} -10,${f2(ly - 34)} -10,${f2(ly + 20)} ${f2(lx)},${f2(ly + 4)}" fill="url(#beamL)"/>` };
}

const DEFS = `<defs>
  <linearGradient id="flame" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#fff3cc"/><stop offset=".34" stop-color="#ffd07a"/><stop offset=".72" stop-color="#f39a47"/><stop offset="1" stop-color="#e0662c"/></linearGradient>
  <radialGradient id="lamp" cx=".5" cy=".55" r=".6">
    <stop offset="0" stop-color="#fff6d8"/><stop offset=".55" stop-color="#ffc56f"/><stop offset="1" stop-color="#e98a3c"/></radialGradient>
  <filter id="glow" x="-80%" y="-80%" width="260%" height="260%">
    <feGaussianBlur stdDeviation="3.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
</defs>`;

function mulberry32(a) {                                  // small seeded random, so stars stay put
  return () => { a |= 0; a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

function page(t, i) {
  const art = t.art();
  const [gx, gy] = toCard(art.light);
  const rnd = mulberry32(7 + i * 101);
  let stars = "";
  for (let n = 0; n < 48; n++) {
    const x = rnd() * 460, y = rnd() * 200, r = 0.35 + rnd() * 0.85, o = 0.16 + rnd() * 0.5;
    if (Math.hypot(x - gx, y - gy) < t.reach * 0.62) continue;          // no stars inside the glow
    if (x > 176 && x < 446 && y > 34 && y < 166) continue;              // nor behind the words
    stars += `<circle cx="${f2(x)}" cy="${f2(y)}" r="${f2(r)}" opacity="${f2(o)}"/>`;
  }
  const fx = art.fx ? art.fx([gx, gy], rnd) : "";
  const g = t.glow, R = t.reach;
  return `<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="${FONTS}"><style>
  html,body{margin:0;background:#0b0813}
  .card{position:relative;width:460px;height:200px;overflow:hidden;background:
    radial-gradient(circle at ${f2(gx)}px ${f2(gy)}px, rgba(255,198,122,${g}) 0, rgba(242,140,68,${f2(g * 0.5)}) ${f2(R * 0.26)}px,
      rgba(150,72,176,${f2(g * 0.22)}) ${f2(R * 0.6)}px, rgba(0,0,0,0) ${R}px),
    radial-gradient(ellipse 360px 230px at 100% 0%, rgba(122,92,240,.26), rgba(0,0,0,0) 70%),
    radial-gradient(ellipse 320px 210px at 92% 112%, rgba(152,70,218,.20), rgba(0,0,0,0) 70%),
    linear-gradient(135deg,#181028 0%,#0e0918 58%,#0a0711 100%)}
  svg.layer{position:absolute;left:0;top:0}
  .art{position:absolute;left:${ICON.x}px;top:${ICON.y}px;width:${ICON.size}px;height:${ICON.size}px;overflow:visible}
  .frame{position:absolute;inset:8px;border:1px solid rgba(232,176,106,.30);border-radius:12px}
  .text{position:absolute;left:186px;right:30px;top:50%;transform:translateY(-50%)}
  .over{font:600 10.5px/1 "Cinzel",Georgia,serif;letter-spacing:.3em;color:#b9a0f2;margin-bottom:10px;white-space:nowrap}
  .name{font:700 31px/1.05 "Cinzel",Georgia,serif;letter-spacing:.05em;text-transform:uppercase;color:#f6f0ff;
    white-space:nowrap;text-shadow:0 0 18px rgba(255,200,130,.28)}
  .rule{display:flex;align-items:center;gap:7px;margin:11px 0 8px;width:150px;color:#e8b06a;font-size:10px}
  .rule i{flex:1;height:1px;background:linear-gradient(90deg,rgba(232,176,106,.8),rgba(232,176,106,0))}
  .tag{font:italic 600 19px/1.25 "Cormorant Garamond",Georgia,serif;color:#dccff5}
</style></head><body><div class="card">
  <svg class="layer" width="460" height="200" viewBox="0 0 460 200"><g fill="#efe6ff">${stars}</g>${fx}</svg>
  <svg class="art" viewBox="0 0 120 120">${DEFS}${art.svg}</svg>
  <div class="frame"></div>
  <div class="text"><div class="over">KEEP THE LANTERN LIT</div><div class="name" id="name">${t.name}</div>
    <div class="rule"><b>✦</b><i></i></div><div class="tag">${t.tag}</div></div>
</div></body></html>`;
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch();
  for (const [i, t] of TIERS.entries()) {
    for (const scale of [1, 2]) {
      const ctx = await browser.newContext({ viewport: { width: 460, height: 200 }, deviceScaleFactor: scale });
      const pg = await ctx.newPage();
      await pg.setContent(page(t, i), { waitUntil: "networkidle" });
      await pg.evaluate(async () => {                     // shrink a long name until it fits
        await document.fonts.ready;
        const el = document.getElementById("name");
        let s = parseFloat(getComputedStyle(el).fontSize);
        while (el.scrollWidth > el.clientWidth && s > 16) { s -= 0.5; el.style.fontSize = s + "px"; }
      });
      await pg.screenshot({ path: path.join(OUT, `patreon-tier-${t.slug}${scale === 2 ? "@2x" : ""}.png`) });
      await ctx.close();
    }
  }
  await browser.close();
  console.log("saved to", OUT);
})();
