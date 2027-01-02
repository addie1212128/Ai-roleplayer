// AI Roleplayer — front-end. Vanilla JS, no build step.
// The server owns story state and assembles the prompt; this client sends
// actions (send/regenerate/swipe/continue), streams the reply, and re-syncs
// from the server after each turn so the two never clobber each other.

const $ = (s) => document.querySelector(s);

const state = {
  characters: [], stories: [], personas: [], lorebooks: [], items: [], groups: [], locations: [], samplerPresets: [], voices: [],
  story: null, model: null,
  streaming: false, abort: null,
  editingCharId: null, editingPersonaId: null, editingLoreId: null,
  editingCharImage: null, editingCharVoice: null, loreDraft: null, tts: false, ttsServer: false,
  storyQuery: "", storyTag: "", activeWorld: "",
};

const prefs = {
  get model() { return localStorage.getItem("rp_model") || ""; },
  set model(v) { try { localStorage.setItem("rp_model", v); } catch {} },
};

// ---------- API ----------
// Access token (only present when the server was bound beyond loopback). Captured
// from ?token=… on first load, kept in sessionStorage, sent on every /api call.
const TOKEN = (() => {
  try {
    const u = new URLSearchParams(location.search).get("token");
    if (u) { sessionStorage.setItem("rp_token", u); return u; }
    return sessionStorage.getItem("rp_token") || "";
  } catch { return ""; }
})();
function authH(h) { return TOKEN ? { ...(h || {}), "X-RP-Token": TOKEN } : (h || {}); }
function tokenQ() { return TOKEN ? ("?token=" + encodeURIComponent(TOKEN)) : ""; }

// Discretion that has to hold from the very first paint (Preferences › Privacy &
// lock): a neutral tab title — and the app lock, whose "locked" (423) answer can
// come back from any call. The server enforces the lock; this only shows the PIN.
const DISCREET_TITLE = "Notes";
const NEUTRAL_ICON = "data:image/svg+xml," + encodeURIComponent("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>" +
  "<rect x='6' y='4' width='20' height='24' rx='3' fill='#d6d6d6'/><path d='M11 11h10M11 16h10M11 21h6' stroke='#9a9a9a' " +
  "stroke-width='2' stroke-linecap='round'/></svg>");
function _flag(k, dflt) { try { const v = localStorage.getItem(k); return v == null ? dflt : v === "1"; } catch { return dflt; } }
function _setFlag(k, on) { try { localStorage.setItem(k, on ? "1" : "0"); } catch {} }
let _lastTitle = "LANTERN";
let _titleCount = 0;   // unread check-ins: "(2) LANTERN" (never with a discreet title)
function setTitle(t) { _lastTitle = t || "LANTERN"; document.title = _flag("rp-discreet", false) ? DISCREET_TITLE : (_titleCount ? `(${_titleCount}) ` : "") + _lastTitle; }
if (_flag("rp-discreet", false)) document.title = DISCREET_TITLE;
const _rawFetch = window.fetch.bind(window);
window.fetch = async (input, init) => {
  const r = await _rawFetch(input, init);
  if (r.status === 423) {
    const u = typeof input === "string" ? input : ((input && input.url) || "");
    if (u.includes("/api/")) { try { showLockScreen(); } catch (e) { /* the page is still starting */ } }
  }
  return r;
};

async function jget(u) { const r = await fetch(u, { headers: authH() }); if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText); return r.json(); }
async function jsend(u, method, body) {
  const r = await fetch(u, { method, headers: authH({ "Content-Type": "application/json" }), body: body != null ? JSON.stringify(body) : undefined });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}
const api = {
  models: () => jget("/api/models"),
  presets: (m) => jget("/api/presets?model=" + encodeURIComponent(m || "")),
  me: () => jget("/api/me"),
  prefs: () => jget("/api/prefs"),
  savePrefs: (patch) => jsend("/api/prefs", "PUT", patch),
  lockSet: (pin, password, idle) => jsend("/api/lock", "POST", { pin, password, idle }),
  lockIdle: (idle) => jsend("/api/lock", "PUT", { idle }),
  lockDisable: (password) => jsend("/api/lock/disable", "POST", { password }),
  lockEngage: () => jsend("/api/lock/engage", "POST"),
  deleteAccount: (password, confirm) => jsend("/api/account/delete", "POST", { password, confirm }),
  charMemory: (cid) => jget(`/api/characters/${encodeURIComponent(cid)}/memory`),
  paintPortrait: (cid) => jsend(`/api/characters/${encodeURIComponent(cid)}/portrait`, "POST"),
  paintCover: (sid) => jsend(`/api/stories/${encodeURIComponent(sid)}/cover`, "POST"),
  paintMissing: () => jsend("/api/art/missing", "POST"),
  repaintCovers: () => jsend("/api/art/repaint-covers", "POST"),
  addCharFact: (cid, body) => jsend(`/api/characters/${encodeURIComponent(cid)}/memory`, "POST", body),
  editCharFact: (cid, key, patch) => jsend(`/api/characters/${encodeURIComponent(cid)}/memory`, "PATCH", { key, ...patch }),
  forgetCharFact: (cid, key) => jsend(`/api/characters/${encodeURIComponent(cid)}/memory/forget`, "POST", { key }),
  signup: (b) => jsend("/api/signup", "POST", b),
  login: (b) => jsend("/api/login", "POST", b),
  logout: () => jsend("/api/logout", "POST"),
  createInvite: () => jsend("/api/invites", "POST"),
  listInvites: () => jget("/api/invites"),
  revokeInvite: (code) => jsend(`/api/invites/${encodeURIComponent(code)}/revoke`, "POST"),
  signupStatus: () => jget("/api/admin/signup"),
  setSignup: (body) => jsend("/api/admin/signup", "POST", body),
  adminUsers: () => jget("/api/admin/users"),
  suspendUser: (id, suspended) => jsend(`/api/admin/users/${id}/suspend`, "POST", { suspended }),
  setContent: (id, allowed) => jsend(`/api/admin/users/${id}/content`, "POST", { allowed }),
  peekWorld: (id) => jget(`/api/admin/users/${id}/world`),
  adminContacts: () => jget("/api/admin/contacts"),
  markContactRead: (id) => jsend(`/api/admin/contacts/${encodeURIComponent(id)}/read`, "POST"),
  deleteContact: (id) => jsend(`/api/admin/contacts/${encodeURIComponent(id)}`, "DELETE"),
  replyContact: (id, body) => jsend(`/api/admin/contacts/${encodeURIComponent(id)}/reply`, "POST", body),
  moveContact: (id, folder) => jsend(`/api/admin/contacts/${encodeURIComponent(id)}/folder`, "POST", { folder }),
  replyTakedown: (id, body) => jsend(`/api/admin/takedowns/${encodeURIComponent(id)}/reply`, "POST", body),
  adminShare: () => jget("/api/admin/share"),
  adminShareHide: (id) => jsend(`/api/admin/share/${encodeURIComponent(id)}/hide`, "POST"),
  // profiles & social (account page)
  myProfile: () => jget("/api/profile"),
  editProfile: (b) => jsend("/api/profile", "PUT", b),
  changePassword: (current, newpw) => jsend("/api/account/password", "POST", { current, new: newpw }),
  adminSetPassword: (uid, newpw) => jsend(`/api/admin/users/${uid}/password`, "POST", { new: newpw }),
  uploadProfilePhoto: (data_b64, ext) => jsend("/api/profile/photo", "POST", { data_b64, ext }),
  clearProfilePhoto: () => jsend("/api/profile/photo", "DELETE"),
  searchUsers: (q) => jget(`/api/users?q=${encodeURIComponent(q || "")}`),
  userProfile: (u) => jget(`/api/users/${encodeURIComponent(u)}`),
  followersOf: (u) => jget(`/api/users/${encodeURIComponent(u)}/followers`),
  followingOf: (u) => jget(`/api/users/${encodeURIComponent(u)}/following`),
  follow: (u) => jsend(`/api/users/${encodeURIComponent(u)}/follow`, "POST"),
  unfollow: (u) => jsend(`/api/users/${encodeURIComponent(u)}/follow`, "DELETE"),
  blockUser: (u) => jsend(`/api/users/${encodeURIComponent(u)}/block`, "POST"),
  unblockUser: (u) => jsend(`/api/users/${encodeURIComponent(u)}/block`, "DELETE"),
  reportUser: (u, reason) => jsend(`/api/users/${encodeURIComponent(u)}/report`, "POST", { reason }),
  adminUserReports: () => jget("/api/admin/user-reports"),
  adminSafety: () => jget("/api/admin/safety"),
  takedownRemove: (id, location) => jsend(`/api/admin/takedowns/${encodeURIComponent(id)}/remove`, "POST", { location: location || "" }),
  takedownStatus: (id, status, note) => jsend(`/api/admin/takedowns/${encodeURIComponent(id)}/status`, "POST", { status, note: note || "" }),
  ageReview: (uid, action, note) => jsend(`/api/admin/age-reviews/${encodeURIComponent(uid)}`, "POST", { action, note: note || "" }),
  notifications: () => jget("/api/notifications"),
  markNotifsRead: () => jsend("/api/notifications/read", "POST"),
  favorites: () => jget("/api/favorites"),
  addFavorite: (kind, ref_id) => jsend("/api/favorites", "POST", { kind, ref_id }),
  removeFavorite: (kind, ref_id) => jsend(`/api/favorites/${kind}/${encodeURIComponent(ref_id)}`, "DELETE"),
  characters: () => jget("/api/characters"),
  saveCharacter: (c) => jsend(c.id ? `/api/characters/${c.id}` : "/api/characters", c.id ? "PUT" : "POST", c),
  deleteCharacter: (id) => fetch(`/api/characters/${id}`, { method: "DELETE", headers: authH() }),
  duplicateCharacter: (id) => jsend(`/api/characters/${id}/duplicate`, "POST", {}),
  importCharacter: (filename, data_b64) => jsend("/api/characters/import", "POST", { filename, data_b64 }),
  setAvatar: (cid, data_b64, ext) => jsend(`/api/characters/${cid}/avatar`, "POST", { data_b64, ext }),
  clearAvatarImg: (cid) => fetch(`/api/characters/${cid}/avatar`, { method: "DELETE", headers: authH() }),
  setVoice: (cid, data_b64, ext) => jsend(`/api/characters/${cid}/voice`, "POST", { data_b64, ext }),
  clearVoice: (cid) => fetch(`/api/characters/${cid}/voice`, { method: "DELETE", headers: authH() }),
  ttsStatus: () => jget("/api/tts/status"),
  imagesStatus: () => jget("/api/images/status"),
  imagesGallery: () => jget("/api/images/gallery"),
  imagesCreate: (body) => jsend("/api/images/create", "POST", body),
  imagesDelete: (id) => jsend(`/api/images/gallery/${encodeURIComponent(id)}`, "DELETE"),
  voices: () => jget("/api/voices"),
  createVoice: (body) => jsend("/api/voices", "POST", body),
  editVoice: (vid, body) => jsend(`/api/voices/${vid}`, "PUT", body),
  deleteVoice: (vid) => jsend(`/api/voices/${vid}`, "DELETE"),
  stories: () => jget("/api/stories"),
  getStory: (id) => jget(`/api/stories/${id}`),
  createStory: (s) => jsend("/api/stories", "POST", s),
  importStory: (filename, data_b64) => jsend("/api/stories/import", "POST", { filename, data_b64 }),
  listStarters: () => jget("/api/starters"),
  startStarter: (id) => jsend(`/api/starters/${id}/start`, "POST"),
  listShared: () => jget("/api/share"),
  shareCreators: (period) => jget("/api/share/creators?period=" + encodeURIComponent(period || "week")),
  publishShare: (body) => jsend("/api/share", "POST", body),
  cloneShare: (id) => jsend(`/api/share/${id}/clone`, "POST"),
  rulecards: () => jget("/api/rulecards"),
  saveRulecard: (c) => jsend(c.id ? `/api/rulecards/${c.id}` : "/api/rulecards", c.id ? "PUT" : "POST", c),
  deleteRulecard: (id) => jsend(`/api/rulecards/${id}`, "DELETE"),
  playRule: (sid, cardId) => jsend(`/api/stories/${sid}/rules`, "POST", { card_id: cardId }),
  momentLine: (text, model) => jsend("/api/moment-line", "POST", { text, model: model || "" }),
  liftRule: (sid, playId) => jsend(`/api/stories/${sid}/rules/${playId}`, "DELETE"),
  unpublishShare: (id) => fetch(`/api/share/${id}`, { method: "DELETE", headers: authH() }),
  reportShare: (id, reason) => jsend(`/api/share/${id}/report`, "POST", { reason }),
  deleteStory: (id) => fetch(`/api/stories/${id}`, { method: "DELETE", headers: authH() }),
  storyMeta: (id, patch) => jsend(`/api/stories/${id}/meta`, "PUT", patch),
  setBackground: (id, data_b64, ext) => jsend(`/api/stories/${id}/background`, "POST", { data_b64, ext }),
  clearBackground: (id) => fetch(`/api/stories/${id}/background`, { method: "DELETE", headers: authH() }),
  memories: (id) => jget(`/api/stories/${id}/memories`),
  addStoryMemory: (id, text) => jsend(`/api/stories/${id}/memories`, "POST", { text }),
  updateStoryMemory: (id, mid, patch) => jsend(`/api/stories/${id}/memories/${mid}`, "PUT", patch),
  deleteStoryMemory: (id, mid) => fetch(`/api/stories/${id}/memories/${mid}`, { method: "DELETE", headers: authH() }),
  addCharMemory: (cid, text) => jsend(`/api/characters/${cid}/memories`, "POST", { text }),
  updateCharMemory: (cid, mid, patch) => jsend(`/api/characters/${cid}/memories/${mid}`, "PUT", patch),
  deleteCharMemory: (cid, mid) => fetch(`/api/characters/${cid}/memories/${mid}`, { method: "DELETE", headers: authH() }),
  relationship: (id) => jget(`/api/stories/${id}/relationship`),
  setRelationship: (id, patch) => jsend(`/api/stories/${id}/relationship`, "PUT", patch),
  saveChapter: (id, label) => jsend(`/api/stories/${id}/chapter`, "POST", { label: label || "" }),
  vault: () => jget("/api/vault"),
  reindexVault: () => jsend("/api/vault/reindex", "POST"),
  exportWorld: (body) => jsend("/api/vault/export-world", "POST", body || {}),
  objectives: (id) => jget(`/api/stories/${id}/objectives`),
  addObjective: (id, text) => jsend(`/api/stories/${id}/objectives`, "POST", { text }),
  updateObjective: (id, oid, patch) => jsend(`/api/stories/${id}/objectives/${oid}`, "PUT", patch),
  deleteObjective: (id, oid) => fetch(`/api/stories/${id}/objectives/${oid}`, { method: "DELETE", headers: authH() }),
  listBranches: (id) => jget(`/api/stories/${id}/branches`),
  saveBranch: (id, name) => jsend(`/api/stories/${id}/branches`, "POST", { name }),
  restoreBranch: (id, bid) => jsend(`/api/stories/${id}/branches/${bid}/restore`, "POST"),
  deleteBranch: (id, bid) => fetch(`/api/stories/${id}/branches/${bid}`, { method: "DELETE", headers: authH() }),
  editMessage: (id, idx, content) => jsend(`/api/stories/${id}/message/${idx}`, "PUT", { content }),
  selectSwipe: (id, idx, swipe_id) => jsend(`/api/stories/${id}/message/${idx}/swipe`, "PUT", { swipe_id }),
  deleteFrom: (id, idx) => fetch(`/api/stories/${id}/message/${idx}`, { method: "DELETE", headers: authH() }),
  keepPartial: (id, body) => jsend(`/api/stories/${id}/keep`, "POST", body),
  personas: () => jget("/api/personas"),
  savePersona: (p) => jsend(p.id ? `/api/personas/${p.id}` : "/api/personas", p.id ? "PUT" : "POST", p),
  deletePersona: (id) => fetch(`/api/personas/${id}`, { method: "DELETE", headers: authH() }),
  lorebooks: () => jget("/api/lorebooks"),
  saveLorebook: (b) => jsend(b.id ? `/api/lorebooks/${b.id}` : "/api/lorebooks", b.id ? "PUT" : "POST", b),
  deleteLorebook: (id) => fetch(`/api/lorebooks/${id}`, { method: "DELETE", headers: authH() }),
  items: () => jget("/api/items"),
  saveItem: (it) => jsend(it.id ? `/api/items/${it.id}` : "/api/items", it.id ? "PUT" : "POST", it),
  deleteItem: (id) => fetch(`/api/items/${id}`, { method: "DELETE", headers: authH() }),
  locations: () => jget("/api/locations"),
  saveLocation: (lo) => jsend(lo.id ? `/api/locations/${lo.id}` : "/api/locations", lo.id ? "PUT" : "POST", lo),
  deleteLocation: (id) => fetch(`/api/locations/${id}`, { method: "DELETE", headers: authH() }),
  groups: () => jget("/api/groups"),
  saveGroup: (g) => jsend(g.id ? `/api/groups/${g.id}` : "/api/groups", g.id ? "PUT" : "POST", g),
  deleteGroup: (id) => fetch(`/api/groups/${id}`, { method: "DELETE", headers: authH() }),
  samplerPresets: () => jget("/api/sampler_presets"),
  saveSamplerPreset: (p) => jsend(p.id ? `/api/sampler_presets/${p.id}` : "/api/sampler_presets", p.id ? "PUT" : "POST", p),
  deleteSamplerPreset: (id) => fetch(`/api/sampler_presets/${id}`, { method: "DELETE", headers: authH() }),
};

// ---------- helpers ----------
function escapeHtml(s) { return (s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function formatContent(s) {
  return escapeHtml(s)
    // A veil / fade-to-black is a scene break, not words in a bubble.
    .replace(/(^|\n)[ \t]*\[fade to black(?:\s*[:\-—–]\s*([^\]\n]{1,80}))?\][ \t]*(?:\n|$)/gi, (m0, pre, label) =>
      `${pre}<span class="scene-break"><span>fade to black</span>${label ? `<span class="sb-label">${label.trim()}</span>` : ""}</span>`)
    .replace(/(^|\n)[ \t]*(?:\*[ \t]*){3,}(?:\n|$)/g, (m0, pre) =>
      `${pre}<span class="scene-break"><span class="sr-only">Scene break</span></span>`)
    .replace(/\(\(\s*([\s\S]+?)\s*\)\)/g, '<span class="thought">($1)</span>')  // ((inner thoughts))
    .replace(/\*([^*]+)\*/g, "<em>$1</em>");                                       // *actions*
}
function stripThink(s) {
  s = (s || "").replace(/<think(?:ing)?>[\s\S]*?<\/think(?:ing)?>/gi, "");
  const low = s.toLowerCase();
  if (low.includes("<think>") && !low.includes("</think>")) s = s.slice(0, low.indexOf("<think>"));
  return s;
}
function estTokens(s) { return Math.ceil((s || "").length / 4); }
function currentCharacter() { return state.story ? state.characters.find((c) => c.id === state.story.character_id) : null; }
function isGroupStory() { return !!(state.story && state.story.member_ids && state.story.member_ids.length); }
function msgCharacter(m) { return (m && m.char_id) ? state.characters.find((c) => c.id === m.char_id) : null; }
function groupMembers() { return isGroupStory() ? state.story.member_ids.map((id) => state.characters.find((c) => c.id === id)).filter(Boolean) : []; }
function avatarHtml(entity, fallback = "🎭") {
  if (entity && entity.avatar_image) return `<img class="av" src="${escapeHtml(_imgv(entity.avatar_image, entity.avatar_v))}" alt="" />`;
  return escapeHtml((entity && entity.avatar) || fallback);
}
// A new image can land at the same path (a repaint), so its version goes on the URL.
function _imgv(url, v) { return v ? `${url}${String(url).includes("?") ? "&" : "?"}v=${encodeURIComponent(v)}` : url; }
// Where a character is shown as art (cards, profile, chat), they always get a
// portrait: their own image, else one painted here in the house style.
function portraitHtml(ch) {
  if (ch && ch.avatar_image) return `<img class="av" src="${escapeHtml(_imgv(ch.avatar_image, ch.avatar_v))}" alt="" />`;
  return `<img class="av av-art" src="${portraitArtUrl(ch || {})}" alt="" />`;
}
function portraitSrc(ch) { return ch && ch.avatar_image ? _imgv(ch.avatar_image, ch.avatar_v) : portraitArtUrl(ch || {}); }
// ---------- text to speech ----------
// Two voices: the browser's built-in Web Speech API (device voices, always on),
// and — when the operator has set up a GPU voice service — server-side cloned
// voices (a custom voice per character). The 🔊 button is a play/stop toggle for
// whichever path is active; clicking it again stops. The server path falls back
// to the browser voice if the pod is unreachable.
let _ttsBtn = null;     // the per-message button currently in its "stop" state
let _ttsAudio = null;   // <audio> element for the server path, while it plays
let _ttsAbort = null;   // AbortController for an in-flight /api/tts request
const _ttsCache = new Map();      // "charId|text" -> blob URL (skip re-synth on replay)
const _TTS_CACHE_MAX = 16;

function cleanForTTS(text) {
  return (text || "").replace(/\*([^*]+)\*/g, "$1").replace(/[*_`#>~]/g, "").trim();
}
function ttsAvailable() { return state.ttsServer || ("speechSynthesis" in window); }
function _ttsServerPref() { try { return localStorage.getItem("rp_tts_server") !== "0"; } catch (e) { return true; } }
function ttsServerOn() { return !!state.ttsServer && _ttsServerPref(); }
function _ttsCachePut(key, url) {
  _ttsCache.set(key, url);
  while (_ttsCache.size > _TTS_CACHE_MAX) {
    const oldKey = _ttsCache.keys().next().value;
    const u = _ttsCache.get(oldKey); _ttsCache.delete(oldKey);
    try { URL.revokeObjectURL(u); } catch (e) {}
  }
}
function _ttsVoice() {
  try {
    const want = localStorage.getItem("rp_tts_voice");
    if (!want) return null;
    return (window.speechSynthesis.getVoices() || []).find((v) => v.voiceURI === want || v.name === want) || null;
  } catch (e) { return null; }
}
function _ttsRate() { try { const r = parseFloat(localStorage.getItem("rp_tts_rate")); return (r >= 0.5 && r <= 2) ? r : 1; } catch (e) { return 1; } }

// Reset a 🔊/▶ button to its resting glyph (buttons stash it in data-idle).
function _resetTtsBtn(b) { if (b) { b.textContent = b.dataset.idle || "🔊"; b.title = b.dataset.idleTitle || "Read aloud"; } }

// Stop whatever is playing or loading (either path) and reset the active button.
function stopSpeaking() {
  try { if ("speechSynthesis" in window) window.speechSynthesis.cancel(); } catch {}
  if (_ttsAbort) { try { _ttsAbort.abort(); } catch {} _ttsAbort = null; }
  if (_ttsAudio) { try { _ttsAudio.pause(); } catch {} _ttsAudio = null; }
  if (_ttsBtn) { _resetTtsBtn(_ttsBtn); _ttsBtn = null; }
}

// Speak `text`. `btnEl` (the button that triggered it) becomes a stop toggle and
// shows ⏳/⏹ while active; `charId` picks that character's cloned voice (server path).
function speak(text, btnEl, charId) {
  if (btnEl && _ttsBtn === btnEl) { stopSpeaking(); return; }   // same button → stop
  stopSpeaking();
  const clean = cleanForTTS(text);
  if (!clean) return;
  if (ttsServerOn()) { _speakServer(clean, btnEl, charId); return; }
  _speakBrowser(clean, btnEl);
}

// The browser's voice for the story's language: your chosen voice if it speaks it,
// else the first voice that does (an English voice reading Spanish sounds wrong).
function _voiceForLang(u, chosen) {
  const lang = textLang(u.text);
  if (!lang || lang === "en") { if (chosen) u.voice = chosen; return; }
  u.lang = _LANG_TAG[lang] || lang;
  if (chosen && String(chosen.lang || "").toLowerCase().startsWith(lang)) { u.voice = chosen; return; }
  try {
    const v = speechSynthesis.getVoices().find((x) => String(x.lang || "").toLowerCase().startsWith(lang));
    if (v) u.voice = v;
  } catch (e) {}
}
function _speakBrowser(clean, btnEl) {
  if (!("speechSynthesis" in window)) return;
  try {
    const u = new SpeechSynthesisUtterance(clean);
    _voiceForLang(u, _ttsVoice());
    u.rate = _ttsRate();
    if (btnEl) {
      _ttsBtn = btnEl; btnEl.textContent = "⏹"; btnEl.title = "Stop reading";
      const restore = () => { if (_ttsBtn === btnEl) { _resetTtsBtn(btnEl); _ttsBtn = null; } };
      u.onend = restore; u.onerror = restore;
    }
    window.speechSynthesis.speak(u);
  } catch {}
}

async function _speakServer(clean, btnEl, charId) {
  const key = (charId || "") + "|" + clean;
  if (btnEl) { _ttsBtn = btnEl; btnEl.textContent = "⏳"; btnEl.title = "Loading… (click to stop)"; }
  let url = _ttsCache.get(key);
  if (!url) {
    try {
      _ttsAbort = new AbortController();
      const res = await fetch("/api/tts", {
        method: "POST",
        headers: authH({ "Content-Type": "application/json" }),
        body: JSON.stringify({ text: clean, character_id: charId || null, language: textLang(clean) || null }),
        signal: _ttsAbort.signal,
      });
      _ttsAbort = null;
      if (!res.ok) throw new Error("tts " + res.status);
      url = URL.createObjectURL(await res.blob());
      _ttsCachePut(key, url);
    } catch (e) {
      _ttsAbort = null;
      if (e && e.name === "AbortError") return;               // user stopped it mid-load
      if (_ttsBtn === btnEl) { _resetTtsBtn(btnEl); _ttsBtn = null; }
      _speakBrowser(clean, btnEl);                            // pod asleep → browser voice
      return;
    }
  }
  if (btnEl && _ttsBtn !== btnEl) return;    // user started/stopped something else while loading
  const audio = new Audio(url);
  _ttsAudio = audio;
  if (btnEl) { btnEl.textContent = "⏹"; btnEl.title = "Stop reading"; }
  const done = () => {
    if (_ttsAudio === audio) _ttsAudio = null;
    if (btnEl && _ttsBtn === btnEl) { _resetTtsBtn(btnEl); _ttsBtn = null; }
  };
  audio.onended = done; audio.onerror = done;
  audio.play().catch(() => done());
}

// Voice + speed picker (Settings). Device-local (localStorage); voices come from
// the browser/OS so the list varies per device and loads asynchronously.
function _populateTtsVoices() {
  const sel = $("#s-tts-voice"); if (!sel || !("speechSynthesis" in window)) return;
  const voices = window.speechSynthesis.getVoices() || [];
  let saved = ""; try { saved = localStorage.getItem("rp_tts_voice") || ""; } catch (e) {}
  sel.innerHTML = `<option value="">Default voice</option>` +
    voices.map((v) => `<option value="${escapeHtml(v.voiceURI)}">${escapeHtml(v.name)}${v.lang ? " (" + escapeHtml(v.lang) + ")" : ""}</option>`).join("");
  sel.value = saved;
  const rate = $("#s-tts-rate"), out = $("#s-tts-rate-val");
  const r = _ttsRate();
  if (rate) rate.value = r;
  if (out) out.textContent = r.toFixed(1) + "×";
}

// ----- voice library (named, reusable cloned voices) -----
async function refreshVoices() {
  try { state.voices = await api.voices(); } catch (e) { state.voices = []; }
  populateVoiceSelect();
}
function populateVoiceSelect(selectedId) {
  const sel = $("#c-voice"); if (!sel) return;
  const cur = selectedId != null ? selectedId : sel.value;
  sel.innerHTML = `<option value="">Use the default voice</option>` +
    state.voices.map((v) => `<option value="${escapeHtml(v.id)}">${escapeHtml(v.name)}${v.default ? " ⭐" : ""}</option>`).join("");
  sel.value = cur || "";
}

// Play a sample line in a specific library voice (empty vid = the ⭐ default).
async function previewVoice(vid, btnEl) {
  if (!state.ttsServer) { showToast("Turn on server voices first (Settings → 🔊 Read aloud)."); return; }
  if (btnEl && _ttsBtn === btnEl) { stopSpeaking(); return; }
  stopSpeaking();
  if (btnEl) { _ttsBtn = btnEl; if (!btnEl.dataset.idle) { btnEl.dataset.idle = btnEl.textContent || "▶"; btnEl.dataset.idleTitle = btnEl.title || "Preview"; } btnEl.textContent = "⏳"; btnEl.title = "Loading… (click to stop)"; }
  try {
    _ttsAbort = new AbortController();
    const res = await fetch("/api/tts", {
      method: "POST", headers: authH({ "Content-Type": "application/json" }),
      body: JSON.stringify({ text: "This is how this voice sounds in a scene.", voice_id: vid || null }),
      signal: _ttsAbort.signal,
    });
    _ttsAbort = null;
    if (!res.ok) throw new Error("tts " + res.status);
    const url = URL.createObjectURL(await res.blob());
    if (btnEl && _ttsBtn !== btnEl) return;
    const audio = new Audio(url); _ttsAudio = audio;
    if (btnEl) btnEl.textContent = "⏹";
    const done = () => { if (_ttsAudio === audio) _ttsAudio = null; if (btnEl && _ttsBtn === btnEl) { _resetTtsBtn(btnEl); _ttsBtn = null; } };
    audio.onended = done; audio.onerror = done; audio.play().catch(() => done());
  } catch (e) {
    _ttsAbort = null;
    if (e && e.name === "AbortError") return;
    if (btnEl && _ttsBtn === btnEl) { _resetTtsBtn(btnEl); _ttsBtn = null; }
    showToast("Couldn't play — is the voice service up?");
  }
}

// Add-a-voice flow: name it, pick a clip, create the library voice, then cb(voice).
let _pendingVoiceCb = null, _pendingVoiceName = "";
function startAddVoice(cb) {
  const name = prompt("Name this voice (e.g. 'Gravelly man'):", "");
  if (name === null) return;
  _pendingVoiceName = (name || "").trim() || "Voice";
  _pendingVoiceCb = cb || null;
  const f = $("#voice-file"); f.value = ""; f.click();
}

function openVoicesModal() { renderVoicesList(); $("#voices-modal").classList.remove("hidden"); }
function closeVoicesModal() { $("#voices-modal").classList.add("hidden"); stopSpeaking(); }
function renderVoicesList() {
  const box = $("#voices-list"); if (!box) return;
  if (!state.voices.length) { box.innerHTML = `<p class="hint">No voices yet. Add one below — a clean ~10-second clip of the voice you want.</p>`; return; }
  box.innerHTML = "";
  const mk = (label, title, fn, idle) => { const b = document.createElement("button"); b.type = "button"; b.className = "ghost"; b.textContent = label; b.title = title; if (idle) b.dataset.idle = idle; b.onclick = fn; return b; };
  state.voices.forEach((v) => {
    const row = document.createElement("div");
    row.style.cssText = "display:flex; align-items:center; gap:8px; padding:6px 0; border-bottom:1px solid rgba(128,128,128,0.25)";
    const star = mk(v.default ? "⭐" : "☆", v.default ? "Default voice" : "Set as the default", async () => {
      try { await api.editVoice(v.id, { default: !v.default }); await refreshVoices(); renderVoicesList(); } catch (e) { alert("Couldn't update: " + (e.message || e)); }
    });
    const name = document.createElement("span"); name.textContent = v.name + (v.default ? "  (default)" : ""); name.style.cssText = "flex:1";
    const prev = mk("▶", "Preview", () => previewVoice(v.id, prev), "▶");
    const ren = mk("✎", "Rename", async () => {
      const n = prompt("Rename voice:", v.name); if (n === null) return;
      try { await api.editVoice(v.id, { name: n }); await refreshVoices(); renderVoicesList(); } catch (e) { alert("Couldn't rename: " + (e.message || e)); }
    });
    const del = mk("🗑", "Delete", async () => {
      if (!confirm(`Delete voice "${v.name}"? Characters using it fall back to the default.`)) return;
      try { await api.deleteVoice(v.id); await refreshVoices(); renderVoicesList(); } catch (e) { alert("Couldn't delete: " + (e.message || e)); }
    });
    row.append(star, name, prev, ren, del);
    box.appendChild(row);
  });
}

function setupTtsControls() {
  const sec = $("#s-tts-section");
  const hasBrowser = "speechSynthesis" in window;
  if (sec) sec.classList.toggle("hidden", !hasBrowser && !state.ttsServer);
  const srvRow = $("#s-tts-server-row");
  if (srvRow) srvRow.classList.toggle("hidden", !state.ttsServer);
  const srvcb = $("#s-tts-server");
  if (srvcb) {
    srvcb.checked = _ttsServerPref();
    if (!srvcb._wired) { srvcb._wired = true; srvcb.addEventListener("change", () => { try { localStorage.setItem("rp_tts_server", srvcb.checked ? "1" : "0"); } catch (e) {} }); }
  }
  if (hasBrowser) {
    _populateTtsVoices();
    try { window.speechSynthesis.onvoiceschanged = _populateTtsVoices; } catch (e) {}
    const sel = $("#s-tts-voice");
    if (sel && !sel._wired) { sel._wired = true; sel.addEventListener("change", () => { try { localStorage.setItem("rp_tts_voice", sel.value); } catch (e) {} }); }
    const rate = $("#s-tts-rate"), out = $("#s-tts-rate-val");
    if (rate && !rate._wired) { rate._wired = true; rate.addEventListener("input", () => { if (out) out.textContent = parseFloat(rate.value).toFixed(1) + "×"; try { localStorage.setItem("rp_tts_rate", rate.value); } catch (e) {} }); }
  }
  const test = $("#s-tts-test");
  if (test && !test._wired) { test._wired = true; test.addEventListener("click", () => speak("This is how the selected voice sounds.")); }
}

// ---------- rendering: messages ----------
// Safety floor: the "you're talking to an AI" notice at the top of every story
// (New York's companion-AI law wants it at the start of each session; California
// wants the "may not be suitable for minors" line on the platform).
function aiNoticeHtml() {
  if (!state.story) return "";
  const char = currentCharacter();
  const who = isGroupStory() ? "Everyone in this scene is an AI character"
    : `${escapeHtml((char && char.name) || "This character")} is an AI character`;
  const lim = storyLimitsSummary();
  return `<div class="ai-notice" role="note">${who}, not a person${lim ? " · " + escapeHtml(lim) : ""} · ` +
    `Companion AI may not be suitable for minors · <a href="/safety" target="_blank" rel="noopener">Safety &amp; support</a></div>`;
}
// "your limits are on · Explicit · Slow burn · off the record" — what this story runs under.
function ageHeld() { return !!((state.uprefs && state.uprefs.age_hold) || (state.me && state.me.age_hold)); }
function effectiveIntensity() {
  const p = state.uprefs || {};
  if (ageHeld()) return "nonsexual";
  const lvl = (state.story && state.story.intensity) || p.intensity || "explicit";
  return (lvl === "explicit" && p.content_allowed === false) ? "suggestive" : lvl;
}
function storyLimitsSummary() {
  if (!state.story) return "";
  const p = state.uprefs || {};
  const st = state.story;
  const parts = [];
  const has = (v) => (Array.isArray(v) ? v.length : String(v || "").trim().length) > 0;
  if (has(p.lines) || has(p.veils) || has(p.ask_first) || has(st.lines) || has(st.veils) || has(st.ask_first)) parts.push("your limits are on");
  if (state.uprefs || st.intensity) parts.push(INTENSITY_LABEL[effectiveIntensity()] || "");
  const pace = st.pacing || p.pacing;
  if (pace && pace !== "natural") parts.push(PACING_LABEL[pace]);
  if (st.off_record) parts.push("off the record");
  return parts.filter(Boolean).join(" · ");
}

// Consecutive turns by the same speaker group together (one avatar per run).
function _sameSpeaker(a, b) {
  if (!a || !b || a.role !== b.role || !!a.ooc !== !!b.ooc) return false;
  if (a.role === "assistant" && isGroupStory()) return (a.char_id || a.name) === (b.char_id || b.name);
  return true;
}
function renderMessages() {
  const box = $("#messages");
  const sid = state.story ? state.story.id : "";
  // Keep the reader's place: follow the bottom only if they were there already
  // (or a different story just opened).
  const follow = box.dataset.story !== sid || _nearBottom(box);
  const prevTop = box.scrollTop;
  box.innerHTML = "";
  box.dataset.story = sid;
  const msgs = state.story ? state.story.messages : [];
  if (!msgs || msgs.length === 0) {
    box.innerHTML = aiNoticeHtml() + `<div class="empty-state"><div class="big portrait-big">${portraitHtml(currentCharacter() || {})}</div><h2>The scene is set</h2><p>Say or do something to begin.</p></div>`;
    updateJumpLatest();
    return;
  }
  const char = currentCharacter();
  box.insertAdjacentHTML("afterbegin", aiNoticeHtml());
  // Rule cards played or lifted show where it happened (before the message at that index).
  const events = (state.story && state.story.rule_events) || [];
  const marks = (i) => events.filter((e) => Math.min(Math.max(0, e.at_msg | 0), msgs.length) === i);
  msgs.forEach((m, i) => {
    const here = marks(i);
    here.forEach((e) => box.appendChild(ruleMarker(e)));
    box.appendChild(buildBubble(m, i, char, i === msgs.length - 1, !_sameSpeaker(msgs[i - 1], m) || !!m.checkin || here.length > 0));
  });
  marks(msgs.length).forEach((e) => box.appendChild(ruleMarker(e)));
  box.scrollTop = follow ? box.scrollHeight : prevTop;
  updateJumpLatest();
  if (sceneOn()) renderScene();   // keep the visual-novel caption in sync
}

function buildBubble(m, i, char, isLast, first = true) {
  const isUser = m.role === "user";
  const wrap = document.createElement("article");
  wrap.className = `msg ${isUser ? "user" : "ai"}${first ? " first" : " cont"}${m.ooc ? " ooc" : ""}${m.checkin ? " checkin" : ""}${isLast ? " last" : ""}`;
  wrap.tabIndex = -1;   // a tap focuses the message, which shows its actions on touch screens
  const speaker = isUser ? null : ((isGroupStory() ? msgCharacter(m) : null) || char);
  const name = isUser ? "You" : (m.ooc ? "The narrator" : (m.name || (speaker && speaker.name) || "Character"));
  if (!isUser) {
    const who = document.createElement("div");
    who.className = "who";
    who.setAttribute("aria-hidden", "true");
    if (first) who.innerHTML = m.ooc ? `<span class="ooc-av">${_icon("spark")}</span>` : portraitHtml(speaker || {});
    wrap.appendChild(who);
  }
  const col = document.createElement("div");
  col.className = "col";
  if (!isUser && first && !m.ooc && isGroupStory() && m.name) {
    const sp = document.createElement("div"); sp.className = "speaker"; sp.textContent = m.name;
    sp.setAttribute("aria-hidden", "true");
    col.appendChild(sp);
  }
  const prevMsg = state.story && state.story.messages ? state.story.messages[i - 1] : null;
  if (m.voice && !(prevMsg && prevMsg.voice)) {   // the start of a stretch said on a voice call
    const tag = document.createElement("div");
    tag.className = "voice-tag";
    tag.innerHTML = `${_icon("phone")}<span>Voice call</span>`;
    col.appendChild(tag);
  }
  if (m.checkin && !isUser) {            // a message the character sent on their own
    const tag = document.createElement("div");
    tag.className = "checkin-tag";
    tag.innerHTML = `${_icon("bell")}<span>Checked in${m.at ? " · " + escapeHtml(timeAgo(m.at)) : ""}</span>`;
    col.appendChild(tag);
  }
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.innerHTML = `<span class="sr-only">${escapeHtml(name)}${m.ooc ? ", out of character" : ""}: </span>` +
    (m.ooc ? `<span class="ooc-tag" aria-hidden="true">OOC</span>` : "") + formatContent(m.content);
  col.appendChild(bubble);
  const rc = !isUser && m.recall;
  const nFacts = rc ? (rc.facts || []).length : 0, nMoments = rc ? (rc.moments || []).length : 0;
  if (nFacts || nMoments) {
    const sp = document.createElement("button");
    sp.type = "button";
    sp.className = "recall-spark";
    const what = nFacts ? `${nFacts} ${_plural(nFacts, "memory", "memories")}` : `${nMoments} earlier ${_plural(nMoments, "moment", "moments")}`;
    sp.innerHTML = `${_icon("spark")}<span>${what}</span>`;
    sp.setAttribute("aria-label", `This reply drew on ${what} — show which`);
    sp.setAttribute("aria-haspopup", "dialog");
    sp.setAttribute("aria-expanded", "false");
    sp.title = "Remembered — tap to see what";
    sp.onclick = (e) => { e.stopPropagation(); openRecallPop(sp, m, speaker); };
    col.appendChild(sp);
  }
  col.appendChild(buildControls(m, i, isLast, bubble));
  wrap.appendChild(col);
  wireLongPress(wrap, () => openMsgSheet(m, i, isLast, bubble));
  return wrap;
}

// What a reply remembered: the facts it used and the earlier moments it looked back at.
function openRecallPop(trigger, m, speaker) {
  const pop = $("#recall-pop"); if (!pop) return;
  if (!pop.classList.contains("hidden") && pop._trigger === trigger) { closeRecallPop(); return; }
  closeRecallPop();
  const rc = m.recall || {};
  const who = (speaker && speaker.name) || "They";
  const cid = speaker && speaker.id;
  pop.innerHTML =
    `<div class="rp-head">${_icon("spark")}<b>${escapeHtml(who)} remembered</b></div>` +
    ((rc.facts || []).length ? `<ul class="rp-facts">${rc.facts.map((f) =>
      `<li>${f.pinned ? _icon("pin") : ""}<span>${escapeHtml(f.text)}</span></li>`).join("")}</ul>` : "") +
    ((rc.moments || []).length ? `<div class="rp-sub">Looked back at</div><ul class="rp-moments">${rc.moments.map((t) =>
      `<li>“${escapeHtml(t)}”</li>`).join("")}</ul>` : "") +
    (cid && !isGroupStory() ? `<button type="button" class="link-btn rp-open">Open ${escapeHtml(who)}'s memory ${_icon("arrow")}</button>` : "");
  const open = pop.querySelector(".rp-open");
  if (open) open.onclick = () => { closeRecallPop(); navigate("#/memory/" + encodeURIComponent(cid)); };
  pop.classList.remove("hidden");
  pop._trigger = trigger;
  trigger.setAttribute("aria-expanded", "true");
  const r = trigger.getBoundingClientRect();
  const w = Math.min(360, window.innerWidth - 24);
  pop.style.width = w + "px";
  pop.style.left = Math.max(12, Math.min(r.left, window.innerWidth - w - 12)) + "px";
  const below = r.bottom + 8, h = pop.offsetHeight;
  pop.style.top = (below + h > window.innerHeight - 12 ? Math.max(12, r.top - h - 8) : below) + "px";
  pop.tabIndex = -1;
  pop.focus({ preventScroll: true });
}
function closeRecallPop() {
  const pop = $("#recall-pop"); if (!pop || pop.classList.contains("hidden")) return;
  pop.classList.add("hidden");
  if (pop._trigger) { pop._trigger.setAttribute("aria-expanded", "false"); pop._trigger.focus({ preventScroll: true }); }
  pop._trigger = null;
}

function _iconBtn(icon, label, fn, cls) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "mc" + (cls ? " " + cls : "");
  b.innerHTML = _icon(icon);
  b.setAttribute("aria-label", label);
  b.title = label;
  b.onclick = fn;
  return b;
}
// The action row under a message: versions + regenerate on the latest reply,
// read aloud, copy, edit, pin to memory, ⋯, and "Skip this" (the X-card).
function buildControls(m, i, isLast, bubble) {
  const ctl = document.createElement("div");
  ctl.className = "msg-controls";
  const isAi = m.role === "assistant";
  if (isAi && isLast) {
    const swipes = m.swipes || [m.content];
    const sid = m.swipe_id || 0;
    const nav = document.createElement("span");
    nav.className = "swipe-nav";
    nav.setAttribute("role", "group");
    nav.setAttribute("aria-label", "Versions of this reply");
    const left = _iconBtn("back", "Previous version", () => swipe(i, -1));
    left.disabled = sid <= 0;
    const count = document.createElement("span");
    count.className = "count";
    count.textContent = `${sid + 1} / ${swipes.length}`;
    count.setAttribute("aria-label", `Version ${sid + 1} of ${swipes.length}`);
    const right = _iconBtn("chevron", sid >= swipes.length - 1 ? "Write another version" : "Next version", () => swipe(i, 1));
    nav.append(left, count, right);
    ctl.appendChild(nav);
    ctl.appendChild(_iconBtn("refresh", "Regenerate this reply", () => chatAction("regenerate")));
  }
  if (isAi && ttsAvailable()) {
    const vc = isGroupStory() ? (msgCharacter(m) || currentCharacter()) : currentCharacter();
    const cid = vc ? vc.id : null;
    const sb = _iconBtn("sound", "Read aloud", () => speak(m.content, sb, cid));   // click again to stop
    ctl.appendChild(sb);
  }
  ctl.appendChild(_iconBtn("copy", "Copy", () => copyMessage(m)));
  ctl.appendChild(_iconBtn("edit", "Edit", () => startEdit(i, bubble)));
  if (!m.ooc) ctl.appendChild(_iconBtn("pin", "Pin to memory", () => pinToMemory(m)));
  const more = _iconBtn("dots", "More actions", (e) => openMsgMenu(e.currentTarget, m, i, isLast, bubble));
  more.setAttribute("aria-haspopup", "menu");
  more.setAttribute("aria-expanded", "false");
  ctl.appendChild(more);
  if (isAi && isLast && !m.ooc) {
    const skip = document.createElement("button");
    skip.type = "button";
    skip.className = "skip-btn";
    skip.innerHTML = `${_icon("skip")}<span>Skip this</span>`;
    skip.title = "Skip this — rewrite the reply without what just happened. No reason needed.";
    skip.onclick = () => skipThis();
    ctl.appendChild(skip);
  }
  return ctl;
}

// The ⋯ on a message: one shared floating menu, filled for that message.
function openMsgMenu(trigger, m, i, isLast, bubble) {
  const entries = [];
  if (m.role === "assistant" && isLast) {
    entries.push({ label: "Continue this reply", icon: "arrow", fn: () => chatAction("continue") });
    entries.push({ label: "Rewrite with a note…", icon: "quill", fn: () => startGuide(i, bubble) });
  }
  entries.push({ label: "Delete from here…", icon: "trash", fn: () => deleteFrom(i), cls: "danger-item" });
  openFloatMenu($("#msg-menu"), trigger, entries);
}

async function pinToMemory(m) {
  if (!state.story) return;
  const text = cleanForTTS(m.content).replace(/\s+/g, " ").trim().slice(0, 500);
  if (!text) return;
  try {
    await api.addStoryMemory(state.story.id, text);
    showToast("📌 Pinned to this story's memory");
    announce("Pinned to memory.");
  } catch (e) { showToast("⚠️ " + e.message); }
}

// "Skip this" — the X-card. Rewrites the latest reply without whatever it just
// introduced, no reason asked; then offers (only offers) to add it to the
// story's lines so it doesn't come back.
const SKIP_NOTE = "The user tapped “Skip this” on your last reply. Rewrite it from the same moment without " +
  "the element it introduced that may be unwelcome, and take the scene in a different direction. " +
  "Don't mention this note, the change, or what was left out.";
async function skipThis() {
  if (!state.story || state.streaming || !_lastIsAssistant()) return;
  const r = await chatAction("regenerate", null, null, SKIP_NOTE, { skip: true });
  if (r && r.ok) offerSkipLine();
}
function offerSkipLine() {
  const lastMsg = [...document.querySelectorAll("#messages .msg")].pop();
  const col = lastMsg && lastMsg.querySelector(".col");
  if (!col || !state.story) return;
  const row = document.createElement("div");
  row.className = "skip-offer";
  row.setAttribute("role", "group");
  row.setAttribute("aria-label", "Keep it out of this story");
  row.innerHTML = `<span>Skipped. Keep it out of this story?</span>` +
    `<input type="text" maxlength="120" placeholder="What to leave out (optional)" aria-label="Add to this story's lines" />` +
    `<button type="button" class="ghost" data-a="add">Add to lines</button><button type="button" class="ghost" data-a="no">No thanks</button>`;
  col.appendChild(row);
  const input = row.querySelector("input");
  const done = () => { row.remove(); $("#input").focus(); };
  const add = async () => {
    const t = input.value.trim();
    if (!t) { input.focus(); return; }
    try {
      const cur = (state.story.lines || "").trim();
      state.story = await api.storyMeta(state.story.id, { lines: cur ? cur + "\n" + t : t });
      showToast("🚫 Added to this story's lines — it won't come up again");
      announce("Added to this story's lines.");
    } catch (e) { showToast("⚠️ " + e.message); }
    done();
  };
  row.querySelector('[data-a="add"]').onclick = add;
  row.querySelector('[data-a="no"]').onclick = done;
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); add(); }
    else if (e.key === "Escape") { e.preventDefault(); done(); }
  });
  scrollToBottom();
}

// Copy a message's current text to the clipboard (with an execCommand fallback
// for non-secure contexts / headless browsers where navigator.clipboard throws).
async function copyMessage(m) {
  const text = (m && m.content) || "";
  if (!text) return;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
    } else {
      throw new Error("no clipboard api");
    }
    showToast("📋 Copied");
  } catch {
    try {
      const ta = document.createElement("textarea");
      ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.focus(); ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      showToast(ok ? "📋 Copied" : "⚠️ Couldn't copy");
    } catch { showToast("⚠️ Couldn't copy"); }
  }
}

// Guided regenerate: a small inline note box under the message. The note steers
// only this one regeneration (server-side, never persisted).
function startGuide(i, bubble) {
  if (state.streaming) return;
  const col = bubble.closest(".col") || ([...document.querySelectorAll("#messages .msg.ai:not(.err) .col")].pop());
  if (!col || col.querySelector(".guide-row")) return;   // already open
  const row = document.createElement("div");
  row.className = "guide-row";
  const input = document.createElement("input");
  input.type = "text";
  input.className = "guide-input";
  input.placeholder = "How should this reply change? (e.g. shorter, angrier, add a twist)…";
  input.setAttribute("aria-label", "How should this reply change?");
  const go = document.createElement("button");
  go.className = "primary"; go.textContent = "Regenerate";
  const cancel = document.createElement("button");
  cancel.className = "ghost"; cancel.textContent = "Cancel";
  row.append(input, go, cancel);
  col.appendChild(row);
  input.focus();
  const run = () => { const note = input.value.trim(); row.remove(); chatAction("regenerate", null, null, note || null); };
  cancel.onclick = () => row.remove();
  go.onclick = run;
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); run(); }
    else if (e.key === "Escape") { e.preventDefault(); row.remove(); }
  });
}

function _nearBottom(el) { return !el || el.scrollHeight - el.scrollTop - el.clientHeight < 160; }
function scrollToBottom(force) {
  const m = $("#messages");
  if (!m) return;
  if (force === true || _nearBottom(m)) m.scrollTop = m.scrollHeight;
  updateJumpLatest();
}
function updateJumpLatest() {
  const m = $("#messages"), j = $("#jump-latest");
  if (!m || !j) return;
  const show = !!state.story && !m.classList.contains("hidden") && !_nearBottom(m);
  j.classList.toggle("hidden", !show);
  const t = j.querySelector("span");
  if (t) t.textContent = state.streaming ? "New reply below" : "Jump to latest";
}
// One polite status line for screen readers: the streaming log itself stays
// quiet (aria-live off), and finished replies are announced once, here.
function announce(text) {
  const st = $("#chat-status");
  if (!st) return;
  st.textContent = "";
  setTimeout(() => { st.textContent = text; }, 40);
}

// Paint the current story's scene background behind the chat, with a themed
// scrim layered on top so message text stays readable. Cleared when there's
// no image (or no open story).
// A versioned image URL (?v=updated) so a re-upload to the same story id busts
// the browser cache instead of showing the stale picture.
function bgUrl(story) {
  const url = story && story.background_image;
  if (!url) return "";
  const v = story.cover_v || (story.updated ? Math.floor(story.updated * 1000) : "");
  return encodeURI(_imgv(url, v));
}

function sceneArtOn() { try { return localStorage.getItem("rp-scene-art") !== "0"; } catch (e) { return true; } }
function syncSceneArtControls() {
  const on = sceneArtOn() ? "true" : "false";
  ["#art-toggle", "#prefs-scene-art"].forEach((sel) => { const el = $(sel); if (el) el.setAttribute("aria-checked", on); });
}
function setSceneArt(on) {
  try { localStorage.setItem("rp-scene-art", on ? "1" : "0"); } catch (e) {}
  syncSceneArtControls();
  applyBackground();
}
// Paint the story's scene behind the chat (under a scrim that keeps text
// readable): its own scene image, else the same illustrated scene as its cover.
function applyBackground() {
  const pane = $("#chat-pane"), art = $("#chat-art");
  if (!pane || !art) return;
  if (!state.story || !sceneArtOn()) { art.style.backgroundImage = ""; pane.classList.remove("has-art"); return; }
  const url = bgUrl(state.story);
  art.style.backgroundImage = url ? `url("${url}")` : storyCoverStyle(state.story).backgroundImage;
  pane.classList.add("has-art");
}
async function clearSceneImage() {
  if (!state.story) return;
  if (!state.story.background_image) { showToast("This story has no scene image — it shows its illustrated scene."); return; }
  try {
    const r = await api.clearBackground(state.story.id);
    if (!r.ok) throw new Error("server " + r.status);
    state.story = await r.json();
    renderBgPreview(); applyBackground(); refreshStories();
    showToast("🖼 Scene image removed");
  } catch (e) { showToast("⚠️ " + e.message); }
}
// "Picture this moment": the latest reply, drawn by the image server (behind the
// image guardrails), becomes the story's scene art and lands in Images too.
async function pictureThisMoment() {
  if (!state.story) return;
  if (!state.imagesEnabled) { showToast("Image generation isn't set up on this server."); return; }
  if (pictureThisMoment.busy) return;
  const msgs = state.story.messages || [];
  const last = [...msgs].reverse().find((m) => m.role === "assistant" && !m.ooc && (m.content || "").trim());
  if (!last) { showToast("Nothing to picture yet — say or do something first."); return; }
  const who = (isGroupStory() ? msgCharacter(last) : null) || currentCharacter();
  const acts = (last.content.match(/\*([^*]+)\*/g) || []).map((x) => x.slice(1, -1)).join(" ");
  let basis = (acts || cleanForTTS(last.content)).replace(/\s+/g, " ").trim().slice(0, 320);
  const look = who ? [who.name, String(who.appearance || who.description || "").split(/(?<=[.!?])\s/)[0]].filter(Boolean).join(", ") : "";
  pictureThisMoment.busy = true;
  const mb = $("#moment-btn");
  if (mb) { mb.classList.add("busy"); mb.setAttribute("aria-busy", "true"); }
  showToast("🖼 Picturing this moment…");
  announce("Picturing this moment.");
  try {
    const lang = textLang(last.content);
    if (lang && lang !== "en") {               // the image model reads English: say the moment in English first
      try {
        const r = await api.momentLine(cleanForTTS(last.content).slice(0, 1200), state.story.model);
        if (r && r.line) basis = r.line;
      } catch (e) { /* use the words as they are */ }
    }
    const prompt = [look, basis, "story scene illustration, painterly, cinematic lighting, violet night, candle-gold light, no text"]
      .filter(Boolean).join(". ");
    const img = await api.imagesCreate({ prompt, width: 1024, height: 576 });
    const blob = await (await fetch(img.url, { headers: authH() })).blob();
    const b64 = await new Promise((res, rej) => {
      const fr = new FileReader();
      fr.onload = () => res(String(fr.result).split(",").pop());
      fr.onerror = rej;
      fr.readAsDataURL(blob);
    });
    state.story = await api.setBackground(state.story.id, b64, "png");
    renderBgPreview(); applyBackground(); refreshStories();
    showToast("🖼 Scene art updated — it's in your Images too");
    announce("Scene art updated.");
  } catch (e) {
    showToast("⚠️ Couldn't picture this — " + (e.message || "try again"));
  } finally {
    pictureThisMoment.busy = false;
    if (mb) { mb.classList.remove("busy"); mb.removeAttribute("aria-busy"); }
  }
}

// Thumbnail of the current background in the settings drawer.
function renderBgPreview() {
  const p = $("#s-bg-preview");
  if (!p) return;
  const url = bgUrl(state.story);
  if (url) { p.innerHTML = `<img src="${escapeHtml(url)}" alt="" />`; p.classList.add("has-img"); }
  else { p.textContent = "No image"; p.classList.remove("has-img"); }
}

// Their one-line hook for the chat header: tagline or role · traits.
function characterHook(char) {
  const hook = [char.tagline || char.role, char.traits]
    .map((x) => String(x || "").replace(/\s+/g, " ").trim()).filter(Boolean).join(" · ");
  return hook || characterTagline(char);
}
function composerPlaceholder() {
  if (_ooc) return "Talk to the narrator, out of character…";
  const c = isGroupStory() ? null : currentCharacter();
  return c ? `Message ${c.name}…` : "Message…";
}
let _chatStoryId = null;
function updateHeader() {
  const char = currentCharacter();
  const group = isGroupStory();
  const open = !!state.story;
  $("#active-avatar").innerHTML = group ? "👥" : portraitHtml(char || {});
  const nameEl = $("#active-name");
  nameEl.textContent = group ? (state.story.title || "Group scene")
    : (char ? char.name : (state.story ? state.story.title : "Pick a character to begin"));
  const canProfile = open && !!char && !group;
  const who = $("#chat-who");
  const lbl = canProfile ? `Open ${char.name}'s profile` : "";
  if (who) { who.disabled = !canProfile; who.setAttribute("aria-label", lbl || "Who's in this scene"); who.title = lbl; }
  nameEl.disabled = !canProfile;
  nameEl.title = lbl;
  const sub = $("#active-sub");
  if (sub) {
    const hook = group ? "Group scene" : (char ? characterHook(char) : "");
    // Safety floor: an always-visible "AI" label whenever a story is open.
    sub.innerHTML = (open ? `<span class="ai-chip" title="LANTERN characters are AI, not people">AI</span> ` : "") + escapeHtml(hook);
  }
  if (!open) { const rem = $("#ai-reminder"); if (rem) rem.classList.add("hidden"); }
  $("#messages").classList.toggle("hidden", !open);
  $("#edit-active-char").classList.toggle("hidden", !char);
  ["#memory-btn", "#objectives-btn", "#chapter-btn", "#branch-btn", "#settings-btn", "#context-btn",
   "#scene-btn", "#scene-art-btn", "#story-more-btn"].forEach((sel) => { const el = $(sel); if (el) el.classList.toggle("hidden", !open); });
  syncCallBtn();
  $("#composer").classList.toggle("hidden", !open);
  const orb = $("#off-record-btn"); if (orb) orb.setAttribute("aria-checked", open && state.story.off_record ? "true" : "false");
  syncCheckinsBtn();
  const mb = $("#moment-btn"); if (mb) mb.classList.toggle("hidden", !(open && state.imagesEnabled));
  if (open) {
    $("#an-input").value = (state.story.authors_note || {}).text || "";
    $("#mood-select").value = state.story.mood || "";
    if (_chatStoryId !== state.story.id) {      // a different story: a clean composer
      _chatStoryId = state.story.id;
      setOoc(false); setNextNote(""); closeQuill();
    }
  } else {
    closeContext();
    setSceneMode(false);
    _chatStoryId = null;
  }
  $("#input").placeholder = composerPlaceholder();
  applyBackground();
  renderRelBadge();
  renderGroupBar();
  renderContextHud();
  if (open && sceneOn()) setSceneMode(true);   // keep scene view in sync across stories
  syncStoryRoute();
}

function renderGroupBar() {
  const bar = $("#group-bar");
  if (!isGroupStory()) { bar.classList.add("hidden"); bar.innerHTML = ""; return; }
  bar.innerHTML = `<span class="hint">Tap to make them speak:</span>`;
  for (const c of groupMembers()) {
    const chip = document.createElement("div");
    chip.className = "group-chip";
    chip.innerHTML = `${avatarHtml(c)}<span>${escapeHtml(c.name)}</span>`;
    chip.onclick = () => chatAction("group_speak", null, c.id);
    bar.appendChild(chip);
  }
  bar.classList.remove("hidden");
}

// ---------- small accessible menus (header ⋯, scene art, ＋, a message's ⋯) ----------
let _openMenu = null;   // { menu, trigger }
function _menuItems(menu) {
  return [...menu.querySelectorAll('[role^="menuitem"]')].filter((b) => !b.disabled && !b.classList.contains("hidden"));
}
function openMenu(trigger, menu, focusFirst) {
  closeMenu();
  menu.classList.remove("hidden");
  trigger.setAttribute("aria-expanded", "true");
  _openMenu = { menu, trigger };
  const first = _menuItems(menu)[0];
  if (focusFirst && first) first.focus();
}
function closeMenu(returnFocus) {
  if (!_openMenu) return;
  const { menu, trigger } = _openMenu;
  _openMenu = null;
  menu.classList.add("hidden");
  trigger.setAttribute("aria-expanded", "false");
  if (returnFocus && trigger.isConnected) trigger.focus();
}
function wireMenuKeys(menu) {
  menu.addEventListener("keydown", (e) => {
    const items = _menuItems(menu);
    const i = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); (items[i + 1] || items[0]).focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); (items[i - 1] || items[items.length - 1]).focus(); }
    else if (e.key === "Home") { e.preventDefault(); if (items[0]) items[0].focus(); }
    else if (e.key === "End") { e.preventDefault(); if (items.length) items[items.length - 1].focus(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeMenu(true); }
    else if (e.key === "Tab") closeMenu();
  });
  // An item runs its own handler first, then the menu closes.
  menu.addEventListener("click", (e) => { if (e.target.closest('[role^="menuitem"]')) closeMenu(); });
}
function wireMenu(trigger, menu, onOpen) {
  if (!trigger || !menu) return;
  const open = (focusFirst) => {
    if (onOpen) onOpen();
    if (_isMobile()) { openSheet(trigger.getAttribute("aria-label") || trigger.title || "", sheetEntriesFrom(menu), trigger); return; }
    openMenu(trigger, menu, focusFirst);
  };
  trigger.addEventListener("click", (e) => {
    e.stopPropagation();
    if (_openMenu && _openMenu.menu === menu) closeMenu();
    else open(e.detail === 0);              // opened from the keyboard: focus the first item
  });
  trigger.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); open(true); }
  });
  wireMenuKeys(menu);
}

// A floating menu (a card's or a message's ⋯, or a right-click): entries are
// { label, icon, fn, cls, disabled } or { sep: true }; it opens by the trigger,
// or at a point for a right-click.
function openFloatMenu(menu, trigger, entries, at) {
  if (!menu) return;
  if (_isMobile()) {
    const lbl = (trigger && trigger.getAttribute("aria-label")) || "";
    openSheet(lbl.replace(/^More (for|actions)\s*:?\s*/i, ""), entries, trigger);
    return;
  }
  if (_openMenu && _openMenu.menu === menu && _openMenu.trigger === trigger && !at) { closeMenu(); return; }
  menu.innerHTML = "";
  for (const e of entries) {
    if (!e) continue;
    if (e.sep) {
      if (menu.lastElementChild && !menu.lastElementChild.classList.contains("menu-sep")) {
        const x = document.createElement("span"); x.className = "menu-sep"; x.setAttribute("role", "separator"); menu.appendChild(x);
      }
      continue;
    }
    const b = document.createElement("button");
    b.type = "button"; b.setAttribute("role", "menuitem");
    if (e.cls) b.className = e.cls;
    b.innerHTML = `${e.icon ? _icon(e.icon) : ""}${escapeHtml(e.label)}`;
    if (e.disabled) b.disabled = true;
    b.onclick = e.fn;
    menu.appendChild(b);
  }
  menu.classList.remove("hidden");
  const mw = menu.offsetWidth, mh = menu.offsetHeight, r = trigger.getBoundingClientRect();
  let x = at ? at.x : r.right - mw;
  let y = at ? at.y : r.bottom + 6;
  if (y + mh > window.innerHeight - 8) y = Math.max(8, (at ? at.y : r.top) - mh - 6);
  menu.style.left = Math.max(8, Math.min(x, window.innerWidth - mw - 8)) + "px";
  menu.style.top = y + "px";
  menu.classList.add("hidden");
  openMenu(trigger, menu, true);
}
// A static menu's items as sheet rows (phones): same labels and icons; tapping a
// row presses the real item, so every handler stays in one place.
function sheetEntriesFrom(menu) {
  const out = [];
  for (const el of menu.children) {
    if (el.classList.contains("menu-sep") || el.getAttribute("role") === "separator") { out.push({ sep: true }); continue; }
    if (!/^menuitem/.test(el.getAttribute("role") || "") || el.classList.contains("hidden") || el.hidden) continue;
    const checked = el.getAttribute("aria-checked");
    out.push({ html: el.innerHTML, disabled: el.disabled, cls: el.classList.contains("danger-item") ? "danger-item" : "",
      hint: checked === "true" ? "On" : (checked === "false" ? "Off" : ""), fn: () => el.click() });
  }
  return out;
}

// A bottom sheet of big rows (phones): the same entries a ⋯ menu would show.
let _sheetReturn = null;
function openSheet(title, entries, returnFocus) {
  const sh = $("#sheet"); if (!sh) return;
  try { closeMenu(); } catch {}
  const box = sh.querySelector(".sheet-items");
  const t = $("#sheet-title");
  t.textContent = title || "Actions";
  t.classList.toggle("sr-only", !title);
  box.innerHTML = "";
  for (const e of entries || []) {
    if (!e) continue;
    if (e.sep) {
      if (box.lastElementChild && !box.lastElementChild.classList.contains("sheet-sep")) {
        const x = document.createElement("span"); x.className = "sheet-sep"; x.setAttribute("role", "separator"); box.appendChild(x);
      }
      continue;
    }
    const b = document.createElement("button");
    b.type = "button"; b.setAttribute("role", "menuitem");
    b.className = "sheet-item" + (e.cls ? " " + e.cls : "");
    b.innerHTML = (e.html != null ? `<span class="sheet-html">${e.html}</span>` : `${e.icon ? _icon(e.icon) : ""}<span>${escapeHtml(e.label)}</span>`) +
      (e.hint ? `<em>${escapeHtml(e.hint)}</em>` : "");
    if (e.disabled) b.disabled = true;
    b.onclick = () => { closeSheet(false); if (e.fn) e.fn(); };
    box.appendChild(b);
  }
  _sheetReturn = returnFocus || document.activeElement;
  sh.classList.remove("hidden");
  requestAnimationFrame(() => sh.classList.add("open"));
  const first = box.querySelector("button:not(:disabled)");
  if (first) first.focus({ preventScroll: true });
  const panel = sh.querySelector(".sheet-panel"); if (panel) panel.scrollTop = 0;
}
function closeSheet(restore = true) {
  const sh = $("#sheet"); if (!sh || sh.classList.contains("hidden")) return;
  sh.classList.remove("open");
  sh.classList.add("hidden");
  if (restore && _sheetReturn && _sheetReturn.isConnected) _sheetReturn.focus({ preventScroll: true });
  _sheetReturn = null;
}
function wireSheet() {
  const sh = $("#sheet"); if (!sh) return;
  sh.addEventListener("click", (e) => { if (e.target === sh) closeSheet(); });
  $("#sheet-cancel").onclick = () => closeSheet();
  sh.addEventListener("keydown", (e) => {
    const items = [...sh.querySelectorAll(".sheet-item:not(:disabled), .sheet-cancel")];
    const i = items.indexOf(document.activeElement);
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeSheet(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); (items[i + 1] || items[0]).focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); (items[i - 1] || items[items.length - 1]).focus(); }
    else if (e.key === "Tab") {                    // keep focus inside the sheet
      const last = items[items.length - 1], first = items[0];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });
}

// Phones: hold a message for its actions, in a sheet (no tiny icons).
function openMsgSheet(m, i, isLast, bubble) {
  if (!state.story || state.streaming) return;
  const isAi = m.role === "assistant";
  const swipes = m.swipes || [m.content], sid = m.swipe_id || 0;
  const entries = [];
  if (isAi && isLast) {
    entries.push({ label: "Regenerate", hint: swipes.length > 1 ? `version ${sid + 1} of ${swipes.length}` : "", icon: "refresh", fn: () => chatAction("regenerate") });
    if (swipes.length > 1) {
      entries.push({ label: "Previous version", icon: "back", disabled: sid <= 0, fn: () => swipe(i, -1) });
      entries.push({ label: sid >= swipes.length - 1 ? "Write another version" : "Next version", icon: "chevron", fn: () => swipe(i, 1) });
    }
    entries.push({ label: "Continue this reply", icon: "arrow", fn: () => chatAction("continue") });
    entries.push({ label: "Rewrite with a note…", icon: "quill", fn: () => startGuide(i, bubble) });
    if (!m.ooc) entries.push({ label: "Skip this", icon: "skip", fn: () => skipThis() });
    entries.push({ sep: true });
  }
  entries.push({ label: "Edit", icon: "edit", fn: () => startEdit(i, bubble) });
  entries.push({ label: "Copy", icon: "copy", fn: () => copyMessage(m) });
  if (!m.ooc) entries.push({ label: "Pin to memory", icon: "pin", fn: () => pinToMemory(m) });
  if (isAi && ttsAvailable()) {
    const vc = isGroupStory() ? (msgCharacter(m) || currentCharacter()) : currentCharacter();
    entries.push({ label: "Read aloud", icon: "sound", fn: () => speak(m.content, null, vc ? vc.id : null) });
  }
  const rc = m.recall;
  if (isAi && rc && ((rc.facts || []).length || (rc.moments || []).length)) {
    entries.push({ label: "What it remembered", icon: "spark", fn: () => {
      const sp = bubble && bubble.parentElement && bubble.parentElement.querySelector(".recall-spark");
      const speaker = (isGroupStory() ? msgCharacter(m) : null) || currentCharacter();
      if (sp) openRecallPop(sp, m, speaker);
    } });
  }
  entries.push({ sep: true });
  entries.push({ label: "Delete from here…", icon: "trash", cls: "danger-item", fn: () => deleteFrom(i) });
  const who = isAi ? (m.ooc ? "The narrator" : (m.name || ((currentCharacter() || {}).name) || "Reply")) : "Your message";
  openSheet(who, entries, bubble && bubble.closest(".msg"));
}
function wireLongPress(el, onPress) {
  let lp = null;
  const cancel = () => { if (lp) { clearTimeout(lp.t); lp = null; } };
  el.addEventListener("pointerdown", (e) => {
    if (e.pointerType !== "touch" || e.target.closest("button, a, textarea, input, select, .edit-area")) return;
    const x0 = e.clientX, y0 = e.clientY;
    lp = { x0, y0, t: setTimeout(() => { lp = null; el._lpAt = Date.now(); if (navigator.vibrate) navigator.vibrate(12); onPress(); }, 480) };
  });
  el.addEventListener("pointermove", (e) => { if (lp && Math.hypot(e.clientX - lp.x0, e.clientY - lp.y0) > 10) cancel(); });
  el.addEventListener("pointerup", cancel);
  el.addEventListener("pointercancel", cancel);
  el.addEventListener("contextmenu", (e) => {       // Android's long-press; stop the native menu
    if (!_isMobile() && !(el._lpAt && Date.now() - el._lpAt < 1500)) return;
    e.preventDefault();
    if (!(el._lpAt && Date.now() - el._lpAt < 1500)) onPress();
  });
}

// Phones: keep the composer above the on-screen keyboard. iOS overlays the
// keyboard instead of resizing the page, so the app follows the visual viewport
// while it's open; the bottom tabs step aside while you type. (The page's class
// is "field-focus", not "typing": .typing is the reply dots' row layout, and the
// page itself would take it, shrinking every page while a text box had focus.)
function wireKeyboard() {
  const vv = window.visualViewport;
  const root = document.documentElement;
  if (vv) {
    const update = () => {
      const kb = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
      // the keyboard, not a pinch-zoom: a field has focus and the page isn't zoomed
      const open = kb > 120 && _isMobile() && document.body.classList.contains("field-focus") && Math.abs((vv.scale || 1) - 1) < 0.01;
      document.body.classList.toggle("kb-open", open);
      root.style.setProperty("--vvh", Math.round(vv.height) + "px");
      root.style.setProperty("--vvtop", Math.round(vv.offsetTop) + "px");
      if (open && state.story) { const box = $("#messages"); if (box && _nearBottom(box)) scrollToBottom(true); }
    };
    vv.addEventListener("resize", update);
    vv.addEventListener("scroll", update);
    update();
  }
  const typingEl = (el) => el && (el.tagName === "TEXTAREA" || el.tagName === "SELECT"
    || (el.tagName === "INPUT" && !/^(checkbox|radio|button|submit|range|color|file)$/i.test(el.type)));
  let off = null;
  document.addEventListener("focusin", (e) => { if (typingEl(e.target)) { clearTimeout(off); document.body.classList.add("field-focus"); if (vv) setTimeout(() => vv.dispatchEvent(new Event("resize")), 350); } });
  document.addEventListener("focusout", (e) => { if (typingEl(e.target)) { off = setTimeout(() => document.body.classList.remove("field-focus"), 120); } });
}

// Wrap a library card with its ⋯ button (and the same menu on right-click).
function withCardMenu(card, entriesFn, label) {
  const wrap = document.createElement("div");
  wrap.className = "card-wrap";
  const more = document.createElement("button");
  more.type = "button";
  more.className = "card-more";
  more.innerHTML = _icon("dots");
  more.setAttribute("aria-label", label || "More actions");
  more.title = label || "More actions";
  more.setAttribute("aria-haspopup", "menu");
  more.setAttribute("aria-expanded", "false");
  more.onclick = (e) => { e.stopPropagation(); openFloatMenu($("#card-menu"), more, entriesFn()); };
  card.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    openFloatMenu($("#card-menu"), more, entriesFn(), { x: e.clientX, y: e.clientY });
  });
  wrap.append(card, more);
  return wrap;
}

// ---------- the composer: OOC, the director's note (quill), the ＋ menu ----------
let _ooc = false;
function setOoc(on) {
  _ooc = !!on;
  const b = $("#ooc-btn"); if (b) b.setAttribute("aria-pressed", _ooc ? "true" : "false");
  const f = document.querySelector("#composer .comp-field"); if (f) f.classList.toggle("ooc", _ooc);
  const inp = $("#input"); if (inp) inp.placeholder = composerPlaceholder();
}
function setNextNote(text) {
  state.nextNote = String(text || "").trim().slice(0, 400);
  const chip = $("#note-chip");
  if (chip) chip.classList.toggle("hidden", !state.nextNote);
  const t = $("#note-text"); if (t) t.textContent = state.nextNote;
  const q = $("#quill-btn"); if (q) q.classList.toggle("on", !!state.nextNote);
}
function openQuill() {
  const p = $("#quill-pop"); if (!p) return;
  p.classList.remove("hidden");
  $("#quill-btn").setAttribute("aria-expanded", "true");
  const i = $("#quill-input"); i.value = state.nextNote || ""; i.focus();
}
function closeQuill(returnFocus) {
  const p = $("#quill-pop");
  if (!p || p.classList.contains("hidden")) return;
  p.classList.add("hidden");
  const q = $("#quill-btn"); if (q) q.setAttribute("aria-expanded", "false");
  if (returnFocus) { const i = $("#input"); if (i) i.focus(); }
}
function insertIntoComposer(text) {
  const inp = $("#input");
  inp.value = inp.value.trim() ? inp.value.replace(/\s+$/, "") + " " + text : text;
  inp.dispatchEvent(new Event("input"));
  inp.focus();
  inp.setSelectionRange(inp.value.length, inp.value.length);
}
function rollDice(n, sides) {
  const rolls = Array.from({ length: n }, () => 1 + Math.floor(Math.random() * sides));
  const total = rolls.reduce((a, b) => a + b, 0);
  const text = n > 1 ? `*rolls ${n}d${sides}: ${rolls.join(" + ")} = ${total}*` : `*rolls a d${sides}: ${total}*`;
  insertIntoComposer(text);
  announce(`Rolled ${n > 1 ? n + "d" + sides : "a d" + sides}: ${total}.`);
}
function renderPlusMenu() {
  const m = $("#plus-menu"); if (!m) return;
  m.innerHTML = "";
  const label = (t) => { const l = document.createElement("span"); l.className = "menu-label"; l.textContent = t; m.appendChild(l); };
  const sep = () => { const x = document.createElement("span"); x.className = "menu-sep"; x.setAttribute("role", "separator"); m.appendChild(x); };
  const add = (text, icon, fn, disabled) => {
    const b = document.createElement("button");
    b.type = "button"; b.setAttribute("role", "menuitem");
    b.innerHTML = `${_icon(icon)}${escapeHtml(text)}`;
    b.onclick = fn;
    if (disabled) b.disabled = true;
    m.appendChild(b);
  };
  add("Write my turn", "wand", () => impersonate());
  if (_lastIsAssistant()) add("Continue their reply", "arrow", () => chatAction("continue"));
  sep(); label("Roll dice");
  add("Roll a d20", "dice", () => rollDice(1, 20));
  add("Roll a d6", "dice", () => rollDice(1, 6));
  add("Roll 2d6", "dice", () => rollDice(2, 6));
  add("Roll a d100", "dice", () => rollDice(1, 100));
  sep(); label("Rule cards");
  const nIn = ((state.story && state.story.rules_in_play) || []).length;
  add(nIn ? `Play a rule card (${nIn} in play)` : "Play a rule card", "spark", () => openDeck());
  sep(); label("Use an item");
  const ids = new Set((state.story && state.story.item_ids) || []);
  const items = (state.items || []).filter((it) => ids.has(it.id)).slice(0, 8);
  if (!items.length) add("No items in this story yet", "bag", () => {}, true);
  items.forEach((it) => add(it.name, "bag", () => insertIntoComposer(`*uses the ${it.name}*`)));
}

async function deleteCurrentStory() {
  if (state.story) await deleteStoryById(state.story);
}

function wireChatChrome() {
  const toProfile = () => { const c = currentCharacter(); if (c && !isGroupStory()) navigate("#/character/" + encodeURIComponent(c.id)); };
  const who = $("#chat-who"); if (who) who.onclick = toProfile;
  const nm = $("#active-name"); if (nm) nm.onclick = toProfile;

  wireMenu($("#scene-art-btn"), $("#scene-art-menu"), () => {
    const clr = $("#art-clear"); if (clr) clr.disabled = !(state.story && state.story.background_image);
    syncSceneArtControls();
  });
  wireMenu($("#story-more-btn"), $("#story-more-menu"));
  wireMenu($("#plus-btn"), $("#plus-menu"), renderPlusMenu);
  wireMenuKeys($("#msg-menu"));
  wireMenuKeys($("#card-menu"));
  document.addEventListener("click", (e) => {
    if (_openMenu && !_openMenu.menu.contains(e.target) && !_openMenu.trigger.contains(e.target)) closeMenu();
    const qp = $("#quill-pop");
    if (qp && !qp.classList.contains("hidden") && !qp.contains(e.target) && !e.target.closest("#quill-btn")) closeQuill();
  });

  const on = (sel, fn) => { const el = $(sel); if (el) el.addEventListener("click", fn); };
  on("#art-moment", () => pictureThisMoment());
  on("#moment-btn", () => pictureThisMoment());
  on("#art-upload", () => { if (state.story) $("#s-bg-file").click(); });
  on("#art-clear", () => clearSceneImage());
  on("#art-toggle", () => setSceneArt(!sceneArtOn()));
  on("#prefs-scene-art", () => setSceneArt(!sceneArtOn()));
  on("#story-export-btn", () => { if (state.story) window.open(`/api/stories/${state.story.id}/export${tokenQ()}`, "_blank"); });
  on("#story-transcript-btn", () => { if (state.story) window.open(`/api/stories/${state.story.id}/transcript${tokenQ()}`, "_blank"); });
  on("#story-delete-btn", () => deleteCurrentStory());
  syncSceneArtControls();

  on("#ooc-btn", () => { setOoc(!_ooc); $("#input").focus(); });
  on("#quill-btn", (e) => { e.stopPropagation(); const p = $("#quill-pop"); if (p.classList.contains("hidden")) openQuill(); else closeQuill(true); });
  on("#quill-cancel", () => closeQuill(true));
  on("#quill-save", () => {
    setNextNote($("#quill-input").value);
    closeQuill(true);
    if (state.nextNote) announce("Director's note set for the next reply.");
  });
  const qi = $("#quill-input");
  if (qi) qi.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); $("#quill-save").click(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeQuill(true); }
  });
  on("#note-clear", () => { setNextNote(""); announce("Director's note removed."); $("#input").focus(); });

  on("#jump-latest-btn", () => { scrollToBottom(true); $("#input").focus(); });
  const log = $("#messages");
  if (log) {
    let ticking = false;
    log.addEventListener("scroll", () => {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(() => { ticking = false; updateJumpLatest(); });
    }, { passive: true });
  }
}

// ---------- inline edit ----------
function startEdit(i, bubble) {
  if (state.streaming) return;
  const msgs = state.story.messages;
  const m = msgs[i];
  const ta = document.createElement("textarea");
  ta.className = "edit-area";
  ta.value = m.content;
  ta.rows = Math.min(12, Math.max(2, m.content.split("\n").length));
  ta.setAttribute("aria-label", "Edit this message — Ctrl+Enter saves, Escape cancels");
  // Your latest line can be saved and re-answered in one go.
  const canRerun = m.role === "user" && !msgs.slice(i + 1).some((x) => x.role === "user");
  const mk = (label, cls) => { const b = document.createElement("button"); b.type = "button"; b.className = cls; b.textContent = label; return b; };
  const rerun = canRerun ? mk("Save & rerun", "primary") : null;
  const save = mk("Save", canRerun ? "ghost" : "primary");
  const cancel = mk("Cancel", "ghost");
  const bar = document.createElement("div");
  bar.className = "edit-bar";
  bar.append(...[rerun, save, cancel].filter(Boolean));
  bubble.replaceWith(ta);
  ta.after(bar);
  const ctl = bar.nextElementSibling; if (ctl && ctl.classList.contains("msg-controls")) ctl.classList.add("hidden");
  ta.focus();
  cancel.onclick = () => renderMessages();
  save.onclick = async () => {
    await api.editMessage(state.story.id, i, ta.value);
    await reloadStory();
  };
  if (rerun) rerun.onclick = async () => {
    await api.editMessage(state.story.id, i, ta.value);
    if (state.story.messages.length - 1 > i) await api.deleteFrom(state.story.id, i + 1);
    await reloadStory();
    chatAction("regenerate");
  };
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); renderMessages(); }
    else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); (rerun || save).click(); }
  });
}

// ---------- safety floor: crisis card + periodic AI reminder ----------
// sessionStorage only (per tab session); every access is guarded because it can
// throw in private modes. Losing it just means the card/reminder can reappear.
function _ss(k, v) {
  try {
    if (v === undefined) return sessionStorage.getItem(k);
    if (v === null) sessionStorage.removeItem(k); else sessionStorage.setItem(k, v);
  } catch { /* storage unavailable */ }
  return null;
}
const AI_REMIND_MS = 3 * 60 * 60 * 1000;     // remind at least every 3 hours of chatting
const AI_IDLE_RESET_MS = 30 * 60 * 1000;     // a 30-minute break starts a fresh stretch
function crisisQuiet() { return _ss("rp-crisis-quiet") === "1"; }
// Players in Japan, Korea, Taiwan, Hong Kong, Thailand, Vietnam or Indonesia (by time zone, else by the
// language they play in) see that place's help lines instead of the US ones. Malaysia reads Indonesian
// menus too but isn't Indonesia: it gets the general card (findahelpline.com), not Indonesia's lines.
const _HELP_ZONES = { "Asia/Tokyo": "jp", "Asia/Seoul": "kr", "Asia/Taipei": "tw", "Asia/Hong_Kong": "hk", "Asia/Macau": "hk",
                      "Asia/Bangkok": "th", "Asia/Ho_Chi_Minh": "vn", "Asia/Saigon": "vn",
                      "Asia/Jakarta": "idn", "Asia/Pontianak": "idn", "Asia/Makassar": "idn", "Asia/Jayapura": "idn",
                      "Asia/Kuala_Lumpur": "us", "Asia/Kuching": "us" };
function _helpRegion() {
  let tz = "";
  try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) {}
  if (_HELP_ZONES[tz]) return _HELP_ZONES[tz];
  const I = window.LANTERN_I18N, menus = (I && I.lang) || "", story = storyLang();
  if (menus === "ja" || story === "ja") return "jp";
  if (menus === "ko" || story === "ko") return "kr";
  if (menus === "zh" || story === "zh") return "tw";
  if (menus === "th" || story === "th") return "th";
  if (menus === "vi" || story === "vi") return "vn";
  if (menus === "id" || story === "id") return "idn";
  return "us";
}
function showCrisisCard() {
  const c = $("#safety-card"); if (!c) return;
  const region = _helpRegion();
  ["us", "jp", "kr", "tw", "hk", "th", "vn", "idn"].forEach((r) => { const el = $("#sc-lines-" + r); if (el) el.classList.toggle("hidden", r !== region); });
  c.classList.remove("hidden");
}
function hideCrisisCard(quiet) {
  const c = $("#safety-card"); if (c) c.classList.add("hidden");
  if (quiet) _ss("rp-crisis-quiet", "1");
}
function noteAiActivity() {
  const now = Date.now();
  const last = +(_ss("rp-ai-last") || 0);
  if (!last || now - last > AI_IDLE_RESET_MS) _ss("rp-ai-since", String(now));
  _ss("rp-ai-last", String(now));
}
function checkAiReminder() {
  if (!state.story) return;
  const now = Date.now();
  const since = +(_ss("rp-ai-since") || 0), last = +(_ss("rp-ai-last") || 0);
  if (!since || !last || now - last > AI_IDLE_RESET_MS) return;
  if (now - since < AI_REMIND_MS) return;
  const char = currentCharacter();
  const who = isGroupStory() ? "everyone in this scene is an AI character"
    : `${(char && char.name) || "this character"} is an AI character`;
  $("#ai-reminder-text").textContent = `Reminder: ${who}, not a person. You've been chatting for a while — a break is always a good idea.`;
  $("#ai-reminder").classList.remove("hidden");
  _ss("rp-ai-since", String(now));   // the next reminder comes 3 hours from now
}
// Minor signal: the account said it (or the character it plays) is under 18.
// The server holds it (non-sexual only, image tools paused) until an admin checks.
function showAgeHold() {
  if (state.me) state.me.age_hold = true;
  if (state.uprefs) state.uprefs.age_hold = true;
  const c = $("#age-hold-card"); if (c) c.classList.remove("hidden");
  loadUserPrefs().then(() => { if (state.story) refreshAiNotice(); });
}
function syncAgeHold(held) {
  if (held === undefined || held === null || ageHeld() === !!held) return;
  if (state.me) state.me.age_hold = !!held;
  if (state.uprefs) state.uprefs.age_hold = !!held;
  if (!held) { const c = $("#age-hold-card"); if (c) c.classList.add("hidden"); }
  loadUserPrefs().then(() => { if (state.story) refreshAiNotice(); });
}
function refreshAiNotice() {
  const n = document.querySelector("#messages .ai-notice");
  if (n) n.outerHTML = aiNoticeHtml();
  const sint = $("#s-intensity");   // the story's own intensity picker locks with the account
  if (sint) { sint.disabled = ageHeld(); sint.title = ageHeld() ? "Non-sexual only while an admin reviews this account" : ""; }
}
function wireSafetyFloor() {
  const ok = $("#safety-card-ok"); if (ok) ok.onclick = () => hideCrisisCard(true);
  const aok = $("#age-hold-ok"); if (aok) aok.onclick = () => $("#age-hold-card").classList.add("hidden");
  const rok = $("#ai-reminder-ok"); if (rok) rok.onclick = () => $("#ai-reminder").classList.add("hidden");
  setInterval(checkAiReminder, 60 * 1000);
}

// ---------- chat ----------
function friendlyError(msg) {
  const m = String(msg || "");
  if (/too fast|429/i.test(m)) return "You're sending messages too fast — give it a moment, then try again.";
  if (/reach|connect|refused|unavailable|timed? ?out|50[234]|backend|offline/i.test(m))
    return "The story model can't be reached right now — it may be starting up. Try again in a minute.";
  if (/empty reply/i.test(m)) return "The model returned an empty reply.";
  return m;
}
function showChatError(msg, retry) {
  const box = $("#messages");
  if (!box) return;
  const row = document.createElement("article");
  row.className = "msg ai err first";
  row.innerHTML = `<div class="who" aria-hidden="true">${_icon("skip")}</div>` +
    `<div class="col"><div class="bubble" role="alert"><b>That reply didn't come through.</b> ${escapeHtml(friendlyError(msg))}</div></div>`;
  if (retry) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "ghost retry"; b.textContent = "Try again";
    b.onclick = () => { row.remove(); retry(); };
    row.querySelector(".bubble").appendChild(b);
  }
  box.appendChild(row);
  scrollToBottom(true);
}

async function chatAction(action, userText, charId, note, opts = {}) {
  if (!state.story || state.streaming) return { ok: false };
  noteAiActivity();
  if (!state.story.model) {
    await api.storyMeta(state.story.id, { model: state.model });
    state.story.model = state.model;
  }
  if (!state.story.model) { alert("Model not available. Build my-roleplayer (ollama create my-roleplayer -f roleplay.Modelfile) or set RP_MODEL to a model you have."); return { ok: false }; }

  // A director's note (the quill) steers whichever reply comes next — once.
  let usedNextNote = false;
  if (!note && state.nextNote && ["send", "regenerate", "swipe", "continue"].includes(action)) {
    note = state.nextNote; usedNextNote = true;
  }
  const ooc = action === "send" && !!opts.ooc;
  const before = state.story.messages;
  const tail = before[before.length - 1];
  const oocReply = ooc || (action === "continue" && !!(tail && tail.ooc)) ||
    ((action === "regenerate" || action === "swipe") && !!((tail && tail.role === "assistant" ? before[before.length - 2] : tail) || {}).ooc);

  // Optimistic UI for a freshly sent user line.
  const voice = action === "send" && !ooc && !!opts.voice;     // said out loud on a voice call
  if (action === "send") state.story.messages.push(ooc ? { role: "user", content: userText, ooc: true }
                                                  : voice ? { role: "user", content: userText, voice: true } : { role: "user", content: userText });
  renderMessages();

  // The reply streams into a pending bubble: a typing cue until the first word.
  const char = currentCharacter();
  let speaker = char;
  if (isGroupStory()) speaker = charId ? state.characters.find((c) => c.id === charId) : null;
  const who = oocReply ? "The narrator" : ((speaker && speaker.name) || (char && char.name) || "They");
  const waking = _aiState === "asleep" || _aiState === "waking";
  const tmp = document.createElement("article");
  tmp.className = "msg ai first pending" + (oocReply ? " ooc" : "");
  const av = oocReply ? `<span class="ooc-av">${_icon("spark")}</span>` : (speaker ? portraitHtml(speaker) : (isGroupStory() ? "👥" : portraitHtml({})));
  tmp.innerHTML = `<div class="who" aria-hidden="true">${av}</div><div class="col"><div class="bubble pending" aria-hidden="true">` +
    `<span class="typing"><i></i><i></i><i></i></span><span class="pending-note">` +
    (waking ? "Waking the story model — the first reply takes about 30 seconds…" : `${escapeHtml(who)} is writing…`) +
    `</span></div></div>`;
  $("#messages").appendChild(tmp);
  const tmpBubble = tmp.querySelector(".bubble");
  scrollToBottom(true);
  announce(waking ? "Waking the story model. The first reply takes about 30 seconds." : `${who} is writing.`);

  state.streaming = true; toggleSendStop(true);
  state.abort = new AbortController();
  let full = "";
  let errorMsg = null;
  let aborted = false;
  let finished = false;

  try {
    noteModelBusy();
    const resp = await fetch("/api/chat", {
      method: "POST", headers: authH({ "Content-Type": "application/json" }),
      body: JSON.stringify({ story_id: state.story.id, action, user_message: userText || null, char_id: charId || null,
                             note: note || null, settings: {}, crisis_quiet: crisisQuiet(), ooc, voice }),
      signal: state.abort.signal,
    });
    if (!resp.ok) {
      // Non-SSE error (e.g. 429 rate-limited, 404): read the JSON detail and
      // surface it — the finally block re-syncs and restores the typed draft.
      let detail = "";
      try { detail = (await resp.json()).detail || ""; } catch {}
      throw new Error(detail || `Request failed (${resp.status})`);
    }
    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const parts = buf.split("\n\n"); buf = parts.pop();
      for (const part of parts) {
        const line = part.replace(/^data: /, "").trim();
        if (!line) continue;
        let obj; try { obj = JSON.parse(line); } catch { continue; }
        if (obj.token) {
          noteModelReplied();
          if (!full) { tmpBubble.classList.remove("pending"); tmpBubble.removeAttribute("aria-hidden"); }
          full += obj.token;
          tmpBubble.innerHTML = formatContent(stripThink(full));
          scrollToBottom();
          if (opts.onToken) opts.onToken(full);
        }
        else if (obj.safety === "crisis") { showCrisisCard(); if (opts.onSafety) opts.onSafety("crisis"); }
        else if (obj.safety === "age_hold") { showAgeHold(); if (opts.onSafety) opts.onSafety("age_hold"); }
        else if (obj.error) { errorMsg = obj.error; }
        else if (obj.done) {
          finished = true;
          syncAgeHold(obj.age_hold);
          updateCtxMeter(obj.prompt_tokens, obj.num_ctx);
          if (obj.memorized) showToast("🧠 Remembered something new");
          if (obj.relationship) {
            state.story.relationship = obj.relationship;
            const d = obj.relationship.last_delta || 0;
            if (d) showToast((d > 0 ? "💗 " : "💔 ") + ((currentCharacter() || {}).name || "They") +
                             (d > 0 ? " warmed toward you" : " cooled toward you"));
          }
          if (obj.objective_updates && obj.objective_updates.length) {
            const u = obj.objective_updates[0];
            showToast((u.status === "done" ? "🎯 Objective complete: " : "🎯 Objective failed: ") + u.text);
          }
        }
      }
    }
  } catch (e) {
    if (e.name === "AbortError") aborted = true;
    else errorMsg = e.message;
  } finally {
    state.streaming = false; state.abort = null; toggleSendStop(false);
    noteModelDone();
    // Stop keeps the partial reply: hand back what had streamed so it's saved.
    let kept = false;
    if (aborted && !finished && !errorMsg && stripThink(full).trim()) {
      try {
        await api.keepPartial(state.story.id, { action, text: full, user_message: userText || null,
                                                char_id: charId || null, ooc, voice });
        kept = true;
      } catch (e) { kept = false; }
    }
    await reloadStory();          // re-sync from the server (source of truth)
    refreshStories();
    checkAiReminder();
    // Nothing was saved for a failed (or stopped, empty) send: give the line back
    // (not a line said on a call: that stays on the call).
    if ((errorMsg || (aborted && !kept)) && action === "send" && userText && !voice) {
      const inp = $("#input"); inp.value = userText; inp.dispatchEvent(new Event("input"));
      if (ooc) setOoc(true);
    }
    if (errorMsg) {
      const retry = action === "send" ? () => $("#composer").requestSubmit()
        : opts.skip ? () => skipThis()
        : () => chatAction(action, null, charId, usedNextNote ? null : note, opts);
      showChatError(errorMsg, retry);
    } else if (aborted) {
      announce(kept ? "Stopped. The reply so far is kept." : "Stopped.");
    } else if (state.story) {
      if (usedNextNote) setNextNote("");
      const last = state.story.messages[state.story.messages.length - 1];
      if (last && last.role === "assistant") announce(`${who} replied: ` + cleanForTTS(last.content).slice(0, 700));
    }
    // Read the finished reply aloud if TTS is on (a call speaks its own replies).
    if (state.tts && !voice && !errorMsg && !aborted && state.story) {
      const last = state.story.messages[state.story.messages.length - 1];
      if (last && last.role === "assistant" && !last.ooc) {
        const vc = isGroupStory() ? (msgCharacter(last) || currentCharacter()) : currentCharacter();
        speak(last.content, null, vc ? vc.id : null);
      }
    }
  }
  return { ok: !errorMsg && !aborted, aborted, error: errorMsg, text: full };
}

// ---------- voice calls ----------
// Talk to a character out loud. The microphone is read on the audio thread
// (static/call-worklet.js); a small loudness detector finds where each thing you say
// starts and ends; that clip goes as a 16 kHz WAV to /api/stt, which turns it into
// text on LANTERN's own pod; the words go in as a normal chat turn marked voice (so
// the story, memory and safety work exactly as for a typed line); and the reply is
// spoken in the character's voice sentence by sentence while it's still being
// written. Half duplex: it doesn't listen while they speak (tap their picture to cut
// in), which also keeps their voice from being heard as yours.
const CALL = {
  on: false, phase: "idle", muted: false, ctx: null, stream: null, node: null, sink: null,
  rate: 48000, floor: 0.004, speech: false, voicedMs: 0, silentMs: 0, uttMs: 0, pre: [], preMs: 0, chunks: [],
  holdUntil: 0, queue: [], fetching: [], src: null, playing: false, aborts: new Set(), queued: 0,
  replyDone: true, gen: 0, turn: 0, fails: 0, started: 0, timer: null, wake: null, char: null, storyId: null,
};
const CALL_START_MS = 160;        // this much loud sound starts an utterance
const CALL_END_SILENCE_MS = 900;  // ...and this much quiet ends it
const CALL_MAX_UTT_MS = 30000, CALL_MIN_UTT_MS = 350, CALL_PREROLL_MS = 300;

function callSupported() {
  return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.AudioWorkletNode
            && (window.AudioContext || window.webkitAudioContext));
}
function callOpen() { const ov = $("#call"); return !!ov && !ov.classList.contains("hidden"); }
function syncCallBtn() {
  const b = $("#call-btn"); if (!b) return;
  b.classList.toggle("hidden", !(state.story && state.callsOn && currentCharacter() && !isGroupStory() && callSupported()));
}

function _callSet(phase, note) {
  if (phase === "listening") CALL.holdUntil = Date.now() + 350;   // let their last word's echo die away
  if (CALL.on) _lastActivity = Date.now();       // a call going on is activity: the app lock waits
  CALL.phase = phase;
  const ov = $("#call"); if (!ov) return;
  ov.dataset.phase = phase;
  const name = (CALL.char && CALL.char.name) || "They";
  const waking = _aiState === "asleep" || _aiState === "waking";
  $("#call-status").textContent = note || ({
    connecting: "Calling…",
    listening: "Listening. Speak when you're ready.",
    hearing: "Listening…",
    thinking: waking ? `Waking ${name}… the first reply takes about 30 seconds.` : `${name} is thinking…`,
    speaking: `${name} is speaking. Tap their picture to cut in.`,
    muted: "You're muted.",
    ended: "Call ended.",
  }[phase] || "");
  const face = $("#call-face");
  if (face) face.setAttribute("aria-label", phase === "speaking" || phase === "thinking" ? `Cut in on ${name}` : name);
}
function _callFmt(s) { return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; }
function _callTick() { if (CALL.started) $("#call-timer").textContent = _callFmt(Math.floor((Date.now() - CALL.started) / 1000)); }

async function startCall() {
  if (CALL.on || callOpen() || !state.story || state.streaming) return;
  const char = currentCharacter();
  if (!char || isGroupStory()) return;
  stopSpeaking();                                  // the read-aloud voice, if it's going
  Object.assign(CALL, { on: true, char, storyId: state.story.id, muted: false, fails: 0, queue: [], fetching: [],
                        queued: 0, replyDone: true, speech: false, chunks: [], pre: [], preMs: 0, voicedMs: 0,
                        silentMs: 0, uttMs: 0, floor: 0.004, playing: false, src: null, started: 0 });
  $("#call-portrait").innerHTML = portraitHtml(char);
  $("#call-name").textContent = char.name;
  $("#call-you").textContent = ""; $("#call-you").classList.add("hidden");
  $("#call-them").textContent = "";
  $("#call-timer").textContent = "00:00";
  _callMuteUi();
  $("#call-end").querySelector("span").textContent = "End";
  $("#call").classList.remove("hidden");
  document.body.classList.add("in-call");
  _callSet("connecting");
  $("#call-end").focus();
  const AC = window.AudioContext || window.webkitAudioContext;
  try { CALL.ctx = new AC(); await CALL.ctx.resume(); }        // inside the tap, so phones allow sound
  catch (e) { endCall("Your browser couldn't start audio for a call.", { keepOpen: true }); return; }
  CALL.rate = CALL.ctx.sampleRate;
  let ready, stream;
  try {
    [ready, stream] = await Promise.all([
      jget("/api/call/ready").catch(() => ({ ok: false, why: "Couldn't reach LANTERN. Check your connection." })),
      navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true,
                                                     autoGainControl: true, channelCount: 1 } }),
    ]);
  } catch (e) {
    const name = e && e.name;
    endCall(name === "NotAllowedError" || name === "SecurityError"
      ? "A call needs your microphone. Allow it for this site in your browser's settings, then try again."
      : name === "NotFoundError" ? "No microphone was found on this device." : "Couldn't open the microphone.",
      { keepOpen: true });
    return;
  }
  if (!CALL.on) { stream.getTracks().forEach((t) => t.stop()); return; }   // hung up while it rang
  CALL.stream = stream;
  if (!ready || !ready.ok) { endCall((ready && ready.why) || "Voice calls are unavailable right now.", { keepOpen: true }); return; }
  try {
    await CALL.ctx.audioWorklet.addModule("/static/call-worklet.js?v=1");
    const src = CALL.ctx.createMediaStreamSource(stream);
    CALL.node = new AudioWorkletNode(CALL.ctx, "lantern-mic-tap");
    CALL.sink = CALL.ctx.createGain(); CALL.sink.gain.value = 0;   // keeps the tap running, silently
    src.connect(CALL.node); CALL.node.connect(CALL.sink); CALL.sink.connect(CALL.ctx.destination);
    CALL.node.port.onmessage = (ev) => _callMic(ev.data);
  } catch (e) { endCall("Your browser couldn't start the call audio.", { keepOpen: true }); return; }
  if (!CALL.on) return;
  CALL.started = Date.now(); _callTick(); CALL.timer = setInterval(_callTick, 1000);
  _callWake();
  announce(`Call connected with ${char.name}.`);
  _callSet("listening", ready.warming ? "Connected. The voice is still warming up, so the first answer may take a little longer. Go ahead." : null);
}

async function _callWake() {
  try { if (CALL.on && navigator.wakeLock && !CALL.wake) CALL.wake = await navigator.wakeLock.request("screen"); } catch (e) { CALL.wake = null; }
}

// One ~20 ms block of microphone samples: find where speech starts and ends.
function _callMic(x) {
  if (!CALL.on) return;
  let sum = 0;
  for (let i = 0; i < x.length; i++) sum += x[i] * x[i];
  const rms = Math.sqrt(sum / x.length), ms = x.length / CALL.rate * 1000;
  const lv = $("#call-level"); if (lv) lv.style.setProperty("--lv", Math.min(1, rms * 14).toFixed(3));
  const open = !CALL.muted && (CALL.phase === "listening" || CALL.phase === "hearing") && Date.now() >= CALL.holdUntil;
  if (!open) { CALL.pre = []; CALL.preMs = 0; CALL.voicedMs = 0; return; }
  if (!CALL.speech) CALL.floor = CALL.floor * 0.97 + Math.min(rms, 0.03) * 0.03;   // the room's own noise
  const loud = rms > Math.max(0.012, CALL.floor * 3.5);
  if (loud) _lastActivity = Date.now();         // talking counts as being here (app lock)
  if (!CALL.speech) {
    CALL.pre.push(x); CALL.preMs += ms;       // keep the start of the first word
    while (CALL.preMs > CALL_PREROLL_MS && CALL.pre.length > 1) CALL.preMs -= CALL.pre.shift().length / CALL.rate * 1000;
    CALL.voicedMs = loud ? CALL.voicedMs + ms : Math.max(0, CALL.voicedMs - ms);
    if (CALL.voicedMs >= CALL_START_MS) {
      Object.assign(CALL, { speech: true, chunks: CALL.pre, pre: [], uttMs: CALL.preMs, preMs: 0, silentMs: 0 });
      _callSet("hearing");
    }
    return;
  }
  CALL.chunks.push(x); CALL.uttMs += ms;
  CALL.silentMs = loud ? 0 : CALL.silentMs + ms;
  if (CALL.silentMs >= CALL_END_SILENCE_MS || CALL.uttMs >= CALL_MAX_UTT_MS) _callHeard();
}

// 16 kHz mono 16-bit WAV from the captured blocks (box-filtered down from the mic's rate).
function _callWav(parts, rate) {
  let n = 0; for (const p of parts) n += p.length;
  const flat = new Float32Array(n); let o = 0;
  for (const p of parts) { flat.set(p, o); o += p.length; }
  const ratio = rate / 16000, outN = Math.max(0, Math.floor(n / ratio)), pcm = new Int16Array(outN);
  for (let i = 0; i < outN; i++) {
    const a = Math.floor(i * ratio), b = Math.min(n, Math.max(a + 1, Math.floor((i + 1) * ratio)));
    let acc = 0; for (let j = a; j < b; j++) acc += flat[j];
    const v = Math.max(-1, Math.min(1, acc / (b - a)));
    pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
  }
  const buf = new ArrayBuffer(44 + pcm.length * 2), dv = new DataView(buf);
  const str = (at, t) => { for (let i = 0; i < t.length; i++) dv.setUint8(at + i, t.charCodeAt(i)); };
  str(0, "RIFF"); dv.setUint32(4, 36 + pcm.length * 2, true); str(8, "WAVE"); str(12, "fmt ");
  dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true);
  dv.setUint32(24, 16000, true); dv.setUint32(28, 32000, true); dv.setUint16(32, 2, true); dv.setUint16(34, 16, true);
  str(36, "data"); dv.setUint32(40, pcm.length * 2, true);
  new Int16Array(buf, 44).set(pcm);
  return new Blob([buf], { type: "audio/wav" });
}

// They stopped talking: transcribe it, then send it as the next turn.
async function _callHeard() {
  const parts = CALL.chunks, dur = CALL.uttMs, tail = CALL.silentMs;
  Object.assign(CALL, { speech: false, chunks: [], voicedMs: 0, silentMs: 0, uttMs: 0 });
  if (dur - tail < CALL_MIN_UTT_MS) { _callSet(CALL.muted ? "muted" : "listening"); return; }   // a click, not words
  let drop = Math.max(0, tail - 250);           // most of the trailing quiet isn't needed
  while (drop > 0 && parts.length > 1) {
    const pm = parts[parts.length - 1].length / CALL.rate * 1000;
    if (pm > drop) break;
    parts.pop(); drop -= pm;
  }
  _callSet("thinking", "…");
  let text = "";
  try {
    const lang = storyLang() || (navigator.language || "en").slice(0, 2).toLowerCase();   // what you'll speak
    const res = await fetch("/api/stt?lang=" + encodeURIComponent(lang), {
      method: "POST", headers: authH({ "Content-Type": "audio/wav" }), body: _callWav(parts, CALL.rate) });
    if (!res.ok) {
      let d = ""; try { d = (await res.json()).detail || ""; } catch (e) {}
      throw new Error(d || `Couldn't hear that (${res.status}).`);
    }
    text = String((await res.json()).text || "").trim();
  } catch (e) {
    if (!CALL.on) return;
    CALL.fails++;
    if (CALL.fails >= 3) { endCall(e.message || "The voice service isn't answering.", { keepOpen: true }); return; }
    _callSet(CALL.muted ? "muted" : "listening", `${e.message || "Couldn't hear that."} Try again.`);
    return;
  }
  if (!CALL.on) return;
  CALL.fails = 0;
  if (!text) { _callSet(CALL.muted ? "muted" : "listening", "Didn't catch that. Say it again?"); return; }
  const you = $("#call-you"); you.textContent = text; you.classList.remove("hidden");
  $("#call-them").textContent = "";
  await _callTurn(text);
}

async function _callTurn(text) {
  const turn = ++CALL.turn;
  Object.assign(CALL, { queued: 0, replyDone: false });
  _callSet("thinking");
  const r = await chatAction("send", text, null, null, {
    voice: true,
    onToken: (full) => { if (CALL.on && CALL.turn === turn) _callReply(full, false); },
    onSafety: () => {
      if (CALL.on) endCall("Call ended so you can see a note from LANTERN in the chat.", { keepStream: true });
    },
  });
  if (!CALL.on || CALL.turn !== turn) return;
  CALL.replyDone = true;
  if (r && r.ok) _callReply(r.text, true);
  else if (r && r.error) { _callSet(CALL.muted ? "muted" : "listening", r.error); return; }
  _callMaybeListen();
}

// What's said out loud: the reply without *actions*, think blocks or markdown.
function _callSpoken(full) {
  let t = stripThink(full || "").replace(/\*[^*]*\*/g, " ").replace(/\*[^*]*$/, "");
  const name = CALL.char && CALL.char.name;
  if (name && t.trimStart().startsWith(name + ":")) t = t.trimStart().slice(name.length + 1);
  return t.replace(/[_`#>~"“”]/g, "").replace(/\s+/g, " ").replace(/^\s+/, "");   // apostrophes stay
}

// Queue each finished sentence for the voice as the reply streams in: the first one
// as soon as it's complete (to start speaking quickly), later ones in batches.
function _callReply(full, final) {
  const spoken = _callSpoken(full);
  $("#call-them").textContent = spoken.trim();
  const rest = spoken.slice(CALL.queued);
  const re = /[.!?…]+["'”’)\]]*\s/g;
  let cut = -1, m;
  while ((m = re.exec(rest))) {
    cut = m.index + m[0].length;
    if (CALL.queued === 0 && cut >= 8) break;
  }
  if (final) cut = rest.length;
  if (cut <= 0) return;
  const piece = rest.slice(0, cut).trim();
  if (!piece || (!final && CALL.queued > 0 && piece.length < 24)) return;   // wait for a bit more
  CALL.queued += cut;
  CALL.queue.push(piece);
  _callPump();
}

function _callPump() {
  while (CALL.fetching.length < 2 && CALL.queue.length) CALL.fetching.push(_callFetchVoice(CALL.queue.shift()));
  if (!CALL.playing && CALL.fetching.length) _callPlayNext();
}

async function _callFetchVoice(text) {
  const ac = new AbortController(); CALL.aborts.add(ac);
  try {
    const res = await fetch("/api/tts", {
      method: "POST", headers: authH({ "Content-Type": "application/json" }),
      body: JSON.stringify({ text, character_id: CALL.char ? CALL.char.id : null, language: textLang(text) || null }), signal: ac.signal });
    if (!res.ok) throw new Error("tts " + res.status);
    return { text, buf: await CALL.ctx.decodeAudioData(await res.arrayBuffer()) };
  } catch (e) {
    return e && e.name === "AbortError" ? { skip: true } : { text };   // no buffer: the device's own voice
  } finally { CALL.aborts.delete(ac); }
}

async function _callPlayNext() {
  if (!CALL.on || CALL.playing || !CALL.fetching.length) return;
  const gen = CALL.gen;
  CALL.playing = true;
  _callSet("speaking");
  const item = await CALL.fetching[0];
  if (gen !== CALL.gen || !CALL.on) return;
  CALL.fetching.shift();
  const after = () => {
    if (gen !== CALL.gen) return;
    CALL.playing = false; CALL.src = null;
    if (CALL.on) { _callPump(); _callMaybeListen(); }
  };
  if (item.skip) { after(); return; }
  if (item.buf && CALL.ctx) {
    const src = CALL.ctx.createBufferSource();
    src.buffer = item.buf; src.connect(CALL.ctx.destination); src.onended = after;
    CALL.src = src; src.start();
    return;
  }
  if ("speechSynthesis" in window) {           // the voice server didn't answer this time
    try {
      const u = new SpeechSynthesisUtterance(item.text);
      _voiceForLang(u, null);
      u.onend = after; u.onerror = after; window.speechSynthesis.speak(u);
      return;
    } catch (e) {}
  }
  after();
}

function _callMaybeListen() {
  if (!CALL.on || !CALL.replyDone || CALL.playing || CALL.queue.length || CALL.fetching.length) return;
  _callSet(CALL.muted ? "muted" : "listening");
}

// Stop their voice (and the reply still being written) and listen again.
function _callStopVoice() {
  CALL.gen++;
  CALL.queue = []; CALL.fetching = [];
  CALL.aborts.forEach((a) => { try { a.abort(); } catch (e) {} }); CALL.aborts.clear();
  if (CALL.src) { try { CALL.src.onended = null; CALL.src.stop(); } catch (e) {} CALL.src = null; }
  try { if ("speechSynthesis" in window) window.speechSynthesis.cancel(); } catch (e) {}
  CALL.playing = false;
}
function callInterrupt() {
  if (!CALL.on || (CALL.phase !== "speaking" && CALL.phase !== "thinking")) return;
  _callStopVoice();
  if (!CALL.replyDone && state.streaming && state.abort) state.abort.abort();   // what came so far is kept
  CALL.replyDone = true; CALL.turn++;
  _callSet(CALL.muted ? "muted" : "listening");
}

function _callMuteUi() {
  const b = $("#call-mute"); if (!b) return;
  b.setAttribute("aria-pressed", CALL.muted ? "true" : "false");
  b.querySelector("use").setAttribute("href", CALL.muted ? "#ic-mic-off" : "#ic-mic");
  b.querySelector("span").textContent = CALL.muted ? "Unmute" : "Mute";
}
function callMute() {
  if (!CALL.on) return;
  CALL.muted = !CALL.muted;
  if (CALL.stream) CALL.stream.getAudioTracks().forEach((t) => { t.enabled = !CALL.muted; });
  if (CALL.muted) Object.assign(CALL, { speech: false, chunks: [], voicedMs: 0 });
  _callMuteUi();
  if (["listening", "hearing", "muted"].includes(CALL.phase)) _callSet(CALL.muted ? "muted" : "listening");
}

// End the call. keepOpen leaves the screen up to say why (End becomes Close);
// keepStream lets a reply that's being written finish in the chat.
function endCall(reason = "", opts = {}) {
  const wasOn = CALL.on, secs = CALL.started ? Math.round((Date.now() - CALL.started) / 1000) : 0;
  CALL.on = false; CALL.started = 0;
  clearInterval(CALL.timer); CALL.timer = null;
  _callStopVoice();
  if (!opts.keepStream && !CALL.replyDone && state.streaming && state.abort) state.abort.abort();
  CALL.replyDone = true; CALL.turn++;
  if (CALL.node) { try { CALL.node.port.onmessage = null; CALL.node.disconnect(); } catch (e) {} CALL.node = null; }
  if (CALL.stream) { CALL.stream.getTracks().forEach((t) => t.stop()); CALL.stream = null; }
  if (CALL.ctx) { try { CALL.ctx.close(); } catch (e) {} CALL.ctx = null; }
  if (CALL.wake) { try { CALL.wake.release(); } catch (e) {} CALL.wake = null; }
  if (opts.keepOpen && callOpen()) {
    _callSet("ended", reason || "Call ended.");
    $("#call-end").querySelector("span").textContent = "Close";
    return;
  }
  const ov = $("#call"); if (ov) { ov.classList.add("hidden"); ov.dataset.phase = "idle"; }
  document.body.classList.remove("in-call");
  if (state.story) renderMessages();
  const btn = $("#call-btn"); if (btn && !btn.classList.contains("hidden")) btn.focus();
  if (reason) showToast(reason);
  else if (wasOn && secs) showToast(`Call ended · ${_callFmt(secs)}`);
}

// Draft the user's next line into the composer, persisting nothing.
async function impersonate() {
  if (!state.story || state.streaming) return;
  if (!state.story.model) {
    await api.storyMeta(state.story.id, { model: state.model });
    state.story.model = state.model;
  }
  if (!state.story.model) { alert("Model not available. Build my-roleplayer (ollama create my-roleplayer -f roleplay.Modelfile) or set RP_MODEL to a model you have."); return; }
  const input = $("#input"); const btn = $("#impersonate-btn");
  const saved = input.value;
  // Don't silently throw away a reply the user already started typing.
  if (saved.trim() && !confirm("Replace your current draft with a suggested reply?")) return;
  // toggleSendStop(true) swaps Send for Stop and disables the box — so Stop can
  // cancel the draft and a mid-draft Send/Enter can't silently clear it.
  state.streaming = true; toggleSendStop(true); if (btn) btn.disabled = true;
  state.abort = new AbortController();
  let full = ""; let errorMsg = null;
  input.value = ""; input.placeholder = "✍️ drafting your reply…";
  try {
    noteModelBusy();
    const resp = await fetch("/api/chat", {
      method: "POST", headers: authH({ "Content-Type": "application/json" }),
      body: JSON.stringify({ story_id: state.story.id, action: "impersonate", settings: {} }),
      signal: state.abort.signal,
    });
    if (!resp.ok) {
      errorMsg = (await resp.json().catch(() => ({}))).detail || ("HTTP " + resp.status);
    } else {
      const reader = resp.body.getReader(); const dec = new TextDecoder(); let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const parts = buf.split("\n\n"); buf = parts.pop();
        for (const part of parts) {
          const line = part.replace(/^data: /, "").trim();
          if (!line) continue;
          let obj; try { obj = JSON.parse(line); } catch { continue; }
          if (obj.token) { noteModelReplied(); full += obj.token; input.value = stripThink(full); input.dispatchEvent(new Event("input")); }
          else if (obj.error) errorMsg = obj.error;
          else if (obj.done && obj.text) { input.value = stripThink(obj.text); input.dispatchEvent(new Event("input")); }
        }
      }
    }
  } catch (e) { if (e.name !== "AbortError") errorMsg = e.message; }
  finally {
    state.streaming = false; state.abort = null; toggleSendStop(false); if (btn) btn.disabled = false;
    noteModelDone();
    input.placeholder = composerPlaceholder();
    // On any error, give the user their original text back (don't strand a
    // partial, untrusted draft). A user-pressed Stop keeps whatever streamed.
    if (errorMsg) { showToast("⚠️ " + errorMsg); input.value = saved; input.dispatchEvent(new Event("input")); }
    input.focus();
  }
}

// Draft a character card from a one-line concept, filling the editor fields.
async function generateCharacter() {
  const concept = $("#c-concept").value.trim();
  if (!concept) { showToast("Describe the character first."); return; }
  if (!state.model) { showToast("Pick a model first (top bar)."); return; }
  const btn = $("#c-generate"); const orig = btn.textContent;
  btn.disabled = true; btn.textContent = "✨ Generating…";
  try {
    const r = await fetch("/api/generate_character", {
      method: "POST", headers: authH({ "Content-Type": "application/json" }),
      body: JSON.stringify({ concept, model: state.model }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j.ok) throw new Error(j.detail || "generation failed");
    const c = j.character; const set = (id, v) => { if (v) $(id).value = v; };
    set("#c-name", c.name); set("#c-description", c.description);
    set("#c-personality", c.personality); set("#c-scenario", c.scenario);
    set("#c-greeting", c.greeting);
    updatePermTokens();
    showToast("✨ Drafted — review and tweak, then Save.");
  } catch (e) { showToast("⚠️ " + e.message); }
  finally { btn.disabled = false; btn.textContent = orig; }
}

// Theme: system (follow OS) / dark / light, remembered in localStorage.
const THEME_LABELS = { system: "🌗 Auto", dark: "🌙 Dark", light: "☀️ Light" };
function _theme() { try { return localStorage.getItem("rp-theme") || "system"; } catch (e) { return "system"; } }
function applyTheme(t) {
  if (t === "dark" || t === "light") document.documentElement.setAttribute("data-theme", t);
  else document.documentElement.removeAttribute("data-theme");
  const b = $("#theme-btn"); if (b) b.textContent = THEME_LABELS[t] || THEME_LABELS.system;
  document.querySelectorAll("#prefs-theme [data-theme-opt]").forEach((o) =>
    o.setAttribute("aria-checked", o.dataset.themeOpt === (t || "system") ? "true" : "false"));
}
function setTheme(t) {
  if (!["system", "dark", "light"].includes(t)) t = "system";
  try { localStorage.setItem("rp-theme", t); } catch (e) {}
  applyTheme(t);
}
function cycleTheme() {
  const order = ["system", "dark", "light"];
  setTheme(order[(order.indexOf(_theme()) + 1) % order.length]);
}

// Appearance palette (the "change the background" switcher): retints the whole
// look. Orthogonal to the light/dark theme above — the two compose. Saved per
// device in localStorage, like the theme.
const PALETTES = ["violet", "ocean", "ember", "forest", "wasteland", "rose"];
function _palette() {
  try { const p = localStorage.getItem("rp-palette"); return PALETTES.includes(p) ? p : "violet"; }
  catch (e) { return "violet"; }
}
function applyPalette(p) {
  if (!PALETTES.includes(p)) p = "violet";
  if (p === "violet") document.documentElement.removeAttribute("data-palette");
  else document.documentElement.setAttribute("data-palette", p);
  document.querySelectorAll(".swatch[data-palette]").forEach((b) => {
    b.setAttribute("aria-pressed", b.dataset.palette === p ? "true" : "false");
  });
  const nm = $("#prefs-palette-name");
  const cur = document.querySelector(`.swatch[data-palette="${p}"]`);
  if (nm && cur) nm.textContent = cur.title || p;
}
function setPalette(p) {
  try { localStorage.setItem("rp-palette", p); } catch (e) {}
  applyPalette(p);
}
// Appearance lives in Preferences now (the old header popover is gone).
function toggleAppearancePop() { navigate("#/preferences/appearance"); }

// ---------- keyboard shortcuts ----------
function _openModals() { return [...document.querySelectorAll(".modal:not(.hidden)")]; }
function _isTyping(el) {
  return el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}
function _lastIdx() { const m = state.story && state.story.messages; return m && m.length ? m.length - 1 : -1; }
function _lastIsAssistant() { const i = _lastIdx(); return i >= 0 && state.story.messages[i].role === "assistant"; }

const SHORTCUTS = [
  ["Enter", "Send message"],
  ["Shift+Enter", "New line"],
  ["← / →", "Previous / next version of the last reply"],
  ["R", "Regenerate last reply"],
  ["G", "Guided regenerate (give a note)"],
  ["C", "Focus the composer"],
  ["M", "Memories"],
  ["O", "Objectives"],
  ["B", "Branches"],
  [",", "Story settings"],
  ["Esc", "Close dialog / cancel"],
  ["?", "Show this list"],
];
function showShortcuts() { showToast("⌨️ Shortcuts — " + SHORTCUTS.map(([k, d]) => `${k}: ${d}`).join("  ·  ")); }

function bindShortcuts() {
  document.addEventListener("keydown", (e) => {
    // Escape always works: cancel an open guide box, else close the top modal.
    if (e.key === "Escape") {
      if (_openMenu) { closeMenu(true); return; }
      const qp = $("#quill-pop"); if (qp && !qp.classList.contains("hidden")) { closeQuill(true); return; }
      const guide = document.querySelector(".guide-row");
      if (guide) { guide.remove(); return; }
      const modals = _openModals();
      if (modals.length) { modals[modals.length - 1].classList.add("hidden"); return; }
      const cp = $("#context-panel");   // the Story panel drawer (its own scrim, not a .modal)
      if (cp && cp.classList.contains("open")) { closeContext(); const cb = $("#context-btn"); if (cb) cb.focus(); return; }
      return;
    }
    // Command palette — works from anywhere, even while typing.
    if ((e.ctrlKey || e.metaKey) && (e.key === "k" || e.key === "K")) { e.preventDefault(); openCmdK(); return; }
    // Everything below is a single-key shortcut: ignore it while typing, while a
    // modal is open, or with a modifier held (so it never eats real input).
    if (_isTyping(e.target) || _openModals().length || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "?") { e.preventDefault(); showShortcuts(); return; }
    if (!state.story || state.streaming) return;
    const i = _lastIdx();
    if (e.key === "c") { e.preventDefault(); const inp = $("#input"); if (inp) inp.focus(); return; }
    if (e.key === "m") { e.preventDefault(); openMemoryModal(); return; }
    if (e.key === "o") { e.preventDefault(); openObjectivesModal(); return; }
    if (e.key === "b") { e.preventDefault(); openBranchModal(); return; }
    if (e.key === ",") { e.preventDefault(); openSettings(); return; }
    if (e.key === "r") { if (_lastIsAssistant()) { e.preventDefault(); chatAction("regenerate"); } return; }
    if (e.key === "g") { if (_lastIsAssistant()) { e.preventDefault(); const b = [...document.querySelectorAll("#messages .msg.ai:not(.err) .bubble")].pop(); if (b) startGuide(i, b); } return; }
    if (e.key === "ArrowLeft") { if (_lastIsAssistant()) { e.preventDefault(); swipe(i, -1); } return; }
    if (e.key === "ArrowRight") { if (_lastIsAssistant()) { e.preventDefault(); swipe(i, 1); } return; }
  });
}

function showToast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => t.classList.add("hidden"), 6000);
}

function updateTtsBtn() {
  const b = $("#tts-btn");
  if (b) b.setAttribute("aria-checked", state.tts ? "true" : "false");
  const sw = $("#prefs-tts"); if (sw) sw.setAttribute("aria-checked", state.tts ? "true" : "false");
}
function setTts(on) {
  state.tts = !!on;
  try { localStorage.setItem("rp_tts", state.tts ? "1" : "0"); } catch {}
  if (!state.tts) stopSpeaking();
  updateTtsBtn();
}

function swipe(i, dir) {
  if (state.streaming) return;
  const m = state.story.messages[i];
  const swipes = m.swipes || [m.content];
  let id = m.swipe_id || 0;
  if (dir > 0 && id >= swipes.length - 1) { chatAction("swipe"); return; }  // generate a new alternate
  id = Math.max(0, Math.min(swipes.length - 1, id + dir));
  m.swipe_id = id; m.content = swipes[id];
  const rec = (m.recalls || [])[id];
  if (rec) m.recall = rec; else delete m.recall;     // the spark follows the version shown
  renderMessages();
  api.selectSwipe(state.story.id, i, id).catch(() => reloadStory());  // resync if the server rejected it
}

async function deleteFrom(i) {
  if (state.streaming) return;
  if (!confirm("Delete this message and everything after it?")) return;
  await api.deleteFrom(state.story.id, i);
  await reloadStory();
  refreshStories();
}

async function reloadStory() {
  if (!state.story) return;
  state.story = await api.getStory(state.story.id);
  renderMessages();
  updateHeader();
}

function toggleSendStop(streaming) {
  const send = $("#send-btn"), stop = $("#stop-btn"), inp = $("#input");
  const had = document.activeElement;
  send.classList.toggle("hidden", streaming);
  stop.classList.toggle("hidden", !streaming);
  inp.readOnly = streaming;
  const log = $("#messages"); if (log) log.setAttribute("aria-busy", streaming ? "true" : "false");
  if (streaming && had === send) stop.focus();
  else if (!streaming && had === stop) inp.focus();
  updateJumpLatest();
}

function updateCtxMeter(prompt_tokens, num_ctx) {
  const el = $("#ctx-meter");
  if (prompt_tokens == null || !num_ctx) { el.classList.add("hidden"); return; }
  el.classList.remove("hidden");
  el.textContent = `ctx ${prompt_tokens} / ${num_ctx}`;
  const ratio = prompt_tokens / num_ctx;
  el.classList.toggle("warn", ratio >= 0.75 && ratio < 0.95);
  el.classList.toggle("over", ratio >= 0.95);
}

// ---------- story lifecycle ----------
async function startStoryWith(char) {
  const alts = (char.alternate_greetings || []).filter((g) => g && g.trim());
  if (alts.length) { openGreetChooser(char, alts); return; }
  await createStoryWithGreeting(char, char.greeting);
}

async function createStoryWithGreeting(char, greeting) {
  const messages = [];
  if (greeting && greeting.trim()) messages.push({ role: "assistant", content: greeting });
  const created = await api.createStory({
    title: char.name, character_id: char.id, character_name: char.name,
    model: state.model, messages, world: char.world || state.activeWorld || "",
  });
  state.story = created;
  await refreshStories();
  renderMessages(); updateHeader();
  $("#ctx-meter").classList.add("hidden");
  $("#input").focus();
}

function openGreetChooser(char, alts) {
  const box = $("#greet-options");
  box.innerHTML = "";
  const options = [{ label: "Default greeting", text: char.greeting || "" }];
  alts.forEach((g, i) => options.push({ label: `Alternate ${i + 1}`, text: g }));
  for (const o of options) {
    const el = document.createElement("div");
    el.className = "greet-option";
    const preview = o.text ? (o.text.length > 400 ? o.text.slice(0, 400) + "…" : o.text) : "(empty opening)";
    el.innerHTML = `<div class="label">${escapeHtml(o.label)}</div>${formatContent(preview)}`;
    el.onclick = () => { $("#greet-modal").classList.add("hidden"); createStoryWithGreeting(char, o.text); };
    box.appendChild(el);
  }
  $("#greet-modal").classList.remove("hidden");
}

function openGroupModal() {
  if (state.characters.length < 2) { alert("Create at least two characters first."); return; }
  const box = $("#group-pick");
  box.innerHTML = "";
  for (const c of state.characters) {
    const label = document.createElement("label");
    label.innerHTML = `<input type="checkbox" value="${escapeHtml(c.id)}" /> <span class="em">${avatarHtml(c)}</span> <span>${escapeHtml(c.name)}</span>`;
    box.appendChild(label);
  }
  $("#group-modal").classList.remove("hidden");
}

async function createGroupStory() {
  const ids = [...$("#group-pick").querySelectorAll("input:checked")].map((i) => i.value);
  if (ids.length < 2) { alert("Pick at least two characters."); return; }
  const members = ids.map((id) => state.characters.find((c) => c.id === id)).filter(Boolean);
  const messages = [];
  for (const c of members) {
    if (c.greeting && c.greeting.trim())
      messages.push({ role: "assistant", content: c.greeting, char_id: c.id, name: c.name, swipes: [c.greeting], swipe_id: 0 });
  }
  const title = "Group: " + members.map((c) => c.name).join(" & ");
  const created = await api.createStory({ title, member_ids: ids, character_name: title, model: state.model, messages, world: state.activeWorld || "" });
  $("#group-modal").classList.add("hidden");
  state.story = created;
  await refreshStories();
  renderMessages(); updateHeader();
  $("#ctx-meter").classList.add("hidden");
  $("#input").focus();
}

async function openStory(id) {
  state.story = await api.getStory(id);
  renderStories(); renderMessages(); updateHeader();
  $("#ctx-meter").classList.add("hidden");
  if (state.story && state.story.checkin_unread) markCheckinSeen(state.story.id);
}

// ---------- home hub (dashboard landing) ----------
function goHome() { navigate("#/home"); }

// ---------- illustrated covers (until a story has real art) ----------
// Every story without a scene image or portrait gets a small painted-style night
// scene in LANTERN's palette — a castle, forest, mountains, town, sea or city,
// picked from the story's own words — so cards never fall back to flat colour.
// Deterministic: the same story always draws the same scene. Step 6 replaces
// these with generated cover art; they stay as the offline fallback.
function _hash32(str) {
  let h = 2166136261 >>> 0; const s = String(str || "x");
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; }
  return h >>> 0;
}
function _rng(seed) {                       // mulberry32
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const SCENE_MOTIFS = [
  ["city", /\b(cyber\w*|neon|space\w*|starship|galax\w*|planets?|station|androids?|robots?|mechs?|futur\w*|sci-?fi|cryo\w*|metropolis|city|downtown|corporat\w*|hackers?|colony|orbit\w*|superhero\w*)\b/i],
  ["sea", /\b(seas?|ocean|ships?|sail\w*|salt\w*|pirates?|privateers?|harbou?r|port|islands?|tides?|captain|shipwreck|coast|beach|mermaids?|sirens?|voyage)\b/i],
  ["castle", /\b(crowns?|crownless|heirs?|kings?|queens?|princes?|princess\w*|thrones?|courts?|castles?|keep|kingdoms?|empires?|royal\w*|knights?|lords?|duke|palace|realm|regent|manor|mansion|academy)\b/i],
  ["forest", /\b(groves?|forests?|woods?|whisper\w*|elf|elven|elves|druids?|glades?|rangers?|fae|fair(y|ies)|faerie|wild\w*|witch\w*|hollow|moss\w*|thicket)\b/i],
  ["mountains", /\b(north\w*|mountains?|peaks?|snow\w*|frost\w*|winter|ice|icy|accord|summit|glacier|highlands?|dwar\w*|cliffs?)\b/i],
  ["town", /\b(inn|tavern|quiet|towns?|village|caf[eé]|bar|shop|home|cottage|street|market|bakery|library|hearth|neighbou?r\w*)\b/i],
];
const _sceneCache = new Map();

function _f(n) { return Math.round(n * 10) / 10; }
function _poly(pts) { return pts.map((p) => _f(p[0]) + "," + _f(p[1])).join(" "); }

// A ridge line across the whole width, closed to the bottom (hills or peaks).
function _ridge(r, y0, amp, n, jag) {
  const step = 400 / n; let d = `M0,220 L0,${_f(y0 + (r() - .5) * amp)}`;
  let px = 0, py = y0;
  for (let i = 1; i <= n; i++) {
    const x = i * step, y = y0 + (r() - .5) * amp;
    if (jag) d += ` L${_f(x - step / 2)},${_f(y0 - amp * (.45 + r() * .55))} L${_f(x)},${_f(y)}`;
    else d += ` Q${_f(px + step / 2)},${_f(Math.min(py, y) - amp * r() * .6)} ${_f(x)},${_f(y)}`;
    px = x; py = y;
  }
  return d + " L400,220 Z";
}
function _pine(x, by, h, w) {
  const t = 4;
  const yk = (k) => by - h + h * .9 * k / t, hw = (k) => w * (.3 + .7 * k / t);
  const right = [[x, by - h]];
  for (let k = 1; k <= t; k++) {
    right.push([x + hw(k), yk(k)]);
    if (k < t) right.push([x + hw(k) * .42, yk(k) + h * .02]);
  }
  right.push([x + w * .08, by - h * .1], [x + w * .08, by], [x - w * .08, by], [x - w * .08, by - h * .1]);
  for (let k = t; k >= 1; k--) {
    right.push([x - hw(k), yk(k)]);
    if (k > 1) right.push([x - hw(k - 1) * .42, yk(k - 1) + h * .02]);
  }
  return `<polygon points="${_poly(right)}"/>`;
}
function _window(x, y, w, h, glow) {
  return `<rect x="${_f(x - w)}" y="${_f(y - h * .6)}" width="${_f(w * 3)}" height="${_f(h * 2.2)}" fill="${glow}" opacity=".18" rx="${_f(w)}"/>` +
         `<rect x="${_f(x)}" y="${_f(y)}" width="${_f(w)}" height="${_f(h)}" fill="${glow}"/>`;
}

// The title decides the scene; the world / character words only break a tie.
function sceneMotif(title, extra, r) {
  for (const text of [title, extra]) {
    for (const [name, rx] of SCENE_MOTIFS) if (rx.test(text || "")) return name;
  }
  return ["castle", "forest", "mountains", "town", "sea"][Math.floor(r() * 5)];
}

function sceneSvg(seedStr, title, extra) {
  const seed = _hash32(seedStr), r = _rng(seed);
  const motif = sceneMotif(title, extra, r);
  const H = {
    castle: 266 + r() * 30, forest: 204 + r() * 32, mountains: 216 + r() * 26,
    town: 282 + r() * 34, sea: 220 + r() * 30, city: 252 + r() * 36,
  }[motif];
  const hsl = (h, s, l, a) => `hsl(${_f(((h % 360) + 360) % 360)} ${s}% ${l}%${a != null ? " / " + a : ""})`;
  const warm = "#f2b766", ink = hsl(H, 34, 7), dark = hsl(H, 32, 11);
  const mx = 70 + r() * 260, my = 30 + r() * 30, mr = 10 + r() * 7;
  const horizon = motif === "town" ? hsl(H + 48, 62, 54) : hsl(H + 22, 52, 45);
  let s = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 220" preserveAspectRatio="xMidYMid slice">` +
    `<defs><linearGradient id="k" x1="0" y1="0" x2="0" y2="1">` +
    `<stop offset="0" stop-color="${hsl(H, 46, 9)}"/><stop offset=".55" stop-color="${hsl(H + 8, 46, 24)}"/>` +
    `<stop offset=".82" stop-color="${horizon}"/></linearGradient>` +
    `<radialGradient id="g" cx="${_f(mx / 400)}" cy="${_f(my / 220)}" r=".55">` +
    `<stop offset="0" stop-color="${hsl(H + 30, 80, 82)}" stop-opacity=".5"/><stop offset="1" stop-color="${hsl(H + 30, 80, 82)}" stop-opacity="0"/></radialGradient>` +
    `<linearGradient id="m" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${hsl(H + 20, 40, 70)}" stop-opacity="0"/>` +
    `<stop offset=".5" stop-color="${hsl(H + 20, 40, 70)}" stop-opacity=".22"/><stop offset="1" stop-color="${hsl(H + 20, 40, 70)}" stop-opacity="0"/></linearGradient></defs>` +
    `<rect width="400" height="220" fill="url(#k)"/><rect width="400" height="220" fill="url(#g)"/>`;
  for (let i = 0; i < 22; i++) {
    s += `<circle cx="${_f(r() * 400)}" cy="${_f(r() * 120)}" r="${_f(.4 + r() * .9)}" fill="#fff" opacity="${_f(.3 + r() * .65)}"/>`;
  }
  if (motif === "city") {          // a ringed planet instead of a moon
    s += `<circle cx="${_f(mx)}" cy="${_f(my + 6)}" r="${_f(mr * 1.7)}" fill="${hsl(H + 40, 55, 68)}" opacity=".85"/>` +
         `<ellipse cx="${_f(mx)}" cy="${_f(my + 6)}" rx="${_f(mr * 3.1)}" ry="${_f(mr * .7)}" fill="none" stroke="${hsl(H + 50, 70, 82)}" stroke-width="1.6" opacity=".7" transform="rotate(-14 ${_f(mx)} ${_f(my + 6)})"/>`;
  } else {
    s += `<circle cx="${_f(mx)}" cy="${_f(my)}" r="${_f(mr * 2.4)}" fill="${hsl(H + 30, 80, 85)}" opacity=".12"/>` +
         `<circle cx="${_f(mx)}" cy="${_f(my)}" r="${_f(mr)}" fill="#f6efff" opacity=".93"/>`;
  }

  if (motif !== "city") {                    // a few long, thin clouds for depth
    for (let i = 0; i < 3; i++) {
      const cy = 40 + r() * 60, cx = r() * 400, w = 70 + r() * 110;
      s += `<ellipse cx="${_f(cx)}" cy="${_f(cy)}" rx="${_f(w)}" ry="${_f(3 + r() * 4)}" fill="${hsl(H + 30, 50, 75)}" opacity="${_f(.06 + r() * .08)}"/>`;
    }
  }

  if (motif === "sea") {
    const hy = 146;
    s += `<path d="${_ridge(r, hy - 4, 8, 3, false)}" fill="${hsl(H + 4, 26, 22)}" opacity=".7"/>`;
    s += `<rect y="${hy}" width="400" height="${220 - hy}" fill="${hsl(H, 42, 13)}"/>`;
    for (let i = 0; i < 9; i++) {              // moonlight on the water
      const w = (34 - i * 3.2) * (.7 + r() * .6), y = hy + 4 + i * 6.5;
      s += `<rect x="${_f(mx - w / 2 + (r() - .5) * 8)}" y="${_f(y)}" width="${_f(w)}" height="1.6" rx=".8" fill="#f6efff" opacity="${_f(.55 - i * .05)}"/>`;
    }
    for (let i = 0; i < 7; i++) {
      const y = hy + 10 + r() * 60, x = r() * 380;
      s += `<path d="M${_f(x)},${_f(y)} q8,-3 16,0" stroke="${hsl(H + 20, 40, 60)}" stroke-width=".8" fill="none" opacity=".35"/>`;
    }
    const sx = mx < 200 ? 250 + r() * 70 : 60 + r() * 70, sy = hy + 26 + r() * 8;   // the ship, away from the moon
    s += `<g fill="${ink}"><path d="M${_f(sx - 34)},${_f(sy)} L${_f(sx + 36)},${_f(sy)} L${_f(sx + 26)},${_f(sy + 11)} L${_f(sx - 26)},${_f(sy + 11)} Z"/>` +
         `<rect x="${_f(sx - 1)}" y="${_f(sy - 54)}" width="2" height="54"/><rect x="${_f(sx - 19)}" y="${_f(sy - 40)}" width="1.6" height="40"/>` +
         `<polygon points="${_poly([[sx + 2, sy - 50], [sx + 28, sy - 8], [sx + 2, sy - 8]])}" opacity=".92"/>` +
         `<polygon points="${_poly([[sx - 2, sy - 52], [sx - 2, sy - 10], [sx - 24, sy - 12]])}" opacity=".85"/>` +
         `<polygon points="${_poly([[sx - 18, sy - 36], [sx - 18, sy - 10], [sx - 34, sy - 10]])}" opacity=".8"/></g>` +
         _window(sx + 24, sy + 3, 1.8, 1.8, warm);
    const lx = sx > 200 ? 24 + r() * 30 : 346 + r() * 30;                             // a lighthouse on the far shore
    s += `<polygon points="${_poly([[lx, 132], [lx + 120 * (lx < 200 ? 1 : -1), 112], [lx + 120 * (lx < 200 ? 1 : -1), 124]])}" fill="${warm}" opacity=".12"/>` +
         `<path d="M${_f(lx - 30)},${hy} Q${_f(lx)},${hy - 14} ${_f(lx + 30)},${hy} Z" fill="${dark}"/>` +
         `<polygon points="${_poly([[lx - 4, hy - 8], [lx + 4, hy - 8], [lx + 2.6, 130], [lx - 2.6, 130]])}" fill="${dark}"/>` +
         _window(lx - 1.5, 126, 3, 3, warm);
  } else if (motif === "city") {
    s += `<rect y="120" width="400" height="70" fill="url(#m)"/>`;
    const neon = ["#6fe3ff", "#ff7ad9", warm, "#b49cff"];
    let x = -6;
    while (x < 404) {
      const w = 14 + r() * 22, h = 34 + r() * (r() < .25 ? 110 : 70), y = 206 - h;
      s += `<rect x="${_f(x)}" y="${_f(y)}" width="${_f(w)}" height="${_f(h + 20)}" fill="${r() < .5 ? dark : ink}"/>`;
      if (r() < .3) s += `<rect x="${_f(x + w / 2 - .5)}" y="${_f(y - 14)}" width="1" height="14" fill="${dark}"/><circle cx="${_f(x + w / 2)}" cy="${_f(y - 14)}" r="1.2" fill="#ff7ad9"/>`;
      const col = neon[Math.floor(r() * neon.length)];
      for (let wy = y + 5; wy < 200; wy += 6) for (let wx = x + 3; wx < x + w - 3; wx += 5)
        if (r() < .22) s += `<rect x="${_f(wx)}" y="${_f(wy)}" width="2" height="2.4" fill="${col}" opacity="${_f(.55 + r() * .4)}"/>`;
      x += w + 1 + r() * 4;
    }
  } else {
    if (motif === "mountains") {             // explicit peaks, so the snow sits on them
      const n = 4 + Math.floor(r() * 2), step = 400 / n, pts = [[-4, 118 + r() * 20]], snow = [];
      for (let i = 0; i < n; i++) {
        const P = [i * step + step * (.3 + r() * .4), 46 + r() * 42], V = [(i + 1) * step, 112 + r() * 26];
        const L = pts[pts.length - 1], lerp = (A, B, t) => [A[0] + (B[0] - A[0]) * t, A[1] + (B[1] - A[1]) * t];
        const a = lerp(P, V, .3), b = lerp(P, V, .17), c = lerp(P, L, .2), d = lerp(P, L, .32);
        snow.push(_poly([P, a, [b[0] - 2, b[1] + 4], [P[0], P[1] + (V[1] - P[1]) * .2], [c[0] + 2, c[1] + 4], d]));
        pts.push(P, V);
      }
      s += `<path d="M-4,220 L${pts.map((q) => _f(q[0]) + "," + _f(q[1])).join(" L")} L404,220 Z" fill="${hsl(H + 6, 24, 31)}" opacity=".92"/>`;
      for (const sp of snow) s += `<polygon points="${sp}" fill="#ece6fb" opacity=".62"/>`;
    } else {
      s += `<path d="${_ridge(r, 138, 18, 3, false)}" fill="${hsl(H + 6, 24, 25)}" opacity=".9"/>`;
    }
    s += `<rect y="128" width="400" height="48" fill="url(#m)"/>`;
    s += `<path d="${_ridge(r, 162, 16, 3, false)}" fill="${dark}"/>`;
    if (motif === "castle") {
      const cx = 140 + r() * 120, by = 156, c = dark;
      let g = `<g fill="${c}" transform="translate(${_f(cx)} ${by}) scale(1.26) translate(${_f(-cx)} ${-by})">`;
      g += `<rect x="${_f(cx - 46)}" y="${by - 22}" width="92" height="40"/>`;                     // curtain wall
      for (let i = 0; i < 12; i++) g += `<rect x="${_f(cx - 46 + i * 8)}" y="${by - 26}" width="4" height="5"/>`;
      g += `<rect x="${_f(cx - 15)}" y="${by - 58}" width="30" height="60"/>`;                     // keep
      for (let i = 0; i < 4; i++) g += `<rect x="${_f(cx - 15 + i * 8)}" y="${by - 62}" width="4.4" height="5"/>`;
      const towers = [[-52, 58, 13], [52, 64, 14], [-26, 72, 10], [24, 80, 11]];
      for (const [dx, h, w] of towers) {
        const tx = cx + dx + (r() - .5) * 4, th = h * (.85 + r() * .3), top = by - th;
        g += `<rect x="${_f(tx - w / 2)}" y="${_f(top)}" width="${_f(w)}" height="${_f(th + 18)}"/>` +
             `<polygon points="${_poly([[tx - w / 2 - 2, top], [tx + w / 2 + 2, top], [tx, top - w * 1.5]])}"/>`;
        if (r() < .6) g += `<rect x="${_f(tx - .4)}" y="${_f(top - w * 1.5 - 9)}" width=".9" height="9"/><polygon points="${_poly([[tx + .5, top - w * 1.5 - 9], [tx + 7, top - w * 1.5 - 7], [tx + .5, top - w * 1.5 - 5]])}"/>`;
      }
      for (let i = 0; i < 9; i++) {
        const wx = cx - 44 + r() * 88, wy = by - 52 + r() * 46;
        g += _window(wx, wy, 1.8, 3, warm);
      }
      s += g + `</g>`;
    } else if (motif === "forest") {
      let back = `<g fill="${hsl(H, 28, 15)}" opacity=".95">`;
      for (let x = -10; x < 410; x += 9 + r() * 10) back += _pine(x, 168, 34 + r() * 30, 9 + r() * 5);
      s += back + `</g>`;
      for (let i = 0; i < 12; i++) {           // fireflies
        const fx = 60 + r() * 280, fy = 128 + r() * 70;
        s += `<circle cx="${_f(fx)}" cy="${_f(fy)}" r="4.5" fill="${warm}" opacity=".12"/><circle cx="${_f(fx)}" cy="${_f(fy)}" r="1.2" fill="${warm}" opacity=".9"/>`;
      }
      let front = `<g fill="${ink}">`;
      for (let x = -14; x < 110; x += 16 + r() * 14) front += _pine(x, 226, 120 + r() * 70, 20 + r() * 9);
      for (let x = 300; x < 420; x += 16 + r() * 14) front += _pine(x, 226, 120 + r() * 70, 20 + r() * 9);
      s += front + `</g>`;
    } else if (motif === "mountains") {
      const kx = mx < 200 ? 250 + r() * 80 : 70 + r() * 80, ky = 150;               // a lone keep on the ridge
      s += `<g fill="${dark}"><rect x="${_f(kx - 8)}" y="${ky - 30}" width="16" height="40"/>` +
           `<polygon points="${_poly([[kx - 10, ky - 30], [kx + 10, ky - 30], [kx, ky - 46]])}"/>` +
           `<rect x="${_f(kx + 8)}" y="${ky - 16}" width="22" height="26"/></g>` +
           _window(kx - 1.5, ky - 22, 3, 4, warm) + _window(kx + 16, ky - 10, 2.4, 3, warm);
      s += `<g fill="${ink}">`;
      for (let x = -10; x < 420; x += 22 + r() * 30) if (Math.abs(x - kx) > 40) s += _pine(x, 214, 24 + r() * 26, 8 + r() * 4);
      s += `</g>`;
    } else {                                  // town at dusk
      const by = 182;
      let g = `<g fill="${dark}">`, wins = "";
      let x = -8;
      const spire = 120 + r() * 160;
      while (x < 408) {
        const w = 26 + r() * 24, h = 22 + r() * 24, roof = 10 + r() * 10;
        if (Math.abs(x + w / 2 - spire) < 22) {
          g += `<rect x="${_f(spire - 9)}" y="${by - 74}" width="18" height="80"/><polygon points="${_poly([[spire - 11, by - 74], [spire + 11, by - 74], [spire, by - 104]])}"/>`;
          wins += _window(spire - 2, by - 62, 4, 6, warm);
          x = spire + 12; continue;
        }
        g += `<rect x="${_f(x)}" y="${_f(by - h)}" width="${_f(w)}" height="${_f(h + 40)}"/>` +
             `<polygon points="${_poly([[x - 3, by - h], [x + w + 3, by - h], [x + w / 2, by - h - roof]])}"/>`;
        if (r() < .5) g += `<rect x="${_f(x + w * .7)}" y="${_f(by - h - roof * .9)}" width="4" height="${_f(roof * .7)}"/>`;
        const nw = 1 + Math.floor(r() * 3);
        for (let i = 0; i < nw; i++) if (r() < .8) wins += _window(x + 5 + i * ((w - 10) / Math.max(1, nw)), by - h + 6 + r() * (h - 14), 3, 4, warm);
        x += w + r() * 3;
      }
      s += g + `</g>` + wins;
      const lx = 40 + r() * 320;                                                       // a street lantern
      s += `<rect x="${_f(lx - .8)}" y="${by + 6}" width="1.6" height="26" fill="${ink}"/>` +
           `<circle cx="${_f(lx)}" cy="${by + 5}" r="14" fill="${warm}" opacity=".16"/><circle cx="${_f(lx)}" cy="${by + 5}" r="2.6" fill="${warm}"/>`;
      s += `<rect y="${by + 18}" width="400" height="40" fill="${ink}"/>`;
    }
  }
  s += `<rect width="400" height="220" fill="${hsl(H, 40, 4)}" opacity=".08"/></svg>`;
  return s;
}

// A portrait painted in code for characters without an image: violet night, a
// candle glow, a silhouette with a gold rim light — and a crown, hood, helm,
// hat, ears or horns when their role or description suggests one.
const PORTRAIT_HUES = [262, 276, 290, 248, 318, 234, 302, 212];
const _portraitCache = new Map();
function portraitMotif(ch) {
  const t = [ch.name, ch.role, ch.career, ch.tagline, ch.description, ch.character_type, (ch.tags || []).join(" ")].join(" ").toLowerCase();
  if (/\b(cat|fox|wolf|kitsune|neko|beast|werewolf|feline|vulpine|catgirl|wolfgirl)\b/.test(t)) return "ears";
  if (/\b(demon|devil|succubus|incubus|tiefling|minotaur|horned|fiend)\b/.test(t)) return "horns";
  if (/\b(witch|wizard|mage|sorcer\w*|warlock|necromancer|enchantress)\b/.test(t)) return "hat";
  if (/\b(pirate|privateer|buccaneer|corsair|sailor|sea captain)\b/.test(t)) return "tricorn";
  if (/\b(king|queen|prince|princess|royal|heir|emperor|empress|monarch|duke|duchess)\b/.test(t)) return "crown";
  if (/\b(knight|paladin|soldier|warrior|guard|templar|squire|legionnaire)\b/.test(t)) return "helm";
  if (/\b(rogue|thief|assassin|ranger|hunter|spy|monk|druid|hooded|cloaked|smuggler|wanderer)\b/.test(t)) return "hood";
  return "";
}
function portraitArtUrl(ch) {
  const key = [ch.id || "", ch.name || "", ch.role || "", ch.description || ""].join("|").slice(0, 400);
  if (_portraitCache.has(key)) return _portraitCache.get(key);
  const seed = _hash32(key || "lantern");
  const rnd = _rng(seed);
  const h = PORTRAIT_HUES[seed % PORTRAIT_HUES.length];
  const motif = portraitMotif(ch);
  const longHair = !motif && rnd() < 0.5;
  const dark = `hsl(${h},38%,6%)`, gold = "hsl(40,88%,62%)";
  let stars = "";
  for (let i = 0; i < 9; i++) {
    const x = Math.round(8 + rnd() * 184), y = Math.round(6 + rnd() * 70), r = (0.6 + rnd() * 1.1).toFixed(1);
    stars += `<circle cx='${x}' cy='${y}' r='${r}' fill='#fff' opacity='${(0.25 + rnd() * 0.5).toFixed(2)}'/>`;
  }
  const body = "M28 200C32 162 58 142 100 139C142 142 168 162 172 200Z M88 108h24v34H88Z";
  const head = "<ellipse cx='100' cy='86' rx='27' ry='33'/>";
  const SHAPES = {
    "": longHair ? "M70 84C67 52 88 44 100 44C114 44 134 52 130 86C133 112 128 134 140 152H60C72 134 67 112 70 84Z"
      : "M72 82C70 55 91 46 102 47C121 48 132 59 129 83C122 67 111 61 100 61C88 61 78 67 72 82Z",
    ears: "M76 66L68 28L95 56Z M124 66L132 28L105 56Z",
    horns: "M82 62C66 52 62 36 72 22C71 38 80 50 92 56Z M118 62C134 52 138 36 128 22C129 38 120 50 108 56Z",
    hat: "M56 62C70 54 130 54 144 62C130 67 70 67 56 62Z M78 59L106 4L124 59Z",
    tricorn: "M56 64C74 44 126 44 144 64C128 56 112 54 100 61C88 54 72 56 56 64Z M76 58C80 40 120 40 124 58Z",
    crown: "",
    helm: "M71 92C69 58 85 49 100 49C115 49 131 58 129 92V98H71Z",
    hood: "M62 122C56 70 77 40 100 40C123 40 144 70 138 122C150 142 160 164 166 200H34C40 164 50 142 62 122Z",
  };
  const extra = SHAPES[motif] || "";
  const sil = `<path d='${body}'/>${head}${extra ? `<path d='${extra}'/>` : ""}`;
  const crown = motif === "crown" ? `<path d='M76 62L80 40L90 53L100 34L110 53L120 40L124 62Z' fill='${gold}' opacity='.92'/>` : "";
  const plume = motif === "helm" ? `<path d='M100 50C104 33 118 25 134 23C121 32 113 42 108 52Z' fill='hsl(${h},62%,46%)'/>` : "";
  const svg = `<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 200'>` +
    `<defs><radialGradient id='b' cx='50%' cy='34%' r='75%'><stop offset='0' stop-color='hsl(${h},42%,30%)'/>` +
    `<stop offset='.55' stop-color='hsl(${h},46%,14%)'/><stop offset='1' stop-color='hsl(${h},52%,6%)'/></radialGradient>` +
    `<radialGradient id='g' cx='50%' cy='50%' r='50%'><stop offset='0' stop-color='${gold}' stop-opacity='.5'/>` +
    `<stop offset='1' stop-color='${gold}' stop-opacity='0'/></radialGradient>` +
    `<radialGradient id='v' cx='50%' cy='45%' r='70%'><stop offset='.6' stop-color='#000' stop-opacity='0'/>` +
    `<stop offset='1' stop-color='#000' stop-opacity='.55'/></radialGradient></defs>` +
    `<rect width='200' height='200' fill='url(#b)'/>${stars}<circle cx='100' cy='84' r='74' fill='url(#g)'/>` +
    `<g fill='${gold}' opacity='.75' transform='translate(2.6 -1.4)'>${sil}</g>` +
    `<g fill='${dark}'>${sil}</g>${plume}${crown}<rect width='200' height='200' fill='url(#v)'/></svg>`;
  const url = "data:image/svg+xml," + encodeURIComponent(svg);
  _portraitCache.set(key, url);
  return url;
}

function sceneArtUrl(seedStr, title, extra) {
  const key = seedStr + "|" + (title || "") + "|" + (extra || "");
  let url = _sceneCache.get(key);
  if (!url) {
    url = `url("data:image/svg+xml;charset=utf-8,${encodeURIComponent(sceneSvg(seedStr, title, extra))}")`;
    if (_sceneCache.size > 200) _sceneCache.clear();
    _sceneCache.set(key, url);
  }
  return url;
}

// A story's cover is a scene: its own scene image, else an illustrated scene
// drawn from its title (see sceneSvg above). Portraits stay on character cards —
// a face cropped into a wide cover reads as a mistake, not a place.
function storyCoverStyle(s) {
  if (s.background_image) return { backgroundImage: `url("${encodeURI(_imgv(s.background_image, s.cover_v))}")` };
  const ch = (state.characters || []).find((c) => c.id === s.character_id);
  const extra = [s.character_name, ch && ch.description, ch && ch.world, ...(s.tags || [])].filter(Boolean).join(" ");
  return { backgroundImage: sceneArtUrl(s.id || s.title || "story", s.title || "", extra) };
}

const _icon = (id) => `<svg class="ic" aria-hidden="true"><use href="#ic-${id}"/></svg>`;
const _fmtCount = (n) => (n || 0).toLocaleString();
const _plural = (n, one, many) => (n === 1 ? one : many);

function timeAgo(ts) {
  if (!ts) return "";
  const sec = Math.max(0, Date.now() / 1000 - ts);
  if (sec < 60) return "just now";
  const units = [[31536000, "year"], [2592000, "month"], [604800, "week"], [86400, "day"], [3600, "hour"], [60, "minute"]];
  for (const [n, u] of units) {
    if (sec >= n) { const v = Math.floor(sec / n); return `${v} ${u}${v === 1 ? "" : "s"} ago`; }
  }
  return "just now";
}

// Cards act as one big link: click, Enter or Space.
function _cardAction(el, fn) {
  el.tabIndex = 0;
  el.setAttribute("role", "link");
  el.onclick = fn;
  el.onkeydown = (e) => { if (e.target === el && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); fn(); } };
}

// One cover card: art, title, who and how long, and a Continue cue. The whole
// card is the action (one action per card); the last story played glows.
function coverCard(s, glow) {
  const c = document.createElement("article");
  c.className = "cover-card" + (glow ? " is-last" : "");
  const title = s.title || "Untitled";
  c.setAttribute("aria-label", `Continue “${title}”` + (s.character_name ? ` with ${s.character_name}` : ""));
  const art = document.createElement("div");
  art.className = "cover-art";
  Object.assign(art.style, storyCoverStyle(s));
  const n = s.turns || 0;
  const body = document.createElement("div");
  body.className = "cover-body";
  body.innerHTML =
    `<h3 class="cover-title" translate="no">${s.pinned ? _icon("pin") : ""}${escapeHtml(title)}</h3>` +
    `<div class="cover-meta"><span>${_icon("user")}${escapeHtml(s.character_name || "—")}</span>` +
    `<span>${_icon("chat")}${_fmtCount(n)} ${_plural(n, "message", "messages")}</span></div>`;
  const go = document.createElement("span");
  go.className = "cover-go";
  go.setAttribute("aria-hidden", "true");
  go.innerHTML = `${_icon("play")}Continue`;
  c.append(art, body, go);
  if (artFresh(s)) c.insertAdjacentHTML("beforeend", artPaintingHtml(s, "Painting the cover…"));
  if (s.off_record) {
    const mark = document.createElement("span");
    mark.className = "cover-mark"; mark.title = "Off the record";
    mark.innerHTML = `${_icon("eye")}<span>Off the record</span>`;
    c.appendChild(mark);
  }
  if (s.checkin_unread) {
    const mark = document.createElement("span");
    mark.className = "cover-mark cover-new"; mark.title = `${s.character_name || "Your character"} checked in`;
    mark.innerHTML = `${_icon("bell")}<span>New message</span>`;
    c.appendChild(mark);
    c.setAttribute("aria-label", c.getAttribute("aria-label") + ", new message");
  }
  if (s.background_image && isAdultChar((state.characters || []).find((x) => x.id === s.character_id))) markAdultArt(c);
  _cardAction(c, () => navigate("#/story/" + encodeURIComponent(s.id)));
  return c;
}

// A quick-start as a cover card: same component, a Start cue instead.
function starterCard(st) {
  const c = document.createElement("article");
  c.className = "cover-card starter-cover";
  c.setAttribute("aria-label", `Start “${st.title || "a quick start"}”`);
  const art = document.createElement("div");
  art.className = "cover-art";
  art.style.backgroundImage = sceneArtUrl("starter:" + (st.id || st.title), st.title || "", (st.genre || "") + " " + (st.blurb || ""));
  const body = document.createElement("div");
  body.className = "cover-body";
  body.innerHTML =
    (st.genre ? `<span class="cover-chip">${escapeHtml(st.genre)}</span>` : "") +
    `<h3 class="cover-title" translate="no">${escapeHtml(st.title || "")}</h3>` +
    `<p class="cover-blurb">${escapeHtml(st.blurb || "")}</p>`;
  const go = document.createElement("span");
  go.className = "cover-go";
  go.setAttribute("aria-hidden", "true");
  go.innerHTML = `${_icon("play")}Start`;
  c.append(art, body, go);
  _cardAction(c, () => startStarterById(st.id, go));
  return c;
}
function starterGrid(list) {
  const grid = document.createElement("div");
  grid.className = "cover-grid";
  for (const st of list) grid.appendChild(starterCard(st));
  return grid;
}

async function startStarterById(id, cue) {
  if (startStarterById.busy) return;
  startStarterById.busy = true;
  const orig = cue ? cue.innerHTML : "";
  if (cue) cue.textContent = "Starting…";
  try {
    const story = await api.startStarter(id);
    // a starter can add a character + world + items, so refresh those too
    await Promise.all([refreshStories(), refreshCharacters(), refreshLorebooks()]);
    await openStory(story.id);
  } catch (e) {
    showToast("⚠️ Couldn't start — " + (e.message || "try again"));
  } finally {
    startStarterById.busy = false;
    if (cue) cue.innerHTML = orig;
  }
}

// A character's one-line hook: their tagline, else the start of their description.
function characterTagline(ch) {
  let t = String(ch.tagline || ch.description || ch.traits || ch.role || "");
  t = t.split(/\n\s*\n/)[0].replace(/\s+/g, " ").trim();       // first paragraph
  if (!ch.tagline) { const m = t.match(/^.{16,140}?[.!?](?=\s|$)/); if (m) t = m[0]; }   // first sentence
  return t.length > 140 ? t.slice(0, 137).trimEnd() + "…" : t;
}
function _lastPlayed() {
  const m = new Map();
  for (const s of state.stories || []) {
    if (s.character_id && (m.get(s.character_id) || 0) < (s.updated || 0)) m.set(s.character_id, s.updated || 0);
  }
  return m;
}
function charactersByRecent() {
  const last = _lastPlayed();
  return [...(state.characters || [])].sort((a, b) =>
    (last.get(b.id) || 0) - (last.get(a.id) || 0) || String(a.name).localeCompare(String(b.name)));
}

// A portrait card: tapping opens the character's profile (never a new chat).
function castCard(ch) {
  const c = document.createElement("article");
  c.className = "cast-card";
  c.setAttribute("aria-label", `${ch.name} — open profile`);
  c.innerHTML =
    (ch.pinned ? `<span class="cast-pin" title="Pinned">${_icon("pin")}</span>` : "") +
    `<div class="cast-portrait">${portraitHtml(ch)}${artPaintingHtml(ch)}</div>` +
    `<h3 class="cast-name" translate="no">${escapeHtml(ch.name)}</h3>` +
    `<p class="cast-tag">${escapeHtml(characterTagline(ch))}</p>`;
  if (ch.avatar_image && isAdultChar(ch)) markAdultArt(c);
  _cardAction(c, () => navigate("#/character/" + encodeURIComponent(ch.id)));
  return c;
}

// Painting state: a doc carries art_pending (a timestamp) while the image server
// works on it. Pages show a shimmer, and a quiet watcher refreshes until it lands.
const ART_STALE = 15 * 60;
function artFresh(d) { return !!(d && d.art_pending && (Date.now() / 1000 - d.art_pending) < ART_STALE); }
function artPaintingHtml(d, label) {
  return artFresh(d) ? `<span class="art-painting" role="status"><span>${escapeHtml(label || "Painting…")}</span></span>` : "";
}
let _artTimer = null, _artUntil = 0;
function _artSig(list) { return (list || []).map((x) => [x.id, x.avatar_image, x.avatar_v, x.background_image, x.cover_v, x.art_pending, x.art_error].join(":")).join("|"); }
function artWatch() {
  _artUntil = Date.now() + 6 * 60 * 1000;
  if (_artTimer) return;
  _artTimer = setInterval(async () => {
    const pending = (state.characters || []).some(artFresh) || (state.stories || []).some(artFresh);
    if (!pending || Date.now() > _artUntil) { clearInterval(_artTimer); _artTimer = null; return; }
    try {
      const [cs, ss] = await Promise.all([api.characters(), api.stories()]);
      if (_artSig(cs) !== _artSig(state.characters)) { state.characters = cs; renderCharacters(); renderLiveViews(); updateHeader(); }
      if (_artSig(ss) !== _artSig(state.stories)) {
        state.stories = ss; renderStories(); renderLiveViews();
        const sm = state.story && ss.find((x) => x.id === state.story.id);
        if (sm && sm.background_image && sm.cover_v !== state.story.cover_v) {
          state.story.background_image = sm.background_image; state.story.cover_v = sm.cover_v; applyBackground();
        }
      }
    } catch (e) { /* try again next tick */ }
  }, 6000);
}
async function paintPortrait(c) {
  if (!state.imagesEnabled) { showToast("Image generation isn't set up on this server."); return; }
  if (c.avatar_image && !c.art_auto && !confirm(`Replace ${c.name}'s portrait with a newly painted one?`)) return;
  try {
    await api.paintPortrait(c.id);
    showToast(`Painting a new portrait of ${c.name}…`); announce("Painting a new portrait.");
    await refreshCharacters(); artWatch();
  } catch (e) { showToast("⚠️ " + e.message); }
}
async function paintCover(s2) {
  if (!state.imagesEnabled) { showToast("Image generation isn't set up on this server."); return; }
  if (s2.background_image && !s2.cover_auto && !confirm("Replace this story's scene image with a newly painted cover?")) return;
  try {
    await api.paintCover(s2.id);
    showToast("Painting a new cover…"); announce("Painting a new cover.");
    await refreshStories(); artWatch();
  } catch (e) { showToast("⚠️ " + e.message); }
}
async function paintMissing() {
  try {
    const r = await api.paintMissing();
    const n = (r.portraits || 0) + (r.covers || 0);
    showToast(n ? `Painting ${r.portraits || 0} ${_plural(r.portraits || 0, "portrait", "portraits")} and ${r.covers || 0} ${_plural(r.covers || 0, "cover", "covers")} — they'll appear as they're done`
      : "Nothing's missing — everyone has a portrait.");
    await Promise.all([refreshCharacters(), refreshStories()]); artWatch();
  } catch (e) { showToast("⚠️ " + e.message); }
}

// New covers for recent stories whose cover LANTERN painted, each from a fresh
// description of where the story opens (never a picture someone set).
async function repaintCovers() {
  try {
    const r = await api.repaintCovers();
    showToast(r.covers ? `Repainting ${r.covers} ${_plural(r.covers, "cover", "covers")} — they'll appear as they're done`
      : "No painted covers to redo yet.");
    await refreshStories(); artWatch();
  } catch (e) { showToast("⚠️ " + e.message); }
}

// 18+ art: characters with an Intimate section (or marked 18+), and community
// cards marked 18+. With "Blur 18+ art" on, they stay blurred until tapped once.
function isAdultChar(c) { return !!(c && (c.nsfw || String(c.intimate || "").trim())); }
function markAdultArt(el) { if (el) el.classList.add("nsfw-art"); return el; }
function wireAdultArt() {
  const reveal = (e) => {
    if (!document.body.classList.contains("blur-nsfw")) return;
    const el = e.target.closest && e.target.closest(".nsfw-art:not(.revealed)");
    if (!el) return;
    if (e.type === "keydown" && !(e.key === "Enter" || e.key === " ")) return;
    e.preventDefault(); e.stopPropagation();
    el.classList.add("revealed");
    announce("Shown.");
  };
  document.addEventListener("click", reveal, true);
  document.addEventListener("keydown", reveal, true);
}
function addCastCard() {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "cast-card cast-add";
  b.innerHTML = `<span class="cast-plus">${_icon("plus")}</span><span class="cast-name">Add New Character</span>` +
    `<span class="cast-tag">Create a new companion for your stories.</span>`;
  b.onclick = () => openCreator();
  return b;
}

function homeHero() {
  const stories = state.stories || [];
  const nS = stories.length, nC = (state.characters || []).length, nW = (state.lorebooks || []).length;
  const nM = stories.reduce((a, s) => a + (s.turns || 0), 0);
  const stats = [
    ["book", nS, _plural(nS, "Story", "Stories"), "#/stories"],
    ["users", nC, _plural(nC, "Character", "Characters"), "#/characters"],
    ["tower", nW, _plural(nW, "World", "Worlds"), "#/worlds"],
    ["chat", nM, _plural(nM, "Message", "Messages"), "#/stories"],
  ];
  const hero = document.createElement("section");
  hero.className = "home-hero";
  hero.innerHTML =
    `<div class="home-hero-art" aria-hidden="true"></div>` +
    `<div class="home-hero-tools">` +
      `<button type="button" class="hero-tool" data-hero="search" aria-label="Search everything" title="Search everything · Ctrl K">${_icon("search")}</button>` +
      `<a class="hero-tool" href="#/preferences" aria-label="Preferences" title="Preferences">${_icon("gear")}</a>` +
    `</div>` +
    `<div class="home-hero-inner">` +
      `<h1 class="home-wordmark">LANTERN</h1>` +
      `<div class="home-flourish" aria-hidden="true"><i></i>${_icon("spark")}<i></i></div>` +
      `<p class="home-tagline">Stories that remember you</p>` +
      `<nav class="home-stats" aria-label="Your library">` +
        stats.map(([ic, n, label, href]) =>
          `<a class="home-stat" href="${href}"><span class="hs-n">${_icon(ic)}<b>${_fmtCount(n)}</b></span><span class="hs-l">${label}</span></a>`).join("") +
      `</nav>` +
    `</div>`;
  hero.querySelector('[data-hero="search"]').onclick = () => openCmdK();
  return hero;
}

function homeSection(title, moreLabel, moreHref, body) {
  const sec = document.createElement("section");
  sec.className = "home-sec";
  const head = document.createElement("header");
  head.className = "home-sec-head";
  head.innerHTML = `<h2>${escapeHtml(title)}</h2>` +
    (moreLabel ? `<a class="home-more" href="${moreHref}">${escapeHtml(moreLabel)}${_icon("arrow")}</a>` : "");
  sec.append(head, body);
  return sec;
}

function renderHub() {
  const hub = $("#hub");
  if (!hub) return;
  hub.innerHTML = "";
  const heroWrap = document.createElement("div");   // measures the hero's width (container units)
  heroWrap.className = "home-hero-wrap";
  heroWrap.appendChild(homeHero());
  hub.appendChild(heroWrap);
  const checkedIn = checkinsSection();
  if (checkedIn) hub.appendChild(checkedIn);
  const recent = [...(state.stories || [])].sort((a, b) => (b.updated || 0) - (a.updated || 0)).slice(0, 4);
  if (recent.length) {
    const grid = document.createElement("div");
    grid.className = "cover-grid";
    recent.forEach((s, i) => grid.appendChild(coverCard(s, i === 0)));
    hub.appendChild(homeSection("Continue your story", "View all stories", "#/stories", grid));
  } else if ((state.starters || []).length) {
    // New here: a quick-start is the fastest way into a first story.
    const st = state.starters;
    hub.appendChild(homeSection("Start your first story", st.length > 4 ? "More quick-starts" : "", "#/stories", starterGrid(st.slice(0, 4))));
  }
  const cast = document.createElement("div");
  cast.className = "cast-grid";
  charactersByRecent().slice(0, 4).forEach((ch) => cast.appendChild(castCard(ch)));
  cast.appendChild(addCastCard());
  hub.appendChild(homeSection("Your Characters", (state.characters || []).length ? "Manage characters" : "", "#/characters", cast));
  maybeWelcome();
}

// The Stories page keeps the quick-starts that left Home.
function renderStoryStarters() {
  const sec = $("#stories-starters"), grid = $("#stories-starter-grid");
  if (!sec || !grid) return;
  const st = state.starters || [];
  sec.classList.toggle("hidden", !st.length);
  grid.innerHTML = "";
  if (st.length) grid.replaceWith(Object.assign(starterGrid(st), { id: "stories-starter-grid" }));
}

// ---------- character profile (#/character/<id>) ----------
// Where you decide: who they are, how they open, your stories together — and
// the two things people come here to do: start a new chat or continue the last.
function fillMacros(text, ch) {
  const me = (state.me && (state.me.display_name || state.me.username)) || "you";
  return String(text || "").replace(/\{\{char\}\}/gi, ch.name || "").replace(/\{\{user\}\}/gi, me);
}
let _profileGreet = 0;
function renderCharProfile(id) {
  const box = $("#char-profile");
  if (!box) return;
  const ch = (state.characters || []).find((c) => c.id === id);
  if (!ch) { navigate("#/characters", { replace: true }); return; }
  if (box.dataset.id !== ch.id) _profileGreet = 0;
  box.dataset.id = ch.id;
  setTitle(ch.name + " · LANTERN");
  const stories = (state.stories || []).filter((s) => s.character_id === ch.id).sort((a, b) => (b.updated || 0) - (a.updated || 0));
  const latest = stories[0];
  const greets = [ch.greeting, ...(ch.alternate_greetings || [])].filter((g) => g && g.trim());
  if (_profileGreet >= greets.length) _profileGreet = 0;
  const hook = [ch.tagline || ch.role, ch.traits].filter((x) => x && x.trim()).join(" · ");
  const world = String(ch.world || ((state.lorebooks || []).find((b) => b.id === ch.lorebook_id) || {}).name || "");
  const chips = [ch.character_type && !/^main$/i.test(ch.character_type) ? ch.character_type : "", ch.career, ...(ch.tags || [])]
    .filter((x) => x && String(x).trim()).slice(0, 5);
  const about = (ch.description || ch.personality || "").trim();

  box.innerHTML =
    `<a class="profile-back" href="#/characters">${_icon("back")}Characters</a>` +
    `<header class="profile-head">` +
      `<div class="profile-portrait${ch.avatar_image && isAdultChar(ch) ? " nsfw-art" : ""}">${portraitHtml(ch)}${artPaintingHtml(ch)}</div>` +
      `<div class="profile-id">` +
        `<h1>${escapeHtml(ch.name)}</h1>` +
        (hook ? `<p class="profile-hook">${escapeHtml(hook)}</p>` : "") +
        ((chips.length || world) ? `<div class="profile-chips">${chips.map((c) => `<span class="chip">${escapeHtml(String(c))}</span>`).join("")}` +
          (world ? `<span class="chip">World: ${escapeHtml(world)}</span>` : "") + `</div>` : "") +
        `<div class="profile-acts">` +
          `<button type="button" class="primary" data-act="start">${_icon("play")}Start new chat</button>` +
          (latest ? `<button type="button" class="ghost" data-act="continue">Continue “${escapeHtml(latest.title || "Untitled")}”</button>` : "") +
          `<button type="button" class="ghost" data-act="edit">${_icon("edit")}Edit</button>` +
          (greets.length && ttsAvailable() ? `<button type="button" class="ghost" data-act="voice">${_icon("sound")}Hear their voice</button>` : "") +
          `<button type="button" class="ghost profile-more" data-act="more" aria-label="More for ${escapeHtml(ch.name)}" aria-haspopup="menu" aria-expanded="false">${_icon("dots")}</button>` +
        `</div>` +
      `</div>` +
    `</header>` +
    (ch.art_error && !ch.avatar_image && state.imagesEnabled
      ? `<p class="profile-art-err" role="status">${_icon("wand")}Couldn't paint a portrait — ${escapeHtml(ch.art_error)} <button type="button" class="link-btn" data-act="repaint">Try again</button></p>` : "") +
    (about ? `<section class="profile-sec"><h2>About</h2>${about.split(/\n{2,}/).map((p) => `<p>${escapeHtml(p)}</p>`).join("")}</section>` : "") +
    (greets.length ? `<section class="profile-sec"><h2>Greeting` +
      (greets.length > 1 ? ` <span class="greet-nav"><button type="button" class="ghost" data-greet="-1" aria-label="Previous greeting">‹</button>` +
        `<span>${_profileGreet + 1} of ${greets.length}</span><button type="button" class="ghost" data-greet="1" aria-label="Next greeting">›</button></span>` : "") +
      `</h2><div class="profile-greet">${formatContent(fillMacros(greets[_profileGreet], ch))}</div></section>` : "") +
    `<section class="profile-sec" id="profile-memory" hidden><h2>What ${escapeHtml(ch.name)} remembers</h2><div class="pm-body"></div></section>` +
    `<section class="profile-sec"><h2>Your stories with ${escapeHtml(ch.name)}</h2>` +
      (stories.length ? `<div class="profile-stories">${stories.map((s) =>
        `<a class="profile-story" href="#/story/${encodeURIComponent(s.id)}"><b>${escapeHtml(s.title || "Untitled")}</b>` +
        `<span>${_fmtCount(s.turns || 0)} ${_plural(s.turns || 0, "message", "messages")} · ${timeAgo(s.updated)}</span>${_icon("chevron")}</a>`).join("")}</div>`
        : `<p class="profile-none">No stories yet — start one above.</p>`) +
    `</section>`;

  box.querySelector('[data-act="start"]').onclick = () => startStoryWith(ch);
  const cont = box.querySelector('[data-act="continue"]');
  if (cont) cont.onclick = () => navigate("#/story/" + encodeURIComponent(latest.id));
  box.querySelector('[data-act="edit"]').onclick = () => openCharModal(ch);
  const rp = box.querySelector('[data-act="repaint"]'); if (rp) rp.onclick = () => paintPortrait(ch);
  const pm = box.querySelector('[data-act="more"]');
  if (pm) pm.onclick = (e) => { e.stopPropagation(); openFloatMenu($("#card-menu"), pm, characterMenuEntries(ch, true)); };
  renderProfileMemory(ch);
  const vb = box.querySelector('[data-act="voice"]');
  if (vb) vb.onclick = () => speak(cleanForTTS(fillMacros(greets[_profileGreet], ch)), vb, ch.id);
  box.querySelectorAll("[data-greet]").forEach((b) => {
    b.onclick = () => { _profileGreet = (_profileGreet + Number(b.dataset.greet) + greets.length) % greets.length; renderCharProfile(ch.id); };
  });
}

// "What they remember": the bond from your latest story, a pinned promise or
// two, and the way into the full Memory page.
async function renderProfileMemory(ch) {
  const box = $("#char-profile");
  const sec = box && box.querySelector("#profile-memory");
  if (!sec) return;
  let mv = null;
  try { mv = await api.charMemory(ch.id); } catch (e) { mv = null; }
  if (box.dataset.id !== ch.id || !box.contains(sec)) return;    // the profile changed meanwhile
  const facts = ((mv && mv.facts) || []).slice(0, 3);
  const bondSt = ((mv && mv.stories) || []).find((x) => x.relationship);
  const rel = bondSt && bondSt.relationship;
  const body = sec.querySelector(".pm-body");
  const total = (mv && mv.counts && mv.counts.total) || 0;
  body.innerHTML =
    (rel ? `<div class="pm-bond"><span>Bond</span><b>${escapeHtml((rel.status && rel.status.trim()) || rel.band || affinityBand(rel.affinity))}</b>` +
      `<span class="pm-bar"><span style="width:${Math.round(((+rel.affinity || 0) + 100) / 2)}%"></span></span><span class="pm-n">${+rel.affinity || 0}</span></div>` : "") +
    (facts.length ? `<ul class="pm-list">${facts.map((m) => `<li>${m.pinned ? _icon("pin") : ""}<span>${escapeHtml(m.text)}</span></li>`).join("")}</ul>`
      : `<p class="pm-empty">Nothing yet — ${escapeHtml(ch.name)} starts remembering as you play.</p>`) +
    `<button type="button" class="ghost pm-open">${_icon("book")}Open memory${total ? ` · ${_fmtCount(total)}` : ""} ${_icon("arrow")}</button>`;
  body.querySelector(".pm-open").onclick = () => navigate("#/memory/" + encodeURIComponent(ch.id));
  sec.hidden = false;
}

// ---------- the one-sentence character creator (#/create) ----------
// Describe › Review › Polish. One sentence drafts the whole character (name,
// tagline, looks, three greetings, personality, tags, a voice) and a portrait
// from the image server; every field has "Write for me"; the preview on the
// right is their card and greeting as you type. The text of the draft survives
// leaving the page (localStorage, per account); the portrait lives in memory.
const CR_TRY = [
  ["a cheerful tavern bard", "A cheerful tavern bard who knows every rumour in town and keeps writing songs about me."],
  ["a rival who won't admit it", "A sharp-tongued rival from the academy who beats me at everything and won't admit they like me."],
  ["a ship's AI", "The dry-witted AI of a long-haul starship, endlessly curious about its only human crew member: me."],
  ["a grumpy dragon", "An ancient, grumpy dragon who lets me stay in their cave in exchange for stories."],
  ["a night-shift detective", "A rumpled night-shift detective who drags me along on cases and hides a soft heart."],
  ["a vampire noble", "A centuries-old vampire noble, impeccably polite, who has decided I'm interesting."],
];
// Text fields: draft key → input.
const CR_INPUTS = {
  concept: "#cr-concept", name: "#cr-name", tagline: "#cr-tagline", description: "#cr-description",
  personality: "#cr-personality", scenario: "#cr-scenario", age: "#cr-age", gender: "#cr-gender",
  pronouns: "#cr-pronouns", appearance: "#cr-appearance", voice_hint: "#cr-voice-hint", tags: "#cr-tags",
  example_dialogue: "#cr-example", extra_notes: "#cr-notes",
};
const CR_DRAFTED = ["name", "tagline", "greeting", "appearance", "description", "personality", "scenario", "tags", "voice_hint"];
let _cr = null, _crFor = "";      // the draft, and whose it is
let _crPortrait = null;           // { url (data URL), b64, ext, source: "painted" | "upload" }
let _crSaving = false;
const _crBusy = new Set();        // fields being written; "all" while the whole draft is; "portrait"
const _crUndo = {};               // field → value before its last "Write for me"
let _crTry0 = Math.floor(Math.random() * CR_TRY.length);

function _crBlank() {
  return { concept: "", name: "", tagline: "", greetings: [""], gi: 0, description: "", personality: "", scenario: "",
    age: "", gender: "", pronouns: "", appearance: "", voice_hint: "", voice_id: "", lorebook_id: "", tags: "",
    example_dialogue: "", extra_notes: "", avatar: "🎭", seed: Math.random().toString(36).slice(2, 10) };
}
function _crKey() { return "rp-creator:" + ((state.me && (state.me.id || state.me.username)) || "local"); }
function _crLoad() {
  try {
    const d = JSON.parse(localStorage.getItem(_crKey()) || "null");
    if (d && typeof d === "object") {
      const out = { ..._crBlank(), ...d };
      for (const k of Object.keys(CR_INPUTS)) out[k] = String(out[k] == null ? "" : out[k]);
      out.greetings = Array.isArray(d.greetings) && d.greetings.length ? d.greetings.slice(0, 6).map((g) => String(g || "")) : [""];
      out.gi = Math.min(Math.max(0, d.gi | 0), out.greetings.length - 1);
      return out;
    }
  } catch (e) { /* a corrupt draft starts fresh */ }
  return _crBlank();
}
let _crSaveT = null;
function _crPersist() {
  clearTimeout(_crSaveT);
  const key = _crKey(), snap = _cr;
  _crSaveT = setTimeout(() => { try { localStorage.setItem(key, JSON.stringify(snap)); } catch (e) {} }, 250);
}
function _crForget() { clearTimeout(_crSaveT); try { localStorage.removeItem(_crKey()); } catch (e) {} }
const _crGreeting = () => (_cr.greetings[_cr.gi] || "");
function _crHasDraft(d = _cr) {
  return !!(d && (d.name.trim() || d.tagline.trim() || d.greetings.some((g) => g.trim()) || d.description.trim() ||
    d.personality.trim() || d.appearance.trim()));
}
function _crTags(d = _cr) { return String(d.tags || "").split(",").map((t) => t.trim()).filter(Boolean).slice(0, 8); }
const _crCanPaint = () => !!state.imagesEnabled && !ageHeld();

function renderCreator() {
  const key = _crKey();
  if (!_cr || _crFor !== key) { _cr = _crLoad(); _crFor = key; _crPortrait = null; for (const k in _crUndo) delete _crUndo[k]; }
  const tryBox = $("#cr-try");
  if (tryBox) {
    const picks = [0, 1, 2].map((i) => CR_TRY[(_crTry0 + i) % CR_TRY.length]);
    tryBox.innerHTML = `<span class="cr-try-lbl">Try:</span>` + picks.map(([label, full]) =>
      `<button type="button" class="chip-btn" data-try="${escapeHtml(full)}">${escapeHtml(label)}</button>`).join("");
    tryBox.querySelectorAll("[data-try]").forEach((b) => { b.onclick = () => {
      const ta = $("#cr-concept"); ta.value = b.dataset.try; _cr.concept = ta.value; _crPersist(); ta.focus();
      ta.setSelectionRange(ta.value.length, ta.value.length);
    }; });
  }
  _crFillInputs();
  _crFillWorlds();
  _crFillVoices();
  const more = $("#cr-more"); if (more) more.open = false;      // details stay folded
  $("#cr-paint").classList.toggle("hidden", !_crCanPaint());
  _crMsg("");
  _crRenderPreview(); _crRenderPortrait(); _crRenderSteps(); _crRenderBusy();
  for (const f of Object.keys(_crUndo)) _crRenderUndo(f);
  // Ready to type, except on phones, where focus would throw the keyboard over the page.
  if (!_crHasDraft() && !_cr.concept.trim() && !_isMobile()) setTimeout(() => { const c = $("#cr-concept"); if (c && document.body.dataset.page === "create") c.focus({ preventScroll: true }); }, 30);
}
function _crFillInputs() {
  for (const [f, sel] of Object.entries(CR_INPUTS)) { const el = $(sel); if (el && el.value !== (_cr[f] || "")) el.value = _cr[f] || ""; }
  _crRenderGreeting();
}
function _crFillWorlds() {
  const sel = $("#cr-world"); if (!sel) return;
  const books = state.lorebooks || [];
  sel.innerHTML = `<option value="">${books.length ? "No world" : "No worlds yet — make one on the Worlds page"}</option>` +
    books.map((b) => `<option value="${escapeHtml(b.id)}">${escapeHtml(b.name || "Untitled world")}</option>`).join("");
  sel.value = books.some((b) => b.id === _cr.lorebook_id) ? _cr.lorebook_id : "";
  sel.disabled = !books.length;
}
function _crFillVoices() {
  const wrap = $("#cr-voice-pick"); if (!wrap) return;
  const voices = state.voices || [];
  const show = !!state.ttsServer && voices.length > 0;
  wrap.classList.toggle("hidden", !show);
  if (!show) return;
  const sel = $("#cr-voice");
  sel.innerHTML = `<option value="">Read aloud in the default voice</option>` +
    voices.map((v) => `<option value="${escapeHtml(v.id)}">${escapeHtml(v.name)}${v.default ? " (default)" : ""}</option>`).join("");
  sel.value = voices.some((v) => v.id === _cr.voice_id) ? _cr.voice_id : "";
}
function _crRenderGreeting() {
  const n = _cr.greetings.length;
  if (_cr.gi >= n) _cr.gi = n - 1;
  $("#cr-greet-label").textContent = n > 1 ? `Greeting · ${_cr.gi + 1} of ${n}` : "Greeting";
  const nav = $(".cr-greet-nav"); if (nav) nav.classList.toggle("hidden", n < 2);
  $("#cr-greet-del").classList.toggle("hidden", n < 2);
  $("#cr-greet-add").classList.toggle("hidden", n >= 6);
  const ta = $("#cr-greeting"); if (ta.value !== _crGreeting()) ta.value = _crGreeting();
}
// The step you're on: nothing drafted yet → Describe; a draft → Review; the
// folded details open → Polish. Earlier steps read as done.
function _crStep() {
  const more = $("#cr-more");
  if (more && more.open) return "polish";
  return (_cr.name.trim() || _crGreeting().trim() || _cr.tagline.trim()) ? "review" : "describe";
}
function _crRenderSteps() {
  const order = ["describe", "review", "polish"], cur = order.indexOf(_crStep());
  document.querySelectorAll(".creator-steps [data-step]").forEach((b) => {
    const i = order.indexOf(b.dataset.step);
    b.classList.toggle("on", i === cur); b.classList.toggle("done", i < cur);
    if (i === cur) b.setAttribute("aria-current", "step"); else b.removeAttribute("aria-current");
  });
}
function _crGoStep(step) {
  if (step === "describe") { const c = $("#cr-concept"); c.scrollIntoView({ block: "center", behavior: "smooth" }); c.focus({ preventScroll: true }); }
  else if (step === "review") { const n = $("#cr-name"); n.scrollIntoView({ block: "center", behavior: "smooth" }); n.focus({ preventScroll: true }); }
  else { const m = $("#cr-more"); m.open = true; m.scrollIntoView({ block: "start", behavior: "smooth" }); const f = $("#cr-description"); if (f) f.focus({ preventScroll: true }); }
  _crRenderSteps();
}
// What the portrait is painted from (and the placeholder keyed on, so it
// doesn't change with every keystroke).
function _crPortraitChar() {
  return { id: "creator-" + _cr.seed, name: _cr.name.trim(), tagline: _cr.tagline.trim(),
    role: (_cr.tagline.split("·")[0] || "").trim(), description: _cr.description.trim() || _cr.concept.trim(),
    appearance: _cr.appearance.trim(), age: _cr.age.trim(), gender: _cr.gender.trim(), pronouns: _cr.pronouns.trim(),
    tags: _crTags() };
}
function _crRenderPreview() {
  const name = _cr.name.trim();
  const nm = $("#cr-pv-name"); nm.textContent = name || "Their name"; nm.classList.toggle("is-empty", !name);
  const tg = $("#cr-pv-tag"); const tl = _cr.tagline.trim();
  tg.textContent = tl || "Their tagline shows here: one line, like a book jacket."; tg.classList.toggle("is-empty", !tl);
  $("#cr-pv-tags").innerHTML = _crTags().slice(0, 5).map((t) => `<span class="chip">${escapeHtml(t)}</span>`).join("");
  const g = _crGreeting().trim();
  $("#cr-pv-greet").innerHTML = g ? formatContent(fillMacros(g, { name: name || "They" }))
    : `<span class="is-empty">Their greeting appears here as you write it.</span>`;
}
function _crRenderPortrait() {
  const box = $("#cr-portrait"); if (!box) return;
  const busy = _crBusy.has("portrait");
  const src = _crPortrait ? _crPortrait.url : portraitArtUrl(_crPortraitChar());
  box.innerHTML = `<img class="av${_crPortrait ? "" : " av-art"}" src="${escapeHtml(src)}" alt="${_crPortrait ? escapeHtml(((_cr.name || "").trim() || "New character") + ", portrait") : ""}" />` +
    (busy ? `<span class="art-painting" role="status"><span>Painting…</span></span>` : "");
  box.classList.toggle("is-busy", busy);
  const pb = $("#cr-paint");
  pb.disabled = busy;
  pb.querySelector("span").textContent = busy ? "Painting…" : _crPortrait ? "Generate another portrait" : "Paint a portrait";
  $("#cr-upload").textContent = "Upload";
}
function _crRenderBusy() {
  const all = _crBusy.has("all");
  const db = $("#cr-draft");
  db.disabled = all; db.setAttribute("aria-busy", all ? "true" : "false");
  db.querySelector("span").textContent = all ? "Writing your character…" : (_crHasDraft() ? "Write everything again" : "Write everything for me");
  document.querySelectorAll("#page-create [data-write]").forEach((b) => {
    const on = _crBusy.has(b.dataset.write);
    b.disabled = all || on; b.classList.toggle("busy", on);
    b.querySelector("span").textContent = on ? "Writing…" : "Write for me";
  });
  document.querySelectorAll("#page-create .cr-field[data-field]").forEach((w) => {
    const f = w.dataset.field;
    const on = _crBusy.has(f) || (all && CR_DRAFTED.includes(f));
    w.classList.toggle("is-writing", on);
    const inp = w.querySelector("input, textarea"); if (inp) { inp.readOnly = on; if (on) inp.setAttribute("aria-busy", "true"); else inp.removeAttribute("aria-busy"); }
  });
  $("#cr-save").disabled = _crSaving || all;
  $("#cr-full").disabled = _crSaving || all;
}
// Messages sit in the bar at the bottom, which is always in view.
function _crMsg(text, opts = {}) {
  const err = $("#cr-error"), st = $("#cr-status");
  if (opts.error) { err.textContent = text; err.classList.remove("hidden"); st.textContent = ""; return; }
  err.classList.add("hidden"); err.textContent = "";
  st.textContent = text || "";
  if (opts.undo) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "link-btn"; b.textContent = "Undo";
    b.onclick = () => { opts.undo(); st.textContent = ""; };
    st.append(" ", b);
  }
}
// "Undo" beside a field's wand, until the field is edited by hand.
function _crRenderUndo(field) {
  const wand = document.querySelector(`#page-create [data-write="${field}"]`); if (!wand) return;
  let u = wand.parentElement.querySelector(".cr-undo");
  if (!(field in _crUndo)) { if (u) u.remove(); return; }
  if (!u) {
    u = document.createElement("button");
    u.type = "button"; u.className = "cr-undo link-btn"; u.textContent = "Undo";
    u.setAttribute("aria-label", "Undo the last write");
    u.onclick = () => {
      if (!(field in _crUndo)) return;
      const prev = _crUndo[field]; delete _crUndo[field];
      if (field === "greeting") { if (prev.gi < _cr.greetings.length) { _cr.greetings[prev.gi] = prev.text; _cr.gi = prev.gi; } }
      else _cr[field] = prev;
      _crPersist(); _crFillInputs(); _crRenderPreview(); _crRenderSteps(); _crRenderUndo(field);
      if (field === "appearance" || field === "name") _crRenderPortrait();
    };
    wand.after(u);
  }
}
function _crSnapshot() { return { cr: JSON.parse(JSON.stringify(_cr)), portrait: _crPortrait }; }
function _crRestore(snap) {
  _cr = snap.cr; _crPortrait = snap.portrait;
  for (const k in _crUndo) delete _crUndo[k];
  _crPersist(); renderCreator();
}

// "Write everything for me": the whole character from the sentence.
async function creatorDraft() {
  if (_crBusy.has("all")) return;
  const concept = ($("#cr-concept").value || "").trim();
  _cr.concept = $("#cr-concept").value;
  if (!concept) { _crMsg("Describe them in a sentence first, or tap one of the ideas.", { error: true }); $("#cr-concept").focus(); return; }
  const target = _cr;
  _crBusy.add("all"); _crRenderBusy(); _crMsg("Writing your character…");
  try {
    const r = await jsend("/api/creator/draft", "POST", { concept, model: state.model || "" });
    if (r.age_hold) showAgeHold();                    // "I'm 15" in their own words: paused for review
    if (target !== _cr) return;                       // started over meanwhile
    const d = r.character || {};
    const before = _crHasDraft() ? _crSnapshot() : null;
    Object.assign(_cr, {
      name: d.name || "", tagline: d.tagline || "", appearance: d.appearance || "", description: d.description || "",
      personality: d.personality || "", scenario: d.scenario || "", age: d.age || "", gender: d.gender || "",
      pronouns: d.pronouns || "", voice_hint: d.voice_hint || "", tags: (d.tags || []).join(", "),
      greetings: (d.greetings && d.greetings.length) ? d.greetings.slice(0, 6) : [""], gi: 0, avatar: d.avatar || "🎭",
    });
    for (const k in _crUndo) delete _crUndo[k];
    _crPersist(); _crFillInputs(); _crRenderPreview(); _crRenderSteps();
    document.querySelectorAll("#page-create .cr-undo").forEach((u) => u.remove());
    _crMsg(`${_cr.name || "Your character"} is drafted. Change anything you like.`,
      before ? { undo: () => _crRestore(before) } : {});
    if (_crCanPaint() && (!_crPortrait || _crPortrait.source === "painted")) creatorPaint();
    else _crRenderPortrait();
  } catch (e) {
    if (target === _cr) _crMsg(e.message || "Couldn't write a draft. Try again.", { error: true });
  } finally {
    _crBusy.delete("all"); _crRenderBusy();
  }
}
// "Write for me" on one field, consistent with everything filled in so far.
async function creatorWrite(field) {
  if (_crBusy.has(field) || _crBusy.has("all")) return;
  if (!_cr.concept.trim() && !_crHasDraft()) {
    _crMsg("Describe them in a sentence first, or fill in a field or two.", { error: true }); $("#cr-concept").focus(); return;
  }
  const target = _cr, gi = _cr.gi;
  const character = {
    name: _cr.name.trim(), tagline: _cr.tagline.trim(), age: _cr.age.trim(), gender: _cr.gender.trim(),
    pronouns: _cr.pronouns.trim(), appearance: _cr.appearance.trim(), description: _cr.description.trim(),
    personality: _cr.personality.trim(), scenario: _cr.scenario.trim(), voice_hint: _cr.voice_hint.trim(),
    tags: _crTags(), greetings: _cr.greetings.map((g) => g.trim()).filter(Boolean),
  };
  _crBusy.add(field); _crRenderBusy(); _crMsg("");
  try {
    const r = await jsend("/api/creator/field", "POST", { field, concept: _cr.concept.trim(), character, model: state.model || "" });
    if (r.age_hold) showAgeHold();
    if (target !== _cr) return;
    const val = String(r.value || "");
    if (field === "greeting") {
      const at = Math.min(gi, _cr.greetings.length - 1);
      _crUndo.greeting = { gi: at, text: _cr.greetings[at] };
      _cr.greetings[at] = val; _cr.gi = at;
    } else { _crUndo[field] = _cr[field]; _cr[field] = val; }
    _crPersist(); _crFillInputs(); _crRenderPreview(); _crRenderSteps(); _crRenderUndo(field);
    if (field === "appearance" && !_crPortrait) _crRenderPortrait();
  } catch (e) {
    if (target === _cr) _crMsg(e.message || "Couldn't write that. Try again.", { error: true });
  } finally {
    _crBusy.delete(field); _crRenderBusy();
  }
}
function _blobToDataUrl(blob) {
  return new Promise((res, rej) => { const fr = new FileReader(); fr.onload = () => res(String(fr.result)); fr.onerror = rej; fr.readAsDataURL(blob); });
}
// A portrait from the image server, painted from the looks (else the profile).
async function creatorPaint() {
  if (_crBusy.has("portrait")) return;
  const pm = $("#cr-portrait-msg");
  if (!_crCanPaint()) { pm.textContent = "Painting isn't available here. Upload a picture instead."; return; }
  const ch = _crPortraitChar();
  if (!ch.name && !ch.appearance && !ch.description && !ch.tagline) { pm.textContent = "Write a little about them first."; return; }
  const target = _cr;
  _crBusy.add("portrait"); pm.textContent = ""; _crRenderPortrait();
  try {
    const r = await fetch("/api/creator/portrait", { method: "POST", headers: authH({ "Content-Type": "application/json" }),
      body: JSON.stringify({ character: { ...ch, tags: undefined } }) });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const url = await _blobToDataUrl(await r.blob());
    if (target !== _cr) return;
    _crPortrait = { url, b64: url.split(",").pop(), ext: "png", source: "painted" };
  } catch (e) {
    if (target === _cr) pm.textContent = "Couldn't paint a portrait: " + (e.message || "try again.");
  } finally {
    _crBusy.delete("portrait"); _crRenderPortrait();
  }
}
function _crUpload(file) {
  const pm = $("#cr-portrait-msg");
  if (!file) return;
  const ext = ({ "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp" })[file.type];
  if (!ext) { pm.textContent = "Use a PNG, JPEG or WebP picture."; return; }
  if (file.size > 8 * 1024 * 1024) { pm.textContent = "That picture is too big (8 MB at most)."; return; }
  const target = _cr;
  _blobToDataUrl(file).then((url) => {
    if (target !== _cr) return;
    _crPortrait = { url, b64: url.split(",").pop(), ext, source: "upload" };
    pm.textContent = ""; _crRenderPortrait();
  }).catch(() => { pm.textContent = "Couldn't read that picture."; });
}
async function creatorSave(openFull) {
  if (_crSaving || _crBusy.has("all")) return;
  const name = _cr.name.trim();
  if (!name) { _crMsg("Give them a name first, or press Write for me.", { error: true }); $("#cr-name").focus(); return; }
  const age = _cr.age.trim(), n = (age.match(/\d+/) || [])[0];
  if (n && +n < 18) {
    _crMsg("LANTERN characters are adults. Give an age of 18 or older.", { error: true });
    $("#cr-more").open = true; _crRenderSteps(); $("#cr-age").focus(); return;
  }
  const greets = _cr.greetings.map((g) => g.trim()).filter(Boolean);
  const char = {
    name, avatar: _cr.avatar || "🎭", tagline: _cr.tagline.trim(), appearance: _cr.appearance.trim(),
    description: _cr.description.trim(), personality: _cr.personality.trim(), scenario: _cr.scenario.trim(),
    greeting: greets[0] || "", alternate_greetings: greets.length > 1 ? greets.slice(1) : null,
    age, gender: _cr.gender.trim(), pronouns: _cr.pronouns.trim(), speech_style: _cr.voice_hint.trim(),
    voice_id: _cr.voice_id || null, lorebook_id: _cr.lorebook_id || null, world: state.activeWorld || "",
    tags: _crTags(), example_dialogue: _cr.example_dialogue, extra_notes: _cr.extra_notes.trim(),
  };
  const portrait = _crPortrait;
  _crSaving = true; _crRenderBusy(); _crMsg("Creating " + name + "…");
  try {
    let saved = await jsend("/api/characters?paint=" + (portrait ? 0 : 1), "POST", char);
    if (portrait) {
      try { saved = await api.setAvatar(saved.id, portrait.b64, portrait.ext); }
      catch (e) { showToast("⚠️ " + name + " is saved, but the portrait didn't upload: " + (e.message || "try again from their page")); }
    }
    _crForget();
    _cr = _crBlank(); _crPortrait = null; for (const k in _crUndo) delete _crUndo[k];
    _crTry0 = (_crTry0 + 3) % CR_TRY.length;
    await refreshCharacters();
    navigate("#/character/" + encodeURIComponent(saved.id));
    showToast("✨ " + name + " is ready");
    if (openFull) openCharModal((state.characters || []).find((c) => c.id === saved.id) || saved);
  } catch (e) {
    _crMsg(e.message || "Couldn't create them. Try again.", { error: true });
  } finally {
    _crSaving = false; _crRenderBusy();
  }
}
function creatorReset() {
  if (!_crHasDraft() && !_cr.concept.trim() && !_crPortrait) { $("#cr-concept").focus(); return; }
  const before = _crSnapshot();
  _cr = _crBlank(); _crPortrait = null; for (const k in _crUndo) delete _crUndo[k];
  _crForget(); renderCreator();
  document.querySelectorAll("#page-create .cr-undo").forEach((u) => u.remove());
  _crMsg("Cleared.", { undo: () => _crRestore(before) });
  $("#cr-concept").focus();
}
// Every way to make a character lands here.
function openCreator() { navigate("#/create"); }
function bindCreator() {
  if (!$("#page-create")) return;
  for (const [f, sel] of Object.entries(CR_INPUTS)) {
    const el = $(sel); if (!el) continue;
    el.addEventListener("input", () => {
      _cr[f] = el.value;
      if (f in _crUndo) { delete _crUndo[f]; _crRenderUndo(f); }
      _crPersist(); _crRenderPreview(); _crRenderSteps();
    });
    if (["name", "tagline", "appearance", "description", "gender"].includes(f)) el.addEventListener("change", () => { if (!_crPortrait) _crRenderPortrait(); });
  }
  const gt = $("#cr-greeting");
  gt.addEventListener("input", () => {
    _cr.greetings[_cr.gi] = gt.value;
    if ("greeting" in _crUndo) { delete _crUndo.greeting; _crRenderUndo("greeting"); }
    _crPersist(); _crRenderPreview(); _crRenderSteps();
  });
  $("#cr-concept").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); creatorDraft(); } });
  $("#cr-draft").onclick = creatorDraft;
  document.querySelectorAll("#page-create [data-write]").forEach((b) => { b.onclick = () => creatorWrite(b.dataset.write); });
  document.querySelectorAll("#page-create [data-gnav]").forEach((b) => { b.onclick = () => {
    const n = _cr.greetings.length; _cr.gi = (_cr.gi + Number(b.dataset.gnav) + n) % n;
    if ("greeting" in _crUndo) { delete _crUndo.greeting; _crRenderUndo("greeting"); }
    _crPersist(); _crRenderGreeting(); _crRenderPreview();
  }; });
  $("#cr-greet-add").onclick = () => {
    if (_cr.greetings.length >= 6) return;
    _cr.greetings.push(""); _cr.gi = _cr.greetings.length - 1;
    if ("greeting" in _crUndo) { delete _crUndo.greeting; _crRenderUndo("greeting"); }
    _crPersist(); _crRenderGreeting(); _crRenderPreview(); $("#cr-greeting").focus();
  };
  $("#cr-greet-del").onclick = () => {
    if (_cr.greetings.length < 2) return;
    const before = _crSnapshot();
    _cr.greetings.splice(_cr.gi, 1); _cr.gi = Math.max(0, _cr.gi - 1);
    if ("greeting" in _crUndo) { delete _crUndo.greeting; _crRenderUndo("greeting"); }
    _crPersist(); _crRenderGreeting(); _crRenderPreview(); _crRenderSteps();
    _crMsg("Greeting removed.", { undo: () => _crRestore(before) });
  };
  $("#cr-more").addEventListener("toggle", _crRenderSteps);
  document.querySelectorAll(".creator-steps [data-step]").forEach((b) => { b.onclick = () => _crGoStep(b.dataset.step); });
  $("#cr-paint").onclick = creatorPaint;
  $("#cr-upload").onclick = () => $("#cr-file").click();
  $("#cr-file").onchange = (e) => { const f = e.target.files[0]; e.target.value = ""; _crUpload(f); };
  $("#cr-world").onchange = (e) => { _cr.lorebook_id = e.target.value; _crPersist(); };
  $("#cr-voice").onchange = (e) => { _cr.voice_id = e.target.value; _crPersist(); };
  $("#cr-voice-play").onclick = () => previewVoice($("#cr-voice").value, $("#cr-voice-play"));
  $("#cr-reset").onclick = creatorReset;
  $("#cr-save").onclick = () => creatorSave(false);
  $("#cr-full").onclick = () => creatorSave(true);
}

// ---------- import from other apps (#/import) ----------
// Drop files exported from SillyTavern, Chub, JanitorAI or Character.AI (cards,
// lorebooks, chats, zips). The server reads them and lists what's inside,
// what can't come over and why, which names clash with yours, and who each
// chat is with; nothing is saved until "Import".
const IMP_KINDS = [["character", "Characters"], ["world", "Worlds"], ["chat", "Chats"]];
const IMP_MAX_FILES = 20;
let _imp = { files: [], items: [], picks: {}, results: null, busy: false, thumbs: {} };

function openImport() { navigate("#/import"); }
function _impReadFile(file) {
  return new Promise((res, rej) => {
    const fr = new FileReader();
    fr.onload = () => res(String(fr.result).split(",").pop());
    fr.onerror = () => rej(new Error("Couldn't read " + file.name));
    fr.readAsDataURL(file);
  });
}
function _impReset() {
  for (const u of Object.values(_imp.thumbs)) { try { URL.revokeObjectURL(u); } catch (e) {} }
  _imp = { files: [], items: [], picks: {}, results: null, busy: false, thumbs: {} };
}
function renderImport() {
  const has = _imp.items.length > 0 || !!_imp.results;
  $("#imp-drop").classList.toggle("hidden", has);
  $("#imp-help").classList.toggle("hidden", has);
  _impRenderList();
}
function _impStatus(text, isError) {
  const st = $("#imp-status");
  st.textContent = text || "";
  st.classList.toggle("is-error", !!isError);
}
async function importScan(fileList) {
  const files = [...(fileList || [])].filter((f) => f && f.size > 0);
  if (!files.length) return;
  if (files.length > IMP_MAX_FILES) { _impStatus(`Choose up to ${IMP_MAX_FILES} files at a time (a zip counts as one).`, true); return; }
  if (_imp.busy) return;
  _impReset();
  _imp.busy = true;
  _impStatus(`Reading ${files.length} file${files.length === 1 ? "" : "s"}…`);
  try {
    for (const f of files) {
      _imp.files.push({ name: f.name, data_b64: await _impReadFile(f) });
      if (/\.png$/i.test(f.name)) _imp.thumbs[f.name] = URL.createObjectURL(f);
    }
    const r = await jsend("/api/import", "POST", { files: _imp.files, dry_run: true });
    _imp.items = r.items || [];
    for (const it of _imp.items) {
      _imp.picks[it.key] = { include: !it.error, replace: false, links: { ...(it.links || {}) } };
    }
    const n = _imp.items.filter((it) => !it.error).length;
    _impStatus(n ? "" : "Nothing in these files can be imported.", !n);
  } catch (e) {
    _impStatus(e.message || "Couldn't read those files.", true);
    _imp.files = []; _imp.items = [];
  } finally {
    _imp.busy = false;
    renderImport();
  }
}
function _impThumb(it) {
  const src = _imp.thumbs[it.file] || portraitArtUrl({ name: it.name });
  return `<img class="imp-thumb${_imp.thumbs[it.file] ? "" : " av-art"}" src="${escapeHtml(src)}" alt="" />`;
}
function _impIcon(kind) { return _icon(kind === "world" ? "globe" : kind === "chat" ? "chat" : "user"); }
// Who a chat is with: a character from this import, one of yours, or a new one.
function _impLinkOptions(it, speaker) {
  const batch = _imp.items.filter((x) => x.kind === "character" && !x.error && _imp.picks[x.key] && _imp.picks[x.key].include);
  const mine = [...(state.characters || [])].sort((a, b) => (a.name || "").localeCompare(b.name || ""));
  const cur = (_imp.picks[it.key].links || {})[speaker] || "new";
  const opt = (v, label) => `<option value="${escapeHtml(v)}"${v === cur ? " selected" : ""}>${escapeHtml(label)}</option>`;
  return opt("new", `A new character named ${speaker}`) +
    (batch.length ? `<optgroup label="From this import">${batch.map((x) => opt("batch:" + x.key, x.name)).join("")}</optgroup>` : "") +
    (mine.length ? `<optgroup label="Your characters">${mine.map((c) => opt("char:" + c.id, c.name)).join("")}</optgroup>` : "");
}
function _impRow(it, child) {
  const p = _imp.picks[it.key] || {};
  const parent = it.parent ? _imp.picks[it.parent] : null;
  const off = !!it.error || (parent && !parent.include);
  const id = "imp-" + it.key.replace(/\W/g, "-");
  const det = (it.details || []).filter(Boolean).map(escapeHtml).join(" · ");
  let extra = "";
  if (!it.error && it.conflict) {
    const many = (it.conflict.count || 1) > 1;
    const what = it.kind === "chat" ? `You already have this story (“${escapeHtml(it.conflict.name)}”).`
      : `You already have ${many ? it.conflict.count + " characters" : "a character"} named ${escapeHtml(it.conflict.name)}.`;
    extra = `<div class="imp-extra"><label for="${id}-r">${what}</label>` +
      `<select id="${id}-r" data-replace="${escapeHtml(it.key)}"><option value="keep"${p.replace ? "" : " selected"}>Keep both</option>` +
      `<option value="replace"${p.replace ? " selected" : ""}>${many ? "Replace the one you used last" : "Replace yours"}</option></select></div>`;
  }
  if (!it.error && it.kind === "chat" && (it.speakers || []).length) {
    extra = `<div class="imp-extra">` + it.speakers.slice(0, 8).map((sp, i) =>
      `<label for="${id}-l${i}">${i ? "and" : "With"}</label><select id="${id}-l${i}" data-link="${escapeHtml(it.key)}" data-speaker="${escapeHtml(sp)}">${_impLinkOptions(it, sp)}</select>`).join("") + `</div>`;
  }
  const warn = (it.warnings || []).map((w) => `<p class="imp-warn">${escapeHtml(w)}</p>`).join("");
  return `<div class="imp-row${child ? " imp-child" : ""}${it.error ? " is-error" : ""}" data-key="${escapeHtml(it.key)}">` +
    (it.error ? `<span class="imp-x" aria-hidden="true">${_icon("skip")}</span>`
      : `<input type="checkbox" id="${id}" data-include="${escapeHtml(it.key)}"${p.include && !off ? " checked" : ""}${off ? " disabled" : ""} />`) +
    (it.kind === "character" ? _impThumb(it) : `<span class="imp-kind">${_impIcon(it.kind)}</span>`) +
    `<div class="imp-main"><label class="imp-name" for="${id}">${escapeHtml(it.name)}</label>` +
    `<span class="imp-src">${escapeHtml(it.source)}${it.file && it.file !== it.name ? " · " + escapeHtml(it.file) : ""}</span>` +
    (it.error ? `<p class="imp-err">${escapeHtml(it.error)}</p>` : (det ? `<span class="imp-det">${det}</span>` : "")) +
    warn + extra + `</div></div>`;
}
function _impCount() {
  return _imp.items.filter((it) => {
    const p = _imp.picks[it.key];
    const parent = it.parent ? _imp.picks[it.parent] : null;
    return !it.error && p && p.include && !(parent && !parent.include);
  }).length;
}
function _impRenderList() {
  const box = $("#imp-list"), bar = $("#imp-bar");
  if (_imp.results) { _impRenderResults(); return; }
  if (!_imp.items.length) { box.innerHTML = ""; bar.classList.add("hidden"); return; }
  const ok = _imp.items.filter((it) => !it.error);
  const bad = _imp.items.filter((it) => it.error);
  let html = `<p class="imp-found">${escapeHtml(IMP_KINDS.map(([k, label]) => {
    const n = ok.filter((it) => it.kind === k && !it.parent).length;
    return n ? `${n} ${n === 1 ? label.toLowerCase().replace(/s$/, "") : label.toLowerCase()}` : "";
  }).filter(Boolean).join(", ") || "Nothing importable")} found in ${_imp.files.length} file${_imp.files.length === 1 ? "" : "s"}.</p>`;
  for (const [kind, label] of IMP_KINDS) {
    const rows = ok.filter((it) => it.kind === kind && !it.parent);
    if (!rows.length) continue;
    html += `<section class="imp-group"><h2>${label} <span class="tab-n">${rows.length}</span></h2>`;
    for (const it of rows) {
      html += _impRow(it, false);
      for (const ch of ok.filter((x) => x.parent === it.key)) html += _impRow(ch, true);
    }
    html += `</section>`;
  }
  if (bad.length) html += `<section class="imp-group imp-bad"><h2>Can't import <span class="tab-n">${bad.length}</span></h2>${bad.map((it) => _impRow(it, false)).join("")}</section>`;
  box.innerHTML = html;
  box.querySelectorAll("[data-include]").forEach((cb) => { cb.onchange = () => {
    _imp.picks[cb.dataset.include].include = cb.checked;
    _impRenderList();                     // children and "with" lists follow
    const again = box.querySelector(`[data-include="${CSS.escape(cb.dataset.include)}"]`); if (again) again.focus();
  }; });
  box.querySelectorAll("[data-replace]").forEach((sel) => { sel.onchange = () => { _imp.picks[sel.dataset.replace].replace = sel.value === "replace"; }; });
  box.querySelectorAll("[data-link]").forEach((sel) => { sel.onchange = () => { _imp.picks[sel.dataset.link].links[sel.dataset.speaker] = sel.value; }; });
  const n = _impCount();
  bar.classList.remove("hidden");
  $("#imp-reset").textContent = "Choose other files";
  $("#imp-bar-msg").textContent = "";
  const go = $("#imp-go");
  go.classList.remove("hidden");
  go.disabled = !n || _imp.busy;
  go.textContent = _imp.busy ? "Importing…" : n ? `Import ${n} item${n === 1 ? "" : "s"}` : "Nothing selected";
}
async function importCommit() {
  if (_imp.busy || !_impCount()) return;
  _imp.busy = true; _impRenderList(); _impStatus("Importing…");
  try {
    const r = await jsend("/api/import", "POST", { files: _imp.files, dry_run: false, picks: _imp.picks });
    _imp.results = r.results || [];
    _imp.covers = r.covers || 0; _imp.coversLeft = r.covers_left || 0;
    if (_imp.covers) artWatch();
    if (r.age_hold) showAgeHold();
    _impStatus("");
    await Promise.all([refreshCharacters(), refreshStories(), refreshLorebooks()].map((p) => p.catch(() => null)));
    const n = _imp.results.filter((x) => x.status === "imported").length;
    showToast(n ? `✨ Imported ${n} item${n === 1 ? "" : "s"}` : "Nothing was imported");
  } catch (e) {
    _impStatus(e.message || "The import didn't finish. Try again.", true);
  } finally {
    _imp.busy = false;
    renderImport();
  }
}
function _impRenderResults() {
  const box = $("#imp-list"), bar = $("#imp-bar");
  const res = _imp.results || [];
  const by = (st) => res.filter((x) => x.status === st);
  const imported = by("imported"), failed = by("failed");
  const made = [...new Set(imported.flatMap((x) => x.new_characters || []))];
  const sum = [imported.length && `${imported.length} imported`, by("skipped").length && `${by("skipped").length} left out`,
    failed.length && `${failed.length} couldn't come over`].filter(Boolean).join(" · ");
  const label = { character: "Character", world: "World", chat: "Story" };
  box.innerHTML = `<p class="imp-found">${escapeHtml(sum || "Nothing was imported.")}</p>` +
    (made.length ? `<p class="imp-note">New characters for your chats: ${escapeHtml(made.join(", "))}. Fill them in from their pages whenever you like.</p>` : "") +
    (_imp.covers ? `<p class="imp-note">Painting covers for ${_imp.covers === 1 ? "the newest story" : `the ${_imp.covers} newest stories`}${_imp.coversLeft ? `; paint the rest from Preferences › Paint what's missing` : ""}.</p>` : "") +
    `<div class="imp-results">` + [...imported, ...failed].map((x) =>
      `<div class="imp-res ${x.status === "imported" ? "is-ok" : "is-error"}">` +
      `<span class="imp-kind">${_icon(x.status === "imported" ? (x.kind === "world" ? "globe" : x.kind === "chat" ? "chat" : "user") : "skip")}</span>` +
      `<div class="imp-main"><b>${escapeHtml(x.name || "")}</b><span class="imp-src">${escapeHtml(label[x.kind] || "")}${x.replaced ? " · replaced yours" : ""}</span>` +
      (x.error ? `<p class="imp-err">${escapeHtml(x.error)}</p>` : "") + `</div>` +
      (x.link ? `<a class="btn ghost imp-open" href="${escapeHtml(x.link)}">Open</a>` : "") + `</div>`).join("") + `</div>`;
  bar.classList.remove("hidden");
  $("#imp-reset").textContent = "Import more files";
  $("#imp-bar-msg").textContent = "";
  $("#imp-go").classList.add("hidden");
}
function bindImport() {
  if (!$("#page-import")) return;
  const input = $("#imp-file"), drop = $("#imp-drop");
  $("#imp-choose").onclick = () => input.click();
  input.onchange = () => { const f = input.files; importScan(f); input.value = ""; };
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("is-over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("is-over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("is-over"); importScan(e.dataTransfer && e.dataTransfer.files); });
  drop.addEventListener("click", (e) => { if (e.target === drop) input.click(); });
  $("#imp-go").onclick = importCommit;
  $("#imp-reset").onclick = () => { _impReset(); _impStatus(""); renderImport(); input.click(); };
}

// ---------- the Memory page (#/memory/<characterId>) ----------
// Everything one character remembers, across every story: see it, fix it, pin
// it, forget it. A fact saved in several banks is one row here, and every change
// reaches all of its copies (the server sees to that).
const MEM_SECTIONS = [["threads", "Promises & threads"], ["you", "About you"], ["them", ""], ["world", "The world"]];
const MEM_TABS = ["pinned", "facts", "timeline", "relationship", "goals"];
let _mem = null, _memTab = "pinned", _memQuery = "", _memAdding = false, _memEditing = null;
const _memForgets = new Map();       // key -> { timer, cid } while its Undo is offered

const _short = (t, n) => { t = String(t || ""); return t.length > n ? t.slice(0, n - 1).trimEnd() + "…" : t; };
const _cap = (t) => { t = String(t || "").trim(); return t ? t[0].toUpperCase() + t.slice(1) : ""; };
function _dayLabel(ts) {
  if (!ts) return "Earlier";
  const d = new Date(ts * 1000), now = new Date();
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(d)) / 86400000);
  if (diff === 0) return "Today";
  if (diff === 1) return "Yesterday";
  return d.toLocaleDateString(undefined, { month: "long", day: "numeric", ...(d.getFullYear() !== now.getFullYear() ? { year: "numeric" } : {}) });
}
function _weekDelta(dl) {
  if (dl == null) return "";
  if (dl > 0) return `<span class="mb-delta up">up ${dl} this week</span>`;
  if (dl < 0) return `<span class="mb-delta down">down ${-dl} this week</span>`;
  return `<span class="mb-delta">steady this week</span>`;
}
function _memCounts() {
  const f = ((_mem && _mem.facts) || []).filter((x) => !_memForgets.has(x.key));
  return { total: f.length, pinned: f.filter((x) => x.pinned).length, auto: f.filter((x) => x.auto).length };
}
function _memWhere(f) {
  if ((f.homes || []).some((h) => h.scope === "character")) return "In every story";
  const titles = [...new Set((f.homes || []).filter((h) => h.scope === "story").map((h) => h.title))];
  return titles.length <= 2 ? titles.join(" · ") : `${titles.slice(0, 2).join(" · ")} +${titles.length - 2}`;
}
const _memSource = (f) => (f.auto ? (f.edited ? "Learned automatically · edited by you" : "Learned automatically") : "Added by you");

async function renderMemoryPage(cid, keep) {
  const box = $("#memory-page"); if (!box || !cid) return;
  if (!keep) {
    _memAdding = false; _memEditing = null;
    box.innerHTML = `<p class="mp-loading" role="status">Opening their memory…</p>`;
  }
  let data;
  try {
    data = await api.charMemory(cid);
    if (!data || !data.character || !Array.isArray(data.facts)) throw new Error("Their memory couldn't be read. Try again in a moment.");
    data.stories = data.stories || [];
  }
  catch (e) {
    if (state.route && state.route.page === "memory" && state.route.id === cid) {
      box.innerHTML = `<a class="profile-back" href="#/characters">${_icon("back")}Characters</a>`;
      box.appendChild(libEmpty("That memory isn't here", e.message || "The character may have been deleted.",
        [["Go to Characters", () => navigate("#/characters"), true]]));
    }
    return;
  }
  if (!state.route || state.route.page !== "memory" || state.route.id !== cid) return;   // moved on meanwhile
  _mem = data;
  if (!keep) { _memTab = (data.counts && data.counts.pinned) ? "pinned" : "facts"; _memQuery = ""; }
  setTitle((data.character.name || "Their") + "'s memory · LANTERN");
  paintMemoryPage();
}

function paintMemoryPage() {
  const box = $("#memory-page"), d = _mem; if (!box || !d) return;
  const ch = d.character, name = ch.name || "They";
  const live = (state.characters || []).find((c) => c.id === ch.id) || ch;
  const c = _memCounts();
  const n = d.stories.length;
  const tabs = [["pinned", "Pinned", c.pinned], ["facts", "Facts", c.total], ["timeline", "Timeline"], ["relationship", "Relationship"], ["goals", "Goals"]];
  box.innerHTML =
    `<a class="profile-back" href="#/character/${encodeURIComponent(ch.id)}">${_icon("back")}${escapeHtml(name)}</a>` +
    `<header class="mp-head">` +
      `<div class="mp-av">${portraitHtml(live)}</div>` +
      `<div class="mp-title"><h1 id="h-memory" tabindex="-1">What ${escapeHtml(name)} remembers</h1>` +
        `<p class="mp-sub">${n ? `across ${n} ${_plural(n, "story", "stories")}` : "no stories yet"}${d.updated ? ` · updated ${timeAgo(d.updated)}` : ""}</p></div>` +
    `</header>` +
    `<div class="mp-tools">` +
      `<div class="lib-search"><svg class="ic" aria-hidden="true"><use href="#ic-search"/></svg><input id="mp-search" type="search" ` +
        `placeholder="Search memories" aria-label="Search memories" autocomplete="off" value="${escapeHtml(_memQuery)}" /></div>` +
      `<button type="button" class="primary" id="mp-add-btn" aria-expanded="${_memAdding}" aria-controls="mp-add">${_icon("plus")}Add memory</button>` +
    `</div>` +
    `<form class="mp-add${_memAdding ? "" : " hidden"}" id="mp-add">` +
      `<label class="sr-only" for="mp-add-text">New memory</label>` +
      `<textarea id="mp-add-text" rows="2" maxlength="280" placeholder="Something ${escapeHtml(name)} should always remember…"></textarea>` +
      `<div class="mp-add-row"><label class="mp-where">Remember it <select id="mp-add-where">` +
        `<option value="">in every story with ${escapeHtml(name)}</option>` +
        d.stories.map((st) => `<option value="${escapeHtml(st.id)}">only in “${escapeHtml(st.title)}”</option>`).join("") +
      `</select></label><label class="check"><input type="checkbox" id="mp-add-pin" /> Pin it</label><span class="grow"></span>` +
      `<button type="button" class="ghost" id="mp-add-cancel">Cancel</button><button type="submit" class="primary">Save</button></div>` +
    `</form>` +
    `<div class="tabs mp-tabs" role="tablist" aria-label="Memory views">` +
      tabs.map(([k, lbl, num]) => `<button type="button" role="tab" id="mtab-${k}" data-mtab="${k}" aria-controls="mp-main" ` +
        `aria-selected="${_memTab === k}" tabindex="${_memTab === k ? 0 : -1}" class="${_memTab === k ? "on" : ""}">${lbl}` +
        `${num != null ? ` <span class="tab-n">${_fmtCount(num)}</span>` : ""}</button>`).join("") +
    `</div>` +
    `<div class="mp-layout">` +
      `<div class="mp-main" id="mp-main" role="tabpanel" aria-labelledby="mtab-${_memTab}"></div>` +
      `<aside class="mp-side" id="mp-side" aria-label="At a glance">${memSideHtml()}</aside>` +
    `</div>`;
  paintMemTab();
  wireMemoryPage();
}

function memFactList(items) {
  return `<ul class="mp-facts">${items.map((f) => {
    const k = escapeHtml(f.key);
    if (_memForgets.has(f.key)) {
      return `<li class="mp-fact is-forgetting" data-key="${k}"><p class="mf-text">Forgotten: “${escapeHtml(_short(f.text, 70))}”</p>` +
        `<div class="mf-acts"><button type="button" class="ghost sm" data-mf="undo">Undo</button></div></li>`;
    }
    const editing = _memEditing === f.key;
    return `<li class="mp-fact${f.pinned ? " is-pinned" : ""}" data-key="${k}">` +
      (editing
        ? `<div class="mf-edit"><textarea maxlength="280" rows="2" aria-label="Edit this memory">${escapeHtml(f.text)}</textarea>` +
          `<div class="mf-edit-acts"><button type="button" class="ghost sm" data-mf="cancel">Cancel</button>` +
          `<button type="button" class="primary sm" data-mf="save">Save</button></div></div>`
        : `<p class="mf-text">${escapeHtml(f.text)}</p>`) +
      `<p class="mf-meta">${escapeHtml(_memSource(f))}${_memWhere(f) ? " · " + escapeHtml(_memWhere(f)) : ""}${f.created ? " · " + timeAgo(f.created) : ""}</p>` +
      (editing ? "" : `<div class="mf-acts">` +
        `<button type="button" class="mf-btn mf-pin" data-mf="pin" aria-pressed="${!!f.pinned}" ` +
          `aria-label="${f.pinned ? "Unpin" : "Pin"}: ${escapeHtml(_short(f.text, 50))}" title="${f.pinned ? "Pinned — always in mind. Tap to unpin" : "Pin — keep it always in mind"}">${_icon("pin")}</button>` +
        `<button type="button" class="mf-btn" data-mf="more" aria-haspopup="menu" aria-expanded="false" aria-label="More for: ${escapeHtml(_short(f.text, 50))}">${_icon("dots")}</button>` +
      `</div>`) +
    `</li>`;
  }).join("")}</ul>`;
}

function sparkline(hist) {
  const pts = (hist || []).filter((h) => h && h.affinity != null);
  if (pts.length < 2) return "";
  const W = 320, H = 46, n = pts.length;
  // Scaled to its own range (at least 20 points tall) so real movement shows.
  const vals = pts.map((h) => +h.affinity);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi - lo < 20) { const mid = (hi + lo) / 2; lo = mid - 10; hi = mid + 10; }
  const y = (v) => Math.round(H - 4 - ((v - lo) / (hi - lo)) * (H - 8));
  const xy = pts.map((h, i) => `${Math.round(4 + i * (W - 8) / (n - 1))},${y(+h.affinity)}`);
  const zero = lo < 0 && hi > 0 ? `<line class="mb-zero" x1="0" x2="${W}" y1="${y(0)}" y2="${y(0)}"/>` : "";
  return `<svg class="mb-spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" ` +
    `aria-label="The bond over its last ${n} changes: from ${vals[0]} to ${vals[n - 1]}">${zero}<polyline points="${xy.join(" ")}"/></svg>`;
}

function paintMemTab() {
  const main = $("#mp-main"), d = _mem; if (!main || !d) return;
  const name = d.character.name || "They";
  const q = _memQuery.trim().toLowerCase();
  if (q) {
    const words = q.split(/\s+/);
    const hits = d.facts.filter((f) => words.every((w) => f.text.toLowerCase().includes(w)));
    main.innerHTML = `<p class="mp-count" role="status">${hits.length ? `${hits.length} ${_plural(hits.length, "memory matches", "memories match")}` : ""}</p>` +
      (hits.length ? memFactList(hits) : "");
    if (!hits.length) main.appendChild(libEmpty(`Nothing matches “${_memQuery.trim()}”`, "Try another word — or add it as a memory.",
      [["Add it as a memory", () => toggleMemAdd(true, _memQuery.trim()), true], ["Clear search", () => { _memQuery = ""; const s2 = $("#mp-search"); if (s2) s2.value = ""; paintMemTab(); }]]));
    return;
  }
  if (_memTab === "pinned" || _memTab === "facts") {
    const list = _memTab === "pinned" ? d.facts.filter((f) => f.pinned) : d.facts;
    if (!list.length) {
      main.innerHTML = "";
      main.appendChild(_memTab === "pinned"
        ? libEmpty("Nothing pinned yet", `Pinned memories stay in ${name}'s mind in every reply. Pin the ones that matter from Facts.`, [["See all facts", () => setMemTab("facts"), true]])
        : libEmpty(`${name} hasn't learned anything yet`, "Memories appear as you play — names, promises, what you like. Or add one yourself.", [["Add a memory", () => toggleMemAdd(true), true]]));
      return;
    }
    main.innerHTML = MEM_SECTIONS.map(([k, lbl]) => {
      const items = list.filter((f) => (f.kind || "world") === k);
      if (!items.length) return "";
      return `<section class="mp-sec"><h2>${escapeHtml(lbl || `About ${name}`)} <span class="tab-n">${items.length}</span></h2>${memFactList(items)}</section>`;
    }).join("");
    return;
  }
  if (_memTab === "timeline") {
    if (!d.facts.length) { main.innerHTML = ""; main.appendChild(libEmpty("No timeline yet", `It fills in as ${name} learns things.`, [])); return; }
    const byDay = new Map();
    [...d.facts].sort((a, b) => (b.created || 0) - (a.created || 0)).forEach((f) => {
      const k = _dayLabel(f.created); if (!byDay.has(k)) byDay.set(k, []); byDay.get(k).push(f);
    });
    main.innerHTML = `<div class="mp-timeline">${[...byDay].map(([day, fs]) =>
      `<section class="mt-day"><h2>${_icon("clock")}${escapeHtml(day)}</h2>${memFactList(fs)}</section>`).join("")}</div>`;
    return;
  }
  if (_memTab === "relationship") {
    const rs = d.stories.filter((st) => st.relationship);
    if (!rs.length) { main.innerHTML = ""; main.appendChild(libEmpty("No bond yet", `How ${name} feels about you grows as you play a story together.`, [])); return; }
    main.innerHTML = rs.map((st) => {
      const r = st.relationship, aff = +r.affinity || 0;
      return `<section class="mp-bond-card"><h2><a href="#/story/${encodeURIComponent(st.id)}">${escapeHtml(st.title)}</a></h2>` +
        `<div class="mb-row"><b>${escapeHtml(_cap(r.status || r.band))}</b><span class="mb-band">${escapeHtml(r.band || "")}</span>${_weekDelta(r.week_delta)}</div>` +
        `<div class="mb-bar" role="img" aria-label="Bond ${aff} out of 100"><span style="width:${Math.round((aff + 100) / 2)}%"></span></div>` +
        sparkline(r.history) + `</section>`;
    }).join("");
    return;
  }
  if (_memTab === "goals") {
    const gs = d.stories.filter((st) => (st.objectives || []).length);
    if (!gs.length) { main.innerHTML = ""; main.appendChild(libEmpty("No goals yet", "Goals are the quests and aims you set in a story's book panel — they resolve on their own as you play.", [])); return; }
    const MARK = { done: "✓", failed: "✕" }, SAY = { done: "done", failed: "failed" };
    main.innerHTML = gs.map((st) => `<section class="mp-goal-card"><h2><a href="#/story/${encodeURIComponent(st.id)}">${escapeHtml(st.title)}</a></h2><ul class="mp-goals">` +
      st.objectives.map((o) => `<li class="g-${escapeHtml(o.status || "active")}"><span class="g-ic" aria-hidden="true">${MARK[o.status] || "○"}</span>` +
        `<span>${escapeHtml(o.text || "")}</span><span class="sr-only"> — ${SAY[o.status] || "in progress"}</span></li>`).join("") + `</ul></section>`).join("");
  }
}

function memSideHtml() {
  const d = _mem; if (!d) return "";
  const rc = d.recall;
  const facts = (rc && rc.facts) || [], moments = (rc && rc.moments) || [];
  const any = facts.length || moments.length;
  const recalled = `<section class="mp-card"><h3>${_icon("spark")}${rc && !rc.last && any ? "Recalled recently" : "Recalled in the last reply"}</h3>` +
    (any
      ? (facts.length ? `<ul class="mc-chips">${facts.map((f) => `<li>${escapeHtml(_short(f.text, 64))}</li>`).join("")}</ul>` : "") +
        (moments.length ? `<ul class="mc-moments">${moments.map((t) => `<li>“${escapeHtml(_short(t, 96))}”</li>`).join("")}</ul>` : "") +
        `<p class="mc-foot">in <a href="#/story/${encodeURIComponent(rc.story_id)}">${escapeHtml(rc.title)}</a></p>`
      : `<p class="mc-none">${rc ? "Nothing from memory in the last reply." : "What they recall shows up here once you've played."}</p>`) +
    `</section>`;
  const bs = d.stories.find((st) => st.relationship);
  const r = bs && bs.relationship;
  const bond = r ? `<section class="mp-card"><h3>${_icon("heart")}Bond</h3><p class="mc-big">${escapeHtml(_cap(r.status || r.band))}</p>` +
    `<p class="mc-sub">${_weekDelta(r.week_delta) || escapeHtml(r.band || "")}</p>` +
    `<div class="mb-bar" role="img" aria-label="Bond ${+r.affinity || 0} out of 100"><span style="width:${Math.round(((+r.affinity || 0) + 100) / 2)}%"></span></div>` +
    `<p class="mc-foot">in <a href="#/story/${encodeURIComponent(bs.id)}">${escapeHtml(bs.title)}</a></p></section>` : "";
  const c = _memCounts();
  const size = `<section class="mp-card"><h3>${_icon("book")}Memory size</h3>` +
    `<p class="mc-big">${_fmtCount(c.total)} ${_plural(c.total, "memory", "memories")}</p>` +
    `<p class="mc-sub">${_fmtCount(c.pinned)} pinned · ${_fmtCount(c.auto)} learned automatically</p>` +
    `<p class="mc-foot">Nothing is deleted unless you choose.</p></section>`;
  return recalled + bond + size;
}
function paintMemSide() { const s2 = $("#mp-side"); if (s2) s2.innerHTML = memSideHtml(); paintMemTabCounts(); }
function paintMemTabCounts() {
  const c = _memCounts();
  const set = (k, n) => { const t = document.querySelector(`#mtab-${k} .tab-n`); if (t) t.textContent = _fmtCount(n); };
  set("pinned", c.pinned); set("facts", c.total);
}

function setMemTab(k, focus) {
  if (!MEM_TABS.includes(k)) return;
  _memTab = k;
  document.querySelectorAll(".mp-tabs [data-mtab]").forEach((t) => {
    const on = t.dataset.mtab === k;
    t.setAttribute("aria-selected", on ? "true" : "false"); t.tabIndex = on ? 0 : -1; t.classList.toggle("on", on);
    if (on && focus) t.focus();
  });
  const main = $("#mp-main"); if (main) main.setAttribute("aria-labelledby", "mtab-" + k);
  paintMemTab();
}
function toggleMemAdd(on, text) {
  _memAdding = !!on;
  const f = $("#mp-add"), b = $("#mp-add-btn");
  if (!f) return;
  f.classList.toggle("hidden", !on);
  if (b) b.setAttribute("aria-expanded", on ? "true" : "false");
  if (on) { const t = $("#mp-add-text"); if (text != null) t.value = text; t.focus(); }
  else if (b) b.focus();
}
async function saveMemAdd() {
  const cid = _mem && _mem.character.id; if (!cid) return;
  const t = $("#mp-add-text"), text = t.value.trim();
  if (!text) { t.focus(); return; }
  const where = $("#mp-add-where").value, pinned = $("#mp-add-pin").checked;
  try {
    await api.addCharFact(cid, { text, story_id: where || null, pinned });
    _memAdding = false;
    if (!pinned && _memTab === "pinned") _memTab = "facts";
    showToast(pinned ? "Remembered and pinned" : "Remembered"); announce("Memory added.");
    await renderMemoryPage(cid, true);
  } catch (e) { showToast("⚠️ " + e.message); }
}
function _memFact(key) { return ((_mem && _mem.facts) || []).find((f) => f.key === key); }
async function mpTogglePin(key) {
  const f = _memFact(key), cid = _mem && _mem.character.id; if (!f || !cid) return;
  try {
    await api.editCharFact(cid, key, { pinned: !f.pinned });
    f.pinned = !f.pinned;
    const msg = f.pinned ? "Pinned — always in mind" : "Unpinned";
    showToast(msg); announce(msg);
    paintMemTab(); paintMemSide();
    const btn = document.querySelector(`.mp-fact[data-key="${CSS.escape(key)}"] [data-mf="pin"]`);
    if (btn) btn.focus();
  } catch (e) { showToast("⚠️ " + e.message); }
}
async function saveMemEdit(key, text) {
  const cid = _mem && _mem.character.id; if (!cid) return;
  text = String(text || "").trim();
  if (!text) { showToast("A memory can't be empty — use Forget instead."); return; }
  try {
    await api.editCharFact(cid, key, { text });
    _memEditing = null;
    showToast("Memory updated"); announce("Memory updated.");
    await renderMemoryPage(cid, true);
  } catch (e) { showToast("⚠️ " + e.message); }
}
function forgetMemFact(key) {
  const cid = _mem && _mem.character.id; if (!cid || _memForgets.has(key)) return;
  _memForgets.set(key, { cid, timer: setTimeout(() => commitMemForget(key), 6000) });
  paintMemTab(); paintMemSide();
  announce("Forgotten. Undo is next to it for a few seconds.");
  const u = document.querySelector(`.mp-fact[data-key="${CSS.escape(key)}"] [data-mf="undo"]`); if (u) u.focus();
}
function undoMemForget(key) {
  const pend = _memForgets.get(key); if (!pend) return;
  clearTimeout(pend.timer); _memForgets.delete(key);
  paintMemTab(); paintMemSide(); announce("Kept.");
}
async function commitMemForget(key, keepalive) {
  const pend = _memForgets.get(key); if (!pend) return;
  clearTimeout(pend.timer); _memForgets.delete(key);
  try {
    if (keepalive) {
      fetch(`/api/characters/${encodeURIComponent(pend.cid)}/memory/forget`, { method: "POST", keepalive: true,
        headers: authH({ "Content-Type": "application/json" }), body: JSON.stringify({ key }) });
    } else {
      await api.forgetCharFact(pend.cid, key);
    }
  } catch (e) { showToast("⚠️ " + e.message); }
  if (_mem && _mem.character.id === pend.cid) {
    _mem.facts = _mem.facts.filter((f) => f.key !== key);
    if (state.route && state.route.page === "memory") { paintMemTab(); paintMemSide(); }
  }
}
function flushMemForgets(keepalive) { [..._memForgets.keys()].forEach((k) => commitMemForget(k, keepalive)); }

function wireMemoryPage() {
  const search = $("#mp-search");
  if (search) {
    search.oninput = () => { _memQuery = search.value; paintMemTab(); };
    search.onkeydown = (e) => { if (e.key === "Escape" && search.value) { e.stopPropagation(); search.value = ""; _memQuery = ""; paintMemTab(); } };
  }
  $("#mp-add-btn").onclick = () => toggleMemAdd(!_memAdding);
  $("#mp-add-cancel").onclick = () => toggleMemAdd(false);
  $("#mp-add").onsubmit = (e) => { e.preventDefault(); saveMemAdd(); };
  $("#mp-add-text").onkeydown = (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); saveMemAdd(); } };
  document.querySelectorAll(".mp-tabs [data-mtab]").forEach((t) => {
    t.onclick = () => setMemTab(t.dataset.mtab);
    t.onkeydown = (e) => {
      const i = MEM_TABS.indexOf(t.dataset.mtab);
      const go = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: MEM_TABS.length - 1 }[e.key];
      if (go == null) return;
      e.preventDefault();
      setMemTab(MEM_TABS[(go + MEM_TABS.length) % MEM_TABS.length], true);
    };
  });
  const main = $("#mp-main");
  main.onclick = (e) => {
    const btn = e.target.closest("[data-mf]"); if (!btn) return;
    const li = btn.closest(".mp-fact"); const key = li && li.dataset.key; if (!key) return;
    const act = btn.dataset.mf;
    if (act === "pin") mpTogglePin(key);
    else if (act === "undo") undoMemForget(key);
    else if (act === "cancel") { _memEditing = null; paintMemTab(); }
    else if (act === "save") saveMemEdit(key, li.querySelector("textarea").value);
    else if (act === "more") {
      e.stopPropagation();
      const f = _memFact(key); if (!f) return;
      openFloatMenu($("#card-menu"), btn, [
        { label: "Edit", icon: "edit", fn: () => { _memEditing = key; paintMemTab(); const ta = document.querySelector(`.mp-fact[data-key="${CSS.escape(key)}"] textarea`); if (ta) { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); } } },
        { label: f.pinned ? "Unpin" : "Pin — keep it always in mind", icon: "pin", fn: () => mpTogglePin(key) },
        { sep: true },
        { label: "Forget…", icon: "trash", cls: "danger-item", fn: () => forgetMemFact(key) },
      ]);
    }
  };
  main.onkeydown = (e) => {
    const ta = e.target.closest && e.target.closest(".mf-edit textarea"); if (!ta) return;
    const key = ta.closest(".mp-fact").dataset.key;
    if (e.key === "Escape") { e.stopPropagation(); _memEditing = null; paintMemTab(); }
    else if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); saveMemEdit(key, ta.value); }
  };
}

// Refreshes repaint whichever of these is on screen (the rest paint on arrival).
function renderLiveViews() {
  const pg = document.body.dataset.page;
  if (!pg || pg === "home") renderHub();
  else if (pg === "character" && state.route && state.route.page === "character") renderCharProfile(state.route.id);
}

// ---------- sidebar lists ----------
function listItem({ emoji, emojiHtml, title, sub, onClick, actions }) {
  const el = document.createElement("div");
  el.className = "list-item";
  const mark = emojiHtml != null ? emojiHtml : escapeHtml(emoji);
  el.innerHTML = `<span class="emoji">${mark}</span><div class="meta"><div class="title">${escapeHtml(title)}</div>${sub ? `<div class="sub">${escapeHtml(sub)}</div>` : ""}</div>`;
  if (onClick) {
    el.onclick = onClick;
    // Keyboard reachable: Tab to the card, Enter/Space opens it.
    el.tabIndex = 0; el.setAttribute("role", "button");
    el.onkeydown = (e) => {
      if (e.target === el && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); onClick(); }
    };
  }
  if ((actions || []).length) {
    const acts = document.createElement("span");
    acts.className = "acts";
    actions.forEach(({ label, title: t, cls, fn }) => {
      const b = document.createElement("button");
      b.className = "act " + (cls || ""); b.textContent = label; b.title = t;
      b.setAttribute("aria-label", t);
      b.onclick = (e) => { e.stopPropagation(); fn(); };
      acts.appendChild(b);
    });
    el.appendChild(acts);
  }
  return el;
}

// A filter bar of every tag in use across saved stories; click one to narrow
// the list, click it (or "All") again to clear. Hidden when nothing is tagged.
// Chips above the grid: All · ★ Favorites (signed in) · each tag.
function renderTagBar() {
  const bar = $("#story-tags");
  if (!bar) return;
  const tags = [...new Set((state.stories || []).flatMap((s) => s.tags || []))].sort((a, b) => a.localeCompare(b));
  const favs = !!(state.accounts && state.me) && (state.stories || []).some((s) => isFaved("story", s.id));
  if (state.storyTag && state.storyTag !== "__fav" && !tags.includes(state.storyTag)) state.storyTag = "";
  if (state.storyTag === "__fav" && !favs) state.storyTag = "";
  bar.innerHTML = "";
  bar.classList.toggle("hidden", !tags.length && !favs);
  if (!tags.length && !favs) return;
  const mk = (label, value) => {
    const on = (state.storyTag || "") === value;
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip-btn" + (on ? " on" : "");
    chip.setAttribute("aria-pressed", on ? "true" : "false");
    chip.innerHTML = label;
    chip.onclick = () => { state.storyTag = on && value ? "" : value; renderStories(); };
    return chip;
  };
  bar.appendChild(mk("All", ""));
  if (favs) bar.appendChild(mk(`${_icon("star")}Favorites`, "__fav"));
  for (const t of tags) bar.appendChild(mk(escapeHtml(t), t));
}

// The "world" picker: a light grouping where stories/characters carry an
// optional `world` label; picking one shows just that world in the sidebar.
// Hidden until at least one world exists. Also fills the editors' autocomplete.
function worldsInUse() {
  const set = new Set();
  for (const s of (state.stories || [])) if (s.world) set.add(s.world);
  for (const c of (state.characters || [])) if (c.world) set.add(c.world);
  for (const it of (state.items || [])) if (it.world) set.add(it.world);
  for (const g of (state.groups || [])) if (g.world) set.add(g.world);
  for (const p of (state.personas || [])) if (p.world) set.add(p.world);
  return [...set].sort((a, b) => a.localeCompare(b));
}
function renderWorldPicker() {
  const worlds = worldsInUse();
  if (state.activeWorld && !worlds.includes(state.activeWorld)) state.activeWorld = "";
  const dl = $("#world-options");
  if (dl) dl.innerHTML = worlds.map((w) => `<option value="${escapeHtml(w)}"></option>`).join("");
  // The world filter sits on every page it narrows (Stories, Characters, Worlds).
  document.querySelectorAll(".world-switch").forEach((wrap) => wrap.classList.toggle("hidden", worlds.length === 0));
  const opts = `<option value="">All worlds</option>` +
    worlds.map((w) => `<option value="${escapeHtml(w)}">${escapeHtml(w)}</option>`).join("");
  document.querySelectorAll(".world-select").forEach((sel) => { sel.innerHTML = opts; sel.value = state.activeWorld || ""; });
}

function _storySort() { try { return localStorage.getItem("rp-story-sort") || "recent"; } catch (e) { return "recent"; } }
const _matchQ = (q, ...fields) => fields.some((f) => String(f || "").toLowerCase().includes(q));
function filterStories(all) {
  const q = (state.storyQuery || "").trim().toLowerCase();
  const list = all.filter((s) => {
    if (q && !_matchQ(q, s.title, s.character_name, (s.tags || []).join(" "))) return false;
    if (state.storyTag === "__fav") { if (!isFaved("story", s.id)) return false; }
    else if (state.storyTag && !(s.tags || []).includes(state.storyTag)) return false;
    if (state.activeWorld && (s.world || "") !== state.activeWorld) return false;
    if (state.storyChar && s.character_id !== state.storyChar && !(s.member_ids || []).includes(state.storyChar)) return false;
    return true;
  });
  const cmp = {
    recent: (a, b) => (b.updated || 0) - (a.updated || 0),
    oldest: (a, b) => (a.updated || 0) - (b.updated || 0),
    title: (a, b) => String(a.title || "").localeCompare(String(b.title || "")),
    longest: (a, b) => (b.turns || 0) - (a.turns || 0),
  }[_storySort()] || ((a, b) => (b.updated || 0) - (a.updated || 0));
  return list.sort((a, b) => (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0) || cmp(a, b));   // pinned stay on top
}
function renderStoryCharFilter() {
  const sel = $("#story-char-filter");
  if (!sel) return;
  const ids = new Set((state.stories || []).flatMap((s) => [s.character_id, ...(s.member_ids || [])]).filter(Boolean));
  const chars = (state.characters || []).filter((c) => ids.has(c.id)).sort((a, b) => String(a.name).localeCompare(String(b.name)));
  if (state.storyChar && !chars.some((c) => c.id === state.storyChar)) state.storyChar = "";
  sel.innerHTML = `<option value="">All</option>` + chars.map((c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)}</option>`).join("");
  sel.value = state.storyChar || "";
}
function clearStoryFilters() {
  state.storyQuery = ""; state.storyTag = ""; state.storyChar = ""; state.activeWorld = "";
  const q = $("#story-search"); if (q) q.value = "";
  renderStories(); renderCharacters(); renderLorebooks(); renderLocations(); renderItems(); renderPersonas(); renderGroups();
}
// A small "nothing here" card: says why, offers one way forward.
function libEmpty(title, text, actions) {
  const d = document.createElement("div");
  d.className = "lib-empty";
  d.innerHTML = `<h3>${escapeHtml(title)}</h3><p>${escapeHtml(text)}</p>`;
  const row = document.createElement("div");
  row.className = "lib-empty-acts";
  for (const [label, fn, primary] of actions || []) {
    const b = document.createElement("button");
    b.type = "button"; b.className = primary ? "primary" : "ghost"; b.textContent = label; b.onclick = fn;
    row.appendChild(b);
  }
  d.appendChild(row);
  return d;
}
function setTabCount(id, n) { const el = $("#n-" + id); if (el) el.textContent = n ? String(n) : ""; }
// The quick-starts sit above the grid while you have only a few stories.
function placeStarters(top) {
  const sec = $("#stories-starters"), list = $("#story-list");
  if (!sec || !list) return;
  if (top && sec.nextElementSibling !== list) list.before(sec);
  else if (!top && list.nextElementSibling !== sec) list.after(sec);
}
function renderStories() {
  renderTagBar();
  renderWorldPicker();
  renderStoryCharFilter();
  const all = state.stories || [];
  const list = filterStories(all);
  const cnt = $("#stories-count");
  if (cnt) cnt.textContent = !all.length ? "" : list.length === all.length
    ? `${all.length} ${all.length === 1 ? "story" : "stories"}` : `${list.length} of ${all.length}`;
  const sortSel = $("#story-sort"); if (sortSel) sortSel.value = _storySort();
  placeStarters(all.length < 4);
  const box = $("#story-list");
  box.innerHTML = "";
  if (!all.length) {
    box.appendChild(libEmpty("No stories yet", (state.starters || []).length
      ? "Start one with any of your characters — or jump into a quick-start above."
      : "Start one with any of your characters.", [["Start a story", () => openNewStory(), true]]));
    return;
  }
  if (!list.length) {
    box.appendChild(libEmpty("No stories match", "Nothing matches these filters — clear them to see every story.",
      [["Clear filters", () => clearStoryFilters(), true]]));
    return;
  }
  for (const s of list) box.appendChild(withCardMenu(coverCard(s, false), () => storyMenuEntries(s), `More for “${s.title || "Untitled"}”`));
}

function storyMenuEntries(s) {
  const signedIn = !!(state.accounts && state.me);
  return [
    { label: "Continue", icon: "play", fn: () => navigate("#/story/" + encodeURIComponent(s.id)) },
    { label: s.pinned ? "Unpin" : "Pin to top", icon: "pin", fn: async () => {
      try { await api.storyMeta(s.id, { pinned: !s.pinned }); await refreshStories(); } catch (e) { showToast("⚠️ " + e.message); } } },
    signedIn ? { label: isFaved("story", s.id) ? "Remove from favorites" : "Add to favorites", icon: "star",
      fn: async () => { await toggleFavorite("story", s.id); renderStories(); } } : null,
    { label: "Rename…", icon: "edit", fn: () => renameStory(s) },
    { label: "Edit tags…", icon: "tag", fn: () => editStoryTags(s) },
    { label: s.off_record ? "Back on the record" : "Off the record", icon: "eye", fn: () => setOffRecord(!s.off_record, s.id) },
    (state.uprefs && state.uprefs.checkins && s.character_id && !(s.member_ids || []).length && !s.off_record)
      ? { label: s.checkins_off ? "Allow check-ins" : "Pause check-ins", icon: "bell", fn: () => setStoryCheckins(s.id, !!s.checkins_off) } : null,
    state.imagesEnabled ? { label: s.background_image ? "Paint a new cover" : "Paint a cover", icon: "wand", fn: () => paintCover(s) } : null,
    { sep: true },
    { label: "Export (.json)", icon: "download", fn: () => window.open(`/api/stories/${s.id}/export${tokenQ()}`, "_blank") },
    { label: "Download transcript (.md)", icon: "download", fn: () => window.open(`/api/stories/${s.id}/transcript${tokenQ()}`, "_blank") },
    { sep: true },
    { label: "Delete…", icon: "trash", cls: "danger-item", fn: () => deleteStoryById(s) },
  ];
}
async function setOffRecord(on, sid) {
  sid = sid || (state.story && state.story.id); if (!sid) return;
  try {
    const st = await api.storyMeta(sid, { off_record: !!on });
    if (state.story && state.story.id === sid) {
      state.story = st; updateHeader(); renderMessages();
      const cb = $("#s-off-record"); if (cb) cb.checked = !!on;
    }
    showToast(on ? "Off the record — nothing here goes into long-term memory or chapters" : "Back on the record");
    announce(on ? "This story is off the record." : "This story is back on the record.");
    await refreshStories();
  } catch (e) { showToast("⚠️ " + e.message); }
}

async function renameStory(s) {
  const t = prompt("Rename this story:", s.title || "");
  if (t == null || !t.trim() || t.trim() === s.title) return;
  try {
    await api.storyMeta(s.id, { title: t.trim() });
    if (state.story && state.story.id === s.id) { state.story.title = t.trim(); updateHeader(); }
    await refreshStories();
  } catch (e) { showToast("⚠️ " + e.message); }
}
async function editStoryTags(s) {
  const t = prompt("Tags for this story (comma-separated):", (s.tags || []).join(", "));
  if (t == null) return;
  const tags = [...new Set(t.split(",").map((x) => x.trim()).filter(Boolean))].slice(0, 20);
  try { await api.storyMeta(s.id, { tags }); await refreshStories(); } catch (e) { showToast("⚠️ " + e.message); }
}
async function deleteStoryById(s) {
  if (!s || !confirm(`Delete “${s.title || "this story"}”? This can't be undone.`)) return;
  try {
    const r = await api.deleteStory(s.id);
    if (!r.ok) throw new Error("server " + r.status);
  } catch (e) { showToast("⚠️ Couldn't delete — " + e.message); return; }
  if (state.story && state.story.id === s.id) { state.story = null; renderMessages(); updateHeader(); }
  await refreshStories();
  showToast("🗑 Story deleted");
}

// ---------- New story: pick who it's with ----------
function openNewStory() {
  const m = $("#newstory-modal");
  if (!m) return;
  const q = $("#ns-search"); if (q) q.value = "";
  renderNewStoryGrid("");
  m.classList.remove("hidden");
  setTimeout(() => { const i = $("#ns-search"); if (i) i.focus(); }, 0);
}
function closeNewStory() { const m = $("#newstory-modal"); if (m) m.classList.add("hidden"); }
function renderNewStoryGrid(query) {
  const g = $("#ns-grid");
  if (!g) return;
  g.innerHTML = "";
  if (!(state.characters || []).length) {
    g.appendChild(libEmpty("No characters yet", "Create one to start a story with — or try a quick-start.",
      [["Create a character", () => { closeNewStory(); openCreator(); }, true]]));
    return;
  }
  const q = (query || "").trim().toLowerCase();
  const list = charactersByRecent().filter((c) => !q || _matchQ(q, c.name, c.description, c.role, c.tagline));
  if (!list.length) { g.innerHTML = `<p class="hint">No one matches “${escapeHtml(query)}”.</p>`; return; }
  for (const c of list) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "ns-pick";
    b.innerHTML = `<span class="ns-av">${portraitHtml(c)}</span>` +
      `<span class="ns-name">${escapeHtml(c.name)}</span><span class="ns-tag">${escapeHtml(characterTagline(c))}</span>`;
    b.onclick = () => { closeNewStory(); startStoryWith(c); };
    g.appendChild(b);
  }
}

function castQuery() { return (state.castQuery || "").trim().toLowerCase(); }
function clearCastFilters() {
  state.castQuery = ""; state.activeWorld = "";
  const q = $("#cast-search"); if (q) q.value = "";
  renderCharacters(); renderPersonas(); renderGroups(); renderStories(); renderLorebooks(); renderLocations(); renderItems();
}
function renderCharacters() {
  renderWorldPicker();
  const all = state.characters || [];
  setTabCount("characters", all.length);
  const box = $("#character-list");
  box.innerHTML = "";
  if (!all.length) {
    box.appendChild(libEmpty("No characters yet", "Create your first companion — or import a Tavern card you already have.",
      [["Create a character", () => openCreator(), true], ["Import from other apps", () => openImport()]]));
    return;
  }
  const q = castQuery();
  let list = charactersByRecent();
  // A world-scoped character shows in its world; a blank-world (global) one everywhere.
  if (state.activeWorld) list = list.filter((c) => !c.world || c.world === state.activeWorld);
  if (q) list = list.filter((c) => _matchQ(q, c.name, c.description, c.role, c.traits, c.tagline));
  list.sort((a, b) => (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0));   // stable: pinned first, then most recent
  if (!list.length) {
    box.appendChild(libEmpty("No one matches", "Nothing in your cast matches these filters.", [["Clear filters", () => clearCastFilters(), true]]));
    return;
  }
  const missing = state.imagesEnabled ? all.filter((c) => !c.avatar_image && !artFresh(c)).length : 0;
  if (missing) {
    const ban = document.createElement("div");
    ban.className = "art-banner";
    ban.innerHTML = `${_icon("wand")}<span>${missing} ${_plural(missing, "character doesn't", "characters don't")} have a painted portrait yet.</span>`;
    const go = document.createElement("button"); go.type = "button"; go.className = "ghost sm"; go.textContent = missing === 1 ? "Paint it" : "Paint them";
    go.onclick = () => { go.disabled = true; paintMissing(); };
    ban.appendChild(go);
    box.appendChild(ban);
  }
  for (const c of list) box.appendChild(withCardMenu(castCard(c), () => characterMenuEntries(c), `More for ${c.name}`));
}

function characterMenuEntries(c, onProfile) {
  return [
    { label: "Start new chat", icon: "play", fn: () => startStoryWith(c) },
    onProfile ? null : { label: "Open profile", icon: "user", fn: () => navigate("#/character/" + encodeURIComponent(c.id)) },
    { label: "Open memory", icon: "book", fn: () => navigate("#/memory/" + encodeURIComponent(c.id)) },
    { label: "Edit", icon: "edit", fn: () => openCharModal(c) },
    { label: "Duplicate", icon: "copy", fn: () => duplicateCharacter(c) },
    state.imagesEnabled ? { label: c.avatar_image ? "Paint a new portrait" : "Paint a portrait", icon: "wand", fn: () => paintPortrait(c) } : null,
    { sep: true },
    { label: "Export card (.json)", icon: "download", fn: () => window.open(`/api/characters/${c.id}/export${tokenQ()}`, "_blank") },
    { label: "Share to Community…", icon: "globe", fn: () => { state.editingCharId = c.id; openPublishModal(); } },
    { label: c.pinned ? "Unpin" : "Pin to top", icon: "pin", fn: () => togglePinCharacter(c) },
    { sep: true },
    { label: "Delete…", icon: "trash", cls: "danger-item", fn: () => deleteCharacterById(c) },
  ];
}
async function togglePinCharacter(c) {
  // A character saved before the adults-only rule may need an age first — say so.
  try { await api.saveCharacter({ ...c, pinned: !c.pinned }); }
  catch (e) { showToast("⚠️ " + (e.message || "Couldn't pin")); }
  await refreshCharacters();
}
async function duplicateCharacter(c) {
  try {
    const d = await api.duplicateCharacter(c.id);
    await refreshCharacters();
    showToast(`📄 Duplicated — now editing “${d.name}”`);
    openCharModal(d);
  } catch (e) { showToast("⚠️ Couldn't duplicate — " + e.message); }
}
async function deleteCharacterById(c) {
  if (!confirm(`Delete ${c.name}? Your stories with them stay, but their card and portrait go.`)) return;
  try {
    const r = await api.deleteCharacter(c.id);
    if (!r.ok) throw new Error("server " + r.status);
  } catch (e) { showToast("⚠️ Couldn't delete — " + e.message); return; }
  await refreshCharacters();
  if (state.route && state.route.page === "character" && state.route.id === c.id) navigate("#/characters", { replace: true });
  showToast(`🗑 ${c.name} deleted`);
}

// A simple library card (personas, groups, places): avatar, name, a line or two, chips.
function libCard({ av, title, text, chips, label, onOpen }) {
  const card = document.createElement("article");
  card.className = "lib-card";
  card.setAttribute("aria-label", label || title);
  card.innerHTML = `<div class="lc-av" aria-hidden="true">${av}</div><div class="lc-body" translate="no"><h3>${escapeHtml(title)}</h3>` +
    (text ? `<p>${escapeHtml(text)}</p>` : "") +
    ((chips || []).filter(Boolean).length ? `<div class="lc-chips">${chips.filter(Boolean).map((c) => `<span class="chip">${escapeHtml(String(c))}</span>`).join("")}</div>` : "") +
    `</div>`;
  _cardAction(card, onOpen);
  return card;
}
const _initial = (name) => escapeHtml(((name || "?").trim()[0] || "?").toUpperCase());

function renderPersonas() {
  const box = $("#persona-list");
  box.innerHTML = "";
  const all = state.personas || [];
  setTabCount("personas", all.length);
  if (!all.length) {
    box.appendChild(libEmpty("No personas yet", "A persona tells the AI who you are in a story — your name, look and role.",
      [["New persona", () => openPersonaModal(null), true]]));
    return;
  }
  const q = castQuery();
  let list = all;
  if (state.activeWorld) list = list.filter((p) => !p.world || p.world === state.activeWorld);
  if (q) list = list.filter((p) => _matchQ(q, p.name, p.description));
  if (!list.length) { box.appendChild(libEmpty("No personas match", "Nothing matches these filters.", [["Clear filters", () => clearCastFilters(), true]])); return; }
  for (const pr of list) {
    const av = (pr.avatar_image || pr.avatar) ? avatarHtml(pr) : _initial(pr.name);
    const card = libCard({ av, title: pr.name, text: pr.description || "", chips: [pr.world], label: `${pr.name} — edit persona`,
                           onOpen: () => openPersonaModal(pr) });
    box.appendChild(withCardMenu(card, () => [
      { label: "Edit", icon: "edit", fn: () => openPersonaModal(pr) },
      { sep: true },
      { label: "Delete…", icon: "trash", cls: "danger-item", fn: async () => {
        if (!confirm(`Delete the persona “${pr.name}”?`)) return;
        try { const r = await api.deletePersona(pr.id); if (!r.ok) throw new Error("server " + r.status); await refreshPersonas(); showToast("🗑 Persona deleted"); }
        catch (e) { showToast("⚠️ " + e.message); } } },
    ], `More for ${pr.name}`));
  }
}

function worldQuery() { return (state.worldQuery || "").trim().toLowerCase(); }
function clearWorldFilters() {
  state.worldQuery = ""; state.activeWorld = "";
  const q = $("#world-search"); if (q) q.value = "";
  renderLorebooks(); renderLocations(); renderItems(); renderRuleCards(); renderStories(); renderCharacters(); renderPersonas(); renderGroups();
}
// A world as a cover card: its illustrated scene, entries, who and what's in it.
function worldCard(b) {
  const c = document.createElement("article");
  c.className = "cover-card world-cover";
  c.setAttribute("aria-label", `${b.name} — open world`);
  const art = document.createElement("div");
  art.className = "cover-art";
  const words = (b.description || "") + " " + (b.entries || []).map((e) => (e.keys || []).join(" ") + " " + (e.comment || "")).join(" ");
  art.style.backgroundImage = sceneArtUrl("world:" + (b.id || b.name), b.name || "", words.slice(0, 600));
  const inWorld = (x) => (x.world || "") === b.name || x.lorebook_id === b.id;
  const nS = (state.stories || []).filter(inWorld).length;
  const nC = (state.characters || []).filter(inWorld).length;
  const nE = (b.entries || []).length;
  const body = document.createElement("div");
  body.className = "cover-body";
  body.innerHTML = `<h3 class="cover-title" translate="no">${escapeHtml(b.name || "Untitled world")}</h3>` +
    `<div class="cover-meta"><span>${_icon("book")}${nE} ${_plural(nE, "entry", "entries")}</span>` +
    `<span>${_icon("users")}${nC} ${_plural(nC, "character", "characters")} · ${nS} ${_plural(nS, "story", "stories")}</span></div>`;
  c.append(art, body);              // the whole card opens the world; ⋯ has the rest
  _cardAction(c, () => openLoreModal(b));
  return c;
}
function renderLorebooks() {
  const box = $("#lore-list");
  box.innerHTML = "";
  const all = state.lorebooks || [];
  setTabCount("worlds", all.length);
  if (!all.length) {
    box.appendChild(libEmpty("No worlds yet", "A world holds the setting, rules and people your characters share.",
      [["New world", () => openLoreModal(null), true]]));
    return;
  }
  const q = worldQuery();
  let list = [...all].sort((a, b) => String(a.name || "").localeCompare(String(b.name || "")));
  if (q) list = list.filter((b) => _matchQ(q, b.name, b.description, (b.entries || []).map((e) => (e.keys || []).join(" ")).join(" ")));
  if (!list.length) { box.appendChild(libEmpty("No worlds match", "Nothing matches your search.", [["Clear search", () => clearWorldFilters(), true]])); return; }
  for (const b of list) box.appendChild(withCardMenu(worldCard(b), () => [
    { label: "Open", icon: "edit", fn: () => openLoreModal(b) },
    { label: "Share to Community…", icon: "globe", fn: () => openPublishModal("world", b) },
    { sep: true },
    { label: "Delete…", icon: "trash", cls: "danger-item", fn: async () => {
      if (!confirm(`Delete the world “${b.name}” and its entries? Stories and characters in it stay.`)) return;
      try { const r = await api.deleteLorebook(b.id); if (!r.ok) throw new Error("server " + r.status); await refreshLorebooks(); showToast("🗑 World deleted"); }
      catch (e) { showToast("⚠️ " + e.message); } } },
  ], `More for ${b.name}`));
}

function itemEmoji(t) {
  t = (t || "").toLowerCase();
  if (/sword|dagger|bow|spear|axe|staff|wand|gun|shield|armor|helmet/.test(t)) return "🗡";
  if (/outfit|jacket|dress|skirt|lingerie|corset|stocking|swimsuit|bikini|uniform|costume|suit|robe|cloak|shoe|heel|boot|glove|hat|mask|glasses|scarf|belt|purse|accessory/.test(t)) return "👗";
  if (/ring|necklace|choker|pendant|locket|bracelet|anklet|earring|brooch|watch|cufflink|crown|tiara|gift|keepsake|token/.test(t)) return "💍";
  if (/dog|cat|horse|bird|familiar|dragon|mount|pet|monster|beast|demon|spirit|ghost/.test(t)) return "🐾";
  if (/potion|crystal|orb|mirror|rune|amulet|talisman|relic|spellbook|spell|scroll|artifact|cursed|lantern/.test(t)) return "✨";
  if (/car|motorcycle|bicycle|truck|van|bus|carriage|chariot|ship|spaceship|plane|helicopter|balloon|airship|train|boat|yacht|limousine/.test(t)) return "🚗";
  if (/collar|leash|whip|paddle|toy|restraint|handcuff|rope|blindfold|gag|furniture|prop/.test(t)) return "🔗";
  if (/map|diary|book|document|letter|note|newspaper|ticket|wallet|passport|invitation|contract|will|photo|portrait|key/.test(t)) return "📜";
  return "📦";
}

function _itemFoldersCollapsed() { try { return JSON.parse(localStorage.getItem("rp-item-folders") || "{}"); } catch (e) { return {}; } }
function _saveItemFoldersCollapsed(m) { try { localStorage.setItem("rp-item-folders", JSON.stringify(m)); } catch (e) {} }
function _itemWorldsCollapsed() { try { return JSON.parse(localStorage.getItem("rp-item-worlds") || "{}"); } catch (e) { return {}; } }
function _saveItemWorldsCollapsed(m) { try { localStorage.setItem("rp-item-worlds", JSON.stringify(m)); } catch (e) {} }

// Apply a change (from a drop) to one item, persist, and re-render.
async function _moveItem(itemId, patch) {
  const it = (state.items || []).find((x) => x.id === itemId);
  if (!it) return;
  try { await api.saveItem({ ...it, ...patch }); await refreshItems(); }
  catch (e) { showToast("⚠️ Couldn't move item — " + (e.message || "try again")); }
}

// A draggable item row.
function _itemRowEl(it) {
  const el = listItem({ emoji: itemEmoji(it.type), title: it.name,
    sub: [it.type, it.world].filter(Boolean).join(" · "), onClick: () => openItemModal(it) });
  el.draggable = true;
  el.dataset.itemId = it.id;
  el.addEventListener("dragstart", (e) => {
    e.dataTransfer.setData("text/plain", it.id);
    e.dataTransfer.effectAllowed = "move";
    el.classList.add("dragging");
    document.body.classList.add("dragging-item");   // reveals the "new folder" drop zones
  });
  el.addEventListener("dragend", () => {
    el.classList.remove("dragging");
    document.body.classList.remove("dragging-item");
  });
  return el;
}

// Turn an element into a drop target that calls onDrop(itemId).
function _makeItemDrop(el, onDrop) {
  el.addEventListener("dragover", (e) => { e.preventDefault(); el.classList.add("drag-over"); });
  el.addEventListener("dragleave", () => el.classList.remove("drag-over"));
  el.addEventListener("drop", (e) => {
    e.preventDefault(); el.classList.remove("drag-over");
    const id = e.dataTransfer.getData("text/plain");
    if (id) onDrop(id);
  });
}

// Render a set of items (all in world `worldForNew`) into `container`, grouped by
// folder: loose items first, then each folder as a collapsible, drop-target group.
function _renderItemsByFolder(container, items, worldForNew) {
  const folders = new Map();
  const loose = [];
  for (const it of items) {
    const f = (it.folder || "").trim();
    if (!f) { loose.push(it); continue; }
    if (!folders.has(f)) folders.set(f, []);
    folders.get(f).push(it);
  }
  for (const it of loose) container.appendChild(_itemRowEl(it));

  const collapsed = _itemFoldersCollapsed();
  for (const [name, fitems] of [...folders.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
    const isCol = !!collapsed[name];
    const head = document.createElement("div");
    head.className = "item-folder" + (isCol ? " collapsed" : "");
    head.innerHTML = `<span class="if-caret">▾</span><span class="if-name">📁 ${escapeHtml(name)}</span><span class="if-count">${fitems.length}</span>`;
    const wrap = document.createElement("div");
    wrap.className = "item-folder-items list" + (isCol ? " sec-hidden" : "");
    for (const it of fitems) wrap.appendChild(_itemRowEl(it));
    head.addEventListener("click", () => {
      const m = _itemFoldersCollapsed(); m[name] = !m[name]; _saveItemFoldersCollapsed(m);
      head.classList.toggle("collapsed", !!m[name]);
      wrap.classList.toggle("sec-hidden", !!m[name]);
    });
    _makeItemDrop(head, (id) => _moveItem(id, { world: worldForNew, folder: name }));
    container.appendChild(head); container.appendChild(wrap);
  }

  // Drop zone to file a dragged item into a brand-new folder (shown only while dragging).
  const newF = document.createElement("div");
  newF.className = "item-folder-new";
  newF.textContent = "＋ drop here → new folder";
  _makeItemDrop(newF, (id) => {
    const name = prompt("New folder name:");
    if (name && name.trim()) _moveItem(id, { world: worldForNew, folder: name.trim() });
  });
  container.appendChild(newF);
}

function renderItems() {
  const box = $("#item-list"); if (!box) return;
  box.innerHTML = "";
  setTabCount("items", (state.items || []).length);
  if (!state.items.length) {
    box.appendChild(libEmpty("No items yet", "Define an object, outfit or companion once; the AI keeps it consistent whenever it comes up.",
      [["New item", () => openItemModal(null), true]]));
    return;
  }
  let list = state.items;
  // A world-scoped item shows in its world; a blank-world (global) item shows everywhere.
  if (state.activeWorld) list = list.filter((it) => !it.world || it.world === state.activeWorld);
  const q = worldQuery();
  if (q) list = list.filter((it) => _matchQ(q, it.name, it.type, it.folder, it.description));
  if (!list.length) { box.appendChild(libEmpty("No items match", "Nothing matches these filters.", [["Clear filters", () => clearWorldFilters(), true]])); return; }

  // Viewing one world: just folder-group (no redundant world header).
  if (state.activeWorld) { _renderItemsByFolder(box, list, state.activeWorld); return; }

  // "All worlds": group by world (collapsible), folders within each. Drag an item
  // onto a world header to move it into that world.
  const byWorld = new Map();
  for (const it of list) {
    const w = (it.world || "").trim();
    if (!byWorld.has(w)) byWorld.set(w, []);
    byWorld.get(w).push(it);
  }
  const collapsed = _itemWorldsCollapsed();
  const entries = [...byWorld.entries()].sort((a, b) =>
    a[0] === "" ? 1 : b[0] === "" ? -1 : a[0].localeCompare(b[0]));   // "Everywhere" last
  for (const [w, items] of entries) {
    const isCol = !!collapsed[w];
    const head = document.createElement("div");
    head.className = "item-world" + (isCol ? " collapsed" : "");
    head.innerHTML = `<span class="if-caret">▾</span><span class="iw-name">${w ? "🌍 " + escapeHtml(w) : "🌍 Everywhere"}</span><span class="if-count">${items.length}</span>`;
    const wrap = document.createElement("div");
    wrap.className = "item-world-items" + (isCol ? " sec-hidden" : "");
    _renderItemsByFolder(wrap, items, w);
    head.addEventListener("click", () => {
      const m = _itemWorldsCollapsed(); m[w] = !m[w]; _saveItemWorldsCollapsed(m);
      head.classList.toggle("collapsed", !!m[w]);
      wrap.classList.toggle("sec-hidden", !!m[w]);
    });
    _makeItemDrop(head, (id) => _moveItem(id, { world: w, folder: "" }));
    box.appendChild(head); box.appendChild(wrap);
  }
}

function renderGroups() {
  const box = $("#group-list"); if (!box) return;
  box.innerHTML = "";
  const all = state.groups || [];
  setTabCount("groups", all.length);
  if (!all.length) {
    box.appendChild(libEmpty("No groups yet", "Factions, families, guilds — the AI uses a member's group for their allegiances.",
      [["New group", () => openSGroupModal(null), true]]));
    return;
  }
  const q = castQuery();
  let list = all;
  if (state.activeWorld) list = list.filter((g) => !g.world || g.world === state.activeWorld);
  if (q) list = list.filter((g) => _matchQ(q, g.name, g.type, g.description));
  if (!list.length) { box.appendChild(libEmpty("No groups match", "Nothing matches these filters.", [["Clear filters", () => clearCastFilters(), true]])); return; }
  for (const g of list) {
    const members = (g.members || []).map((id) => (state.characters || []).find((c) => c.id === id)).filter(Boolean);
    const n = (g.members || []).length;
    const av = members.length ? `<span class="lc-stack">${members.slice(0, 3).map((c) => `<span>${portraitHtml(c)}</span>`).join("")}</span>` : "👥";
    const card = libCard({ av, title: g.name, text: members.length ? members.map((c) => c.name).join(", ") : (g.description || ""),
      chips: [g.type, `${n} member${n === 1 ? "" : "s"}`, g.world], label: `${g.name} — edit group`, onOpen: () => openSGroupModal(g) });
    box.appendChild(withCardMenu(card, () => [
      { label: "Edit", icon: "edit", fn: () => openSGroupModal(g) },
      { sep: true },
      { label: "Delete…", icon: "trash", cls: "danger-item", fn: async () => {
        if (!confirm(`Delete the group “${g.name}”? Its members stay.`)) return;
        try { const r = await api.deleteGroup(g.id); if (!r.ok) throw new Error("server " + r.status); await refreshGroups(); showToast("🗑 Group deleted"); }
        catch (e) { showToast("⚠️ " + e.message); } } },
    ], `More for ${g.name}`));
  }
}

// ---------- locations (places a story happens in) ----------
function _locWorldsCollapsed() { try { return JSON.parse(localStorage.getItem("rp-loc-worlds") || "{}"); } catch (e) { return {}; } }
function _saveLocWorldsCollapsed(m) { try { localStorage.setItem("rp-loc-worlds", JSON.stringify(m)); } catch (e) {} }

function placeCard(l) {
  const card = libCard({ av: "📍", title: l.name, text: l.description || l.atmosphere || "", chips: [l.type, l.world],
                         label: `${l.name} — edit place`, onOpen: () => openLocationModal(l) });
  return withCardMenu(card, () => [
    { label: "Edit", icon: "edit", fn: () => openLocationModal(l) },
    { sep: true },
    { label: "Delete…", icon: "trash", cls: "danger-item", fn: async () => {
      if (!confirm(`Delete the place “${l.name}”?`)) return;
      try { const r = await api.deleteLocation(l.id); if (!r.ok) throw new Error("server " + r.status); await refreshLocations(); showToast("🗑 Place deleted"); }
      catch (e) { showToast("⚠️ " + e.message); } } },
  ], `More for ${l.name}`);
}
function renderLocations() {
  const box = $("#location-list"); if (!box) return;
  box.innerHTML = "";
  const all = state.locations || [];
  setTabCount("places", all.length);
  if (!all.length) {
    box.appendChild(libEmpty("No places yet", "Define a location once — a town, a tavern, a forest — and the AI keeps it consistent whenever a scene is set there.",
      [["New place", () => openLocationModal(null), true]]));
    return;
  }
  let list = all;
  if (state.activeWorld) list = list.filter((l) => !l.world || l.world === state.activeWorld);
  const q = worldQuery();
  if (q) list = list.filter((l) => _matchQ(q, l.name, l.type, l.description));
  if (!list.length) { box.appendChild(libEmpty("No places match", "Nothing matches these filters.", [["Clear filters", () => clearWorldFilters(), true]])); return; }
  const grid = (items) => { const g = document.createElement("div"); g.className = "card-grid lib-grid"; items.forEach((l) => g.appendChild(placeCard(l))); return g; };
  if (state.activeWorld) { box.appendChild(grid(list)); return; }
  // "All worlds": a section per world (collapsible), "Everywhere" last.
  const byWorld = new Map();
  for (const l of list) { const w = (l.world || "").trim(); if (!byWorld.has(w)) byWorld.set(w, []); byWorld.get(w).push(l); }
  const collapsed = _locWorldsCollapsed();
  const entries = [...byWorld.entries()].sort((a, b) => a[0] === "" ? 1 : b[0] === "" ? -1 : a[0].localeCompare(b[0]));
  for (const [w, items] of entries) {
    const isCol = !!collapsed[w];
    const head = document.createElement("button");
    head.type = "button";
    head.className = "lib-sec-head" + (isCol ? " collapsed" : "");
    head.setAttribute("aria-expanded", isCol ? "false" : "true");
    head.innerHTML = `<span class="if-caret" aria-hidden="true">▾</span><span>${escapeHtml(w || "Everywhere")}</span><span class="tab-n">${items.length}</span>`;
    const g = grid(items);
    g.classList.toggle("hidden", isCol);
    head.onclick = () => {
      const m = _locWorldsCollapsed(); m[w] = !m[w]; _saveLocWorldsCollapsed(m);
      head.classList.toggle("collapsed", !!m[w]); head.setAttribute("aria-expanded", m[w] ? "false" : "true");
      g.classList.toggle("hidden", !!m[w]);
    };
    box.append(head, g);
  }
}

const LOCATION_FIELD_MAP = {
  "loc-name": "name", "loc-type": "type", "loc-aliases": "aliases", "loc-world": "world",
  "loc-description": "description", "loc-atmosphere": "atmosphere", "loc-notable_features": "notable_features",
  "loc-history": "history", "loc-significant_events": "significant_events",
  "loc-politics": "politics", "loc-social_hierarchy": "social_hierarchy", "loc-economy": "economy",
  "loc-culture": "culture", "loc-traditions": "traditions", "loc-activities": "activities",
  "loc-technology": "technology", "loc-flora_fauna": "flora_fauna",
};
function openLocationModal(loc) {
  state.editingLocationId = loc ? loc.id : null;
  $("#location-modal-title").textContent = loc ? `Edit ${loc.name}` : "New Place";
  const g = (k) => (loc && loc[k] != null ? loc[k] : "");
  for (const [id, key] of Object.entries(LOCATION_FIELD_MAP)) { const el = $("#" + id); if (el) el.value = g(key); }
  if (!loc && state.activeWorld) $("#loc-world").value = state.activeWorld;   // new place inherits the active world
  $("#location-delete").classList.toggle("hidden", !loc);
  document.querySelectorAll("#location-modal details.loc-section").forEach((d) => { d.open = false; });
  $("#location-modal").classList.remove("hidden");
  $("#loc-name").focus();
}
async function saveLocationFromModal() {
  const name = $("#loc-name").value.trim();
  if (!name) { alert("Name your place."); return; }
  const lo = { id: state.editingLocationId };
  for (const [id, key] of Object.entries(LOCATION_FIELD_MAP)) { const el = $("#" + id); lo[key] = el ? el.value.trim() : ""; }
  try { await api.saveLocation(lo); } catch (e) { showToast("⚠️ Couldn't save place — " + (e.message || "try again")); return; }
  $("#location-modal").classList.add("hidden");
  await refreshLocations();
}

// ---------- social group modal ----------
function renderGroupMembers() {
  const box = $("#g-members"); if (!box) return;
  box.innerHTML = "";
  const chars = state.characters || [];
  if (!chars.length) { box.innerHTML = `<div class="hint">No characters yet — create some first, then add them here.</div>`; return; }
  const sel = state.groupMembersDraft || new Set();
  for (const c of chars) {
    const lab = document.createElement("label");
    lab.className = "group-member";
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.checked = sel.has(c.id);
    cb.onchange = () => { if (cb.checked) sel.add(c.id); else sel.delete(c.id); };
    lab.appendChild(cb);
    lab.appendChild(document.createTextNode(" " + c.name));
    box.appendChild(lab);
  }
}
function openSGroupModal(group) {
  state.editingGroupId = group ? group.id : null;
  $("#sgroup-modal-title").textContent = group ? `Edit ${group.name}` : "New Group";
  const g = (k) => (group && group[k] != null ? group[k] : "");
  $("#g-name").value = g("name"); $("#g-type").value = g("type");
  $("#g-world").value = g("world"); $("#g-description").value = g("description");
  if (!group && state.activeWorld) $("#g-world").value = state.activeWorld;
  state.groupMembersDraft = new Set((group && Array.isArray(group.members)) ? group.members : []);
  renderGroupMembers();
  $("#sgroup-delete").classList.toggle("hidden", !group);
  $("#sgroup-modal").classList.remove("hidden");
  $("#g-name").focus();
}
async function saveSGroupModal() {
  const name = $("#g-name").value.trim();
  if (!name) { alert("Give your group a name."); return; }
  const grp = {
    id: state.editingGroupId, name,
    type: $("#g-type").value, world: $("#g-world").value.trim(),
    description: $("#g-description").value.trim(),
    members: [...(state.groupMembersDraft || new Set())],
  };
  try {
    await api.saveGroup(grp);
  } catch (e) { showToast("⚠️ Couldn't save group — " + (e.message || "try again")); return; }
  $("#sgroup-modal").classList.add("hidden");
  await refreshGroups();
}

// Relationship links in the character editor: targets are other characters + items.
function charLinkTargets() {
  const chars = (state.characters || []).filter((c) => c.id !== state.editingCharId)
    .map((c) => ({ id: c.id, name: c.name, type: "character" }));
  const items = (state.items || []).map((it) => ({ id: it.id, name: it.name, type: "item" }));
  return { chars, items };
}
function renderCharLinks() {
  const box = $("#c-links"); if (!box) return;
  box.innerHTML = "";
  const draft = state.charLinksDraft || [];
  if (!draft.length) { box.innerHTML = `<div class="hint">No links yet. Add one below.</div>`; return; }
  const { chars, items } = charLinkTargets();
  const grp = (label, arr, sel) => arr.length
    ? `<optgroup label="${label}">` + arr.map((o) => {
        const v = o.type + ":" + o.id;
        return `<option value="${v}"${sel === v ? " selected" : ""}>${escapeHtml(o.name)}</option>`;
      }).join("") + `</optgroup>` : "";
  draft.forEach((lnk, i) => {
    const sel = (lnk.target_type && lnk.target_id) ? `${lnk.target_type}:${lnk.target_id}` : "";
    const row = document.createElement("div");
    row.className = "row link-row";
    row.innerHTML =
      `<select class="link-target" style="flex:0 0 42%"><option value="">— pick a target —</option>` +
      grp("Characters", chars, sel) + grp("Items", items, sel) + `</select>` +
      `<input class="link-rel" type="text" placeholder="relationship (e.g. older sister; rival)" style="flex:1" />` +
      `<button class="mini link-del" type="button" title="Remove">✕</button>`;
    const selEl = row.querySelector(".link-target");
    const relEl = row.querySelector(".link-rel");
    relEl.value = lnk.relation || "";
    selEl.onchange = () => { const p = selEl.value.split(":"); draft[i].target_type = p[0] || ""; draft[i].target_id = p[1] || ""; };
    relEl.oninput = () => { draft[i].relation = relEl.value; };
    row.querySelector(".link-del").onclick = () => { draft.splice(i, 1); renderCharLinks(); };
    box.appendChild(row);
  });
}

// ---------- character modal ----------
function openCharModal(char) {
  state.editingCharId = (char && char.id) || null;
  $("#char-modal-title").textContent = char && char.id ? `Edit ${char.name}` : "New Character";
  const g = (k, d = "") => (char && char[k] != null ? char[k] : d);
  $("#c-avatar").value = g("avatar", "🎭");
  state.editingCharImage = (char && char.avatar_image) || null;
  renderAvatarPreview();
  state.editingCharVoice = (char && char.voice_sample) || null;  // legacy per-char clip, preserved on save
  populateVoiceSelect(char ? (char.voice_id || "") : "");
  $("#c-altgreet").value = ((char && char.alternate_greetings) || []).join("\n---\n");
  $("#c-name").value = g("name");
  $("#c-description").value = g("description");
  $("#c-personality").value = g("personality");
  $("#c-scenario").value = g("scenario");
  $("#c-greeting").value = g("greeting");
  $("#c-example").value = g("example_dialogue");
  $("#c-system").value = g("system_prompt");
  $("#c-phi").value = g("post_history_instructions");
  $("#c-pov").value = g("pov");
  const lbSel = $("#c-lorebook");
  lbSel.innerHTML = `<option value="">None</option>` + state.lorebooks.map((b) => `<option value="${b.id}">${escapeHtml(b.name)}</option>`).join("");
  lbSel.value = g("lorebook_id");
  const pf = { "c-age": "age", "c-gender": "gender", "c-career": "career", "c-aspiration": "aspiration", "c-traits": "traits", "c-skills": "skills", "c-speech": "speech_style", "c-relationships": "relationships", "c-living": "living",
    "c-pronouns": "pronouns", "c-role": "role", "c-ctype": "character_type", "c-aliases": "aliases",
    "c-abilities": "abilities", "c-weaknesses": "weaknesses", "c-motives": "motives", "c-fears": "fears", "c-tone": "tone",
    "c-about-user": "about_user", "c-intimate": "intimate", "c-extra-notes": "extra_notes", "c-world": "world",
    "c-hard-limits": "hard_limits", "c-tagline": "tagline", "c-appearance": "appearance" };
  for (const [id, key] of Object.entries(pf)) $("#" + id).value = g(key);
  $("#c-tags").value = (Array.isArray(g("tags", [])) ? g("tags", []) : String(g("tags")).split(",")).map((t) => String(t).trim()).filter(Boolean).join(", ");
  if (!char && state.activeWorld) $("#c-world").value = state.activeWorld;   // new character inherits the active world
  state.charLinksDraft = (char && Array.isArray(char.links)) ? char.links.map((l) => ({ ...l })) : [];
  renderCharLinks();
  const ds = (char && char.default_settings) || {};
  $("#c-def-temp").value = ds.temperature != null ? ds.temperature : "";
  $("#c-def-pred").value = ds.num_predict != null ? ds.num_predict : "";
  $("#char-delete").classList.toggle("hidden", !state.editingCharId);
  $("#char-export").classList.toggle("hidden", !state.editingCharId);
  $("#char-share").classList.toggle("hidden", !state.editingCharId);
  updatePermTokens();
  $("#char-modal").classList.remove("hidden");
  $("#c-name").focus();
}
function closeCharModal() { $("#char-modal").classList.add("hidden"); }
function renderAvatarPreview() {
  const p = $("#c-avatar-preview");
  if (state.editingCharImage) p.innerHTML = `<img src="${escapeHtml(state.editingCharImage)}" alt="" />`;
  else p.textContent = ($("#c-avatar").value || "").trim() || "🎭";
}
function parseAltGreetings(v) {
  const parts = (v || "").split(/\n-{3,}\n/).map((s) => s.trim()).filter(Boolean);
  return parts.length ? parts : null;
}
function updatePermTokens() {
  const t = estTokens($("#c-description").value) + estTokens($("#c-personality").value) + estTokens($("#c-scenario").value);
  const el = $("#perm-tokens");
  el.textContent = `~${t} permanent tokens`;
  el.classList.toggle("warn", t > 1200);
}
async function saveCharFromModal() {
  const name = $("#c-name").value.trim();
  if (!name) { alert("Give your character a name."); return; }
  // Platform rule (mirrors the server): an Intimate section needs an adult age.
  const ageVal = $("#c-age").value.trim();
  if ($("#c-intimate").value.trim() && !/\d/.test(ageVal) && !/adult|ageless|immortal|ancient/i.test(ageVal)) {
    alert(`Give ${name} an age of 18 or older (a number, like 24) to use the Intimate section.`);
    const ageEl = $("#c-age"); const box = ageEl.closest("details"); if (box) box.open = true; ageEl.focus();
    return;
  }
  const ds = {};
  const dTemp = parseFloat($("#c-def-temp").value);
  if (!Number.isNaN(dTemp)) ds.temperature = dTemp;
  const dPred = parseInt($("#c-def-pred").value, 10);
  if (!Number.isNaN(dPred)) ds.num_predict = dPred;
  const char = {
    id: state.editingCharId, avatar: $("#c-avatar").value.trim() || "🎭", name,
    description: $("#c-description").value.trim(), personality: $("#c-personality").value.trim(),
    scenario: $("#c-scenario").value.trim(), greeting: $("#c-greeting").value.trim(),
    example_dialogue: $("#c-example").value, system_prompt: $("#c-system").value,
    post_history_instructions: $("#c-phi").value, pov: $("#c-pov").value,
    lorebook_id: $("#c-lorebook").value || null,
    alternate_greetings: parseAltGreetings($("#c-altgreet").value),
    avatar_image: state.editingCharImage,
    voice_sample: state.editingCharVoice,
    voice_id: $("#c-voice").value || null,
    age: $("#c-age").value.trim(), gender: $("#c-gender").value.trim(),
    pronouns: $("#c-pronouns").value.trim(), role: $("#c-role").value.trim(),
    character_type: $("#c-ctype").value, aliases: $("#c-aliases").value.trim(),
    career: $("#c-career").value.trim(), aspiration: $("#c-aspiration").value.trim(),
    traits: $("#c-traits").value.trim(), skills: $("#c-skills").value.trim(),
    abilities: $("#c-abilities").value.trim(), weaknesses: $("#c-weaknesses").value.trim(),
    motives: $("#c-motives").value.trim(), fears: $("#c-fears").value.trim(),
    speech_style: $("#c-speech").value.trim(), tone: $("#c-tone").value.trim(),
    relationships: $("#c-relationships").value.trim(),
    living: $("#c-living").value.trim(),
    about_user: $("#c-about-user").value.trim(), intimate: $("#c-intimate").value.trim(),
    extra_notes: $("#c-extra-notes").value.trim(),
    world: $("#c-world").value.trim(),
    hard_limits: $("#c-hard-limits").value.trim(),
    tagline: $("#c-tagline").value.trim(), appearance: $("#c-appearance").value.trim(),
    tags: $("#c-tags").value.split(",").map((t) => t.trim()).filter(Boolean).slice(0, 8),
    links: (state.charLinksDraft || []).filter((l) => l.target_id && l.target_type)
      .map((l) => ({ target_id: l.target_id, target_type: l.target_type, relation: (l.relation || "").trim() })),
    default_settings: Object.keys(ds).length ? ds : null,
  };
  try {
    await api.saveCharacter(char);
  } catch (e) { showToast("⚠️ Couldn't save character — " + (e.message || "try again")); return; }
  closeCharModal();
  await refreshCharacters();
}

// ---------- persona modal ----------
function openPersonaModal(p) {
  state.editingPersonaId = p ? p.id : null;
  $("#persona-modal-title").textContent = p ? `Edit ${p.name}` : "New Persona";
  $("#p-name").value = p ? p.name : "";
  $("#p-desc").value = p ? (p.description || "") : "";
  $("#p-world").value = p ? (p.world || "") : (state.activeWorld || "");
  $("#persona-delete").classList.toggle("hidden", !p);
  $("#persona-modal").classList.remove("hidden");
  $("#p-name").focus();
}
async function savePersonaFromModal() {
  const name = $("#p-name").value.trim();
  if (!name) { alert("Name your persona."); return; }
  try {
    await api.savePersona({ id: state.editingPersonaId, name, description: $("#p-desc").value.trim(), world: $("#p-world").value.trim() });
  } catch (e) { showToast("⚠️ Couldn't save persona — " + (e.message || "try again")); return; }
  $("#persona-modal").classList.add("hidden");
  await refreshPersonas();
}

// ---------- lorebook modal ----------
function openLoreModal(book) {
  state.editingLoreId = book ? book.id : null;
  state.loreDraft = book ? JSON.parse(JSON.stringify(book)) : { name: "", entries: [] };
  if (!state.loreDraft.entries) state.loreDraft.entries = [];
  $("#lore-modal-title").textContent = book ? `Edit ${book.name}` : "New World";
  $("#l-name").value = state.loreDraft.name || "";
  $("#l-setting").value = state.loreDraft.setting || "";
  $("#l-rules").value = state.loreDraft.rules || "";
  $("#l-npcs").value = state.loreDraft.npcs || "";
  $("#l-tags").value = (state.loreDraft.tags || []).join(", ");
  $("#lore-delete").classList.toggle("hidden", !book);
  $("#lore-share").classList.toggle("hidden", !book);
  renderLoreEntries();
  $("#lore-modal").classList.remove("hidden");
  $("#l-name").focus();
}
function renderLoreEntries() {
  const box = $("#lore-entries"); box.innerHTML = "";
  state.loreDraft.entries.forEach((e, idx) => {
    const row = document.createElement("div");
    row.className = "lore-entry";
    row.innerHTML = `
      <div class="lore-head">
        <input data-k="keys" placeholder="Trigger keywords, comma-separated (e.g. castle, keep)" value="${escapeHtml((e.keys || []).join(', '))}" />
        <button class="act del" title="Remove">🗑</button>
      </div>
      <textarea data-k="content" rows="2" placeholder="What the AI should know when a keyword appears…">${escapeHtml(e.content || "")}</textarea>
      <div class="opts">
        <label class="inline"><input type="checkbox" data-k="constant" ${e.constant ? "checked" : ""}/> Always on</label>
        <label class="inline">Position
          <select data-k="position">
            <option value="before" ${e.position !== "after" ? "selected" : ""}>Top (context)</option>
            <option value="after" ${e.position === "after" ? "selected" : ""}>Near end (stronger)</option>
          </select>
        </label>
        <label class="inline">Priority <input type="number" data-k="order" value="${escapeHtml(String(e.order != null ? e.order : 100))}" style="width:70px"/></label>
      </div>`;
    row.querySelector(".del").onclick = () => { state.loreDraft.entries.splice(idx, 1); renderLoreEntries(); };
    row.querySelectorAll("[data-k]").forEach((inp) => {
      inp.onchange = () => {
        const k = inp.dataset.k;
        if (k === "keys") e.keys = inp.value.split(",").map((s) => s.trim()).filter(Boolean);
        else if (k === "constant") e.constant = inp.checked;
        else if (k === "order") e.order = parseInt(inp.value) || 0;
        else e[k] = inp.value;
      };
    });
    box.appendChild(row);
  });
}
async function saveLoreFromModal() {
  const name = $("#l-name").value.trim();
  if (!name) { alert("Name your world."); return false; }
  state.loreDraft.name = name;
  state.loreDraft.setting = $("#l-setting").value.trim();
  state.loreDraft.rules = $("#l-rules").value.trim();
  state.loreDraft.npcs = $("#l-npcs").value.trim();
  state.loreDraft.tags = $("#l-tags").value.split(",").map((t) => t.trim()).filter(Boolean);
  try {
    await api.saveLorebook({ id: state.editingLoreId, ...state.loreDraft });
  } catch (e) { showToast("⚠️ Couldn't save world — " + (e.message || "try again")); return false; }
  $("#lore-modal").classList.add("hidden");
  await refreshLorebooks();
  return true;
}
// Share the world open in the editor: save it first, so what's shared is what you see.
async function shareLoreFromModal() {
  const id = state.editingLoreId;
  if (!id || !(await saveLoreFromModal())) return;
  const b = (state.lorebooks || []).find((x) => x.id === id);
  if (b) openPublishModal("world", b);
}

// ---------- item modal ----------
const ITEM_FIELD_MAP = { "it-name": "name", "it-type": "type", "it-aliases": "aliases", "it-world": "world", "it-folder": "folder",
  "it-description": "description", "it-appearance": "appearance", "it-properties": "properties",
  "it-materials": "materials", "it-origin": "origin", "it-history": "history", "it-significance": "significance" };
function openItemModal(item) {
  state.editingItemId = item ? item.id : null;
  $("#item-modal-title").textContent = item ? `Edit ${item.name}` : "New Item";
  const g = (k) => (item && item[k] != null ? item[k] : "");
  for (const [id, key] of Object.entries(ITEM_FIELD_MAP)) $("#" + id).value = g(key);
  if (!item && state.activeWorld) $("#it-world").value = state.activeWorld;  // new item inherits the active world
  // autocomplete of existing folder names
  const fdl = $("#folder-options");
  if (fdl) {
    const folders = [...new Set((state.items || []).map((i) => (i.folder || "").trim()).filter(Boolean))].sort();
    fdl.innerHTML = folders.map((f) => `<option value="${escapeHtml(f)}"></option>`).join("");
  }
  $("#item-delete").classList.toggle("hidden", !item);
  $("#item-modal").classList.remove("hidden");
  $("#it-name").focus();
}
async function saveItemFromModal() {
  const name = $("#it-name").value.trim();
  if (!name) { alert("Give your item a name."); return; }
  const it = { id: state.editingItemId };
  for (const [id, key] of Object.entries(ITEM_FIELD_MAP)) {
    const el = $("#" + id);
    it[key] = (id === "it-type") ? el.value : el.value.trim();
  }
  it.name = name;
  try {
    await api.saveItem(it);
  } catch (e) { showToast("⚠️ Couldn't save item — " + (e.message || "try again")); return; }
  $("#item-modal").classList.add("hidden");
  await refreshItems();
}

// ---------- branches (saved timelines) ----------
async function openBranchModal() {
  if (!state.story) return;
  $("#branch-name").value = "";
  await renderBranchList();
  $("#branch-modal").classList.remove("hidden");
  $("#branch-name").focus();
}
async function renderBranchList() {
  const box = $("#branch-list"); box.innerHTML = "";
  let list = [];
  try { list = await api.listBranches(state.story.id); } catch { list = []; }
  if (!list.length) { box.innerHTML = `<div class="hint">No saved branches yet. Save one above to remember this point.</div>`; return; }
  list.slice().reverse().forEach((b) => {   // newest first
    const when = b.created ? new Date(b.created * 1000).toLocaleString() : "";
    box.appendChild(listItem({
      emoji: b.auto ? "⏱" : "🌿", title: b.name, sub: `${b.turns} msgs${when ? " · " + when : ""}`,
      onClick: () => restoreBranch(b),
      actions: [
        { label: "⤵", title: "Restore this timeline", fn: () => restoreBranch(b) },
        { label: "🗑", title: "Delete branch", cls: "del", fn: async () => {
            if (!confirm(`Delete branch “${b.name}”?`)) return;
            await api.deleteBranch(state.story.id, b.id); await renderBranchList();
        } },
      ],
    }));
  });
}
async function saveBranchFromModal() {
  if (!state.story) return;
  try {
    await api.saveBranch(state.story.id, $("#branch-name").value.trim());
    $("#branch-name").value = "";
    await renderBranchList();
    showToast("🌿 Timeline saved");
  } catch (e) { showToast("⚠️ " + e.message); }
}
async function restoreBranch(b) {
  if (!state.story || state.streaming) return;
  if (!confirm(`Restore “${b.name}”? Your current timeline is auto-saved first.`)) return;
  try {
    state.story = await api.restoreBranch(state.story.id, b.id);
    $("#branch-modal").classList.add("hidden");
    renderMessages(); updateHeader(); refreshStories();
    $("#ctx-meter").classList.add("hidden");
    showToast("🌿 Restored");
  } catch (e) { showToast("⚠️ " + e.message); }
}

// ---------- memories (per-story + per-character) ----------
async function openMemoryModal() {
  if (!state.story) return;
  await renderMemories();
  $("#memory-modal").classList.remove("hidden");
  $("#mem-add-input").focus();
}

async function renderMemories() {
  let data;
  try { data = await api.memories(state.story.id); }
  catch (e) { showToast("⚠️ " + e.message); return; }
  state.memCharId = data.character_id || null;
  const full = $("#mem-full-page");
  if (full) {
    full.classList.toggle("hidden", !data.character_id || isGroupStory());
    full.textContent = `See everything ${data.character_name || "they"} remembers, across every story →`;
    full.onclick = () => { $("#memory-modal").classList.add("hidden"); navigate("#/memory/" + encodeURIComponent(data.character_id)); };
  }
  $("#mem-char-name").textContent = data.character_name || "This character";
  $("#mem-char-section").classList.toggle("hidden", !data.character_id);
  renderMemList($("#mem-story-list"), data.story || [], "story");
  renderMemList($("#mem-char-list"), data.character || [], "char");
}

function renderMemList(box, mems, scope) {
  box.innerHTML = "";
  if (!mems.length) { box.innerHTML = `<div class="hint">None yet.</div>`; return; }
  const ordered = mems.slice().sort((a, b) =>
    (Number(!!b.pinned) - Number(!!a.pinned)) || ((b.created || 0) - (a.created || 0)));
  for (const m of ordered) {
    const row = document.createElement("div");
    row.className = "mem-row" + (m.pinned ? " pinned" : "");
    const text = document.createElement("div");
    text.className = "mem-text"; text.textContent = m.text;
    row.appendChild(text);
    if (m.source === "auto") {
      const tag = document.createElement("span");
      tag.className = "mem-auto"; tag.textContent = "auto"; tag.title = "Captured automatically";
      row.appendChild(tag);
    }
    const acts = document.createElement("div"); acts.className = "mem-acts";
    const mk = (label, title, fn, cls) => {
      const b = document.createElement("button");
      b.className = "act " + (cls || ""); b.textContent = label; b.title = title; b.onclick = fn; return b;
    };
    acts.appendChild(mk(m.pinned ? "📌" : "📍", m.pinned ? "Unpin" : "Pin (always remember)",
      () => toggleMemPin(scope, m), m.pinned ? "pin on" : "pin"));
    if (scope === "story" && state.memCharId)
      acts.appendChild(mk("⭐", "Make this character always remember it", () => promoteMem(m)));
    acts.appendChild(mk("✎", "Edit", () => editMem(scope, m, row)));
    acts.appendChild(mk("🗑", "Delete", () => deleteMem(scope, m), "del"));
    row.appendChild(acts);
    box.appendChild(row);
  }
}

async function toggleMemPin(scope, m) {
  try {
    if (scope === "story") await api.updateStoryMemory(state.story.id, m.id, { pinned: !m.pinned });
    else await api.updateCharMemory(state.memCharId, m.id, { pinned: !m.pinned });
    await renderMemories();
  } catch (e) { showToast("⚠️ " + e.message); }
}

async function promoteMem(m) {
  if (!state.memCharId) return;
  try {
    await api.addCharMemory(state.memCharId, m.text);
    const r = await api.deleteStoryMemory(state.story.id, m.id);
    if (!r.ok) throw new Error("server " + r.status);
    await renderMemories();
    showToast("⭐ Now permanent for this character");
  } catch (e) { showToast("⚠️ " + e.message); }
}

function editMem(scope, m, row) {
  if (row.querySelector(".mem-edit")) return;
  const textEl = row.querySelector(".mem-text");
  const acts = row.querySelector(".mem-acts");
  const input = document.createElement("input");
  input.className = "mem-edit"; input.type = "text"; input.value = m.text;
  textEl.replaceWith(input);
  if (acts) acts.classList.add("hidden");
  input.focus();
  const commit = async () => {
    const t = input.value.trim();
    if (!t) { renderMemories(); return; }
    try {
      if (scope === "story") await api.updateStoryMemory(state.story.id, m.id, { text: t });
      else await api.updateCharMemory(state.memCharId, m.id, { text: t });
    } catch (e) { showToast("⚠️ " + e.message); }
    renderMemories();
  };
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); commit(); }
    else if (e.key === "Escape") { e.preventDefault(); renderMemories(); }
  });
}

async function deleteMem(scope, m) {
  if (!confirm("Delete this memory?")) return;
  try {
    const r = scope === "story"
      ? await api.deleteStoryMemory(state.story.id, m.id)
      : await api.deleteCharMemory(state.memCharId, m.id);
    if (!r.ok) throw new Error("server " + r.status);
    await renderMemories();
  } catch (e) { showToast("⚠️ " + e.message); }
}

// ---------- relationship (character ↔ you) ----------
function affinityBand(a) {
  a = +a || 0;
  if (a <= -60) return "hostile and distrustful";
  if (a <= -20) return "wary and guarded";
  if (a < 20) return "neutral — still getting acquainted";
  if (a < 60) return "warm and friendly";
  return "deeply attached and trusting";
}

function renderRelBadge() {
  const badge = $("#rel-badge");
  if (!badge) return;
  const show = !!state.story && !isGroupStory() && !!currentCharacter();
  badge.classList.toggle("hidden", !show);
  if (!show) return;
  const rel = state.story.relationship || { affinity: 0, status: "" };
  const aff = +rel.affinity || 0;
  // It lives in the story panel, under a scene summary that already shows the
  // bond, so it's simply the way in to adjusting it.
  badge.innerHTML = `<span class="rel-emoji">💗</span><span class="rel-label">Adjust the bond…</span>`;
  badge.title = `${(currentCharacter() || {}).name || "They"}: ${affinityBand(aff)} (affinity ${aff}). Click to adjust.`;
}

// --- Story-context drawer: a slide-in panel with a live scene HUD + the
// per-story tools, so the chat stays immersive and the context is one tap away. ---
function closeContext() {
  const p = $("#context-panel"); if (!p) return;
  p.classList.remove("open"); p.setAttribute("aria-hidden", "true");
  const sc = $("#context-scrim"); if (sc) sc.hidden = true;
  const b = $("#context-btn"); if (b) b.setAttribute("aria-expanded", "false");
}
function openContext() {
  if (!state.story) return;
  renderContextHud();
  const p = $("#context-panel"); if (!p) return;
  p.classList.add("open"); p.setAttribute("aria-hidden", "false");
  const sc = $("#context-scrim"); if (sc) sc.hidden = false;
  const b = $("#context-btn"); if (b) b.setAttribute("aria-expanded", "true");
}
function toggleContext() {
  const p = $("#context-panel");
  if (p && p.classList.contains("open")) closeContext(); else openContext();
}
function renderContextHud() {
  const hud = $("#cp-hud"); if (!hud) return;
  if (!state.story) { hud.innerHTML = ""; return; }
  const group = isGroupStory();
  const present = group ? groupMembers().map((c) => escapeHtml(c.name)).join(", ")
                        : escapeHtml((currentCharacter() || {}).name || state.story.title || "—");
  const rows = [`<div class="cp-row"><span>🎭 Present</span><b>${present || "—"}</b></div>`];
  if (!group) {
    const rel = state.story.relationship || { affinity: 0, status: "" };
    const aff = +rel.affinity || 0;
    const label = (rel.status && rel.status.trim()) || affinityBand(aff);
    const pct = Math.round((aff + 100) / 2);
    const tone = aff <= -20 ? "cold" : (aff >= 20 ? "warm" : "neutral");
    rows.push(`<div class="cp-row"><span>💗 Bond</span><b>${escapeHtml(label)}</b></div>`
      + `<div class="cp-bar ${tone}"><span style="width:${pct}%"></span></div>`);
  }
  if (state.story.mood) rows.push(`<div class="cp-row"><span>🎚️ Mood</span><b>${escapeHtml(state.story.mood)}</b></div>`);
  const lb = (state.lorebooks || []).find((b) => b.id === state.story.lorebook_id);
  if (lb) rows.push(`<div class="cp-row"><span>🌍 World</span><b>${escapeHtml(lb.name)}</b></div>`);
  const objs = state.story.objectives || [];
  const active = objs.find((o) => o && o.status !== "done" && o.status !== "complete") || objs[0];
  if (active) {
    const t = String(active.text || active.title || active.goal || "").replace(/\s+/g, " ").trim().slice(0, 64);
    if (t) rows.push(`<div class="cp-row"><span>🎯 Goal</span><b>${escapeHtml(t)}</b></div>`);
  }
  hud.innerHTML = rows.join("");
  renderRulesPanel();
}
function wireContext() {
  const btn = $("#context-btn"); if (btn) btn.onclick = toggleContext;
  const cl = $("#context-close"); if (cl) cl.onclick = closeContext;
  const sc = $("#context-scrim"); if (sc) sc.onclick = closeContext;
  document.querySelectorAll("#context-panel [data-open]").forEach((b) => {
    b.onclick = () => { const t = $("#" + b.dataset.open); if (t) { closeContext(); t.click(); } };
  });
}

// ---------- app shell: a labeled sidebar of destinations + real pages ----------
// Hash routes: #/home  #/stories  #/characters[/personas|/groups]
// #/worlds[/items|/places]  #/images  #/community  #/preferences[/<group>]
// #/story/<id>. Links in the nav/tabs just change the hash; code paths that open
// a story (cards, ⌘K, imports) push #/story/<id> via syncStoryRoute().
const PAGES = ["home", "stories", "characters", "worlds", "images", "community", "preferences", "story", "character", "memory", "create", "import"];
const PAGE_TITLES = { home: "Home", stories: "Stories", characters: "Characters", worlds: "Worlds",
  images: "Images", community: "Community", preferences: "Preferences", create: "New character", import: "Import" };
const PAGE_TABS = { characters: ["characters", "personas", "groups"], worlds: ["worlds", "places", "items", "rules"] };

function parseRoute(hash) {
  const parts = String(hash || "").replace(/^#\/?/, "").split("/").filter(Boolean)
    .map((p) => { try { return decodeURIComponent(p); } catch { return p; } });
  const page = parts[0] || "home";
  if (page === "story" || page === "character" || page === "memory") return { page, id: parts[1] || "" };
  return { page: PAGES.includes(page) ? page : "home", tab: parts[1] || "" };
}
function navigate(hash, opts = {}) {
  if (!hash.startsWith("#")) hash = "#" + hash;
  if (location.hash !== hash) {
    if (opts.replace) history.replaceState(null, "", hash); else history.pushState(null, "", hash);
  }
  renderRoute();
}
function showPage(page) {
  document.querySelectorAll("#main > .page").forEach((p) => p.classList.toggle("hidden", p.dataset.page !== page));
  const navKey = page === "story" ? "stories" : (page === "character" || page === "memory" || page === "create") ? "characters" : page;   // a story lives under Stories; profiles, memory and the creator under Characters
  document.querySelectorAll("#nav [data-nav]").forEach((a) => {
    const on = a.dataset.nav === navKey;
    a.classList.toggle("on", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  document.body.dataset.page = page;
  updateMobileTabs();
  closeMoreSheet();
  closeAccountMenu();
  const title = page === "story" ? ((state.story && state.story.title) || "Story")
    : page === "character" ? (((state.characters || []).find((c) => state.route && c.id === state.route.id) || {}).name || "Character")
    : page === "memory" ? ((((state.characters || []).find((c) => state.route && c.id === state.route.id) || {}).name || "Their") + "'s memory")
    : PAGE_TITLES[page];
  setTitle((title ? title + " · " : "") + "LANTERN");
}
function setPageTab(page, tab) {
  const sec = $(`#page-${page}`); if (!sec) return;
  const tabs = PAGE_TABS[page] || [];
  if (!tabs.includes(tab)) tab = tabs[0];
  sec.querySelectorAll(".tabs [data-tab]").forEach((t) => {
    const on = t.dataset.tab === tab;
    t.classList.toggle("on", on); t.setAttribute("aria-selected", on ? "true" : "false");
  });
  sec.querySelectorAll("[data-panel]").forEach((p) => p.classList.toggle("hidden", p.dataset.panel !== tab));
  sec.querySelectorAll("[data-tab-actions]").forEach((p) => p.classList.toggle("hidden", p.dataset.tabActions !== tab));
}
// Close the open story when the user goes anywhere else (stop a reply mid-stream).
function leaveStory() {
  if (!state.story) return;
  if (state.streaming && state.abort) { try { state.abort.abort(); } catch {} }
  try { stopSpeaking(); } catch {}
  state.story = null;
  const cm = $("#ctx-meter"); if (cm) cm.classList.add("hidden");
  updateHeader();
  renderStories();
}
let _routeSeq = 0;
async function renderRoute() {
  const seq = ++_routeSeq;
  const r = parseRoute(location.hash);
  state.route = r;
  if (callOpen() && !(r.page === "story" && r.id === CALL.storyId)) endCall();
  if (r.page === "story") {
    if (!r.id) { navigate("#/stories", { replace: true }); return; }
    if (!state.story || state.story.id !== r.id) {
      try { await openStory(r.id); }
      catch (e) { if (seq === _routeSeq) { showToast("⚠️ That story couldn't be opened."); navigate("#/stories", { replace: true }); } return; }
      if (seq !== _routeSeq) return;
    }
    showPage("story");
    if (state.afterOpen === "memory") { state.afterOpen = null; openMemoryModal(); }
    return;
  }
  if ((r.page === "character" || r.page === "memory") && !r.id) { navigate("#/characters", { replace: true }); return; }
  flushMemForgets();
  closeRecallPop();
  leaveStory();
  showPage(r.page);
  onPageShown(r.page, r.tab);
}
function onPageShown(page, tab) {
  if (page === "home") renderHub();
  else if (page === "character") renderCharProfile(state.route && state.route.id);
  else if (page === "memory") renderMemoryPage(state.route && state.route.id);
  else if (page === "create") renderCreator();
  else if (page === "import") renderImport();
  else if (PAGE_TABS[page]) setPageTab(page, tab);
  else if (page === "images") {
    renderGallery();
    const st = $("#studio-status");
    if (st && !state.imagesEnabled) st.textContent = "Image generation isn't enabled on this server yet.";
  } else if (page === "community") loadCommunity();
  else if (page === "preferences") renderPreferences(tab);
  const pg = $(`#page-${page}`); if (pg && page !== "preferences") pg.scrollTop = 0;
}
// Opening a story from anywhere (cards, lists, ⌘K, imports) lands on its page;
// a story that closes or vanishes while shown goes back to Stories.
function syncStoryRoute() {
  if (state.story) {
    const want = "#/story/" + encodeURIComponent(state.story.id);
    if (location.hash !== want) history.pushState(null, "", want);
    state.route = { page: "story", id: state.story.id };
    if (document.body.dataset.page !== "story") showPage("story");
  } else if (state.route && state.route.page === "story") {
    navigate("#/stories", { replace: true });
  }
}

// --- the account row (bottom of the sidebar) ---
function closeAccountMenu() {
  const m = $("#account-menu"); if (m) m.classList.add("hidden");
  const b = $("#account-who"); if (b) b.setAttribute("aria-expanded", "false");
}
function toggleAccountMenu() {
  const m = $("#account-menu"); if (!m) return;
  const show = m.classList.contains("hidden");
  m.classList.toggle("hidden", !show);
  const b = $("#account-who"); if (b) b.setAttribute("aria-expanded", show ? "true" : "false");
}

// --- phones: bottom tabs + the "More" sheet ---
// Phones get the tabs and sheets: under 700px wide, or a phone held sideways
// (short and not too wide). Tablets (700–1199px) keep the sidebar, as icons.
const PHONE_MQ = "(max-width: 699px), (max-width: 950px) and (max-height: 500px)";
function _isMobile() { return window.matchMedia(PHONE_MQ).matches; }
function closeMoreSheet() {
  const s = $("#more-sheet"); if (s) s.classList.add("hidden");
  const b = document.querySelector('#mobile-tabs [data-mtab="more"]'); if (b) b.setAttribute("aria-expanded", "false");
}
function updateMobileTabs() {
  const page = (state.route && state.route.page) || "home";
  const key = page === "story" ? "stories" : (page === "character" || page === "memory" || page === "create") ? "characters" : page;
  const sheetOpen = !$("#more-sheet").classList.contains("hidden");
  document.querySelectorAll("#mobile-tabs .mtab").forEach((t) => {
    const k = t.dataset.mtab;
    const on = k === "more" ? (sheetOpen || ["images", "community", "preferences"].includes(key)) : k === key;
    t.classList.toggle("on", on);
  });
}
function wireMobileTabs() {
  const more = document.querySelector('#mobile-tabs [data-mtab="more"]');
  if (more) more.onclick = (e) => {
    e.stopPropagation();
    const s = $("#more-sheet"); const show = s.classList.contains("hidden");
    s.classList.toggle("hidden", !show); more.setAttribute("aria-expanded", show ? "true" : "false");
    updateMobileTabs();
  };
  const ms = $("#more-search"); if (ms) ms.onclick = () => { closeMoreSheet(); openCmdK(); };
  document.addEventListener("click", (e) => {
    const s = $("#more-sheet");
    if (s && !s.classList.contains("hidden") && !s.contains(e.target) && !e.target.closest('[data-mtab="more"]')) { closeMoreSheet(); updateMobileTabs(); }
  });
  updateMobileTabs();
}

// --- Preferences: grouped pages (one at a time) and a search across every label ---
const PREF_GROUPS = ["appearance", "language", "content", "checkins", "privacy", "voice", "model", "account", "data", "help"];
let _prefGroup = "appearance";
function renderPreferences(group) {
  applyTheme(_theme());
  applyPalette(_palette());
  updateTtsBtn();
  const acc = !!(state.accounts && state.me);
  const admin = acc && state.me.role === "admin";
  document.querySelectorAll("#page-preferences .accounts-only").forEach((el) => el.classList.toggle("hidden", !acc));
  document.querySelectorAll("#page-preferences [data-admin-only]").forEach((el) => el.classList.toggle("hidden", !admin));
  if (acc) {
    const nm = $("#prefs-account-name"); if (nm) nm.textContent = "@" + state.me.username + (admin ? " · admin" : "");
    const sub = $("#prefs-account-sub");
    if (sub) sub.textContent = ageHeld() ? "Non-sexual stories only while an admin reviews this account"
      : state.me.content_allowed ? "Intimate content: on (approved)" : "Intimate content: off until an admin approves it";
  }
  if (!PREF_GROUPS.includes(group) || (group === "account" && !acc)) group = _prefGroup && (_prefGroup !== "account" || acc) ? _prefGroup : "appearance";
  _prefGroup = group;
  syncAppearancePrefs();
  renderContentPrefs();
  renderPrivacyPrefs();
  renderCheckinPrefs();
  loadPushDevices();
  const q = $("#prefs-search");
  filterPrefs(q ? q.value : "");
  const pg = $("#page-preferences"); if (pg) pg.scrollTop = 0;
}
function showPrefGroup(group) {
  document.querySelectorAll(".prefs-nav [data-jump]").forEach((a) => {
    const on = a.dataset.jump === group;
    a.classList.toggle("on", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  document.querySelectorAll("#prefs-groups .prefs-group").forEach((g) => {
    const accOnly = g.classList.contains("accounts-only") && !(state.accounts && state.me);
    g.classList.toggle("hidden", accOnly || g.dataset.group !== group);
  });
}
// Search every setting's label, description and synonyms; matching rows from
// every group show together, grouped under their headings.
function filterPrefs(raw) {
  const q = (raw || "").trim().toLowerCase();
  const groups = [...document.querySelectorAll("#prefs-groups .prefs-group")];
  const acc = !!(state.accounts && state.me);
  const pageEl = $("#page-preferences"); if (pageEl) pageEl.classList.toggle("is-searching", !!q);
  const rows = (g) => g.querySelectorAll(".set-row, .plain-words, .prefs-foot");
  if (!q) {
    groups.forEach((g) => rows(g).forEach((r) => r.classList.remove("filtered-out")));
    $("#prefs-noresults").classList.add("hidden");
    $("#prefs-searching").textContent = "";
    showPrefGroup(_prefGroup);
    return;
  }
  const words = q.split(/\s+/);
  let hits = 0;
  groups.forEach((g) => {
    if (g.classList.contains("accounts-only") && !acc) { g.classList.add("hidden"); return; }
    let n = 0;
    rows(g).forEach((r) => {
      if (r.classList.contains("prefs-foot")) { r.classList.add("filtered-out"); return; }
      if (r.classList.contains("hidden")) return;           // admin-only and similar
      const hay = (r.textContent + " " + (r.dataset.keys || "") + " " + g.querySelector("h2").textContent).toLowerCase();
      const hit = words.every((w) => hay.includes(w));
      r.classList.toggle("filtered-out", !hit);
      if (hit) n++;
    });
    g.classList.toggle("hidden", n === 0);
    hits += n;
  });
  document.querySelectorAll(".prefs-nav [data-jump]").forEach((a) => { a.classList.remove("on"); a.removeAttribute("aria-current"); });
  $("#prefs-noresults").classList.toggle("hidden", hits > 0);
  $("#prefs-searching").textContent = hits ? `${hits} ${_plural(hits, "setting matches", "settings match")}` : "No settings match";
}

// Appearance (this device)
function _storySize() { try { return localStorage.getItem("rp-story-size") || "18"; } catch { return "18"; } }
function applyStorySize() { document.documentElement.style.setProperty("--story-size", _storySize() + "px"); }
function applyMotion() {
  const on = _flag("rp-reduce-motion", false);
  document.body.classList.toggle("reduce-motion", on);
  document.querySelectorAll("video[autoplay]").forEach((v) => { try { if (on) v.pause(); else v.play().catch(() => {}); } catch {} });
}
function applyHoverActions() { document.body.classList.toggle("actions-always", !_flag("rp-hover-actions", true)); }
function _setSwitch(sel, on) { const el = $(sel); if (el) el.setAttribute("aria-checked", on ? "true" : "false"); }
function syncAppearancePrefs() {
  const size = _storySize();
  document.querySelectorAll("#prefs-story-size [data-size]").forEach((b) => b.setAttribute("aria-checked", b.dataset.size === size ? "true" : "false"));
  const sl = $("#prefs-story-size-label"); if (sl) sl.textContent = size + "px";
  _setSwitch("#prefs-reduce-motion", _flag("rp-reduce-motion", false));
  _setSwitch("#prefs-hover-actions", _flag("rp-hover-actions", true));
}

// ---------- languages: what stories are told in (and, where translated, the menus) ----------
const _LANG_TAG = { en: "en-US", es: "es-ES", pt: "pt-BR", fr: "fr-FR", de: "de-DE", it: "it-IT", ja: "ja-JP", ko: "ko-KR", zh: "zh-TW", th: "th-TH", vi: "vi-VN", id: "id-ID" };
function langName(code) { const l = (state.languages || []).find((x) => x.code === code); return l ? l.native : code; }
// The open story's language: its own setting, else the account's; "" = automatic.
// The language some story text is in: the story's choice, else Japanese, Korean, Thai, Vietnamese or
// Chinese when it's written in one (Automatic follows what you write; kana is only Japanese, Hangul
// only Korean, Thai letters only Thai, ă đ ơ ư and tone-marked vowels only Vietnamese, and Chinese
// characters without kana or Hangul are Chinese), else "".
function textLang(text, st) {
  const t = String(text || "");
  return storyLang(st) || (/[\u3040-\u30ff]/.test(t) ? "ja" : /[\uac00-\ud7a3]/.test(t) ? "ko"
    : /[\u0e01-\u0e5b]/.test(t) ? "th" : /[ăđơưĂĐƠƯ\u1ea0-\u1ef9]/.test(t) ? "vi"
    : /[\u3400-\u4dbf\u4e00-\u9fff]/.test(t) ? "zh" : _looksIndonesian(t) ? "id" : "");
}
// Indonesian has no letters of its own: it's told by its everyday words, when they make up a good
// share of the text (the server's languages.looks_indonesian, the same way).
const _ID_WORDS = new Set(("yang dan tidak tak enggak nggak gak aku saya kamu anda ini itu dengan untuk ada sudah udah " +
  "belum bisa ingin pengen apa kenapa mengapa bagaimana gimana siapa sekarang juga karena tapi tetapi kalau kalo saja " +
  "aja banget sangat lagi kita kami mereka dia akan sedang terima kasih tolong maaf boleh punya seperti kayak lebih " +
  "masih jadi kok sih dong deh nih mohon silakan selamat").split(" "));
function _looksIndonesian(t) {
  const words = String(t || "").toLowerCase().match(/[a-z]+/g) || [];
  const hits = words.filter((w) => _ID_WORDS.has(w));
  return new Set(hits).size >= 3 && hits.length >= 0.3 * words.length;
}
function storyLang(st) {
  st = st || state.story;
  return ((st && st.settings && st.settings.reply_language) || (state.uprefs && state.uprefs.reply_language) || "");
}
function _fillLangSelect(sel, firstLabel, codes) {
  if (!sel) return;
  const cur = sel.value;
  const list = (state.languages || []).filter((l) => !codes || codes.includes(l.code));
  sel.innerHTML = `<option value="">${escapeHtml(firstLabel)}</option>` +
    list.map((l) => `<option value="${escapeHtml(l.code)}">${escapeHtml(l.native)}${l.native !== l.name ? " · " + escapeHtml(l.name) : ""}</option>`).join("");
  sel.value = cur;
}
// The menus' language: saved to your account and remembered on this device (so the
// sign-in screen speaks it too), then the page reloads in it.
async function setMenuLanguage(code) {
  await savePrefsPatch({ ui_language: code });
  _useMenuLanguage(code || "");
}
// Signed in on a new device: use the menu language your account chose (once).
function syncMenuLanguage() {
  const p = state.uprefs;
  if (!p || typeof p.ui_language !== "string" || _storedMenuLanguage() === p.ui_language) return;
  _useMenuLanguage(p.ui_language);
}
function _storedMenuLanguage() { try { return localStorage.getItem("rp-ui-lang"); } catch (e) { return null; } }
// Remember the choice on this device, then reload in it — only if the browser really kept
// it (a browser that can't store it would otherwise reload forever).
function _useMenuLanguage(code) {
  const I = window.LANTERN_I18N; if (!I) return;
  I.setLang(code);
  if (_storedMenuLanguage() === code && I.choose(code) !== I.lang) location.reload();
}
function renderLanguagePrefs() {
  const p = state.uprefs || {};
  const rs = $("#prefs-reply-lang");
  if (rs) { _fillLangSelect(rs, "Automatic (the language you write in)"); rs.value = p.reply_language || ""; }
  const menus = state.menuLanguages || ["en"];
  const row = $("#prefs-ui-lang-row"); if (row) row.classList.toggle("hidden", menus.length < 2);
  const us = $("#prefs-ui-lang");
  if (us) { _fillLangSelect(us, "Automatic (this device's language)", menus); us.value = p.ui_language || ""; }
}

// Content & limits, and the discretion switches (the account's, on the server)
async function loadUserPrefs() {
  try { state.uprefs = await api.prefs(); } catch (e) { /* keep what we had */ }
  syncMenuLanguage();
  applyUserPrefs();
  _syncCheckinTz();
}
function applyUserPrefs() {
  const p = state.uprefs || {};
  renderLanguagePrefs();
  document.body.classList.toggle("blur-nsfw", p.blur_nsfw !== false);
  if (state.uprefs) {                       // remembered on this device so the first paint is right
    _setFlag("rp-discreet", !!p.discreet_title);
    _setFlag("rp-cover", !!p.privacy_cover);
  }
  applyDiscreet();
  applyPrivacyCover();
}
const INTENSITY_LABEL = { fade: "Fade to black", suggestive: "Suggestive", explicit: "Explicit", nonsexual: "Non-sexual (account under review)" };
const PACING_LABEL = { slow: "Slow burn", natural: "Natural", fast: "Fast" };
function renderContentPrefs() {
  const p = state.uprefs;
  const box = $("#prefs-content"); if (!box) return;
  box.classList.toggle("is-loading", !p);
  if (!p) { if (!renderContentPrefs._busy) { renderContentPrefs._busy = true; loadUserPrefs().finally(() => { renderContentPrefs._busy = false; if (state.uprefs) { renderContentPrefs(); renderPrivacyPrefs(); renderCheckinPrefs(); } }); } return; }
  const shown = p.effective_intensity || p.intensity;
  document.querySelectorAll("#prefs-intensity [data-intensity]").forEach((b) => {
    b.setAttribute("aria-checked", b.dataset.intensity === shown ? "true" : "false");
    b.disabled = !!p.age_hold || (b.dataset.intensity === "explicit" && !p.content_allowed);
  });
  const note = $("#prefs-intensity-note");
  if (note) {
    const why = p.age_hold ? " · Locked to non-sexual stories while an admin reviews this account"
      : p.content_allowed ? "" : " · Explicit opens once an admin approves your account";
    note.classList.toggle("hidden", !why); note.textContent = why;
  }
  ["lines", "veils", "ask_first"].forEach((k) => {
    const host = $(`#prefs-${k} .chips`); if (!host) return;
    host.innerHTML = "";
    const list = p[k] || [];
    if (!list.length) { host.innerHTML = `<span class="chip-none">None yet</span>`; return; }
    list.forEach((t, idx) => {
      const c = document.createElement("span"); c.className = "chip chip-limit";
      c.innerHTML = `<span>${escapeHtml(t)}</span>`;
      const x = document.createElement("button"); x.type = "button"; x.className = "chip-x";
      x.setAttribute("aria-label", `Remove “${t}”`); x.textContent = "×";
      x.onclick = () => savePrefsPatch({ [k]: list.filter((_, j2) => j2 !== idx) }, `Removed “${t}”`);
      c.appendChild(x); host.appendChild(c);
    });
  });
  document.querySelectorAll("#prefs-pacing [data-pacing]").forEach((b) => b.setAttribute("aria-checked", b.dataset.pacing === p.pacing ? "true" : "false"));
  _setSwitch("#prefs-blur", p.blur_nsfw !== false);
  _setSwitch("#prefs-auto-art", p.auto_art !== false);
}
async function savePrefsPatch(patch, msg) {
  try {
    state.uprefs = await api.savePrefs(patch);
    applyUserPrefs(); renderContentPrefs(); renderPrivacyPrefs(); renderCheckinPrefs(); syncCheckinsBtn();
    if (state.story) renderMessages();     // the notice line says what applies
    if (msg) { showToast(msg); announce(msg); }
  } catch (e) { showToast("⚠️ " + e.message); }
}
const _idleLabel = (m) => (+m >= 60 ? "1 hour" : `${m} ${_plural(+m, "minute", "minutes")}`);
function renderPrivacyPrefs() {
  const p = state.uprefs || {};
  _setSwitch("#prefs-cover", !!p.privacy_cover);
  _setSwitch("#prefs-discreet", !!p.discreet_title);
  const lk = state.lock || { enabled: false, idle: 5 };
  const sub = $("#prefs-lock-sub");
  if (sub) sub.textContent = lk.enabled ? `On · asks for your PIN after ${_idleLabel(lk.idle || 5)} away`
    : "Off · a PIN that asks before anything shows, after you've been away";
  const off = $("#prefs-lock-off-ctl"), on = $("#prefs-lock-on-ctl");
  if (off) off.classList.toggle("hidden", !!lk.enabled);
  if (on) on.classList.toggle("hidden", !lk.enabled);
  const sel = $("#prefs-lock-idle"); if (sel) sel.value = String(lk.idle || 5);
  const n = (state.stories || []).filter((x) => x.off_record).length;
  const oc = $("#prefs-offrecord-count"); if (oc) oc.textContent = n ? `${n} ${_plural(n, "story is", "stories are")} off the record now.` : "";
}
function exportEverything() { window.open("/api/backup" + tokenQ(), "_blank"); showToast("Preparing your download…"); }

// Discreet mode: a neutral tab title and icon
function applyDiscreet() {
  const on = _flag("rp-discreet", false);
  const link = document.querySelector('link[rel="icon"]');
  if (link) { if (!link.dataset.orig) link.dataset.orig = link.getAttribute("href"); link.setAttribute("href", on ? NEUTRAL_ICON : link.dataset.orig); }
  setTitle(_lastTitle);
}

// The app lock's screen. The server refuses a locked session everything but the
// unlock call, so this is only the way back in — not the lock itself.
let _lockTimer = null, _lastActivity = Date.now(), _hiddenAt = 0, _needsBoot = false, _coverThenLock = false;
function _appInert(on) { const app = $("#app"); if (app) app.inert = !!on; }
function showLockScreen() {
  const ls = $("#lock-screen"); if (!ls) return;
  const cover = $("#privacy-cover");
  if (cover && !cover.classList.contains("hidden")) { _coverThenLock = true; return; }   // the cover stays up first
  if (!ls.classList.contains("hidden")) return;
  try { closeMenu(); } catch {}
  ls.classList.remove("hidden");
  _appInert(true);
  $("#lock-error").textContent = "";
  const pin = $("#lock-pin"); pin.value = "";
  setTimeout(() => pin.focus(), 30);
}
function hideLockScreen() { $("#lock-screen").classList.add("hidden"); _appInert(false); _lastActivity = Date.now(); }
async function submitUnlock(e) {
  if (e) e.preventDefault();
  const pin = $("#lock-pin").value.trim(), err = $("#lock-error"), btn = $("#lock-go");
  if (!/^\d{4,8}$/.test(pin)) { err.textContent = "Enter your 4–8 digit PIN."; return; }
  btn.disabled = true;
  try {
    const r = await fetch("/api/lock/unlock", { method: "POST", headers: authH({ "Content-Type": "application/json" }), body: JSON.stringify({ pin }) });
    const j = await r.json().catch(() => ({}));
    if (r.ok) {
      if (j.user) { state.me = j.user; updateAccountBar(); }
      hideLockScreen();
      startLockWatch();
      if (_needsBoot) { _needsBoot = false; hideAuthOverlay(); await loadInitialData(); }
      return;
    }
    if (r.status === 401) { location.reload(); return; }      // too many tries: signed out, back to sign-in
    err.textContent = j.detail || "That PIN isn't right.";
    $("#lock-pin").value = ""; $("#lock-pin").focus();
  } catch (e2) { err.textContent = "Couldn't reach LANTERN. Try again."; }
  finally { btn.disabled = false; }
}
async function engageLock() {
  if (!state.lock || !state.lock.enabled) return;
  if (callOpen()) endCall();                    // never a live microphone behind the lock screen
  try { await api.lockEngage(); } catch (e) { /* a 423 already shows the screen */ }
  showLockScreen();
}
function startLockWatch() {
  clearInterval(_lockTimer); _lockTimer = null;
  if (!state.lock || !state.lock.enabled) return;
  _lastActivity = Date.now();
  _lockTimer = setInterval(() => {
    if (!$("#lock-screen").classList.contains("hidden")) return;
    if (Date.now() - _lastActivity > (state.lock.idle || 5) * 60000) engageLock();
  }, 10000);
}

// The privacy cover: blank when you switch away, or at once with the panic key
// (Esc twice, or a double-tap on the top-right corner of a phone).
function applyPrivacyCover() { document.body.classList.toggle("cover-armed", _flag("rp-cover", false)); }
function showPrivacyCover() {
  const c = $("#privacy-cover"); if (!c || !c.classList.contains("hidden")) return;
  if (!$("#lock-screen").classList.contains("hidden")) return;       // the lock already hides everything
  c.classList.remove("hidden");
  _appInert(true);
}
function hidePrivacyCover() {
  const c = $("#privacy-cover"); if (!c || c.classList.contains("hidden")) return;
  c.classList.add("hidden");
  _appInert(false);
  if (_coverThenLock) { _coverThenLock = false; showLockScreen(); }
}
function panic() {
  showPrivacyCover();
  if (state.lock && state.lock.enabled) { _coverThenLock = true; api.lockEngage().catch(() => {}); }
}
function wirePrivacy() {
  $("#lock-form").addEventListener("submit", submitUnlock);
  $("#lock-signout").onclick = async () => { try { await api.logout(); } catch {} location.reload(); };
  ["pointerdown", "keydown", "wheel", "touchstart", "mousemove"].forEach((ev) =>
    window.addEventListener(ev, () => { _lastActivity = Date.now(); }, { passive: true, capture: true }));
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      _hiddenAt = Date.now();
      if (_flag("rp-cover", false)) showPrivacyCover();
    } else if (state.lock && state.lock.enabled && _hiddenAt && Date.now() - _hiddenAt > (state.lock.idle || 5) * 60000) {
      engageLock();
    }
  });
  const cover = $("#privacy-cover");
  cover.addEventListener("click", hidePrivacyCover);
  let lastEsc = 0;
  document.addEventListener("keydown", (e) => {
    const c = $("#privacy-cover");
    if (c && !c.classList.contains("hidden")) { e.preventDefault(); hidePrivacyCover(); return; }
    if (e.key !== "Escape" || !_flag("rp-cover", false)) return;
    const now = Date.now();
    if (now - lastEsc < 500) { lastEsc = 0; panic(); } else lastEsc = now;
  }, true);
  // Phones: a double-tap in the top-right corner. Listened for on the page (no
  // overlay), so a single tap there still reaches whatever button sits under it.
  let lastTap = 0;
  document.addEventListener("pointerup", (e) => {
    if (e.pointerType !== "touch" || !_flag("rp-cover", false)) return;
    if (e.clientX < window.innerWidth - 56 || e.clientY > 56) return;
    const now = Date.now();
    if (now - lastTap < 400) { lastTap = 0; panic(); } else lastTap = now;
  }, true);
}

// Setting, changing or turning off the PIN (each needs the account password).
let _lockMode = "set";
function openLockModal(mode) {
  _lockMode = mode;
  const m = $("#lock-modal");
  $("#lk-title").textContent = mode === "disable" ? "Turn off the app lock" : mode === "change" ? "Change your PIN" : "Set a PIN";
  m.querySelectorAll("#lk-pin, #lk-pin2").forEach((el) => { el.value = ""; el.closest(".field").classList.toggle("hidden", mode === "disable"); });
  $("#lk-idle-field").classList.toggle("hidden", mode !== "set");
  $("#lk-idle").value = String((state.lock && state.lock.idle) || 5);
  $("#lk-pass").value = "";
  $("#lk-error").textContent = "";
  $("#lk-save").textContent = mode === "disable" ? "Turn off" : mode === "change" ? "Save PIN" : "Turn on";
  m.classList.remove("hidden");
  setTimeout(() => (mode === "disable" ? $("#lk-pass") : $("#lk-pin")).focus(), 30);
}
async function saveLockModal() {
  const err = $("#lk-error"); err.textContent = "";
  const pass = $("#lk-pass").value;
  if (!pass) { err.textContent = "Enter your account password."; $("#lk-pass").focus(); return; }
  try {
    if (_lockMode === "disable") {
      state.lock = { ...(await api.lockDisable(pass)), locked: false };
      showToast("App lock is off");
    } else {
      const pin = $("#lk-pin").value.trim(), pin2 = $("#lk-pin2").value.trim();
      if (!/^\d{4,8}$/.test(pin)) { err.textContent = "Use a PIN of 4 to 8 digits."; $("#lk-pin").focus(); return; }
      if (pin !== pin2) { err.textContent = "The two PINs don't match."; $("#lk-pin2").focus(); return; }
      const idle = _lockMode === "set" ? +$("#lk-idle").value : undefined;
      state.lock = { ...(await api.lockSet(pin, pass, idle)), locked: false };
      showToast(_lockMode === "change" ? "PIN changed" : `App lock is on — it asks after ${_idleLabel(state.lock.idle)} away`);
    }
    $("#lock-modal").classList.add("hidden");
    startLockWatch();
    renderPrivacyPrefs();
  } catch (e) { err.textContent = e.message; }
}

// Deleting the account: password + DELETE, after a last chance to export.
function openDeleteAccount() {
  ["#del-pass", "#del-confirm"].forEach((s2) => { $(s2).value = ""; });
  $("#del-error").textContent = "";
  $("#del-go").disabled = true;
  $("#delete-modal").classList.remove("hidden");
  setTimeout(() => $("#del-pass").focus(), 30);
}
async function confirmDeleteAccount() {
  const err = $("#del-error"); err.textContent = "";
  const btn = $("#del-go"); btn.disabled = true;
  try {
    await api.deleteAccount($("#del-pass").value, $("#del-confirm").value);
    try { localStorage.clear(); sessionStorage.clear(); } catch {}
    location.replace("/");
  } catch (e) { err.textContent = e.message; btn.disabled = false; }
}

function wirePreferences() {
  document.querySelectorAll("#prefs-theme [data-theme-opt]").forEach((b) => { b.onclick = () => setTheme(b.dataset.themeOpt); });
  document.querySelectorAll("#prefs-palette .swatch").forEach((b) => { b.onclick = () => setPalette(b.dataset.palette); });
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  on("#prefs-tts", () => setTts(!state.tts));
  on("#prefs-voices", () => openVoicesModal());
  on("#prefs-model-retry", () => refreshModels());
  on("#prefs-profile", () => openProfile());
  on("#prefs-notifs", () => openNotifications());
  on("#prefs-people", () => openPeople());
  on("#prefs-invite", () => createInviteFlow());
  on("#prefs-admin", () => openAdmin());
  on("#prefs-logout", async () => { try { await api.logout(); } catch {} location.reload(); });
  on("#prefs-backup", exportEverything);
  on("#prefs-export", exportEverything);
  on("#prefs-import-story", () => openImport());
  on("#prefs-import-char", () => openImport());
  on("#prefs-shortcuts", () => showShortcuts());
  // groups + search
  document.querySelectorAll(".prefs-nav [data-jump]").forEach((a) => a.addEventListener("click", () => {
    const q = $("#prefs-search"); if (q && q.value) { q.value = ""; }
  }));
  const search = $("#prefs-search");
  if (search) {
    search.addEventListener("input", () => filterPrefs(search.value));
    search.addEventListener("keydown", (e) => { if (e.key === "Escape" && search.value) { e.stopPropagation(); search.value = ""; filterPrefs(""); } });
  }
  // appearance
  document.querySelectorAll("#prefs-story-size [data-size]").forEach((b) => {
    b.onclick = () => { try { localStorage.setItem("rp-story-size", b.dataset.size); } catch {} applyStorySize(); syncAppearancePrefs(); };
  });
  on("#prefs-reduce-motion", () => { _setFlag("rp-reduce-motion", !_flag("rp-reduce-motion", false)); applyMotion(); syncAppearancePrefs(); });
  on("#prefs-hover-actions", () => { _setFlag("rp-hover-actions", !_flag("rp-hover-actions", true)); applyHoverActions(); syncAppearancePrefs(); });
  // content & limits
  document.querySelectorAll("#prefs-intensity [data-intensity]").forEach((b) => {
    b.onclick = () => savePrefsPatch({ intensity: b.dataset.intensity }, `Intensity: ${INTENSITY_LABEL[b.dataset.intensity]}`);
  });
  document.querySelectorAll("#prefs-pacing [data-pacing]").forEach((b) => {
    b.onclick = () => savePrefsPatch({ pacing: b.dataset.pacing }, `Pacing: ${PACING_LABEL[b.dataset.pacing]}`);
  });
  const rlang = $("#prefs-reply-lang");
  if (rlang) rlang.onchange = () => savePrefsPatch({ reply_language: rlang.value },
    rlang.value ? `✓ Stories will be told in ${langName(rlang.value)}` : "✓ Stories follow the language you write in");
  const ulang = $("#prefs-ui-lang");
  if (ulang) ulang.onchange = () => setMenuLanguage(ulang.value);
  document.querySelectorAll("#page-preferences .chip-edit").forEach((ed) => {
    const form = ed.querySelector(".chip-add"), input = form.querySelector("input"), k = ed.dataset.key;
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const v = input.value.trim(); if (!v) { input.focus(); return; }
      const cur = (state.uprefs && state.uprefs[k]) || [];
      if (cur.some((x) => x.toLowerCase() === v.toLowerCase())) { showToast(`“${v}” is already there`); input.select(); return; }
      await savePrefsPatch({ [k]: [...cur, v] }, `Added “${v}”`);
      input.value = ""; input.focus();
    });
  });
  on("#prefs-blur", () => savePrefsPatch({ blur_nsfw: !(state.uprefs && state.uprefs.blur_nsfw !== false) }));
  on("#prefs-auto-art", () => {
    const next = !(state.uprefs && state.uprefs.auto_art !== false);
    savePrefsPatch({ auto_art: next }, next ? "New characters and stories get painted art" : "Auto-painting is off");
  });
  on("#prefs-paint-missing", () => paintMissing());
  on("#prefs-repaint-covers", () => repaintCovers());
  // check-ins
  on("#prefs-checkins-on", () => toggleCheckins());
  document.querySelectorAll("#prefs-checkin-after [data-after]").forEach((b) => {
    b.onclick = () => savePrefsPatch({ checkin_after: b.dataset.after, ..._tzPatch() }, `Check-ins come after ${CHECKIN_AFTER_LABEL[b.dataset.after]}`);
  });
  ["#prefs-quiet-start", "#prefs-quiet-end"].forEach((sel) => { const el = $(sel); if (el) el.onchange = () => saveQuietHours(); });
  on("#prefs-checkin-notify", () => toggleCheckinNotify());
  on("#prefs-push-test", () => testPush());
  on("#prefs-push-preview", () => savePrefsPatch({ push_preview: !(state.uprefs && state.uprefs.push_preview) },
    !(state.uprefs && state.uprefs.push_preview) ? "Notifications will show the message itself" : "Notifications will say who checked in, not what they wrote"));
  on("#prefs-checkin-now", () => tryCheckinNow());
  // privacy & lock
  on("#prefs-cover", () => savePrefsPatch({ privacy_cover: !(state.uprefs && state.uprefs.privacy_cover) },
    !(state.uprefs && state.uprefs.privacy_cover) ? "Privacy cover on — press Esc twice to cover the screen" : "Privacy cover off"));
  on("#prefs-discreet", () => savePrefsPatch({ discreet_title: !(state.uprefs && state.uprefs.discreet_title) }));
  on("#prefs-lock-setup", () => openLockModal("set"));
  on("#prefs-lock-change", () => openLockModal("change"));
  on("#prefs-lock-disable", () => openLockModal("disable"));
  on("#prefs-lock-now", () => engageLock());
  const idle = $("#prefs-lock-idle");
  if (idle) idle.addEventListener("change", async () => {
    try { state.lock = { ...(await api.lockIdle(+idle.value)), locked: false }; startLockWatch(); renderPrivacyPrefs(); showToast(`Locks after ${_idleLabel(state.lock.idle)} away`); }
    catch (e) { showToast("⚠️ " + e.message); }
  });
  on("#lk-save", saveLockModal);
  on("#lk-cancel", () => $("#lock-modal").classList.add("hidden"));
  ["#lk-pin", "#lk-pin2", "#lk-pass"].forEach((sel) => { const el = $(sel); if (el) el.addEventListener("keydown", (e) => { if (e.key === "Enter") saveLockModal(); }); });
  bindModal("#lock-modal", ["#lk-cancel"]);
  // account
  on("#prefs-delete", openDeleteAccount);
  on("#del-cancel", () => $("#delete-modal").classList.add("hidden"));
  on("#del-export", exportEverything);
  on("#del-go", confirmDeleteAccount);
  const dc = $("#del-confirm"), dp = $("#del-pass");
  const syncDel = () => { $("#del-go").disabled = !(dp.value && dc.value.trim().toUpperCase() === "DELETE"); };
  if (dc) dc.addEventListener("input", syncDel);
  if (dp) dp.addEventListener("input", syncDel);
  bindModal("#delete-modal", ["#del-cancel"]);
  wirePrivacy();
  applyStorySize(); applyMotion(); applyHoverActions(); applyUserPrefs();
}

function wireShell() {
  window.addEventListener("hashchange", renderRoute);
  wireSheet();
  wireKeyboard();
  wireAdultArt();
  document.addEventListener("click", (e) => {
    const pop = $("#recall-pop");
    if (pop && !pop.classList.contains("hidden") && !pop.contains(e.target) && !e.target.closest(".recall-spark")) closeRecallPop();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeRecallPop(); });
  window.addEventListener("pagehide", () => flushMemForgets(true));
  const st = $("#ai-status"); if (st) st.onclick = () => navigate("#/preferences/model");
  const who = $("#account-who"); if (who) who.onclick = (e) => { e.stopPropagation(); toggleAccountMenu(); };
  const na = $("#nav-admin"); if (na) na.onclick = () => openAdmin();
  const menu = $("#account-menu");
  if (menu) menu.addEventListener("click", (e) => { if (e.target.closest("button")) closeAccountMenu(); });
  document.addEventListener("click", (e) => {
    const m = $("#account-menu");
    if (m && !m.classList.contains("hidden") && !m.contains(e.target) && !e.target.closest("#account-who")) closeAccountMenu();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeAccountMenu(); closeMoreSheet(); } });
  wirePreferences();
}

// --- Scene mode: a visual-novel view (big portrait + caption) over the chat ---
function sceneOn() { const p = $("#chat-pane"); return !!(p && p.classList.contains("scene-on")); }
function setSceneMode(on) {
  const pane = $("#chat-pane"); if (!pane) return;
  if (on && !state.story) return;
  pane.classList.toggle("scene-on", on);
  const st = $("#scene-stage"); if (st) { st.classList.toggle("hidden", !on); st.setAttribute("aria-hidden", on ? "false" : "true"); }
  const msgs = $("#messages"); if (msgs && state.story) msgs.classList.toggle("hidden", on);
  const b = $("#scene-btn"); if (b) b.setAttribute("aria-checked", on ? "true" : "false");
  if (on) renderScene();
}
function toggleSceneMode() { setSceneMode(!sceneOn()); }
function renderScene() {
  if (!sceneOn() || !state.story) return;
  const msgs = state.story.messages || [];
  let last = null;
  for (let i = msgs.length - 1; i >= 0; i--) { if (msgs[i].role === "assistant") { last = msgs[i]; break; } }
  if (!last) last = msgs[msgs.length - 1] || null;
  const speaker = (last && last.role === "assistant" && isGroupStory()) ? (msgCharacter(last) || currentCharacter()) : currentCharacter();
  const bg = $("#scene-bg");
  const sbg = bgUrl(state.story);
  if (sbg) { bg.style.background = ""; bg.style.backgroundImage = `url("${encodeURI(sbg)}")`; }
  else if (speaker && speaker.avatar_image) { bg.style.background = ""; bg.style.backgroundImage = `url("${encodeURI(speaker.avatar_image)}")`; }
  else { bg.style.backgroundImage = ""; bg.style.background = "radial-gradient(90% 80% at 50% 8%, color-mix(in srgb, var(--accent) 22%, var(--bg)), var(--bg))"; }
  const pt = $("#scene-portrait");
  pt.className = "scene-portrait"; pt.textContent = "";
  pt.style.backgroundImage = `url("${speaker && speaker.avatar_image ? encodeURI(portraitSrc(speaker)) : portraitSrc(speaker || {})}")`;
  const cap = $("#scene-caption");
  if (!last) { cap.innerHTML = `<div class="body">Say or do something to begin.</div>`; return; }
  const nm = last.role === "assistant" ? (last.name || (speaker && speaker.name) || "") : "You";
  cap.innerHTML = (nm ? `<div class="who">${escapeHtml(nm)}</div>` : "") + `<div class="body">${formatContent(last.content)}</div>`;
}
function wireScene() { const b = $("#scene-btn"); if (b) b.onclick = toggleSceneMode; }

// --- Command palette (Ctrl/Cmd+K): jump to any story, character, or action ---
let _cmdkItems = [], _cmdkSel = 0;
// Everything is reachable from here: every page and tab, every global action,
// the open story's tools, and (below) every story and character by name.
function _cmdkActions() {
  const go = (h) => () => navigate(h);
  const A = [
    { icon: "🏠", title: "Home", sub: "Go to", run: go("#/home") },
    { icon: "📖", title: "Stories", sub: "Go to", run: go("#/stories") },
    { icon: "🎭", title: "Characters", sub: "Go to", run: go("#/characters") },
    { icon: "🙂", title: "Personas", sub: "Go to", run: go("#/characters/personas") },
    { icon: "👪", title: "Groups", sub: "Go to", run: go("#/characters/groups") },
    { icon: "🏰", title: "Worlds", sub: "Go to", run: go("#/worlds") },
    { icon: "📦", title: "Items", sub: "Go to", run: go("#/worlds/items") },
    { icon: "📍", title: "Places", sub: "Go to", run: go("#/worlds/places") },
    { icon: "🃏", title: "Rule cards", sub: "Go to", run: go("#/worlds/rules") },
    { icon: "🌐", title: "Community", sub: "Go to", run: go("#/community") },
    { icon: "⚙️", title: "Preferences", sub: "Go to", run: go("#/preferences") },
    { icon: "🎨", title: "Appearance — theme & palette", sub: "Preferences", run: go("#/preferences/appearance") },
    { icon: "🛡️", title: "Content & limits — intensity, lines, veils, pacing", sub: "Preferences", run: go("#/preferences/content") },
    { icon: "🔒", title: "Privacy & lock — PIN, privacy cover, discreet title", sub: "Preferences", run: go("#/preferences/privacy") },
    { icon: "📦", title: "Export everything", sub: "Download all your data", run: () => exportEverything() },
    ...(state.lock && state.lock.enabled ? [{ icon: "🔒", title: "Lock now", sub: "App lock", run: () => engageLock() }] : []),
    { icon: "🔊", title: "Voice — read aloud & voice library", sub: "Preferences", run: go("#/preferences/voice") },
    { icon: "🧠", title: "Model & AI status", sub: "Preferences", run: go("#/preferences/model") },
    { icon: "🌗", title: "Switch theme (system / dark / light)", sub: "Action", run: () => cycleTheme() },
    { icon: state.tts ? "🔇" : "🔈", title: state.tts ? "Stop reading replies aloud" : "Read replies aloud", sub: "Action", run: () => setTts(!state.tts) },
    ...(state.story && state.callsOn && currentCharacter() && !isGroupStory() && callSupported()
      ? [{ icon: "📞", title: `Call ${currentCharacter().name}`, sub: "Voice call", run: () => startCall() }] : []),
    { icon: "📖", title: "New story…", sub: "Action", run: () => openNewStory() },
    { icon: "➕", title: "New character", sub: "Action", run: () => openCreator() },
    { icon: "👥", title: "New group scene", sub: "Action", run: () => openGroupModal() },
    { icon: "🙂", title: "New persona", sub: "Action", run: () => openPersonaModal(null) },
    { icon: "🏰", title: "New world", sub: "Action", run: () => openLoreModal(null) },
    { icon: "📦", title: "New item", sub: "Action", run: () => openItemModal(null) },
    { icon: "📍", title: "New place", sub: "Action", run: () => openLocationModal(null) },
    { icon: "⬇", title: "Import from other apps", sub: "Characters, worlds and chats from SillyTavern, Chub, JanitorAI, Character.AI", run: () => openImport() },
    { icon: "💾", title: "Download a backup", sub: "Action", run: () => window.open("/api/backup" + tokenQ(), "_blank") },
    { icon: "⌨️", title: "Keyboard shortcuts", sub: "Help", run: () => showShortcuts() },
    { icon: "❓", title: "Help & guide", sub: "Help", run: () => window.open("/help", "_blank", "noopener") },
    { icon: "🛡️", title: "Safety & support", sub: "Help", run: () => window.open("/safety", "_blank", "noopener") },
  ];
  if (state.supportOn) A.push({ icon: "💜", title: "Support LANTERN", sub: "Help", run: () => window.open("/donate", "_blank", "noopener") });
  if (state.imagesEnabled) A.splice(8, 0, { icon: "🖼️", title: "Images", sub: "Go to", run: go("#/images") });
  if (state.accounts && state.me) {
    A.push({ icon: "👤", title: "Your profile", sub: "Account", run: () => openProfile() });
    A.push({ icon: "🔔", title: "Notifications", sub: "Account", run: () => openNotifications() });
    A.push({ icon: "🔍", title: "Find people", sub: "Account", run: () => openPeople() });
    if (state.me.role === "admin") {
      A.push({ icon: "🛠️", title: "Admin dashboard", sub: "Account", run: () => openAdmin() });
      A.push({ icon: "🎟️", title: "Invite a tester", sub: "Account", run: () => createInviteFlow() });
    }
    A.push({ icon: "⎋", title: "Log out", sub: "Account", run: async () => { try { await api.logout(); } catch {} location.reload(); } });
  }
  if (state.story) {
    A.unshift(
      { icon: "📑", title: "Story context", sub: "This story", run: () => toggleContext() },
      { icon: "🃏", title: "Play a rule card", sub: "This story", run: () => openDeck() },
      { icon: "🎬", title: "Toggle scene mode", sub: "This story", run: () => toggleSceneMode() },
      { icon: "⚙", title: "Story settings", sub: "This story", run: () => openSettings() },
      { icon: "🧠", title: "Memories", sub: "This story", run: () => openMemoryModal() },
      { icon: "🎯", title: "Objectives", sub: "This story", run: () => openObjectivesModal() },
      { icon: "🌿", title: "Branches", sub: "This story", run: () => openBranchModal() },
      { icon: "📓", title: "Save chapter", sub: "This story", run: () => { const b = $("#chapter-btn"); if (b) b.click(); } },
    );
  }
  return A;
}
function _cmdkIndex() {
  const items = _cmdkActions().map((a) => ({ icon: a.icon, title: a.title, sub: a.sub || "Action", run: a.run }));
  (state.characters || []).forEach((ch) =>
    items.push({ icon: ch.avatar_image ? "🎭" : (ch.avatar || "🎭"), title: ch.name, sub: "Character · open profile", run: () => navigate("#/character/" + encodeURIComponent(ch.id)) }));
  (state.characters || []).forEach((ch) =>
    items.push({ icon: "🧠", title: `${ch.name}'s memory`, sub: "Memory · what they remember", run: () => navigate("#/memory/" + encodeURIComponent(ch.id)) }));
  (state.stories || []).forEach((s) =>
    items.push({ icon: "💬", title: s.title || "Untitled", sub: (s.character_name ? s.character_name + " · " : "") + "Open story", run: () => openStory(s.id) }));
  (state.personas || []).forEach((p) => items.push({ icon: "🙂", title: p.name, sub: "Persona · edit", run: () => openPersonaModal(p) }));
  (state.groups || []).forEach((g) => items.push({ icon: "👥", title: g.name, sub: "Group · edit", run: () => openSGroupModal(g) }));
  (state.lorebooks || []).forEach((b) => items.push({ icon: "🏰", title: b.name, sub: "World · open", run: () => openLoreModal(b) }));
  (state.locations || []).forEach((l) => items.push({ icon: "📍", title: l.name, sub: "Place · edit", run: () => openLocationModal(l) }));
  (state.items || []).forEach((it) => items.push({ icon: itemEmoji(it.type), title: it.name, sub: "Item · edit", run: () => openItemModal(it) }));
  (state.rulecards || []).filter((c) => !c.builtin).forEach((c) => items.push({ icon: c.icon || "🃏", title: c.name, sub: "Rule card · edit", run: () => openRuleModal(c) }));
  return items;
}
function renderCmdk(q) {
  q = (q || "").trim().toLowerCase();
  let items = _cmdkIndex();
  if (q) {
    // Best match first: the title starts with it, then a word in the title
    // does, then the title has it anywhere, then only the subtitle does.
    const rank = (it) => {
      const t = it.title.toLowerCase();
      if (t === q) return -1;
      if (t.startsWith(q)) return 0;
      if (t.split(/[\s\-–—·(]+/).some((w) => w.startsWith(q))) return 1;
      if (t.includes(q)) return 2;
      return it.sub.toLowerCase().includes(q) ? 3 : 9;
    };
    items = items.map((it, i) => ({ it, i, r: rank(it) })).filter((x) => x.r < 9)
      .sort((a, b) => a.r - b.r || a.i - b.i).map((x) => x.it);
  }
  items = items.slice(0, 40);
  _cmdkItems = items;
  if (_cmdkSel >= items.length) _cmdkSel = 0;
  const list = $("#cmdk-list");
  list.innerHTML = items.length
    ? items.map((it, i) => `<div class="cmdk-item${i === _cmdkSel ? " sel" : ""}" data-i="${i}"><span class="ci">${escapeHtml(it.icon)}</span><span class="ct">${escapeHtml(it.title)}</span><span class="cs">${escapeHtml(it.sub)}</span></div>`).join("")
    : `<div class="cmdk-empty">No matches.</div>`;
  list.querySelectorAll(".cmdk-item").forEach((el) => {
    el.onclick = () => runCmdk(+el.dataset.i);
    el.onmousemove = () => { if (_cmdkSel !== +el.dataset.i) { _cmdkSel = +el.dataset.i; _markCmdk(); } };
  });
}
function _markCmdk() {
  const list = $("#cmdk-list");
  list.querySelectorAll(".cmdk-item").forEach((el, i) => el.classList.toggle("sel", i === _cmdkSel));
  const sel = list.querySelector(".cmdk-item.sel"); if (sel) sel.scrollIntoView({ block: "nearest" });
}
function runCmdk(i) { const it = _cmdkItems[i]; if (!it) return; closeCmdK(); try { it.run(); } catch (e) {} }
function openCmdK() {
  const m = $("#cmdk"); if (!m) return;
  _cmdkSel = 0; m.classList.remove("hidden");
  const inp = $("#cmdk-input"); inp.value = ""; renderCmdk(""); setTimeout(() => inp.focus(), 0);
}
function closeCmdK() { const m = $("#cmdk"); if (m) m.classList.add("hidden"); }
function wireCmdK() {
  const inp = $("#cmdk-input"); if (!inp) return;
  inp.addEventListener("input", () => { _cmdkSel = 0; renderCmdk(inp.value); });
  inp.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); _cmdkSel = Math.min(_cmdkSel + 1, _cmdkItems.length - 1); _markCmdk(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); _cmdkSel = Math.max(_cmdkSel - 1, 0); _markCmdk(); }
    else if (e.key === "Enter") { e.preventDefault(); runCmdk(_cmdkSel); }
    else if (e.key === "Escape") { e.preventDefault(); closeCmdK(); }
  });
  const m = $("#cmdk");
  if (m) m.addEventListener("click", (e) => { if (e.target === m) closeCmdK(); });
}

// First-run welcome — shown once to brand-new users (no stories yet).
function maybeWelcome() {
  try { if (localStorage.getItem("rp-welcomed")) return; } catch (e) { return; }
  if ((state.stories || []).length) { try { localStorage.setItem("rp-welcomed", "1"); } catch (e) {} return; }
  const m = $("#welcome-modal"); if (!m) return;
  m.classList.remove("hidden");
  try { localStorage.setItem("rp-welcomed", "1"); } catch (e) {}
}

async function openRelModal() {
  if (!state.story) return;
  let rel;
  try { rel = await api.relationship(state.story.id); }
  catch (e) { showToast("⚠️ " + e.message); return; }
  state.story.relationship = { affinity: rel.affinity, status: rel.status, updated: rel.updated,
                               history: rel.history, last_delta: rel.last_delta };
  $("#rel-char-name").textContent = (currentCharacter() || {}).name || state.story.character_name || "the character";
  $("#rel-aff").value = rel.affinity || 0;
  $("#rel-aff-val").textContent = rel.affinity || 0;
  $("#rel-band").textContent = rel.band || affinityBand(rel.affinity);
  $("#rel-status").value = rel.status || "";
  const last = (rel.history || [])[(rel.history || []).length - 1];
  $("#rel-reason").textContent = (last && last.reason) ? `Last shift: ${last.reason}` : "";
  $("#rel-modal").classList.remove("hidden");
}

async function saveRelFromModal() {
  if (!state.story) return;
  const affinity = parseInt($("#rel-aff").value, 10);
  const status = $("#rel-status").value.trim();
  try {
    const rel = await api.setRelationship(state.story.id, { affinity, status });
    state.story.relationship = { affinity: rel.affinity, status: rel.status,
                                 updated: rel.updated, history: rel.history };
    $("#rel-modal").classList.add("hidden");
    renderRelBadge();
    renderContextHud();   // the Story panel's summary shows the bond too
    showToast("💗 Relationship updated");
  } catch (e) { showToast("⚠️ " + e.message); }
}

// ---------- objectives (story goals / quests) ----------
const OBJ_ICON = { active: "⬜", done: "✅", failed: "❌" };
const OBJ_NEXT = { active: "done", done: "failed", failed: "active" };

async function openObjectivesModal() {
  if (!state.story) return;
  await renderObjectives();
  $("#objectives-modal").classList.remove("hidden");
  $("#obj-add-input").focus();
}

async function renderObjectives() {
  let data;
  try { data = await api.objectives(state.story.id); }
  catch (e) { showToast("⚠️ " + e.message); return; }
  state.story.objectives = data.objectives || [];
  renderContextHud();     // the Story panel's summary shows the current goal
  const box = $("#obj-list"); box.innerHTML = "";
  if (!state.story.objectives.length) {
    box.innerHTML = `<div class="hint">No goals yet. Add one above to give the story direction.</div>`;
    return;
  }
  const rank = { active: 0, done: 1, failed: 2 };
  const ordered = state.story.objectives.slice().sort((a, b) =>
    ((rank[a.status] || 0) - (rank[b.status] || 0)) || ((a.created || 0) - (b.created || 0)));
  for (const o of ordered) {
    const row = document.createElement("div");
    row.className = "mem-row obj-" + (o.status || "active");
    const toggle = document.createElement("button");
    toggle.className = "obj-status"; toggle.textContent = OBJ_ICON[o.status] || "⬜";
    toggle.title = `Status: ${o.status || "active"} — click to cycle`;
    toggle.onclick = () => cycleObjective(o);
    row.appendChild(toggle);
    const text = document.createElement("div");
    text.className = "mem-text obj-text"; text.textContent = o.text;
    row.appendChild(text);
    const acts = document.createElement("div"); acts.className = "mem-acts";
    const mk = (label, title, fn, cls) => {
      const b = document.createElement("button");
      b.className = "act " + (cls || ""); b.textContent = label; b.title = title; b.onclick = fn; return b;
    };
    acts.appendChild(mk("✎", "Edit", () => editObjective(o, row)));
    acts.appendChild(mk("🗑", "Delete", () => deleteObjectiveItem(o), "del"));
    row.appendChild(acts);
    box.appendChild(row);
  }
}

async function cycleObjective(o) {
  const next = OBJ_NEXT[o.status || "active"] || "active";
  try { await api.updateObjective(state.story.id, o.id, { status: next }); await renderObjectives(); }
  catch (e) { showToast("⚠️ " + e.message); }
}

function editObjective(o, row) {
  if (row.querySelector(".mem-edit")) return;
  const textEl = row.querySelector(".obj-text");
  const acts = row.querySelector(".mem-acts");
  const input = document.createElement("input");
  input.className = "mem-edit"; input.type = "text"; input.value = o.text;
  textEl.replaceWith(input);
  if (acts) acts.classList.add("hidden");
  input.focus();
  const commit = async () => {
    const t = input.value.trim();
    if (!t) { renderObjectives(); return; }
    try { await api.updateObjective(state.story.id, o.id, { text: t }); } catch (e) { showToast("⚠️ " + e.message); }
    renderObjectives();
  };
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); commit(); }
    else if (e.key === "Escape") { e.preventDefault(); renderObjectives(); }
  });
}

async function deleteObjectiveItem(o) {
  if (!confirm("Delete this objective?")) return;
  try {
    const r = await api.deleteObjective(state.story.id, o.id);
    if (!r.ok) throw new Error("server " + r.status);
    await renderObjectives();
  } catch (e) { showToast("⚠️ " + e.message); }
}

async function refreshVaultStatus() {
  const el = $("#s-vault-status"); if (!el) return;
  try {
    const v = await api.vault();
    el.textContent = v.enabled
      ? `Vault: ${v.dir} · ${v.indexed} passage(s) indexed (embed: ${v.embed_model}).`
      : "No vault configured — set RP_VAULT_DIR to your Obsidian vault and restart the app.";
  } catch { /* leave the default hint */ }
}

// ---------- settings drawer ----------
// The "Items in this story" picker: items in the story's world (or global) with a
// checkbox each; checked ones become the story's always-on inventory.
function renderStoryItemsPicker() {
  const box = $("#s-items"); if (!box) return;
  box.innerHTML = "";
  const allBtn = $("#s-items-all");
  const story = state.story; if (!story) return;
  const world = (story.world || "").trim();
  const avail = (state.items || []).filter((it) => !it.world || !world || it.world === world);
  if (!avail.length) {
    box.innerHTML = `<div class="hint">No items yet — create some in the sidebar, then attach them here.</div>`;
    if (allBtn) allBtn.style.display = "none";
    return;
  }
  const sel = new Set(story.item_ids || []);
  for (const it of avail) {
    const lab = document.createElement("label");
    lab.className = "group-member";
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.value = it.id; cb.checked = sel.has(it.id); cb.style.width = "auto";
    cb.addEventListener("change", _updateStoryItemsAllLabel);
    lab.appendChild(cb);
    lab.appendChild(document.createTextNode(" " + (it.name || "item") + (it.type ? ` (${it.type})` : "")));
    box.appendChild(lab);
  }
  if (allBtn) { allBtn.style.display = ""; _updateStoryItemsAllLabel(); }
}
function _updateStoryItemsAllLabel() {
  const allBtn = $("#s-items-all"); if (!allBtn) return;
  const boxes = [...document.querySelectorAll("#s-items input[type=checkbox]")];
  const allChecked = boxes.length > 0 && boxes.every((cb) => cb.checked);
  allBtn.textContent = allChecked ? "Clear all" : "Select all";
}
function toggleAllStoryItems() {
  const boxes = [...document.querySelectorAll("#s-items input[type=checkbox]")];
  const allChecked = boxes.length > 0 && boxes.every((cb) => cb.checked);
  boxes.forEach((cb) => { cb.checked = !allChecked; });
  _updateStoryItemsAllLabel();
}

// The "Places in this story" picker: locations in the story's world (or global),
// checked ones become the story's always-on places.
function renderStoryLocationsPicker() {
  const box = $("#s-locations"); if (!box) return;
  box.innerHTML = "";
  const allBtn = $("#s-locations-all");
  const story = state.story; if (!story) return;
  const world = (story.world || "").trim();
  const avail = (state.locations || []).filter((l) => !l.world || !world || l.world === world);
  if (!avail.length) {
    box.innerHTML = `<div class="hint">No places yet — create some (＋ Places in the sidebar), then attach them here.</div>`;
    if (allBtn) allBtn.style.display = "none";
    return;
  }
  const sel = new Set(story.location_ids || []);
  for (const l of avail) {
    const lab = document.createElement("label");
    lab.className = "group-member";
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.value = l.id; cb.checked = sel.has(l.id); cb.style.width = "auto";
    cb.addEventListener("change", _updateStoryLocationsAllLabel);
    lab.appendChild(cb);
    lab.appendChild(document.createTextNode(" " + (l.name || "place") + (l.type ? ` (${l.type})` : "")));
    box.appendChild(lab);
  }
  if (allBtn) { allBtn.style.display = ""; _updateStoryLocationsAllLabel(); }
}
function _updateStoryLocationsAllLabel() {
  const allBtn = $("#s-locations-all"); if (!allBtn) return;
  const boxes = [...document.querySelectorAll("#s-locations input[type=checkbox]")];
  allBtn.textContent = (boxes.length > 0 && boxes.every((cb) => cb.checked)) ? "Clear all" : "Select all";
}
function toggleAllStoryLocations() {
  const boxes = [...document.querySelectorAll("#s-locations input[type=checkbox]")];
  const allChecked = boxes.length > 0 && boxes.every((cb) => cb.checked);
  boxes.forEach((cb) => { cb.checked = !allChecked; });
  _updateStoryLocationsAllLabel();
}

async function openSettings() {
  if (!state.story) return;
  const model = state.modelLocked ? state.model : (state.story.model || state.model || "");
  const preset = (await api.presets(model)).settings;
  const s = { ...preset, ...(state.story.settings || {}) };
  const modelSel = $("#s-model");
  modelSel.innerHTML = $("#model-select").innerHTML;
  modelSel.value = model;
  modelSel.disabled = !!state.modelLocked;   // pinned by the host — no switching
  const perSel = $("#s-persona");
  perSel.innerHTML = `<option value="">None</option>` + state.personas.map((p) => `<option value="${p.id}">${escapeHtml(p.name)}</option>`).join("");
  perSel.value = state.story.persona_id || "";
  const set = (id, v) => { $(id).value = v; };
  set("#s-temp", s.temperature); $("#s-temp-val").textContent = (+s.temperature).toFixed(2);
  set("#s-ctx", s.num_ctx); $("#s-ctx-val").textContent = s.num_ctx;
  set("#s-pred", s.num_predict); $("#s-pred-val").textContent = s.num_predict;
  set("#s-minp", s.min_p); set("#s-topp", s.top_p); set("#s-topk", s.top_k);
  set("#s-reppen", s.repeat_penalty); set("#s-repn", s.repeat_last_n);
  $("#s-embed").value = s.embed_model || "nomic-embed-text";
  $("#s-worldmem").checked = s.world_memory !== false;   // default on
  refreshVaultStatus();
  $("#s-inner").checked = !!s.inner_monologue;
  $("#s-automem").checked = s.auto_memory !== false;   // default on
  $("#s-autorel").checked = s.auto_relationship !== false;  // default on
  $("#s-autoobj").checked = s.auto_objectives !== false;    // default on
  $("#s-style").value = s.style || "";
  $("#s-length").value = s.length || "";
  _fillLangSelect($("#s-lang"), "Use my default" + (state.uprefs && state.uprefs.reply_language ? ` (${langName(state.uprefs.reply_language)})` : " (automatic)"));
  $("#s-lang").value = s.reply_language || "";
  $("#s-varyopenings").checked = s.vary_openings !== false; // default on
  $("#s-scene").value = state.story.scene || "";
  $("#s-lines").value = state.story.lines || "";
  $("#s-veils").value = state.story.veils || "";
  $("#s-ask_first").value = state.story.ask_first || "";
  $("#s-intensity").value = state.story.intensity || "";
  $("#s-pacing").value = state.story.pacing || "";
  $("#s-off-record").checked = !!state.story.off_record;
  const ex = document.querySelector('#s-intensity option[value="explicit"]');
  if (ex) ex.disabled = !!(state.uprefs && state.uprefs.content_allowed === false);
  const sint = $("#s-intensity");
  if (sint) { sint.disabled = ageHeld(); sint.title = ageHeld() ? "Non-sexual only while an admin reviews this account" : ""; }
  $("#s-tags").value = (state.story.tags || []).join(", ");
  $("#s-world").value = state.story.world || "";
  renderStoryItemsPicker();
  renderStoryLocationsPicker();
  _populateTtsVoices();
  renderBgPreview();
  $("#s-ban").value = s.ban_phrases || "";
  $("#s-preset-name").value = "";
  await loadSamplerPresets();
  $("#settings-modal").classList.remove("hidden");
}

// The sampler knobs a story / preset / character-default can carry (read from
// the settings-drawer inputs). Kept in one place so Save settings and Save
// preset stay in sync.
function currentSamplerInputs() {
  return {
    temperature: parseFloat($("#s-temp").value), num_ctx: parseInt($("#s-ctx").value),
    num_predict: parseInt($("#s-pred").value), min_p: parseFloat($("#s-minp").value),
    top_p: parseFloat($("#s-topp").value), top_k: parseInt($("#s-topk").value),
    repeat_penalty: parseFloat($("#s-reppen").value), repeat_last_n: parseInt($("#s-repn").value),
    inner_monologue: $("#s-inner").checked, ban_phrases: $("#s-ban").value,
  };
}

// Push a settings bundle onto the drawer inputs (only keys it actually carries).
function applySamplerSettings(s) {
  s = s || {};
  if (s.temperature != null) { $("#s-temp").value = s.temperature; $("#s-temp-val").textContent = (+s.temperature).toFixed(2); }
  if (s.num_ctx != null) { $("#s-ctx").value = s.num_ctx; $("#s-ctx-val").textContent = s.num_ctx; }
  if (s.num_predict != null) { $("#s-pred").value = s.num_predict; $("#s-pred-val").textContent = s.num_predict; }
  if (s.min_p != null) $("#s-minp").value = s.min_p;
  if (s.top_p != null) $("#s-topp").value = s.top_p;
  if (s.top_k != null) $("#s-topk").value = s.top_k;
  if (s.repeat_penalty != null) $("#s-reppen").value = s.repeat_penalty;
  if (s.repeat_last_n != null) $("#s-repn").value = s.repeat_last_n;
  if (s.inner_monologue != null) $("#s-inner").checked = !!s.inner_monologue;
  if (s.ban_phrases != null) $("#s-ban").value = s.ban_phrases;
}

async function loadSamplerPresets(selectId) {
  try { state.samplerPresets = await api.samplerPresets(); } catch { state.samplerPresets = []; }
  const sel = $("#s-preset-list");
  sel.innerHTML = `<option value="">— choose —</option>` +
    state.samplerPresets.map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`).join("");
  if (selectId) sel.value = selectId;
}

async function saveSettings() {
  const settings = {
    ...currentSamplerInputs(),
    embed_model: $("#s-embed").value.trim() || "nomic-embed-text",
    world_memory: $("#s-worldmem").checked,
    auto_memory: $("#s-automem").checked, auto_relationship: $("#s-autorel").checked,
    auto_objectives: $("#s-autoobj").checked,
    style: $("#s-style").value, length: $("#s-length").value, vary_openings: $("#s-varyopenings").checked,
    reply_language: $("#s-lang").value,
  };
  const tags = [...new Set($("#s-tags").value.split(",").map((t) => t.trim()).filter(Boolean))];
  const item_ids = [...document.querySelectorAll("#s-items input[type=checkbox]:checked")].map((cb) => cb.value);
  const location_ids = [...document.querySelectorAll("#s-locations input[type=checkbox]:checked")].map((cb) => cb.value);
  const patch = { model: $("#s-model").value, persona_id: $("#s-persona").value || null, settings, scene: $("#s-scene").value, tags, world: $("#s-world").value.trim(), item_ids, location_ids };
  state.story = await api.storyMeta(state.story.id, patch);
  $("#settings-modal").classList.add("hidden");
  updateHeader();
  refreshStories();
}

// ---------- models ----------
// The sidebar's live AI card: green when the model is up and loaded, amber when
// it's asleep (your next message wakes it, which takes a moment) or waking right
// now, red when it can't be reached. Tapping it opens Preferences › Model.
let _aiState = "unknown";
function setAiStatus(st, sub) {
  if (st === true) st = "online"; else if (st === false) st = "offline";
  _aiState = st;
  const el = $("#ai-status");
  if (el) {
    ["online", "asleep", "waking", "offline"].forEach((k) => el.classList.toggle(k, k === st));
    el.title = sub + " — open Preferences › Model";
  }
  const s = $("#ai-status-sub"); if (s) s.textContent = sub;
  const ps = $("#prefs-model-status"); if (ps) { ps.textContent = sub; ps.dataset.state = st; }
  const cd = $("#chat-dot"); if (cd) { cd.className = "chat-dot " + st; cd.title = sub; }
}
const _modelName = (m) => String(m || "").replace(/:latest$/, "");
// Whoever runs this LANTERN (single-user mode, or the admin of a hosted one) sees
// what to fix when the AI is down; testers see plain words.
function _isOperator() { return !state.accounts || !!(state.me && state.me.role === "admin"); }
function renderOfflineBanner(res) {
  const b = $("#ollama-banner"); if (!b) return;
  b.classList.toggle("hidden", !!res.ok);
  if (res.ok) return;
  const text = $("#ollama-banner-text"), retry = $("#retry-ollama");
  if (!state.accounts) {
    if (text) text.innerHTML = `⚠️ Can't reach Ollama. Install it and make sure it's running (<code>ollama serve</code>), then`;
    if (retry) retry.textContent = "retry";
  } else if (_isOperator()) {
    if (text) text.innerHTML = `⚠️ The server can't reach the AI. Check the pod and Tailscale (on the pod: <code>bash /root/lantern-pod/pod_watchdog.sh status</code>), then`;
    if (retry) retry.textContent = "check again";
  } else {
    if (text) text.textContent = "The storyteller is offline right now. Your stories are safe, and chats will work again soon.";
    if (retry) retry.textContent = "Try again";
  }
}
function applyAiStatus(res) {
  const t = $("#ai-status-title"); if (t) t.textContent = res.backend === "openai" ? "Cloud AI" : "Local AI";
  if (!res.ok) { setAiStatus("offline", _isOperator() ? "Offline · can't reach the model" : "Offline · back soon"); return; }
  if (!res.models || !res.models.length) { setAiStatus("offline", _isOperator() ? "Model not found" : "Not ready yet"); return; }
  if (_aiState === "waking") return;           // a reply is loading it right now
  const model = state.model || res.locked || res.models[0];
  if (Array.isArray(res.loaded) && !res.loaded.some((m) => _modelName(m) === _modelName(model))) {
    setAiStatus("asleep", "Asleep · wakes on your next message");
    return;
  }
  setAiStatus("online", "Running · " + _modelName(model));
}
// A reply is starting: if the model was asleep, say it's waking up; the first
// token means it's awake.
function noteModelBusy() { if (_aiState === "asleep") setAiStatus("waking", "Waking up · first reply takes a moment"); }
function noteModelReplied() { if (_aiState === "waking" || _aiState === "asleep") setAiStatus("online", "Running · " + _modelName(state.model)); }
function noteModelDone() { if (_aiState === "waking") { _aiState = "unknown"; pollAiStatus(); } }

let _modelsSig = "", _aiPoll = null;
async function pollAiStatus() {
  let res;
  try { res = await api.models(); } catch (e) { setAiStatus("offline", "Offline · can't reach the server"); return; }
  if (JSON.stringify([res.ok, res.models, res.locked]) !== _modelsSig) await refreshModels(res);
  else applyAiStatus(res);
}
function startAiPolling() {
  if (_aiPoll) return;
  _aiPoll = setInterval(() => { if (document.visibilityState === "visible" && !state.streaming) pollAiStatus(); }, 60000);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && !state.streaming) pollAiStatus(); });
}

async function refreshModels(pre) {
  const res = pre || await api.models();
  _modelsSig = JSON.stringify([res.ok, res.models, res.locked]);
  renderOfflineBanner(res);
  const sel = $("#model-select");
  sel.innerHTML = "";
  if (!res.ok || !res.models.length) {
    sel.innerHTML = `<option value="">— no models —</option>`;
    state.model = null;
    $("#model-hint").textContent = !_isOperator()
      ? (res.ok ? "The storyteller isn't ready yet." : "The storyteller is offline right now.")
      : (res.ok ? "Model not found — build my-roleplayer (see TRAINING.md) or set RP_MODEL." : "Ollama offline.");
    applyAiStatus(res);
    return;
  }
  for (const m of res.models) { const o = document.createElement("option"); o.value = m; o.textContent = m; sel.appendChild(o); }
  state.modelLocked = !!res.locked;
  const want = res.locked || (prefs.model && res.models.includes(prefs.model) ? prefs.model : res.models[0]);
  sel.value = want; state.model = want;
  sel.disabled = !!res.locked;   // pinned by the host — no switching
  $("#model-hint").textContent = res.locked
    ? `Locked to ${want} (set by the host).`
    : `${res.models.length} model(s) available.`;
  applyAiStatus(res);
}

// ---------- import ----------
function handleImportFile(file) {
  const reader = new FileReader();
  reader.onload = async () => {
    const b64 = String(reader.result).split(",").pop();
    try {
      const char = await api.importCharacter(file.name, b64);
      await refreshCharacters(); await refreshLorebooks();
      openCharModal(char);
    } catch (e) { alert("Import failed: " + e.message); }
  };
  reader.readAsDataURL(file);
}

// ---------- community sharing center ----------
let _communityCards = [];

async function openCommunity() { navigate("#/community"); }

let _communityTag = "";          // the tag the grid is filtered to ("" = none)
let _communityFocus = "";        // a card to scroll to and light up once it's drawn
const CARD_KIND_LABEL = { character: "Character", world: "World", rule: "Rule card" };
function worldCardMeta(pv) {
  const bits = [];
  if (pv.places) bits.push(`📍 ${pv.places} ${_plural(pv.places, "place", "places")}`);
  if (pv.items) bits.push(`📦 ${pv.items} ${_plural(pv.items, "item", "items")}`);
  if (pv.lore) bits.push(`📜 ${pv.lore} lore`);
  return bits.join(" · ");
}

// From a "new card" notification: show that card, clearing filters that could hide it.
function focusCommunityCard(cid) {
  _communityFocus = cid; _communityTag = "";
  const s = $("#community-search"); if (s) s.value = "";
  const f = $("#community-following"); if (f) f.checked = false;
  const g = $("#community-genre"); if (g) g.value = "";
  const k = $("#community-kind"); if (k) k.value = "";
  if (location.hash === "#/community") loadCommunity(); else navigate("#/community");
}

async function loadCommunity() {
  const grid = $("#community-grid");
  grid.innerHTML = `<div class="hint" style="padding:20px">Loading…</div>`;
  try { _communityCards = await api.listShared(); }
  catch (e) { grid.innerHTML = ""; showToast("⚠️ Couldn't load community — " + (e.message || "")); return; }
  const fw = $("#community-following-wrap");
  if (fw) fw.classList.toggle("hidden", !(state.accounts && state.me));
  populateCommunityGenres();
  renderCommunityCards();
  renderCommunityCreators();
}

// 1234 → "1.2k", 25300 → "25k"
function fmtCount(n) {
  n = Number(n) || 0;
  if (n < 1000) return String(n);
  if (n < 10000) return (Math.floor(n / 100) / 10).toString().replace(/\.0$/, "") + "k";
  return Math.floor(n / 1000) + "k";
}

function setCommunityTag(tag) {
  _communityTag = (tag || "").toLowerCase();
  const s = $("#community-search");
  if (s && s.value.trim().startsWith("#")) s.value = "";
  renderCommunityCards();
}

// Top creators: this week if anyone earned anything this week, else all time.
async function renderCommunityCreators() {
  const box = $("#community-creators"); if (!box) return;
  let data = null;
  try {
    data = await api.shareCreators("week");
    if (!(data.creators || []).length) data = await api.shareCreators("all");
  } catch { data = null; }
  const rows = (data && data.creators) || [];
  box.classList.toggle("hidden", !rows.length);
  if (!rows.length) { box.innerHTML = ""; return; }
  box.innerHTML = `<span class="cc-creators-head">🏆 Top creators ${data.period === "week" ? "this week" : "of all time"}</span>`;
  for (const r of rows.slice(0, 5)) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "cc-creator";
    b.title = `${r.username}: ⭐ ${r.stars} · ⇩ ${r.clones} · ▶ ${r.plays} · 💬 ${r.messages}`;
    const av = r.photo ? `<img src="${escapeHtml(r.photo)}" alt="" />` : escapeHtml((r.username || "?").slice(0, 1).toUpperCase());
    b.innerHTML = `<span class="cc-rank-n">${r.rank}</span><span class="cc-av">${av}</span>` +
      `<span class="cc-cname">${escapeHtml(r.username)}</span><span class="cc-cstars">⭐ ${fmtCount(r.stars)}</span>`;
    b.onclick = () => openProfile(r.username);
    box.appendChild(b);
  }
}

// Popular tags across the cards being shown, most used first.
function renderCommunityTags(cards) {
  const box = $("#community-tags"); if (!box) return;
  const counts = new Map();
  cards.forEach((c) => (c.tags || []).forEach((t) => counts.set(t, (counts.get(t) || 0) + 1)));
  const top = [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 12).map((e) => e[0]);
  if (_communityTag && !top.includes(_communityTag)) top.unshift(_communityTag);
  box.classList.toggle("hidden", !top.length);
  box.innerHTML = "";
  for (const t of top) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "chip cc-tag" + (t === _communityTag ? " on" : "");
    b.textContent = "#" + t + (t === _communityTag ? "  ×" : "");
    b.setAttribute("aria-pressed", t === _communityTag ? "true" : "false");
    b.title = t === _communityTag ? "Show every tag" : "Only cards tagged " + t;
    b.onclick = () => setCommunityTag(t === _communityTag ? "" : t);
    box.appendChild(b);
  }
}

function populateCommunityGenres() {
  const sel = $("#community-genre"); if (!sel) return;
  const cur = sel.value;
  const genres = [...new Set(_communityCards.map((c) => (c.genre || "").trim()).filter(Boolean))].sort();
  sel.innerHTML = `<option value="">All genres</option>` +
    genres.map((g) => `<option value="${escapeHtml(g)}">${escapeHtml(g)}</option>`).join("");
  if (genres.includes(cur)) sel.value = cur;
}

function renderCommunityCards() {
  const grid = $("#community-grid");
  const showNsfw = $("#community-nsfw").checked;
  let q = ($("#community-search") && $("#community-search").value || "").trim().toLowerCase();
  const sort = ($("#community-sort") && $("#community-sort").value) || "trending";
  const genre = ($("#community-genre") && $("#community-genre").value) || "";
  let tag = _communityTag;
  if (q.startsWith("#")) { tag = q.slice(1).trim(); q = ""; }       // "#vampire" searches a tag
  let list = _communityCards.filter((c) => showNsfw || !c.nsfw);
  if (genre) list = list.filter((c) => (c.genre || "") === genre);
  const kindSel = ($("#community-kind") && $("#community-kind").value) || "";
  if (kindSel) list = list.filter((c) => (c.kind || "character") === kindSel);
  renderCommunityTags(list);
  if (tag) list = list.filter((c) => (c.tags || []).includes(tag));
  const onlyFollowing = !!($("#community-following") && $("#community-following").checked);
  if (onlyFollowing) list = list.filter((c) => c.followed);
  if (q) list = list.filter((c) =>
    (c.title || "").toLowerCase().includes(q) || (c.author || "").toLowerCase().includes(q) ||
    (c.blurb || "").toLowerCase().includes(q) || ((c.preview || {}).name || "").toLowerCase().includes(q) ||
    ((c.preview || {}).description || "").toLowerCase().includes(q) ||
    (c.tags || []).some((t) => t.includes(q)));
  // Ranking: trending = this week's stars, downloads, plays and messages; top = all time.
  const KEYS = { trending: (c) => (c.score_week || 0) * 1e6 + (c.score_all || 0), top: (c) => c.score_all || 0,
                 stars: (c) => c.stars || 0, played: (c) => c.plays || 0, cloned: (c) => c.clones || 0,
                 new: (c) => c.created || 0 };
  const key = KEYS[sort] || KEYS.trending;
  list = list.slice().sort((a, b) => (key(b) - key(a)) || ((b.created || 0) - (a.created || 0)));
  const ranked = sort === "trending" || sort === "top";
  grid.innerHTML = "";
  const empty = $("#community-empty");
  empty.classList.toggle("hidden", list.length > 0);
  empty.textContent = !_communityCards.length
    ? "No cards shared yet. Be the first! Share a character, a world or a rule card from its ⋯ menu."
    : onlyFollowing ? "No cards from people you follow yet. Follow creators from their profile to see their cards here."
    : "Nothing matches these filters.";
  list.forEach((c, i) => {
    const pv = c.preview || {};
    const kind = c.kind || "character";
    const card = document.createElement("div");
    card.className = "hub-card community-card kind-" + kind + (c.nsfw ? " nsfw-art" : "");
    card.dataset.card = c.id;
    const earned = sort === "trending" ? c.score_week : c.score_all;
    const rank = ranked && i < 3 && earned > 0 ? `<span class="cc-rank r${i + 1}" title="#${i + 1} ${sort === "trending" ? "this week" : "of all time"}">#${i + 1}</span>` : "";
    const tags = (c.tags || []).slice(0, 4).map((t) =>
      `<button type="button" class="chip cc-tag${t === tag ? " on" : ""}" data-tag="${escapeHtml(t)}">#${escapeHtml(t)}</button>`).join("");
    card.innerHTML =
      `<div class="st-top"><span class="st-emoji">${escapeHtml(pv.avatar || "🎭")}</span>${rank}` +
      `<span class="st-genre">${escapeHtml((CARD_KIND_LABEL[kind] || "Character") + (c.genre ? " · " + c.genre : ""))}</span></div>` +
      `<div class="hc-title"><span translate="no">${escapeHtml(c.title || "Untitled")}</span>${c.nsfw ? ` <span class="tag warn">18+</span>` : ""}</div>` +
      `<div class="cc-author">by <span class="cc-author-link link" data-author="${escapeHtml(c.author || "")}">${escapeHtml(c.author || "anonymous")}</span></div>` +
      (kind === "rule"
        ? `<div class="hc-sub cc-rule-text" translate="no">${escapeHtml(ruleText(pv.description || ""))}</div>` +
          (c.blurb ? `<div class="hc-sub" translate="no">${escapeHtml(c.blurb)}</div>` : "")
        : `<div class="hc-sub" translate="no">${escapeHtml(c.blurb || pv.description || "")}</div>`) +
      (kind === "world" && worldCardMeta(pv) ? `<div class="cc-world-meta">${escapeHtml(worldCardMeta(pv))}</div>` : "") +
      (tags ? `<div class="cc-tags">${tags}</div>` : "") +
      `<div class="cc-stats"><span title="Stars">⭐ ${fmtCount(c.stars)}</span><span title="Downloads">⇩ ${fmtCount(c.clones)}</span>` +
      `<span title="Plays: stories started">▶ ${fmtCount(c.plays)}</span><span title="Messages sent">💬 ${fmtCount(c.messages)}</span></div>`;
    card.querySelectorAll(".cc-tag").forEach((b) => { b.onclick = () => setCommunityTag(b.dataset.tag === tag ? "" : b.dataset.tag); });
    const acts = document.createElement("div");
    acts.className = "cc-acts";
    const clone = document.createElement("button");
    clone.className = "primary"; clone.textContent = { world: "⇩ Get world", rule: "⇩ Add to deck" }[kind] || "⇩ Clone";
    clone.onclick = () => cloneSharedCard(c.id, clone);
    acts.appendChild(clone);
    const fav = document.createElement("button");
    const starred = isFaved("card", c.id);
    fav.className = "ghost cc-fav"; fav.textContent = starred ? "⭐" : "☆";
    fav.title = starred ? "Take your star back" : "Give it a star";
    fav.setAttribute("aria-pressed", starred ? "true" : "false");
    fav.onclick = async () => {
      const was = isFaved("card", c.id), on = await toggleFavorite("card", c.id, fav);
      if (on !== was) { c.stars = Math.max(0, (c.stars || 0) + (on ? 1 : -1)); renderCommunityCards(); }
    };
    acts.appendChild(fav);
    const al = card.querySelector(".cc-author-link");
    if (al && c.author) al.onclick = () => openProfile(c.author);
    if (c.mine) {
      const un = document.createElement("button");
      un.className = "ghost"; un.textContent = "Unpublish";
      un.onclick = () => unpublishSharedCard(c.id);
      acts.appendChild(un);
    } else {
      const rep = document.createElement("button");
      rep.className = "ghost cc-report"; rep.title = "Report this card"; rep.textContent = "⚑";
      rep.onclick = () => reportSharedCard(c.id);
      acts.appendChild(rep);
    }
    card.appendChild(acts);
    grid.appendChild(card);
  });
  if (_communityFocus) {
    const target = _communityFocus;
    _communityFocus = "";
    const el = grid.querySelector(`[data-card="${CSS.escape(target)}"]`);
    if (el) {
      el.scrollIntoView({ block: "center", behavior: "smooth" });
      el.classList.add("cc-focus");
      setTimeout(() => el.classList.remove("cc-focus"), 3000);
    } else {
      const c = _communityCards.find((x) => x.id === target);
      if (c && c.nsfw && !$("#community-nsfw").checked) {     // an 18+ card: show 18+ and look again
        $("#community-nsfw").checked = true; _communityFocus = target; renderCommunityCards();
      } else showToast("That card isn't on the Community page anymore.");
    }
  }
}

async function cloneSharedCard(id, btn) {
  if (btn) btn.disabled = true;
  try {
    const r = await api.cloneShare(id);
    if (r.kind === "rule") {
      await refreshRulecards();
      showToast(`✓ Added “${r.name}” to your rule cards`);
    } else if (r.kind === "world") {
      await Promise.all([refreshLorebooks(), refreshItems(), refreshLocations()]);
      showToast(`✓ Got the world “${r.name}”: it's in your worlds now`);
    } else {
      await Promise.all([refreshCharacters(), refreshLorebooks(), refreshItems(), refreshLocations()]);
      showToast(`✓ Cloned “${r.name}”: it's in your characters now`);
    }
    const c = _communityCards.find((x) => x.id === id);
    if (c) { c.clones = (c.clones || 0) + 1; renderCommunityCards(); }
  } catch (e) { showToast("⚠️ Clone failed — " + (e.message || "")); }
  finally { if (btn) btn.disabled = false; }
}

async function reportSharedCard(id) {
  const reason = prompt("What's wrong with this card? (optional)\nThis flags it for the operator to review.");
  if (reason === null) return;
  try { await api.reportShare(id, reason || ""); showToast("✓ Reported — thanks for flagging it."); }
  catch (e) { showToast("⚠️ Couldn't report — " + (e.message || "")); }
}

async function unpublishSharedCard(id) {
  if (!confirm("Remove this card from the community? Your original character stays in your account.")) return;
  try {
    const r = await api.unpublishShare(id);
    if (!r.ok) { showToast("⚠️ Couldn't unpublish"); return; }
    _communityCards = _communityCards.filter((x) => x.id !== id);
    renderCommunityCards();
    showToast("✓ Unpublished.");
  } catch (e) { showToast("⚠️ Couldn't unpublish — " + (e.message || "")); }
}

// ---------- Profile / social (account page) ----------
state.favRefs = new Set();        // "kind:ref_id" the current user has favorited
state._editPhoto = undefined;     // undefined=unchanged, null=clear, string=new data-uri

async function loadFavorites() {
  if (!(state.accounts && state.me)) { state.favRefs = new Set(); return; }
  try { const f = await api.favorites(); state.favRefs = new Set(f.refs || []); }
  catch { state.favRefs = new Set(); }
}
function isFaved(kind, ref) { return state.favRefs.has(kind + ":" + ref); }
async function toggleFavorite(kind, ref, btn) {
  const on = isFaved(kind, ref);
  if (btn) btn.disabled = true;
  try {
    if (on) { await api.removeFavorite(kind, ref); state.favRefs.delete(kind + ":" + ref); }
    else { await api.addFavorite(kind, ref); state.favRefs.add(kind + ":" + ref); }
  } catch (e) { showToast("⚠️ " + (e.message || "Couldn't update favorite")); return on; }
  finally { if (btn) btn.disabled = false; }
  return !on;
}

async function openProfile(username) {
  const card = $("#profile-card");
  card.innerHTML = `<div class="hint" style="padding:20px">Loading…</div>`;
  $("#profile-modal").classList.remove("hidden");
  try {
    const mine = !username || (state.me && username === state.me.username);
    renderProfile(mine ? await api.myProfile() : await api.userProfile(username));
  } catch (e) {
    card.innerHTML = `<div class="modal-head"><h3>Profile</h3></div>` +
      `<p class="profile-empty">⚠️ ${escapeHtml(e.message || "Couldn't load this profile.")}</p>` +
      `<div class="modal-actions"><span class="spacer"></span><button class="ghost" id="pf-close">Close</button></div>`;
    $("#pf-close").onclick = () => $("#profile-modal").classList.add("hidden");
  }
}

function renderProfile(p) {
  const card = $("#profile-card");
  state._profile = p;
  const close = `<div class="modal-actions"><span class="spacer"></span><button class="ghost" id="pf-close">Close</button></div>`;
  if (p.hidden) {
    card.innerHTML = `<div class="profile-card-body"><div class="profile-head">` +
      `<div class="pfp-big">👤</div><div class="profile-identity"><h2>${escapeHtml(p.display_name || p.username)}</h2>` +
      `<div class="handle">@${escapeHtml(p.username)}</div></div></div>` +
      `<p class="profile-empty">🔒 This profile is private.</p>` +
      (p.blocked_by_me ? `<div class="profile-actions"><button class="ghost" id="pf-unblock">Unblock</button></div>` : "") +
      close + `</div>`;
    $("#pf-close").onclick = () => $("#profile-modal").classList.add("hidden");
    const ub = $("#pf-unblock"); if (ub) ub.onclick = async () => { try { await api.unblockUser(p.username); openProfile(p.username); } catch (e) { showToast("⚠️ " + e.message); } };
    return;
  }
  const c = p.counts || {};
  const photo = p.photo ? `<img src="${escapeHtml(p.photo)}" alt="" />` : "👤";
  const actions = p.is_me
    ? `<button class="primary" id="pf-edit">✎ Edit profile</button>`
    : `<button class="primary follow-btn${p.is_following ? " following" : ""}" id="pf-follow" title="Follow to get a notification when they share something new">${p.is_following ? "✓ Following" : "+ Follow"}</button>` +
      `<button class="ghost" id="pf-block">${p.blocked_by_me ? "Unblock" : "Block"}</button>` +
      `<button class="ghost" id="pf-report">⚑ Report</button>`;
  const chips = (arr, make) => arr.map(make).join("");
  const cardChip = (x) => { const pv = x.preview || {}; return `<div class="fav-chip"><span class="fc-emoji">${escapeHtml(pv.avatar || "🎭")}</span><span class="fc-title" translate="no">${escapeHtml(x.title || "Untitled")}</span><span class="fc-by">by ${escapeHtml(x.author || "?")}</span></div>`; };
  const favCards = p.favorites_cards || [], favStories = p.favorites_stories || [], pub = p.published || [];
  let favHtml = "";
  if (favCards.length || favStories.length) {
    favHtml = `<div class="profile-section"><h4>⭐ Favorites</h4><div class="fav-chip-row">` +
      chips(favCards, cardChip) +
      chips(favStories, (s) => `<div class="fav-chip"><span class="fc-emoji">📖</span><span class="fc-title" translate="no">${escapeHtml(s.title || "Untitled")}</span><span class="fc-by">your story</span></div>`) +
      `</div></div>`;
  } else if (p.is_me) {
    favHtml = `<div class="profile-section"><h4>⭐ Favorites</h4><p class="profile-empty">No favorites yet — tap ☆ on a story or a community card to add one.</p></div>`;
  }
  const pubHtml = pub.length
    ? `<div class="profile-section"><h4>🌐 Published (${pub.length})</h4><div class="fav-chip-row">` +
      chips(pub, (x) => { const pv = x.preview || {}; return `<div class="fav-chip"><span class="fc-emoji">${escapeHtml(pv.avatar || "🎭")}</span><span class="fc-title" translate="no">${escapeHtml(x.title || "Untitled")}</span><span class="fc-by">⭐ ${fmtCount(x.stars)} · ⇩ ${fmtCount(x.clones)}</span></div>`; }) +
      `</div></div>`
    : "";
  card.innerHTML = `<div class="profile-card-body">` +
    `<div class="profile-head"><div class="pfp-big">${photo}</div>` +
    `<div class="profile-identity"><h2>${escapeHtml(p.display_name || p.username)}</h2>` +
    `<div class="handle">@${escapeHtml(p.username)}${p.role === "admin" ? ' · <span class="tag">admin</span>' : ""}</div>` +
    (p.bio ? `<p class="profile-bio">${escapeHtml(p.bio)}</p>` : "") + `</div></div>` +
    `<div class="profile-stats">` +
    `<div class="stat clickable" id="pf-followers"><b>${c.followers || 0}</b><span>Followers</span></div>` +
    `<div class="stat clickable" id="pf-following"><b>${c.following || 0}</b><span>Following</span></div>` +
    `<div class="stat"><b>${fmtCount(c.stories)}</b><span>Stories</span></div>` +
    `<div class="stat"><b>${fmtCount(c.messages)}</b><span>Messages</span></div></div>` +
    (pub.length ? `<div class="profile-earned">${p.is_me ? "Your" : "Their"} cards earned ` +
      [["⭐", "stars", "star"], ["⇩", "clones", "download"], ["▶", "plays", "play"], ["💬", "messages", "message"]]
        .map(([icon, key, word]) => { const n = (p.earned || {})[key] || 0;
          return `<b>${icon} ${fmtCount(n)}</b> ${word}${n === 1 ? "" : "s"}`; }).join(" · ") + `</div>` : "") +
    `<div class="profile-actions">${actions}</div>` + favHtml + pubHtml + close + `</div>`;
  $("#pf-close").onclick = () => $("#profile-modal").classList.add("hidden");
  $("#pf-followers").onclick = () => openFollowList(p.username, "followers");
  $("#pf-following").onclick = () => openFollowList(p.username, "following");
  if (p.is_me) {
    $("#pf-edit").onclick = () => openEditProfile();
  } else {
    $("#pf-follow").onclick = async () => {
      try {
        const r = p.is_following ? await api.unfollow(p.username) : await api.follow(p.username);
        p.is_following = !p.is_following;
        if (r && r.followers != null) p.counts.followers = r.followers;
        renderProfile(p);
      } catch (e) { showToast("⚠️ " + (e.message || "Couldn't update follow")); }
    };
    $("#pf-block").onclick = async () => {
      try {
        if (p.blocked_by_me) { await api.unblockUser(p.username); }
        else { if (!confirm(`Block @${p.username}? They won't be able to see your profile or follow you.`)) return; await api.blockUser(p.username); }
        openProfile(p.username);
      } catch (e) { showToast("⚠️ " + (e.message || "")); }
    };
    const _pfRep = $("#pf-report");
    if (_pfRep) _pfRep.onclick = async () => {
      const reason = prompt(`Report @${p.username}? Add a reason (optional) — this flags them for the operator to review.`);
      if (reason === null) return;
      try { await api.reportUser(p.username, reason || ""); showToast("✓ Reported — thanks for flagging."); }
      catch (e) { showToast("⚠️ " + (e.message || "")); }
    };
  }
}

async function openFollowList(username, which) {
  $("#follow-list-title").textContent = which === "following" ? "Following" : "Followers";
  const box = $("#follow-list"); box.innerHTML = `<div class="hint">Loading…</div>`;
  $("#follow-list-modal").classList.remove("hidden");
  try {
    const r = which === "following" ? await api.followingOf(username) : await api.followersOf(username);
    const users = r.users || [];
    box.innerHTML = users.length ? "" : `<div class="profile-empty">Nobody yet.</div>`;
    for (const u of users) {
      const row = document.createElement("div"); row.className = "fu-row";
      row.innerHTML = `<div class="fu-ava">${u.photo ? `<img src="${escapeHtml(u.photo)}" alt="" />` : "👤"}</div>` +
        `<div class="fu-name"><b>${escapeHtml(u.display_name || u.username)}</b><span>@${escapeHtml(u.username)}</span></div>`;
      row.onclick = () => { $("#follow-list-modal").classList.add("hidden"); openProfile(u.username); };
      box.appendChild(row);
    }
  } catch (e) { box.innerHTML = `<div class="profile-empty">⚠️ ${escapeHtml(e.message || "")}</div>`; }
}

// --- image generation (Stable Diffusion on the pod) ---
async function generateImageB64(promptText) {
  const r = await fetch("/api/images/generate", {
    method: "POST", headers: authH({ "Content-Type": "application/json" }),
    body: JSON.stringify({ prompt: promptText }),
  });
  if (!r.ok) {
    let d = "Image generation failed.";
    try { d = (await r.json()).detail || d; } catch {}
    throw new Error(d);
  }
  const blob = await r.blob();
  return await new Promise((res, rej) => {
    const fr = new FileReader(); fr.onload = () => res(String(fr.result)); fr.onerror = rej;
    fr.readAsDataURL(blob);   // → "data:image/png;base64,…"
  });
}
function applyImagesEnabled() {
  const d = state.imagesEnabled ? "" : "none";
  ["#c-avatar-gen", "#pe-photo-gen"].forEach((s) => { const el = $(s); if (el) el.style.display = d; });
  // The Images destination only shows when the server can generate.
  document.querySelectorAll('[data-nav="images"], [data-more="images"]').forEach((el) =>
    el.classList.toggle("hidden", !state.imagesEnabled));
  document.querySelectorAll("[data-needs-images]").forEach((el) => el.classList.toggle("hidden", !state.imagesEnabled));
  const mb = $("#moment-btn"); if (mb) mb.classList.toggle("hidden", !(state.imagesEnabled && state.story));
  const ps = $("#prefs-img-status");
  if (ps) ps.textContent = state.imagesEnabled ? "Set up — character portraits and the Images page work" : "Not set up on this server";
}

// --- image studio (free-prompt generation + personal gallery) — now the Images page ---
const studio = { aspect: { w: 768, h: 768 }, busy: false };

function openStudio() {
  if (!state.imagesEnabled) { showToast("Image generation isn't enabled yet."); return; }
  navigate("#/images");
}
function closeStudio() { /* the studio is a page now; nothing to close */ }

async function renderGallery() {
  const grid = $("#studio-gallery");
  let items = [];
  try { items = await api.imagesGallery(); } catch (e) { /* leave empty */ }
  $("#studio-empty").classList.toggle("hidden", items.length > 0);
  grid.innerHTML = items.map((it) => {
    const p = escapeHtml(it.prompt || "");
    return `<figure class="studio-shot" data-id="${it.id}">
      <img src="${it.url}" alt="${p}" loading="lazy" />
      <figcaption title="${p}">${p}</figcaption>
      <div class="studio-shot-actions">
        <button class="mini" data-act="reuse" title="Put this prompt back in the box">↻</button>
        <a class="mini" href="${it.url}" download="lantern-${it.id}.png" title="Download">⬇</a>
        <button class="mini" data-act="del" title="Delete">🗑</button>
      </div>
    </figure>`;
  }).join("");
  grid.querySelectorAll(".studio-shot").forEach((fig) => {
    const id = fig.dataset.id;
    const item = items.find((x) => x.id === id);
    fig.querySelector('[data-act="reuse"]').onclick = () => {
      $("#studio-prompt").value = item.prompt || "";
      if (item.negative) { $("#studio-negative").value = item.negative; showAdvanced(true); }
      $("#studio-prompt").focus();
    };
    fig.querySelector('[data-act="del"]').onclick = async () => {
      if (!confirm("Delete this image?")) return;
      try { await api.imagesDelete(id); renderGallery(); }
      catch (e) { showToast(e.message || "Couldn't delete."); }
    };
  });
}

function showAdvanced(force) {
  const adv = $("#studio-advanced");
  const show = force === undefined ? adv.classList.contains("hidden") : force;
  adv.classList.toggle("hidden", !show);
  const t = $("#studio-advanced-toggle");
  if (t) t.textContent = show ? "Advanced ▴" : "Advanced ▾";
}

// True when the prompt is nothing but style-button words: there's no subject,
// so the model would draw something of its own choosing.
function studioOnlyStyle(prompt) {
  let rest = prompt;
  document.querySelectorAll("#studio-presets [data-add]").forEach((c) => { rest = rest.split(c.dataset.add).join(" "); });
  return !rest.replace(/[\s,.;:!]+/g, "");
}

async function studioGenerate() {
  if (studio.busy) return;
  const prompt = $("#studio-prompt").value.trim();
  if (!prompt) { $("#studio-prompt").focus(); showToast("Describe what you want to see."); return; }
  if (studioOnlyStyle(prompt)) {
    $("#studio-prompt").focus(); showToast("Describe what to draw first. The style buttons only add a look."); return;
  }
  studio.busy = true;
  const btn = $("#studio-generate"); const old = btn.textContent;
  btn.disabled = true; btn.textContent = "✨ Generating…";
  $("#studio-status").textContent = "Painting your image on the GPU — this can take 10–30 seconds…";
  const body = { prompt, width: studio.aspect.w, height: studio.aspect.h };
  const neg = $("#studio-negative").value.trim(); if (neg) body.negative = neg;
  const steps = parseInt($("#studio-steps").value, 10); if (Number.isFinite(steps)) body.steps = steps;
  const seed = parseInt($("#studio-seed").value, 10); if (Number.isFinite(seed)) body.seed = seed;
  try {
    await api.imagesCreate(body);
    $("#studio-status").textContent = "";
    await renderGallery();
  } catch (e) {
    $("#studio-status").textContent = "⚠️ " + (e.message || "Image generation failed.");
  } finally {
    studio.busy = false; btn.disabled = false; btn.textContent = old;
  }
}

function wireStudio() {
  const btn = $("#studio-btn"); if (btn) btn.onclick = openStudio;
  const close = $("#studio-close"); if (close) close.onclick = closeStudio;
  const gen = $("#studio-generate"); if (gen) gen.onclick = studioGenerate;
  const advT = $("#studio-advanced-toggle"); if (advT) advT.onclick = () => showAdvanced();
  const presets = $("#studio-presets");
  if (presets) presets.querySelectorAll("[data-add]").forEach((c) => {
    c.onclick = () => {
      const ta = $("#studio-prompt");
      const add = c.dataset.add;
      ta.value = ta.value.trim() ? ta.value.trim().replace(/,\s*$/, "") + ", " + add : add;
      ta.focus();
    };
  });
  const aspect = $("#studio-aspect");
  if (aspect) aspect.querySelectorAll("[data-w]").forEach((c) => {
    c.onclick = () => {
      aspect.querySelectorAll("[data-w]").forEach((x) => x.classList.remove("active"));
      c.classList.add("active");
      studio.aspect = { w: parseInt(c.dataset.w, 10), h: parseInt(c.dataset.h, 10) };
    };
  });
  const ta = $("#studio-prompt");
  if (ta) ta.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); studioGenerate(); }
  });
}

// ---------- check-ins ----------
// After a quiet stretch a character can send you a short message, in character,
// into your story (Preferences › Check-ins, off unless turned on). The server
// writes them on its own clock (app/checkins.py); the page polls for unread
// ones, shows them on Home, marks their stories, and can raise a browser
// notification while LANTERN is open in another tab.
const CHECKIN_NOTIFY_KEY = "rp-checkin-notify";   // this device wants check-in notifications
const PUSH_KEY = "rp-push-on";                     // …and has a push subscription (works while closed)
const CHECKIN_AFTER_LABEL = { day: "a quiet day", days: "a few quiet days", week: "a quiet week" };
let _checkinPoll = null, _checkinKnown = null, _checkinLast = 0;

function _tzPatch() {
  let tz = "";
  try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch {}
  return { tz, tz_offset: -new Date().getTimezoneOffset() };
}
function _syncCheckinTz() {               // you travelled: quiet hours follow your clock
  const p = state.uprefs;
  if (!p || !p.checkins) return;
  const t = _tzPatch();
  if (t.tz !== (p.tz || "") || t.tz_offset !== (p.tz_offset || 0)) api.savePrefs(t).then((np) => { state.uprefs = np; }).catch(() => {});
}
function _checkinNotifyOn() {
  return _flag(CHECKIN_NOTIFY_KEY, false) && "Notification" in window && Notification.permission === "granted";
}
function renderCheckinPrefs() {
  const p = state.uprefs || {};
  _setSwitch("#prefs-checkins-on", !!p.checkins);
  document.querySelectorAll("#prefs-checkin-after [data-after]").forEach((b) =>
    b.setAttribute("aria-checked", b.dataset.after === (p.checkin_after || "day") ? "true" : "false"));
  const qs = $("#prefs-quiet-start"), qe = $("#prefs-quiet-end");
  if (qs && document.activeElement !== qs) qs.value = p.quiet_start || "22:00";
  if (qe && document.activeElement !== qe) qe.value = p.quiet_end || "08:00";
  const tz = $("#prefs-checkin-tz"); if (tz) tz.textContent = _tzPatch().tz || "your time";
  _setSwitch("#prefs-checkin-notify", _checkinNotifyOn());
  _setSwitch("#prefs-push-preview", !!p.push_preview);
  const pv = $("#prefs-push-preview"); if (pv) pv.disabled = !!p.discreet_title;
  const pvs = $("#prefs-push-preview-sub");
  if (pvs) pvs.textContent = p.discreet_title ? "Your discreet tab title keeps notifications to “New message”."
    : "Off: a notification says who checked in, not what they wrote. An app lock keeps it off.";
  const g = $("#prefs-checkins"); if (g) g.classList.toggle("checkins-off", !p.checkins);
  _renderPushSub();
}
async function toggleCheckins() {
  const next = !(state.uprefs && state.uprefs.checkins);
  const after = CHECKIN_AFTER_LABEL[(state.uprefs && state.uprefs.checkin_after) || "day"];
  await savePrefsPatch({ checkins: next, ..._tzPatch() },
    next ? `Check-ins on: a character can reach out after ${after}` : "Check-ins off");
}
async function saveQuietHours() {
  const qs = $("#prefs-quiet-start"), qe = $("#prefs-quiet-end");
  if (!qs || !qe || !qs.value || !qe.value) return;
  await savePrefsPatch({ quiet_start: qs.value, quiet_end: qe.value, ..._tzPatch() },
    qs.value === qe.value ? "No quiet hours" : `Quiet hours: ${qs.value} to ${qe.value}`);
}
// Phone notifications (Web Push): this device subscribes with the server's key and
// the server pushes check-ins to it, even while LANTERN is closed. Where push
// isn't available, the page itself raises a notification while it's open.
let _pushInfo = null;
async function _pushServer() {
  if (!_pushInfo) { try { _pushInfo = await jget("/api/push/key"); } catch { return { enabled: false, key: "" }; } }
  return _pushInfo;
}
function _pushSupported() { return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window; }
function _isIOS() { return /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1); }
function _standalone() { return !!((window.matchMedia && matchMedia("(display-mode: standalone)").matches) || navigator.standalone === true); }
function _iosNeedsHomeScreen() { return _isIOS() && !_standalone() && !("PushManager" in window); }
function _b64uBytes(str) {
  const b = atob((str + "=".repeat((4 - str.length % 4) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(b, (ch) => ch.charCodeAt(0));
}
function _swReady() {
  return Promise.race([navigator.serviceWorker.ready,
    new Promise((_, rej) => setTimeout(() => rej(new Error("the app's background helper isn't running")), 5000))]);
}
async function _subscribePush(key) {
  const reg = await _swReady();
  const want = _b64uBytes(key);
  const cur = await reg.pushManager.getSubscription();
  if (cur) {
    const k = cur.options && cur.options.applicationServerKey ? new Uint8Array(cur.options.applicationServerKey) : null;
    if (!k || (k.length === want.length && k.every((x, i) => x === want[i]))) return cur;
    await cur.unsubscribe();            // made with another server key: start over
  }
  return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: want });
}
async function _renderPushSub() {
  const el = $("#prefs-push-sub"); if (!el) return;
  const srv = await _pushServer();
  el.textContent = _iosNeedsHomeScreen()
    ? "On iPhone and iPad, add LANTERN to your Home Screen first (Share › Add to Home Screen), then turn this on from there."
    : !("Notification" in window) ? "This browser can't show notifications."
    : (srv.enabled && _pushSupported())
      ? (_checkinNotifyOn() && _flag(PUSH_KEY, false) ? "On: check-ins reach this device even when LANTERN is closed."
        : "Check-ins reach this phone or computer even when LANTERN is closed.")
      : "A notification from your browser when a check-in arrives while LANTERN is open in another tab.";
}
async function toggleCheckinNotify() {
  if (_checkinNotifyOn()) { await pushOff(); return; }
  if (_iosNeedsHomeScreen()) {
    showToast("On iPhone and iPad: in Safari, tap Share › Add to Home Screen, open LANTERN from there, then turn this on."); return;
  }
  if (!("Notification" in window)) { showToast("This browser can't show notifications."); return; }
  let perm = Notification.permission;
  if (perm === "default") { try { perm = await Notification.requestPermission(); } catch { perm = "denied"; } }
  if (perm !== "granted") {
    renderCheckinPrefs();
    showToast("Notifications are blocked for this site. Allow them in your browser's site settings."); return;
  }
  const srv = await _pushServer();
  if (srv.enabled && _pushSupported()) {
    try {
      const sub = await _subscribePush(srv.key);
      await jsend("/api/push/subscribe", "POST", sub.toJSON());
      _setFlag(CHECKIN_NOTIFY_KEY, true); _setFlag(PUSH_KEY, true);
      renderCheckinPrefs(); loadPushDevices();
      showToast("Notifications on for this device. Send a test to see one.");
      return;
    } catch (e) {
      console.warn("push subscribe failed", e);   // fall through: notifications while open
    }
  }
  _setFlag(CHECKIN_NOTIFY_KEY, true); _setFlag(PUSH_KEY, false); renderCheckinPrefs();
  showToast(srv.enabled ? "This browser can't get notifications while LANTERN is closed, so they'll come while it's open in another tab."
    : "You'll get a notification when a check-in arrives while LANTERN is open");
}
async function pushOff() {
  if (_pushSupported()) {
    try {
      const reg = await _swReady();
      const sub = await reg.pushManager.getSubscription();
      if (sub) {
        try { await jsend("/api/push/unsubscribe", "POST", { endpoint: sub.endpoint }); } catch {}
        try { await sub.unsubscribe(); } catch {}
      }
    } catch {}
  }
  _setFlag(CHECKIN_NOTIFY_KEY, false); _setFlag(PUSH_KEY, false);
  renderCheckinPrefs(); loadPushDevices();
  showToast("Notifications off on this device");
}
// Opening LANTERN refreshes this device's subscription (browsers rotate them).
async function syncPushSubscription() {
  if (!_flag(PUSH_KEY, false) || !_pushSupported() || Notification.permission !== "granted") return;
  const srv = await _pushServer(); if (!srv.enabled) return;
  try { const sub = await _subscribePush(srv.key); await jsend("/api/push/subscribe", "POST", sub.toJSON()); } catch {}
}
async function loadPushDevices() {
  const row = $("#prefs-push-devices-row"), ul = $("#prefs-push-devices"), test = $("#prefs-push-test-row");
  if (!row || !ul) return;
  let items = [];
  try { items = (await jget("/api/push/devices")).items || []; } catch {}
  row.classList.toggle("hidden", !items.length);
  if (test) test.classList.toggle("hidden", !items.length);
  ul.innerHTML = "";
  items.forEach((d) => {
    const li = document.createElement("li");
    li.innerHTML = `<span class="pd-name">${_icon("bell")}<b>${escapeHtml(d.label || "A device")}</b></span>` +
      `<span class="pd-when">${escapeHtml(d.last_ok ? "notified " + timeAgo(d.last_ok) : "added " + timeAgo(d.created))}</span>`;
    const x = document.createElement("button");
    x.type = "button"; x.className = "ghost sm"; x.textContent = "Remove";
    x.setAttribute("aria-label", `Remove ${d.label || "this device"}`);
    x.onclick = async () => {
      try { await jsend(`/api/push/devices/${encodeURIComponent(d.id)}`, "DELETE"); showToast("Removed"); }
      catch (e) { showToast("⚠️ " + e.message); }
      loadPushDevices();
    };
    li.appendChild(x); ul.appendChild(li);
  });
}
async function testPush() {
  const b = $("#prefs-push-test"); if (b) b.disabled = true;
  try {
    const r = await jsend("/api/push/test", "POST");
    showToast(`Sent to ${r.sent} ${_plural(r.sent, "device", "devices")}. It should arrive in a moment.`);
    loadPushDevices();
  } catch (e) { showToast("⚠️ " + e.message); }
  finally { if (b) b.disabled = false; }
}
async function tryCheckinNow() {
  const b = $("#prefs-checkin-now");
  if (b) { b.disabled = true; b.textContent = "Writing…"; }
  try {
    const r = await jsend("/api/checkins/now", "POST");
    showToast(`${r.character_name || "Your character"} checked in`);
    await refreshStories();
    navigate("#/story/" + encodeURIComponent(r.story_id));    // see it where it landed
  } catch (e) { showToast("⚠️ " + e.message); }
  finally { if (b) { b.disabled = false; b.textContent = "Try one now"; } }
}
function syncCheckinsBtn() {
  const b = $("#checkins-btn"); if (!b) return;
  const open = !!state.story;
  b.setAttribute("aria-checked", open && !state.story.checkins_off ? "true" : "false");
  b.classList.toggle("hidden", !open || isGroupStory() || !!state.story.off_record || !(state.uprefs && state.uprefs.checkins));
}
async function setStoryCheckins(sid, allow) {
  try {
    const st = await api.storyMeta(sid, { checkins_off: !allow });
    if (state.story && state.story.id === sid) { state.story = st; syncCheckinsBtn(); }
    showToast(allow ? "Check-ins on for this story" : "Check-ins paused for this story");
    await refreshStories();
  } catch (e) { showToast("⚠️ " + e.message); }
}

async function pollCheckins(force, quiet) {
  if (state.accounts && !state.me) return;
  if (!force && Date.now() - _checkinLast < 45000) return;
  _checkinLast = Date.now();
  let r;
  try { r = await jget("/api/checkins"); } catch { return; }
  const items = r.items || [];
  const key = (x) => x.story_id + ":" + x.at;
  const fresh = _checkinKnown ? items.filter((x) => !_checkinKnown.has(key(x))) : [];
  _checkinKnown = new Set(items.map(key));
  const changed = items.map(key).join("|") !== (state.checkins || []).map(key).join("|");
  state.checkins = items;
  if (fresh.length && !quiet) announceCheckins(fresh);
  if (!changed) return;
  renderCheckinBadges();
  if (fresh.length) { try { await refreshStories(); } catch {} }   // story cards get their mark
  if (document.body.dataset.page === "home") renderHub();
}
function startCheckinPolling() {
  if (_checkinPoll) return;
  pollCheckins(true, true);
  syncPushSubscription();
  // Every 4 minutes while you're looking (or always, if you asked to be notified).
  _checkinPoll = setInterval(() => { if (document.visibilityState === "visible" || _checkinNotifyOn()) pollCheckins(); }, 240000);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") pollCheckins(); });
}
function announceCheckins(list) {
  const x = list[0];
  const who = x.character_name || "A character";
  const more = list.length > 1 ? ` (and ${list.length - 1} more)` : "";
  showToast(`${who} checked in${more}`);
  announce(`${who} checked in${more}.`);
  // A device with push gets the server's notification; this one is for the others.
  if (!_checkinNotifyOn() || _flag(PUSH_KEY, false) || document.visibilityState === "visible") return;
  const discreet = _flag("rp-discreet", false);
  const title = discreet ? "New message" : `${who} checked in`;
  const hash = "#/story/" + encodeURIComponent(x.story_id);
  const opts = { body: discreet ? "" : (x.preview || ""), tag: "lantern-checkin", data: { hash } };
  if (!discreet) opts.icon = "/static/media/icon-192.png";
  const plain = () => {
    try {
      const n = new Notification(title, opts);
      n.onclick = () => { window.focus(); navigate(hash); n.close(); };
    } catch {}
  };
  if (navigator.serviceWorker && navigator.serviceWorker.controller) {
    navigator.serviceWorker.ready.then((reg) => reg.showNotification(title, opts)).catch(plain);
  } else plain();
}
function renderCheckinBadges() {
  const n = (state.checkins || []).length;
  document.querySelectorAll('[data-nav="stories"], [data-mtab="stories"]').forEach((el) => {
    el.classList.toggle("has-dot", n > 0);
    if (n) el.setAttribute("aria-label", `Stories, ${n} new ${_plural(n, "message", "messages")}`);
    else el.removeAttribute("aria-label");
  });
  _titleCount = n; setTitle(_lastTitle);
}
async function markCheckinSeen(sid) {
  state.checkins = (state.checkins || []).filter((x) => x.story_id !== sid);
  const s = (state.stories || []).find((x) => x.id === sid); if (s) s.checkin_unread = null;
  if (state.story && state.story.id === sid) state.story.checkin_unread = null;
  renderCheckinBadges();
  try { await jsend(`/api/stories/${encodeURIComponent(sid)}/checkin/seen`, "POST"); } catch {}
}
// Home: who checked in, newest first.
function checkinsSection() {
  const list = state.checkins || [];
  if (!list.length) return null;
  const discreet = _flag("rp-discreet", false);
  const box = document.createElement("div");
  box.className = "checkin-list";
  list.slice(0, 3).forEach((x) => {
    const ch = (state.characters || []).find((c) => c.id === x.character_id)
      || { name: x.character_name, avatar_image: x.avatar_image, avatar_v: x.avatar_v, avatar: x.avatar };
    const card = document.createElement("article");
    card.className = "checkin-card";
    card.setAttribute("aria-label", `${x.character_name || "A character"} checked in, in “${x.title || "Untitled"}”. Open the story`);
    card.innerHTML =
      `<div class="checkin-ava">${portraitHtml(ch)}</div>` +
      `<div class="checkin-body">` +
        `<div class="checkin-head"><b>${escapeHtml(x.character_name || "A character")}</b><span>checked in · ${escapeHtml(timeAgo(x.at))}</span></div>` +
        `<p class="checkin-text">${escapeHtml(discreet ? "A new message is waiting in your story." : (x.preview || ""))}</p>` +
        `<div class="checkin-story">${_icon("book")}<span>${escapeHtml(x.title || "Untitled")}</span></div>` +
      `</div>` +
      `<span class="checkin-go" aria-hidden="true">${_icon("chat")}Reply</span>`;
    if (ch.avatar_image && isAdultChar(ch)) markAdultArt(card.querySelector(".checkin-ava"));
    _cardAction(card, () => navigate("#/story/" + encodeURIComponent(x.story_id)));
    box.appendChild(card);
  });
  const more = list.length > 3 ? `${list.length - 3} more in Stories` : "";
  return homeSection(list.length === 1 ? "Checked in" : "New messages", more, "#/stories", box);
}

// --- notifications ---
const _NOTIF_ICON = { follow: "👤", favorite: "⭐", clone: "⇩", new_card: "✨" };
async function refreshNotifBadge() {
  if (!(state.accounts && state.me)) return;
  try {
    const r = await api.notifications();
    const b = $("#notif-badge"); if (!b) return;
    if (r.unread > 0) { b.textContent = r.unread > 9 ? "9+" : String(r.unread); b.classList.remove("hidden"); }
    else b.classList.add("hidden");
  } catch {}
}
async function openNotifications() {
  const box = $("#notif-list"); box.innerHTML = `<div class="hint">Loading…</div>`;
  $("#notif-modal").classList.remove("hidden");
  try {
    const items = (await api.notifications()).items || [];
    box.innerHTML = items.length ? "" : `<div class="profile-empty">No notifications yet.</div>`;
    for (const n of items) {
      const row = document.createElement("div"); row.className = "fu-row" + (n.read ? "" : " unread");
      const when = n.created ? new Date(n.created * 1000).toLocaleString() : "";
      row.innerHTML = `<div class="fu-ava">${_NOTIF_ICON[n.kind] || "🔔"}</div>` +
        `<div class="fu-name"><b>${escapeHtml(n.text || "")}</b><span>${escapeHtml(when)}</span></div>`;
      if (n.kind === "new_card" && n.ref) row.onclick = () => { $("#notif-modal").classList.add("hidden"); focusCommunityCard(n.ref); };
      else if (n.actor) row.onclick = () => { $("#notif-modal").classList.add("hidden"); openProfile(n.actor); };
      box.appendChild(row);
    }
    await api.markNotifsRead();
    const b = $("#notif-badge"); if (b) b.classList.add("hidden");
  } catch (e) { box.innerHTML = `<div class="profile-empty">⚠️ ${escapeHtml(e.message || "")}</div>`; }
}

// --- find people (search / discovery) ---
let _peopleTimer = null;
async function openPeople() {
  $("#people-modal").classList.remove("hidden");
  const inp = $("#people-search"); if (inp) inp.value = "";
  await runPeopleSearch("");
  if (inp) inp.focus();
}
async function runPeopleSearch(q) {
  const box = $("#people-list"); box.innerHTML = `<div class="hint">Searching…</div>`;
  try { renderPeopleRows((await api.searchUsers(q)).users || [], q); }
  catch (e) { box.innerHTML = `<div class="profile-empty">⚠️ ${escapeHtml(e.message || "")}</div>`; }
}
function renderPeopleRows(users, q) {
  const box = $("#people-list"); box.innerHTML = "";
  if (!users.length) {
    box.innerHTML = `<div class="profile-empty">${q ? "No one matches “" + escapeHtml(q) + "”." : "No one to show yet."}</div>`;
    return;
  }
  for (const u of users) {
    const row = document.createElement("div"); row.className = "fu-row";
    row.innerHTML = `<div class="fu-ava">${u.photo ? `<img src="${escapeHtml(u.photo)}" alt="" />` : "👤"}</div>` +
      `<div class="fu-name"><b>${escapeHtml(u.display_name || u.username)}</b><span>@${escapeHtml(u.username)}</span></div>` +
      `<span class="fu-followers">${u.followers || 0} followers</span>`;
    const fb = document.createElement("button");
    fb.className = "follow-btn" + (u.is_following ? " following" : "");
    fb.textContent = u.is_following ? "✓ Following" : "+ Follow";
    fb.onclick = async (e) => {
      e.stopPropagation();
      try {
        if (u.is_following) { await api.unfollow(u.username); u.is_following = false; }
        else { await api.follow(u.username); u.is_following = true; }
        fb.className = "follow-btn" + (u.is_following ? " following" : "");
        fb.textContent = u.is_following ? "✓ Following" : "+ Follow";
      } catch (err) { showToast("⚠️ " + (err.message || "")); }
    };
    row.appendChild(fb);
    row.onclick = () => { $("#people-modal").classList.add("hidden"); openProfile(u.username); };
    box.appendChild(row);
  }
}

function _renderEditPhoto(photo) { $("#pe-photo").innerHTML = photo ? `<img src="${escapeHtml(photo)}" alt="" />` : "👤"; }
function openEditProfile() {
  const me = state.me || {}, p = state._profile || {};
  const dn = (me.display_name && me.display_name !== me.username) ? me.display_name
    : (p.display_name && p.display_name !== p.username ? p.display_name : "");
  $("#pe-name").value = dn;
  $("#pe-bio").value = (p.bio != null ? p.bio : me.bio) || "";
  $("#pe-hidden").checked = !!(p.profile_hidden || me.profile_hidden);
  state._editPhoto = undefined;
  _renderEditPhoto(me.avatar_image || p.photo);
  $("#profile-edit-modal").classList.remove("hidden");
}
async function saveProfile() {
  const btn = $("#pe-save"); btn.disabled = true;
  try {
    await api.editProfile({ display_name: $("#pe-name").value, bio: $("#pe-bio").value, hidden: $("#pe-hidden").checked });
    if (state._editPhoto === null) { await api.clearProfilePhoto(); }
    else if (typeof state._editPhoto === "string") {
      const [meta, b64] = state._editPhoto.split(",");
      const ext = ((meta.match(/image\/(\w+)/) || [, "png"])[1] || "png").toLowerCase();
      await api.uploadProfilePhoto(b64, ext);
    }
    const me = await api.me(); state.me = me.user || state.me;
    updateAccountBar();
    $("#profile-edit-modal").classList.add("hidden");
    showToast("✓ Profile saved");
    openProfile();
  } catch (e) { showToast("⚠️ " + (e.message || "Couldn't save profile")); }
  finally { btn.disabled = false; }
}

// ---------- rule cards: cards that change how a world works, played into stories ----------
// {{user}} / {{char}} on a card, the way a reader sees them.
function ruleText(t) {
  return String(t || "").replace(/\{\{\s*user\s*\}\}/gi, "the player").replace(/\{\{\s*char\s*\}\}/gi, "the character");
}
function ruleGist(t, cap = 72) {
  const first = ruleText(t).trim().split(/\.\s/)[0].replace(/\.$/, "");
  return first.length <= cap ? first : first.slice(0, cap).replace(/\s+\S*$/, "") + "…";
}
function ruleCardEl(c, opts = {}) {
  const el = document.createElement("article");
  el.className = "rule-card" + (c.builtin ? " builtin" : "") + (opts.inPlay ? " in-play" : "");
  el.dataset.rule = c.id || "";
  el.setAttribute("aria-label", `${c.name} rule card`);
  const tags = (c.tags || []).slice(0, 3).map((t) => `<span class="rc-tag">#${escapeHtml(t)}</span>`).join("");
  const own = c.builtin ? "" : ' translate="no"';         // your own words stay yours; the built-in deck is translated
  el.innerHTML =
    `<div class="rc-face"><span class="rc-icon" aria-hidden="true">${escapeHtml(c.icon || "🃏")}</span>` +
    `<h3 class="rc-name"><span${own}>${escapeHtml(c.name || "Untitled")}</span>${c.nsfw ? ` <span class="tag warn">18+</span>` : ""}</h3>` +
    `<p class="rc-text"${own}>${escapeHtml(ruleText(c.text))}</p>` +
    (tags ? `<div class="rc-tags">${tags}</div>` : "") +
    (opts.inPlay ? `<div class="rc-badge">In play</div>` : c.from_card ? `<div class="rc-from" title="Downloaded from the Community">⇩ From the Community</div>` : "") +
    `</div>`;
  return el;
}
// Worlds › Rule cards: your own cards, then the built-in deck.
function renderRuleCards() {
  const box = $("#rule-list"); if (!box) return;
  box.innerHTML = "";
  const all = state.rulecards || [];
  setTabCount("rules", all.length);
  const q = worldQuery();
  const match = (c) => !q || _matchQ(q, c.name, c.text, (c.tags || []).join(" "));
  const mine = all.filter((c) => !c.builtin && match(c)), built = all.filter((c) => c.builtin && match(c));
  const head = (title, n) => {
    const h = document.createElement("div"); h.className = "rc-sec-head";
    h.innerHTML = `<span>${escapeHtml(title)}</span>${n ? `<span class="tab-n">${n}</span>` : ""}`;
    return h;
  };
  const grid = () => { const g = document.createElement("div"); g.className = "rule-grid"; return g; };
  if (q && !mine.length && !built.length) {
    box.appendChild(libEmpty("No rule cards match", "Nothing matches your search.", [["Clear search", () => clearWorldFilters(), true]]));
    return;
  }
  box.appendChild(head("Your cards", mine.length));
  const g1 = grid();
  for (const c of mine) {
    const el = ruleCardEl(c);
    _cardAction(el, () => openRuleModal(c));
    g1.appendChild(withCardMenu(el, () => [
      { label: "Edit", icon: "edit", fn: () => openRuleModal(c) },
      { label: "Share to Community…", icon: "globe", fn: () => openPublishModal("rule", c) },
      ...(state.story ? [{ label: "Play in this story", icon: "spark", fn: () => playRule(c) }] : []),
      { sep: true },
      { label: "Delete…", icon: "trash", cls: "danger-item", fn: () => deleteRuleCard(c) },
    ], `More for ${c.name}`));
  }
  if (!q) {
    const add = document.createElement("button");
    add.type = "button"; add.className = "rule-card rc-new";
    add.innerHTML = `<span class="rc-icon" aria-hidden="true">＋</span><span>New rule card</span>`;
    add.onclick = () => openRuleModal(null);
    g1.appendChild(add);
  }
  box.appendChild(g1);
  if (built.length) {
    box.appendChild(head("The built-in deck", built.length));
    const g2 = grid();
    for (const c of built) {
      const el = ruleCardEl(c);
      _cardAction(el, () => openRuleModal(c, true));
      el.title = "Copy it to make your own version";
      g2.appendChild(withCardMenu(el, () => [
        { label: "Copy and edit", icon: "copy", fn: () => openRuleModal(c, true) },
        ...(state.story ? [{ label: "Play in this story", icon: "spark", fn: () => playRule(c) }] : []),
      ], `More for ${c.name}`));
    }
    box.appendChild(g2);
  }
}
// The editor: a new card, one of yours, or a copy of a built-in to make your own.
function openRuleModal(card, copy = false) {
  const c = card || {};
  state.editingRuleId = (!copy && c.id && !c.builtin) ? c.id : null;
  $("#rule-modal-title").textContent = state.editingRuleId ? `Edit ${c.name}` : copy ? `Your version of ${c.name}` : "New rule card";
  $("#rc-icon").value = c.icon || "";
  $("#rc-name").value = c.name || "";
  $("#rc-text").value = c.text || "";
  $("#rc-tags").value = (c.tags || []).join(", ");
  $("#rc-nsfw").checked = !!c.nsfw;
  $("#rc-delete").classList.toggle("hidden", !state.editingRuleId);
  $("#rule-modal").classList.remove("hidden");
  $("#rc-name").focus();
}
async function saveRuleFromModal() {
  const body = { id: state.editingRuleId || undefined, name: $("#rc-name").value.trim(), icon: $("#rc-icon").value.trim(),
    text: $("#rc-text").value.trim(), tags: $("#rc-tags").value.split(",").map((t) => t.trim()).filter(Boolean),
    nsfw: $("#rc-nsfw").checked };
  if (!body.name) { showToast("Give the card a name."); $("#rc-name").focus(); return; }
  if (!body.text) { showToast("Write what the card changes about the world."); $("#rc-text").focus(); return; }
  const btn = $("#rc-save"); btn.disabled = true;
  try {
    const saved = await api.saveRulecard(body);
    $("#rule-modal").classList.add("hidden");
    await refreshRulecards();
    if (!$("#deck-modal").classList.contains("hidden")) renderDeck();
    showToast(`✓ Saved “${saved.name}”`);
  } catch (e) { showToast("⚠️ " + (e.message || "Couldn't save the card")); }
  finally { btn.disabled = false; }
}
async function deleteRuleCard(c) {
  if (!c || !c.id || !confirm(`Delete the rule card “${c.name}”? Stories it's already in play in keep it until you lift it.`)) return false;
  try { await api.deleteRulecard(c.id); await refreshRulecards(); showToast("🗑 Rule card deleted"); return true; }
  catch (e) { showToast("⚠️ " + (e.message || "Couldn't delete it")); return false; }
}
async function deleteRuleFromModal() {
  const c = (state.rulecards || []).find((x) => x.id === state.editingRuleId);
  if (await deleteRuleCard(c)) $("#rule-modal").classList.add("hidden");
}
// The deck: play a card into the open story (or lift one that's in play).
function openDeck() {
  if (!state.story) { showToast("Open a story first, then play a card into it."); return; }
  $("#deck-search").value = "";
  renderDeck();
  $("#deck-modal").classList.remove("hidden");
  $("#deck-search").focus();
  if (!(state.rulecards || []).length) refreshRulecards().then(renderDeck);
}
function renderDeck() {
  const grid = $("#deck-grid"); if (!grid) return;
  const q = (($("#deck-search") || {}).value || "").trim().toLowerCase();
  const inPlay = new Map(((state.story && state.story.rules_in_play) || []).map((r) => [r.card_id, r]));
  const full = inPlay.size >= 5;
  let list = (state.rulecards || []).slice().sort((a, b) => (inPlay.has(b.id) - inPlay.has(a.id)) || (a.builtin - b.builtin));
  if (q) list = list.filter((c) => _matchQ(q, c.name, c.text, (c.tags || []).join(" ")));
  grid.innerHTML = "";
  if (!list.length) { grid.innerHTML = `<p class="hint">No cards match.</p>`; return; }
  for (const c of list) {
    const playing = inPlay.get(c.id);
    const el = ruleCardEl(c, { inPlay: !!playing });
    const b = document.createElement("button");
    b.type = "button";
    if (playing) {
      b.className = "ghost rc-play"; b.textContent = "Lift";
      b.title = "Lift it: the world goes back to its usual rules";
      b.onclick = () => liftRule(playing.id, b);
    } else {
      b.className = "primary rc-play"; b.textContent = "Play";
      b.disabled = full; b.title = full ? "Five cards are in play. Lift one first." : `Play ${c.name} into this story`;
      b.onclick = () => playRule(c, b);
    }
    el.appendChild(b);
    grid.appendChild(el);
  }
}
async function playRule(c, btn) {
  if (!state.story) { showToast("Open a story first, then play a card into it."); return; }
  if (state.streaming) { showToast("Let the reply finish, then play the card."); return; }
  if (btn) btn.disabled = true;
  try {
    applyStoryRules(await api.playRule(state.story.id, c.id));
    $("#deck-modal").classList.add("hidden");
    showToast(`${c.icon || "🃏"} ${c.name} is in play`);
    announce(`${c.name} is in play. The next reply shows it arriving.`);
  } catch (e) { showToast("⚠️ " + (e.message || "Couldn't play that card")); if (btn) btn.disabled = false; }
}
async function liftRule(playId, btn) {
  if (!state.story) return;
  if (state.streaming) { showToast("Let the reply finish, then lift the card."); return; }
  if (btn) btn.disabled = true;
  const before = ((state.story && state.story.rules_in_play) || []).find((r) => r.id === playId);
  try {
    applyStoryRules(await api.liftRule(state.story.id, playId));
    showToast(`${before ? before.name : "The card"} was lifted`);
  } catch (e) { showToast("⚠️ " + (e.message || "Couldn't lift it")); if (btn) btn.disabled = false; }
}
// Take the server's word for what's in play; leave the rest of the story as it is.
function applyStoryRules(s) {
  if (!state.story || !s || s.id !== state.story.id) return;
  state.story.rules_in_play = s.rules_in_play || [];
  state.story.rule_events = s.rule_events || [];
  renderMessages();
  renderContextHud();
  if (!$("#deck-modal").classList.contains("hidden")) renderDeck();
}
// The Story panel: the cards in play, each with Lift, and Play a card.
function renderRulesPanel() {
  const box = $("#cp-rules"); if (!box) return;
  const rules = (state.story && state.story.rules_in_play) || [];
  box.innerHTML = "";
  if (!rules.length) {
    const p = document.createElement("p"); p.className = "cp-empty";
    p.textContent = "None in play. A rule card changes how this world works until you lift it.";
    box.appendChild(p);
  }
  for (const r of rules) {
    const row = document.createElement("div");
    row.className = "cp-rule"; row.title = ruleText(r.text);
    row.innerHTML = `<span class="cp-rule-icon" aria-hidden="true">${escapeHtml(r.icon || "🃏")}</span>` +
      `<span class="cp-rule-name">${escapeHtml(r.name)}<span class="cp-rule-gist">${escapeHtml(ruleGist(r.text))}</span></span>`;
    const lift = document.createElement("button");
    lift.type = "button"; lift.className = "mini"; lift.textContent = "Lift";
    lift.setAttribute("aria-label", `Lift ${r.name}`);
    lift.onclick = () => liftRule(r.id, lift);
    row.appendChild(lift);
    box.appendChild(row);
  }
  const play = document.createElement("button");
  play.type = "button"; play.className = "ghost cp-play"; play.id = "cp-play";
  play.innerHTML = `<span aria-hidden="true">🃏</span> <span>Play a card</span>`;
  play.disabled = rules.length >= 5;
  play.onclick = () => { closeContext(); openDeck(); };
  box.appendChild(play);
}
// In the chat, where a card was played or lifted.
function ruleMarker(e) {
  const d = document.createElement("div");
  d.className = "rule-marker " + (e.action === "lifted" ? "lifted" : "played");
  d.setAttribute("role", "note");
  d.innerHTML = `<span class="rm-line" aria-hidden="true"></span><span class="rm-chip"><span aria-hidden="true">${escapeHtml(e.icon || "🃏")}</span> ` +
    `<b>${escapeHtml(e.name || "A rule card")}</b> ${e.action === "lifted" ? "was lifted" : "is in play"}</span><span class="rm-line" aria-hidden="true"></span>`;
  return d;
}

// Share a character (the one open in the editor), a world or a rule card.
function openPublishModal(kind, obj) {
  kind = typeof kind === "string" ? kind : "character";     // a click event when wired straight to a button
  let target = obj;
  if (kind === "character") {
    target = state.characters.find((c) => c.id === state.editingCharId);
    if (!target) { showToast("Save the character first, then share it."); return; }
  }
  if (!target || !target.id) { showToast("Save it first, then share it."); return; }
  state.publishTarget = { kind, id: target.id };
  const nm = escapeHtml(target.name || "this");
  $("#publish-what").innerHTML = kind === "world"
    ? `Publish the world <b>${nm}</b>, with its places, items and lore, as a card anyone can download.`
    : kind === "rule" ? `Publish the rule card <b>${nm}</b> so anyone can add it to their deck.`
    : `Publish <b id="publish-char-name">${nm}</b> (plus its world, places &amp; items, if any) as a card anyone can browse and clone.`;
  $("#publish-title").value = target.name || "";
  $("#publish-blurb").value = (kind === "rule" ? "" : (target.description || (kind === "world" ? target.setting : "") || "")).slice(0, 400);
  $("#publish-genre").value = "";
  let tags = [...(target.tags || [])];
  if (kind === "character") {
    const world = (state.lorebooks || []).find((b) => b.id === target.lorebook_id);
    tags = tags.concat((world && world.tags) || []);
  }
  tags = [...new Set(tags.map((t) => String(t).trim().toLowerCase()).filter(Boolean))];
  $("#publish-tags").value = tags.slice(0, 10).join(", ");
  $("#publish-nsfw").checked = kind === "rule" ? !!target.nsfw : false;
  $("#publish-confirm").checked = false;
  $("#publish-modal").classList.remove("hidden");
}

async function doPublish() {
  const t = state.publishTarget || { kind: "character", id: state.editingCharId };
  if (!t.id) { showToast("Nothing selected to share."); return; }
  if (!$("#publish-confirm").checked) { showToast("Please tick the confirmation box to publish."); return; }
  const title = $("#publish-title").value.trim();
  if (!title) { showToast("Give your card a title."); return; }
  const key = { character: "character_id", world: "world_id", rule: "rulecard_id" }[t.kind] || "character_id";
  const btn = $("#publish-go"); const orig = btn.textContent; btn.disabled = true; btn.textContent = "Publishing…";
  try {
    await api.publishShare({ [key]: t.id, title,
      blurb: $("#publish-blurb").value.trim(), genre: $("#publish-genre").value.trim(),
      tags: $("#publish-tags").value.split(",").map((t) => t.trim()).filter(Boolean),
      nsfw: $("#publish-nsfw").checked, confirm: true });
    $("#publish-modal").classList.add("hidden");
    showToast("✓ Shared to the community!");
  } catch (e) { showToast("⚠️ Publish failed — " + (e.message || "")); }
  finally { btn.disabled = false; btn.textContent = orig; }
}

// ---------- refreshers ----------
async function refreshModelsAll() { await refreshModels(); }
async function refreshCharacters() { state.characters = await api.characters(); renderCharacters(); renderLiveViews(); updateHeader(); if (state.characters.some(artFresh)) artWatch(); }
async function refreshStories() { state.stories = await api.stories(); renderStories(); renderLiveViews(); if (state.stories.some(artFresh)) artWatch(); }
async function refreshPersonas() { state.personas = await api.personas(); renderPersonas(); renderWorldPicker(); }
async function refreshLorebooks() { state.lorebooks = await api.lorebooks(); renderLorebooks(); renderLiveViews(); }
async function refreshItems() { state.items = await api.items(); renderItems(); }
async function refreshGroups() { state.groups = await api.groups(); renderGroups(); }
async function refreshLocations() { state.locations = await api.locations(); renderLocations(); }
async function refreshRulecards() { state.rulecards = await api.rulecards().catch(() => state.rulecards || []); renderRuleCards(); }
async function refreshStarters() { state.starters = await api.listStarters().catch(() => []); renderStoryStarters(); renderLiveViews(); }

// ---------- wiring ----------
function bindModal(id, closeIds) {
  closeIds.forEach((c) => $(c) && ($(c).onclick = () => $(id).classList.add("hidden")));
  $(id).addEventListener("click", (e) => { if (e.target.id === id.slice(1)) $(id).classList.add("hidden"); });
}

function init() {
  $("#model-select").addEventListener("change", (e) => { state.model = e.target.value; prefs.model = e.target.value; });
  $("#retry-ollama").addEventListener("click", (e) => { e.preventDefault(); refreshModels(); });

  // text-to-speech toggle (also in Preferences › Voice)
  try { state.tts = localStorage.getItem("rp_tts") === "1"; } catch { state.tts = false; }
  updateTtsBtn();
  if (!ttsAvailable()) $("#tts-btn").classList.add("hidden");
  $("#tts-btn").onclick = () => setTts(!state.tts);
  setupTtsControls();
  // Discover whether the operator set up server-side cloned voices, then reveal
  // those controls (and the read-aloud toggle) once we know.
  api.ttsStatus().then((s) => {
    state.ttsServer = !!(s && s.enabled);
    state.callsOn = !!(s && s.calls);
    syncCallBtn();
    if (ttsAvailable()) $("#tts-btn").classList.remove("hidden");
    setupTtsControls();
    const pv = $("#prefs-voice-status");
    if (pv) pv.textContent = state.ttsServer ? "Set up — characters can speak in cloned voices" : "Not set up — read-aloud uses your device's voices";
  }).catch(() => { const pv = $("#prefs-voice-status"); if (pv) pv.textContent = "Couldn't check"; });

  // voice calls
  $("#call-btn").onclick = () => startCall();
  $("#call-end").onclick = () => endCall();
  $("#call-mute").onclick = () => callMute();
  $("#call-face").onclick = () => callInterrupt();
  $("#call").addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); endCall(); }
    else if (e.key === "Tab") {                    // keep focus on the call screen
      const f = [...$("#call").querySelectorAll("button:not([disabled])")];
      const i = f.indexOf(document.activeElement);
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
    }
  });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") _callWake(); });

  // story import / full backup
  $("#import-story-btn").onclick = () => openImport();
  $("#import-story-file").addEventListener("change", (e) => {
    const f = e.target.files[0]; e.target.value = "";
    if (!f) return;
    const reader = new FileReader();
    reader.onload = async () => {
      const b64 = String(reader.result).split(",").pop();
      try { const s = await api.importStory(f.name, b64); await refreshStories(); await openStory(s.id); }
      catch (err) { alert("Story import failed: " + err.message); }
    };
    reader.readAsDataURL(f);
  });
  $("#story-search").addEventListener("input", (e) => { state.storyQuery = e.target.value; renderStories(); });
  // the library pages: filters, sort, search, and the New story picker
  const scf = $("#story-char-filter"); if (scf) scf.addEventListener("change", () => { state.storyChar = scf.value; renderStories(); });
  const ssort = $("#story-sort"); if (ssort) ssort.addEventListener("change", () => {
    try { localStorage.setItem("rp-story-sort", ssort.value); } catch (e) {}
    renderStories();
  });
  const csearch = $("#cast-search"); if (csearch) csearch.addEventListener("input", () => {
    state.castQuery = csearch.value; renderCharacters(); renderPersonas(); renderGroups();
  });
  const wsearch = $("#world-search"); if (wsearch) wsearch.addEventListener("input", () => {
    state.worldQuery = wsearch.value; renderLorebooks(); renderLocations(); renderItems(); renderRuleCards();
  });
  const nsb = $("#new-story-btn"); if (nsb) nsb.onclick = () => openNewStory();
  const nss = $("#ns-search"); if (nss) nss.addEventListener("input", () => renderNewStoryGrid(nss.value));
  const nsg = $("#ns-group"); if (nsg) nsg.onclick = () => { closeNewStory(); openGroupModal(); };
  const nsc = $("#ns-create"); if (nsc) nsc.onclick = () => { closeNewStory(); openCreator(); };
  const nsq = $("#ns-quick"); if (nsq) nsq.onclick = () => {
    closeNewStory(); navigate("#/stories");
    setTimeout(() => { const st = $("#stories-starters"); if (st && !st.classList.contains("hidden")) st.scrollIntoView({ behavior: "smooth" }); }, 60);
  };
  if ($("#newstory-modal")) bindModal("#newstory-modal", ["#ns-close"]);
  try { state.activeWorld = localStorage.getItem("rp-world") || ""; } catch {}
  // The world filter appears on each page it narrows; every copy drives the same state.
  document.querySelectorAll(".world-select").forEach((wsel) => wsel.addEventListener("change", () => {
    state.activeWorld = wsel.value;
    try { localStorage.setItem("rp-world", wsel.value); } catch {}
    renderStories(); renderCharacters(); renderPersonas(); renderItems(); renderGroups(); renderLocations();
  }));
  // Theme + palette now live in Preferences › Appearance.
  applyTheme(_theme());
  applyPalette(_palette());
  $("#c-generate").addEventListener("click", generateCharacter);

  // greeting chooser
  $("#greet-cancel").onclick = () => $("#greet-modal").classList.add("hidden");
  bindModal("#greet-modal", []);

  // group scenes
  $("#new-group-btn").onclick = openGroupModal;
  $("#group-cancel").onclick = () => $("#group-modal").classList.add("hidden");
  $("#group-create").onclick = createGroupStory;
  bindModal("#group-modal", []);

  // character modal
  $("#new-char-btn").onclick = () => openCreator();
  bindCreator();
  { const enc = $("#empty-new-char"); if (enc) enc.onclick = () => openCreator(); }  // first-run CTA
  $("#edit-active-char").onclick = () => { const c = currentCharacter(); if (c) openCharModal(c); };
  $("#char-cancel").onclick = closeCharModal;
  $("#char-save").onclick = saveCharFromModal;
  $("#c-add-link").onclick = () => { (state.charLinksDraft = state.charLinksDraft || []).push({ target_id: "", target_type: "", relation: "" }); renderCharLinks(); };
  ["#c-description", "#c-personality", "#c-scenario"].forEach((s) => $(s).addEventListener("input", updatePermTokens));
  $("#c-avatar").addEventListener("input", renderAvatarPreview);
  $("#c-avatar-upload").onclick = () => {
    if (!state.editingCharId) { alert("Save the character first, then add an image."); return; }
    $("#avatar-file").click();
  };
  $("#avatar-file").addEventListener("change", (e) => {
    const f = e.target.files[0]; e.target.value = "";
    if (!f || !state.editingCharId) return;
    const reader = new FileReader();
    reader.onload = async () => {
      const b64 = String(reader.result).split(",").pop();
      const ext = (f.name.split(".").pop() || "png").toLowerCase();
      try {
        const updated = await api.setAvatar(state.editingCharId, b64, ext);
        state.editingCharImage = updated.avatar_image; renderAvatarPreview(); await refreshCharacters();
      } catch (err) { alert("Avatar upload failed: " + err.message); }
    };
    reader.readAsDataURL(f);
  });
  $("#c-avatar-clear").onclick = async () => {
    if (state.editingCharId && state.editingCharImage) {
      try { const r = await api.clearAvatarImg(state.editingCharId); if (!r.ok) throw new Error("server " + r.status); }
      catch (e) { alert("Couldn't clear the image: " + e.message); return; }
    }
    state.editingCharImage = null; renderAvatarPreview(); await refreshCharacters();
  };
  $("#c-avatar-gen").onclick = async () => {
    if (!state.editingCharId) { alert("Save the character first, then generate an image."); return; }
    const desc = prompt("Describe the character's look for an AI image:",
                        ($("#c-description").value || "").slice(0, 200));
    if (!desc) return;
    const btn = $("#c-avatar-gen"); const old = btn.textContent; btn.disabled = true; btn.textContent = "✨ Generating…";
    try {
      const b64 = (await generateImageB64(desc)).split(",").pop();
      const updated = await api.setAvatar(state.editingCharId, b64, "png");
      state.editingCharImage = updated.avatar_image; renderAvatarPreview(); await refreshCharacters();
    } catch (e) { alert("Couldn't generate: " + (e.message || "")); }
    finally { btn.disabled = false; btn.textContent = old; }
  };
  $("#voice-file").addEventListener("change", (e) => {
    const f = e.target.files[0]; e.target.value = "";
    const cb = _pendingVoiceCb; _pendingVoiceCb = null;
    if (!f) return;
    const reader = new FileReader();
    reader.onload = async () => {
      const b64 = String(reader.result).split(",").pop();
      const ext = (f.name.split(".").pop() || "wav").toLowerCase();
      try {
        const v = await api.createVoice({ name: _pendingVoiceName, data_b64: b64, ext });
        await refreshVoices();
        if (cb) cb(v);
        showToast("🎙️ Voice added");
      } catch (err) { alert("Voice upload failed: " + (err.message || err)); }
    };
    reader.readAsDataURL(f);
  });
  $("#c-voice-add").onclick = () => startAddVoice((v) => populateVoiceSelect(v.id));
  $("#c-voice-preview").onclick = () => previewVoice($("#c-voice").value, $("#c-voice-preview"));
  $("#c-voice-manage").onclick = openVoicesModal;
  $("#voices-add").onclick = () => startAddVoice(() => renderVoicesList());
  $("#voices-close").onclick = closeVoicesModal;
  refreshVoices();
  $("#char-delete").onclick = async () => {
    if (!state.editingCharId || !confirm("Delete this character? Saved stories keep working.")) return;
    const r = await api.deleteCharacter(state.editingCharId);
    if (!r.ok) { showToast("⚠️ Couldn't delete — try again"); return; }
    closeCharModal(); await refreshCharacters();
  };
  $("#char-export").onclick = () => { if (state.editingCharId) window.open(`/api/characters/${state.editingCharId}/export${tokenQ()}`, "_blank"); };
  $("#char-share").onclick = openPublishModal;
  // the app shell (router, nav, account menu, Preferences) + the community page
  wireShell();
  wireStudio();
  wireContext();
  wireScene();
  wireChatChrome();
  wireMobileTabs();
  wireCmdK();
  wireSafetyFloor();
  { const wc = $("#welcome-close"); if (wc) wc.onclick = () => $("#welcome-modal").classList.add("hidden"); }
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
    // A check-in notification was tapped: open its story here.
    navigator.serviceWorker.addEventListener("message", (e) => { const d = e.data || {}; if (d.type === "open" && typeof d.hash === "string" && d.hash.startsWith("#/")) navigate(d.hash); });
  }
  $("#community-refresh").onclick = loadCommunity;
  { const cs = $("#community-search"); if (cs) cs.addEventListener("input", renderCommunityCards); }
  ["#community-sort", "#community-kind", "#community-genre", "#community-nsfw", "#community-following"].forEach((s) => {
    const el = $(s); if (el) el.addEventListener("change", renderCommunityCards);
  });
  $("#community-nsfw").addEventListener("change", renderCommunityCards);
  $("#publish-cancel").onclick = () => $("#publish-modal").classList.add("hidden");
  $("#publish-go").onclick = doPublish;
  // Rule cards: the editor, the deck, and sharing a world from its editor.
  $("#new-rule-btn").onclick = () => openRuleModal(null);
  $("#rc-save").onclick = saveRuleFromModal;
  $("#rc-delete").onclick = deleteRuleFromModal;
  bindModal("#rule-modal", ["#rc-cancel"]);
  bindModal("#deck-modal", ["#deck-close"]);
  $("#deck-search").addEventListener("input", renderDeck);
  $("#deck-new").onclick = () => openRuleModal(null);
  $("#lore-share").onclick = shareLoreFromModal;
  const DICE_NAMES = [
    "Elara", "Sebastian", "Nova", "Dmitri", "Isolde", "Rhys", "Mara", "Theo", "Lyra", "Cassius",
    "Seraphina", "Kai", "Rowan", "Anya", "Soren", "Vivienne", "Jasper", "Nadia", "Orion", "Freya",
    "Lucian", "Priya", "Dorian", "Yara", "Ezra", "Celeste", "Malik", "Ingrid", "Silas", "Noor",
    "Vesper", "Idris", "Ophelia", "Ronin", "Thalia", "Amara", "Bastian", "Juno", "Caspian", "Wren",
  ];
  $("#c-name-dice").onclick = () => {
    const cur = $("#c-name").value.trim();
    let pick = cur;
    for (let i = 0; i < 8 && (!pick || pick === cur); i++) pick = DICE_NAMES[Math.floor(Math.random() * DICE_NAMES.length)];
    $("#c-name").value = pick;
    $("#c-name").dispatchEvent(new Event("input", { bubbles: true }));
  };
  bindModal("#char-modal", []);

  // import
  $("#import-char-btn").onclick = () => openImport();
  bindImport();
  $("#import-file").addEventListener("change", (e) => { if (e.target.files[0]) handleImportFile(e.target.files[0]); e.target.value = ""; });

  // persona modal
  $("#new-persona-btn").onclick = () => openPersonaModal(null);
  $("#persona-cancel").onclick = () => $("#persona-modal").classList.add("hidden");
  $("#persona-save").onclick = savePersonaFromModal;
  $("#persona-delete").onclick = async () => {
    if (!state.editingPersonaId || !confirm("Delete this persona?")) return;
    const r = await api.deletePersona(state.editingPersonaId);
    if (!r.ok) { showToast("⚠️ Couldn't delete — try again"); return; }
    $("#persona-modal").classList.add("hidden"); await refreshPersonas();
  };
  bindModal("#persona-modal", []);

  // lorebook modal
  $("#new-lore-btn").onclick = () => openLoreModal(null);
  $("#new-item-btn").onclick = () => openItemModal(null);
  $("#item-cancel").onclick = () => $("#item-modal").classList.add("hidden");
  $("#item-save").onclick = saveItemFromModal;
  $("#item-delete").onclick = async () => {
    if (!state.editingItemId || !confirm("Delete this item?")) return;
    const r = await api.deleteItem(state.editingItemId);
    if (!r.ok) { showToast("⚠️ Couldn't delete — try again"); return; }
    $("#item-modal").classList.add("hidden"); await refreshItems();
  };
  bindModal("#item-modal", []);
  $("#new-location-btn").onclick = () => openLocationModal(null);
  $("#location-cancel").onclick = () => $("#location-modal").classList.add("hidden");
  $("#location-save").onclick = saveLocationFromModal;
  $("#location-delete").onclick = async () => {
    if (!state.editingLocationId || !confirm("Delete this place?")) return;
    const r = await api.deleteLocation(state.editingLocationId);
    if (!r.ok) { showToast("⚠️ Couldn't delete — try again"); return; }
    $("#location-modal").classList.add("hidden"); await refreshLocations();
  };
  bindModal("#location-modal", []);
  $("#new-sgroup-btn").onclick = () => openSGroupModal(null);
  $("#sgroup-cancel").onclick = () => $("#sgroup-modal").classList.add("hidden");
  $("#sgroup-save").onclick = saveSGroupModal;
  $("#sgroup-delete").onclick = async () => {
    if (!state.editingGroupId || !confirm("Delete this group?")) return;
    const r = await api.deleteGroup(state.editingGroupId);
    if (!r.ok) { showToast("⚠️ Couldn't delete — try again"); return; }
    $("#sgroup-modal").classList.add("hidden"); await refreshGroups();
  };
  bindModal("#sgroup-modal", []);
  $("#lore-add-entry").onclick = () => { state.loreDraft.entries.push({ keys: [], content: "", order: 100, position: "before" }); renderLoreEntries(); };
  $("#lore-cancel").onclick = () => $("#lore-modal").classList.add("hidden");
  $("#lore-save").onclick = saveLoreFromModal;
  $("#lore-delete").onclick = async () => {
    if (!state.editingLoreId || !confirm("Delete this lorebook?")) return;
    const r = await api.deleteLorebook(state.editingLoreId);
    if (!r.ok) { showToast("⚠️ Couldn't delete — try again"); return; }
    $("#lore-modal").classList.add("hidden"); await refreshLorebooks();
  };
  bindModal("#lore-modal", []);

  // branches (saved timelines)
  $("#branch-btn").onclick = openBranchModal;
  $("#branch-save").onclick = saveBranchFromModal;
  $("#branch-cancel").onclick = () => $("#branch-modal").classList.add("hidden");
  $("#branch-name").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); saveBranchFromModal(); } });
  bindModal("#branch-modal", []);

  // memories (per-story + per-character)
  $("#memory-btn").onclick = openMemoryModal;
  $("#memory-cancel").onclick = () => $("#memory-modal").classList.add("hidden");
  $("#mem-add-btn").onclick = async () => {
    const t = $("#mem-add-input").value.trim(); if (!t || !state.story) return;
    try { await api.addStoryMemory(state.story.id, t); $("#mem-add-input").value = ""; await renderMemories(); }
    catch (e) { showToast("⚠️ " + e.message); }
  };
  $("#mem-add-input").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("#mem-add-btn").click(); } });
  $("#mem-char-add-btn").onclick = async () => {
    const t = $("#mem-char-add-input").value.trim(); if (!t || !state.memCharId) return;
    try { await api.addCharMemory(state.memCharId, t); $("#mem-char-add-input").value = ""; await renderMemories(); }
    catch (e) { showToast("⚠️ " + e.message); }
  };
  $("#mem-char-add-input").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("#mem-char-add-btn").click(); } });
  bindModal("#memory-modal", []);

  // relationship (character ↔ you)
  $("#rel-badge").onclick = openRelModal;
  $("#rel-save").onclick = saveRelFromModal;
  $("#rel-cancel").onclick = () => $("#rel-modal").classList.add("hidden");
  $("#rel-aff").addEventListener("input", (e) => {
    $("#rel-aff-val").textContent = e.target.value;
    $("#rel-band").textContent = affinityBand(e.target.value);
  });
  bindModal("#rel-modal", []);

  // save chapter (export the session as an Obsidian-friendly markdown note)
  $("#chapter-btn").onclick = async () => {
    if (!state.story) return;
    const label = prompt("Save this session as a chapter.\nOptional name (e.g. “Chapter 3 — The Fenwood”):", "");
    if (label === null) return;  // cancelled
    try {
      const r = await api.saveChapter(state.story.id, label.trim());
      showToast("📓 Saved “" + r.filename + "”");
    } catch (e) { showToast("⚠️ " + e.message); }
  };

  // objectives (story goals / quests)
  $("#objectives-btn").onclick = openObjectivesModal;
  $("#objectives-cancel").onclick = () => $("#objectives-modal").classList.add("hidden");
  $("#obj-add-btn").onclick = async () => {
    const t = $("#obj-add-input").value.trim(); if (!t || !state.story) return;
    try { await api.addObjective(state.story.id, t); $("#obj-add-input").value = ""; await renderObjectives(); }
    catch (e) { showToast("⚠️ " + e.message); }
  };
  $("#obj-add-input").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("#obj-add-btn").click(); } });
  bindModal("#objectives-modal", []);

  // profile / social
  bindModal("#profile-modal", []);                          // pf-close wired per-render; backdrop closes
  bindModal("#profile-edit-modal", ["#pe-cancel"]);
  bindModal("#follow-list-modal", ["#follow-list-close"]);
  const _pfBtn = $("#profile-btn"); if (_pfBtn) _pfBtn.onclick = () => openProfile();
  const _peSave = $("#pe-save"); if (_peSave) _peSave.onclick = saveProfile;
  const _pePwSave = $("#pe-pw-save");
  if (_pePwSave) _pePwSave.onclick = async () => {
    const cur = $("#pe-pw-cur").value, nw = $("#pe-pw-new").value, msg = $("#pe-pw-msg");
    if (!cur || !nw) { msg.textContent = "Fill in both fields."; return; }
    _pePwSave.disabled = true; msg.textContent = "";
    try {
      await api.changePassword(cur, nw);
      msg.textContent = "✓ Password updated — other devices were signed out.";
      $("#pe-pw-cur").value = ""; $("#pe-pw-new").value = "";
    } catch (e) { msg.textContent = "⚠️ " + (e.message || "Couldn't change password."); }
    finally { _pePwSave.disabled = false; }
  };
  const _pePick = $("#pe-photo-btn"); if (_pePick) _pePick.onclick = () => $("#profile-photo-file").click();
  const _peClear = $("#pe-photo-clear"); if (_peClear) _peClear.onclick = () => { state._editPhoto = null; _renderEditPhoto(null); };
  const _peGen = $("#pe-photo-gen");
  if (_peGen) _peGen.onclick = async () => {
    const desc = prompt("Describe your profile picture for an AI image:");
    if (!desc) return;
    const old = _peGen.textContent; _peGen.disabled = true; _peGen.textContent = "✨ Generating…";
    try {
      const dataUrl = await generateImageB64(desc);
      state._editPhoto = dataUrl; _renderEditPhoto(dataUrl);   // Save uploads it
    } catch (e) { showToast("⚠️ " + (e.message || "Couldn't generate")); }
    finally { _peGen.disabled = false; _peGen.textContent = old; }
  };
  const _ppf = $("#profile-photo-file");
  if (_ppf) _ppf.onchange = () => {
    const f = _ppf.files && _ppf.files[0]; if (!f) return;
    const rd = new FileReader();
    rd.onload = () => { state._editPhoto = rd.result; _renderEditPhoto(rd.result); };
    rd.readAsDataURL(f);
    _ppf.value = "";
  };
  const _peopleBtn = $("#people-btn"); if (_peopleBtn) _peopleBtn.onclick = () => openPeople();
  bindModal("#people-modal", ["#people-close"]);
  const _peopleInp = $("#people-search");
  if (_peopleInp) _peopleInp.addEventListener("input", () => {
    clearTimeout(_peopleTimer);
    _peopleTimer = setTimeout(() => runPeopleSearch(_peopleInp.value), 250);
  });
  const _notifBtn = $("#notif-btn"); if (_notifBtn) _notifBtn.onclick = () => openNotifications();
  bindModal("#notif-modal", ["#notif-close"]);

  // settings drawer
  $("#settings-btn").onclick = openSettings;
  $("#settings-cancel").onclick = () => $("#settings-modal").classList.add("hidden");
  $("#settings-save").onclick = saveSettings;
  { const b = $("#s-items-all"); if (b) b.onclick = toggleAllStoryItems; }
  { const b = $("#s-locations-all"); if (b) b.onclick = toggleAllStoryLocations; }

  // world memory: reindex the Obsidian vault
  $("#s-vault-reindex").onclick = async () => {
    const b = $("#s-vault-reindex"); const orig = b.textContent;
    b.disabled = true; b.textContent = "Indexing…";
    try { const r = await api.reindexVault(); showToast(`📚 Indexed ${r.indexed} passage(s)`); await refreshVaultStatus(); }
    catch (e) { showToast("⚠️ " + e.message); }
    finally { b.disabled = false; b.textContent = orig; }
  };

  // world export: write characters/lore/chapters into Worlds/<name>/ (Galaxy layout)
  $("#s-vault-export").onclick = async () => {
    const dflt = state.activeWorld || (state.story && state.story.world) || "My World";
    const name = (prompt("Name this world (a 'solar system' folder in your vault):",
                         dflt) || "").trim();
    if (!name) return;
    const b = $("#s-vault-export"); const orig = b.textContent;
    b.disabled = true; b.textContent = "Exporting…";
    try {
      const r = await api.exportWorld({ world: name });
      showToast(`🌌 Exported “${r.world}” — ${r.characters} char · ${r.lore} lore · ${r.chapters} chapter(s)`);
    } catch (e) { showToast("⚠️ " + e.message); }
    finally { b.disabled = false; b.textContent = orig; }
  };

  // scene background (uploads/clears immediately, like avatars)
  $("#s-bg-upload").onclick = () => { if (state.story) $("#s-bg-file").click(); };
  $("#s-bg-file").addEventListener("change", (e) => {
    const f = e.target.files[0]; e.target.value = "";
    if (!f || !state.story) return;
    const reader = new FileReader();
    reader.onload = async () => {
      const b64 = String(reader.result).split(",").pop();
      const ext = (f.name.split(".").pop() || "png").toLowerCase();
      try {
        state.story = await api.setBackground(state.story.id, b64, ext);
        renderBgPreview(); applyBackground(); refreshStories();
        showToast("🖼 Background set");
      } catch (err) { showToast("⚠️ " + err.message); }
    };
    reader.readAsDataURL(f);
  });
  $("#s-bg-clear").onclick = () => clearSceneImage();
  $("#s-temp").addEventListener("input", (e) => $("#s-temp-val").textContent = (+e.target.value).toFixed(2));
  $("#s-ctx").addEventListener("input", (e) => $("#s-ctx-val").textContent = e.target.value);
  $("#s-pred").addEventListener("input", (e) => $("#s-pred-val").textContent = e.target.value);
  $("#s-reset-preset").onclick = async () => {
    const p = (await api.presets($("#s-model").value)).settings;
    $("#s-temp").value = p.temperature; $("#s-temp-val").textContent = (+p.temperature).toFixed(2);
    $("#s-ctx").value = p.num_ctx; $("#s-ctx-val").textContent = p.num_ctx;
    $("#s-pred").value = p.num_predict; $("#s-pred-val").textContent = p.num_predict;
    $("#s-minp").value = p.min_p; $("#s-topp").value = p.top_p; $("#s-topk").value = p.top_k;
    $("#s-reppen").value = p.repeat_penalty; $("#s-repn").value = p.repeat_last_n;
  };

  // saveable sampler presets
  $("#s-preset-list").addEventListener("change", () => {
    const p = state.samplerPresets.find((x) => x.id === $("#s-preset-list").value);
    if (p) { applySamplerSettings(p.settings || {}); $("#s-preset-name").value = p.name; }
  });
  $("#s-preset-save").onclick = async () => {
    const name = ($("#s-preset-name").value || "").trim()
      || (state.samplerPresets.find((x) => x.id === $("#s-preset-list").value) || {}).name;
    if (!name) { showToast("Name the preset first."); return; }
    // Same name overwrites that preset; a new name creates one.
    const match = state.samplerPresets.find((x) => (x.name || "").toLowerCase() === name.toLowerCase());
    try {
      const saved = await api.saveSamplerPreset({ id: match ? match.id : undefined, name, settings: currentSamplerInputs() });
      await loadSamplerPresets(saved.id);
      $("#s-preset-name").value = saved.name;
      showToast("💾 Preset saved");
    } catch (e) { showToast("⚠️ " + e.message); }
  };
  $("#s-preset-del").onclick = async () => {
    const sel = $("#s-preset-list").value;
    if (!sel) { showToast("Pick a preset to delete."); return; }
    try { await api.deleteSamplerPreset(sel); $("#s-preset-name").value = ""; await loadSamplerPresets(); showToast("🗑 Preset deleted"); }
    catch (e) { showToast("⚠️ " + e.message); }
  };

  // mood (save on change)
  $("#mood-select").addEventListener("change", async () => {
    if (!state.story) return;
    state.story = await api.storyMeta(state.story.id, { mood: $("#mood-select").value });
  });

  // the story's lines + veils (save on change; sent to the AI every turn)
  const LIMIT_SAVED = { lines: "🚫 Lines saved", veils: "🌒 Veils saved", ask_first: "Ask-first saved" };
  ["lines", "veils", "ask_first"].forEach((k) => {
    const el = $("#s-" + k);
    if (el) el.addEventListener("change", async () => {
      if (!state.story) return;
      try { state.story = await api.storyMeta(state.story.id, { [k]: el.value }); showToast(LIMIT_SAVED[k]); renderMessages(); }
      catch (e) { showToast("⚠️ " + e.message); }
    });
  });
  ["intensity", "pacing"].forEach((k) => {
    const el = $("#s-" + k);
    if (el) el.addEventListener("change", async () => {
      if (!state.story) return;
      try {
        state.story = await api.storyMeta(state.story.id, { [k]: el.value });
        const lbl = (k === "intensity" ? INTENSITY_LABEL : PACING_LABEL)[el.value];
        showToast(`${k === "intensity" ? "Intensity" : "Pacing"} for this story: ${lbl || "your default"}`);
        renderMessages();
      } catch (e) { showToast("⚠️ " + e.message); }
    });
  });
  const offRec = $("#s-off-record");
  if (offRec) offRec.addEventListener("change", () => setOffRecord(offRec.checked));
  const offBtn = $("#off-record-btn");
  if (offBtn) offBtn.addEventListener("click", () => { if (state.story) setOffRecord(!state.story.off_record); });
  const ciBtn = $("#checkins-btn");
  if (ciBtn) ciBtn.addEventListener("click", () => { if (state.story) setStoryCheckins(state.story.id, !!state.story.checkins_off); });

  // author's note (save on blur)
  $("#an-input").addEventListener("change", async () => {
    if (!state.story) return;
    const an = state.story.authors_note || { depth: 4, role: "system" };
    an.text = $("#an-input").value;
    state.story = await api.storyMeta(state.story.id, { authors_note: an });
  });

  // composer
  const input = $("#input");
  input.addEventListener("input", () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 160) + "px"; });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#composer").requestSubmit(); } });
  $("#composer").addEventListener("submit", (e) => {
    e.preventDefault();
    if (state.streaming) return;           // the box is read-only while a reply streams
    const text = input.value.trim();
    if (!text) return;
    const ooc = _ooc;
    input.value = ""; input.style.height = "auto";
    if (ooc) setOoc(false);                // OOC covers one line, then the story resumes
    chatAction("send", text, null, null, { ooc });
  });
  $("#stop-btn").onclick = () => { if (state.abort) state.abort.abort(); };

  bindShortcuts();

  // auth form wiring (no-op visually unless accounts mode is on)
  $("#auth-form").addEventListener("submit", (e) => { e.preventDefault(); submitAuth(); });
  $("#auth-toggle").onclick = (e) => { e.preventDefault(); setAuthMode(state.authMode === "login" ? "signup" : "login"); };
  // Show/hide password — lets you see exactly what was typed/autofilled (catches
  // iOS autofill or a mistyped character that silently breaks login). Used on the
  // login box and on both change-password fields in Edit Profile.
  function wirePwEye(eyeId, inputId) {
    const eye = $(eyeId), inp = $(inputId);
    if (!eye || !inp) return;
    eye.onclick = () => {
      const show = inp.type === "password";
      inp.type = show ? "text" : "password";
      eye.textContent = show ? "🙈" : "👁";
      const lbl = show ? "Hide password" : "Show password";
      eye.setAttribute("aria-label", lbl); eye.setAttribute("title", lbl);
      inp.focus();
    };
  }
  wirePwEye("#auth-pass-eye", "#auth-pass");
  wirePwEye("#pe-pw-cur-eye", "#pe-pw-cur");
  wirePwEye("#pe-pw-new-eye", "#pe-pw-new");
  ["#auth-age", "#auth-terms"].forEach((sel) => { const el = $(sel); if (el) el.onchange = syncSignupGate; });
  const lo = $("#logout-btn"); if (lo) lo.onclick = async () => { try { await api.logout(); } catch {} location.reload(); };
  const ib = $("#invite-btn"); if (ib) ib.onclick = createInviteFlow;
  const ab = $("#admin-btn"); if (ab) ab.onclick = openAdmin;
  const ac = $("#admin-close"); if (ac) ac.onclick = () => $("#admin-modal").classList.add("hidden");
  const ani = $("#admin-new-invite"); if (ani) ani.onclick = async () => { await createInviteFlow(); await renderAdminInvites(); };
  const aso = $("#admin-signup-open"); if (aso) aso.onchange = saveSignupGate;
  const asc = $("#admin-signup-cap"); if (asc) asc.onchange = () => { if ($("#admin-signup-open").checked) saveSignupGate(); };

  // initial load — gated by auth when accounts mode is on
  (async () => {
    if (!(await ensureAuth())) return;   // shows the login overlay; stops until signed in
    await loadInitialData();
  })();
}

async function loadInitialData() {
  loadUserPrefs();         // Content & limits + discretion (blur, discreet title, privacy cover)
  await refreshModels();
  startAiPolling();        // keep the sidebar's AI card live (asleep / waking / running / offline)
  await loadFavorites();   // so story / community stars render correct on first paint
  refreshNotifBadge();     // background: light up the 🔔 badge if anything's waiting
  api.imagesStatus().then((s) => { state.imagesEnabled = !!s.enabled; applyImagesEnabled(); }).catch(() => {});
  await Promise.all([refreshCharacters(), refreshStories(), refreshPersonas(), refreshLorebooks(), refreshItems(), refreshGroups(), refreshLocations(), refreshStarters(), refreshRulecards()]);
  await renderRoute();   // land on whatever page the URL names (default: Home)
  startCheckinPolling();  // characters who checked in while you were away
}

// ---------- accounts (dormant unless the server has LANTERN_ACCOUNTS on) ----------
async function ensureAuth() {
  let me;
  try { me = await api.me(); } catch { me = { accounts: false, user: null }; }
  state.accounts = !!me.accounts;
  state.supportOn = !!me.support;          // a "Support LANTERN" page is set up on the server
  state.signupOpen = !!me.signup_open;      // signups are open: no invite code needed
  state.languages = me.languages || [];     // what stories can be told in
  state.menuLanguages = me.menu_languages || ["en"];
  const supRow = $("#set-support"); if (supRow) supRow.classList.toggle("hidden", !state.supportOn);
  state.lock = me.lock || null;
  if (me.lock && me.lock.locked) {            // locked: only the PIN screen until it's entered
    state.me = null; _needsBoot = true;
    hideAuthOverlay(); showLockScreen();
    return false;
  }
  state.me = me.user || null;
  updateAccountBar();
  if (me.accounts && !me.user) { showAuthOverlay(); return false; }
  hideAuthOverlay();
  startLockWatch();
  return true;
}

function setAuthMode(mode) {
  state.authMode = mode;
  const signup = mode === "signup";
  $("#auth-title").textContent = signup ? "Create your account" : "Welcome back";
  $("#auth-submit").textContent = signup ? "Sign up" : "Log in";
  $("#auth-signup-only").style.display = signup ? "" : "none";
  $("#auth-invite").style.display = state.signupOpen ? "none" : "";      // open signups: no code
  const lpa = $("#lp-access"); if (lpa) lpa.textContent = state.signupOpen ? "Open for testing" : "Invite-only";
  $("#auth-toggle").textContent = signup ? "Have an account? Log in"
    : (state.signupOpen ? "New here? Create an account" : "Have an invite? Create an account");
  $("#auth-error").textContent = "";
  syncSignupGate();
}

// Creating an account is gated on confirming 18+ AND agreeing to the Terms:
// the Sign up button stays disabled until both boxes are ticked. (The server
// enforces this too — this is just so it's obvious in the browser.)
function syncSignupGate() {
  const btn = $("#auth-submit"); if (!btn) return;
  if (state.authMode !== "signup") { btn.disabled = false; return; }
  const age = $("#auth-age"), terms = $("#auth-terms");
  btn.disabled = !(age && age.checked && terms && terms.checked);
}

function showAuthOverlay() {
  setAuthMode(state.authMode || "login");      // refresh the wording (signups may have opened)
  $("#auth-overlay").classList.remove("hidden");
  const u = $("#auth-user"); if (u) u.focus();
}
function hideAuthOverlay() { $("#auth-overlay").classList.add("hidden"); }

async function submitAuth() {
  const err = $("#auth-error"); err.textContent = "";
  const username = $("#auth-user").value.trim();
  const password = $("#auth-pass").value;
  try {
    if (state.authMode === "signup") {
      if (!$("#auth-age").checked || !$("#auth-terms").checked) {
        err.textContent = "Please confirm you're 18 or older and agree to the Terms.";
        return;
      }
      await api.signup({ username, password, invite: $("#auth-invite").value.trim(),
                         age_confirm: $("#auth-age").checked, agree_terms: $("#auth-terms").checked });
    } else {
      await api.login({ username, password });
    }
    hideAuthOverlay();
    await ensureAuth();
    await loadInitialData();
  } catch (e) { err.textContent = e.message || "Something went wrong."; }
}

function updateAccountBar() {
  const bar = $("#account-bar"); if (!bar) return;
  const na = $("#nav-admin");
  if (state.accounts && state.me) {
    bar.classList.remove("hidden");
    const isAdmin = state.me.role === "admin";
    const name = state.me.display_name || state.me.username || "";
    const nm = $("#account-name"); if (nm) nm.textContent = name + (isAdmin ? " · admin" : "");
    const av = $("#account-avatar");
    if (av) {
      const photo = state.me.avatar_image;
      if (photo) av.innerHTML = `<img src="${escapeHtml(photo)}" alt="" />`;
      else av.textContent = (name.trim()[0] || "?").toUpperCase();
    }
    const ib = $("#invite-btn"); if (ib) ib.style.display = isAdmin ? "" : "none";
    const ab = $("#admin-btn"); if (ab) ab.style.display = isAdmin ? "" : "none";
    if (na) na.classList.toggle("hidden", !isAdmin);
  } else {
    bar.classList.add("hidden");
    if (na) na.classList.add("hidden");
  }
}

async function createInviteFlow() {
  try {
    const r = await api.createInvite();
    const code = r.invite.code;
    try { await navigator.clipboard.writeText(code); } catch {}
    showToast("🎟️ Invite code (copied): " + code);
  } catch (e) { showToast("⚠️ " + e.message); }
}

// ---------- admin dashboard (M2) ----------
async function openAdmin() {
  $("#admin-peek").classList.add("hidden");
  $("#admin-modal").classList.remove("hidden");
  await Promise.all([renderAdminSafety(), renderAdminUsers(), renderAdminSignup(), renderAdminInvites(), renderAdminContacts(), renderAdminShare(), renderAdminUserReports()]);
}

// Safety floor: TAKE IT DOWN requests (48-hour clock), refused image requests,
// the anonymous crisis-card count, and whether the pod's output check is on.
const _TD_LABEL = { open: "open", removed: "removed", resolved: "resolved", rejected: "rejected" };
const _BLOCK_LABEL = { minor: "minor-coded", real_person: "real person", output: "output check" };
async function renderAdminSafety() {
  const box = $("#admin-takedowns"); const head = $("#admin-safety-head");
  const st = $("#admin-safety-status"); const bl = $("#admin-blocked"); const blh = $("#admin-blocked-head");
  if (!box) return;
  box.textContent = "Loading…";
  try {
    const s = await api.adminSafety();
    const open = s.open_takedowns || 0;
    const ageOpen = s.open_age_reviews || 0;
    if (head) head.textContent = "Safety" + (ageOpen ? ` · ${ageOpen} age review${ageOpen > 1 ? "s" : ""}` : "") +
      (open ? ` · ${open} removal request${open > 1 ? "s" : ""} open` : "");
    renderAgeReviews(s.age_reviews || []);
    const ic = s.image_check || {};
    const check = !ic.enabled ? "Image generation is off."
      : !ic.reachable ? "Image pod unreachable — output check unknown."
      : ic.output_check ? `Image output check: on (threshold ${ic.threshold}).`
      : "⚠️ Image output check: OFF — update the image server on the pod.";
    const gpu = ic.gpu ? ` GPU: ${ic.gpu.free_gb} of ${ic.gpu.total_gb} GB free.` : "";
    const problem = ic.problem
      ? ` ⚠️ Image server problem${ic.problem_at ? ` (${ic.problem_at})` : ""}: ${ic.problem}` : "";
    if (st) st.textContent = `${check}${gpu} Crisis cards shown: ${(s.crisis || {}).total || 0}.` +
      (s.blocklist ? " Custom blocklist: on." : "") + problem;
    const tds = s.takedowns || [];
    box.innerHTML = tds.length ? "" : "No removal requests.";
    tds.forEach((t) => {
      const row = document.createElement("div");
      row.className = "admin-row msg" + (t.status === "open" ? " unread" : "");
      const when = t.created ? new Date(t.created * 1000).toLocaleString() : "";
      const h = Number(t.hours_left);
      const clock = t.status !== "open" ? "" : (h > 0 ? ` <span class="tag warn">${Math.floor(h)}h left</span>` : ' <span class="tag warn">OVERDUE</span>');
      const log = (t.log || []).map((l) => `<div class="admin-row-sub">↳ ${escapeHtml(l.by || "")}: ${escapeHtml(l.what || "")}</div>`).join("");
      row.innerHTML =
        `<div class="admin-row-main"><b>${escapeHtml(t.name || "Request")}</b>` +
        ` <span class="tag">${escapeHtml(_TD_LABEL[t.status] || t.status || "")}</span>${clock}` +
        `<div class="admin-row-sub">${escapeHtml(t.relationship === "authorized" ? "for someone they represent" : "about themselves")} · ${escapeHtml(t.contact || "")}${when ? " · " + escapeHtml(when) : ""}</div>` +
        `<div class="admin-msg-body">📍 ${escapeHtml(t.location || "")}${t.details ? "\n" + escapeHtml(t.details) : ""}</div>${log}</div>`;
      const acts = document.createElement("div"); acts.className = "admin-row-acts";
      const mk = (txt, title, fn) => { const b = document.createElement("button"); b.className = "mini"; b.textContent = txt; b.title = title; b.onclick = fn; acts.appendChild(b); };
      if (t.status === "open") {
        mk("🗑", "Remove the image + identical copies", async () => {
          const isLink = /\/(images|avatars|pfp)\//i.test(t.location || "");
          const loc = isLink ? "" : prompt("Paste the LANTERN image link to remove (it contains /images/, /avatars/ or /pfp/):", "");
          if (!isLink && !loc) return;
          try { const r = await api.takedownRemove(t.id, loc); showToast((r.ok ? "🗑 " : "⚠️ ") + (r.detail || "")); await renderAdminSafety(); }
          catch (e) { showToast("⚠️ " + e.message); }
        });
        mk("✓", "Mark resolved (handled another way)", async () => {
          const note = prompt("Optional note — what was done?", "") ?? null; if (note === null) return;
          try { await api.takedownStatus(t.id, "resolved", note); await renderAdminSafety(); } catch (e) { showToast("⚠️ " + e.message); }
        });
        mk("✕", "Reject (not valid)", async () => {
          const note = prompt("Why is it being rejected? (kept on the request)", ""); if (note === null) return;
          try { await api.takedownStatus(t.id, "rejected", note); await renderAdminSafety(); } catch (e) { showToast("⚠️ " + e.message); }
        });
      } else {
        mk("↺", "Reopen", async () => { try { await api.takedownStatus(t.id, "open", ""); await renderAdminSafety(); } catch (e) { showToast("⚠️ " + e.message); } });
      }
      const addr = ((t.contact || "").match(_EMAIL_IN_TEXT) || [])[0];
      if (addr) {
        mk("✉", "Email the requester", () => openAdminReply(box, {
          to: addr, name: t.name, subject: "LANTERN — your removal request " + t.id, mail: s.mail,
          send: (subject, message) => api.replyTakedown(t.id, { subject, message }),
          done: renderAdminSafety,
        }));
      }
      row.appendChild(acts);
      box.appendChild(row);
    });
    const ev = s.events || [];
    if (blh) blh.textContent = "Refused image requests" + (ev.length ? ` · ${ev.length}` : "");
    if (bl) {
      bl.innerHTML = ev.length ? "" : "None so far.";
      ev.forEach((e) => {
        const row = document.createElement("div"); row.className = "admin-row";
        const when = e.created ? new Date(e.created * 1000).toLocaleString() : "";
        row.innerHTML = `<div class="admin-row-main"><span class="tag warn">${escapeHtml(_BLOCK_LABEL[e.reason] || e.reason || "")}</span> ` +
          `<b>@${escapeHtml(e.username || "local")}</b><div class="admin-row-sub">${escapeHtml(when)}</div>` +
          `<div class="admin-msg-body">${escapeHtml(e.text || "")}</div></div>`;
        bl.appendChild(row);
      });
    }
  } catch (e) { box.textContent = "⚠️ " + e.message; }
}

// Minor signal: accounts that said they (or the character they play) are under
// 18. Held (non-sexual, image tools paused) until the admin decides.
const _AGE_LABEL = { open: "needs review", kept: "kept restricted", cleared: "cleared", suspended: "suspended" };
const _AGE_WHERE = { chat: "in a chat", "edited message": "in an edited message", "director's note": "in a director's note",
  bio: "in their profile bio", persona: "in a persona", creator: "in the character creator", "imported chat": "in a chat they imported" };
function _markMatch(text, match) {
  const t = String(text || ""); const m = String(match || "");
  const i = m ? t.toLowerCase().indexOf(m.toLowerCase()) : -1;
  if (i < 0) return escapeHtml(t);
  return escapeHtml(t.slice(0, i)) + "<mark>" + escapeHtml(t.slice(i, i + m.length)) + "</mark>" + escapeHtml(t.slice(i + m.length));
}
function renderAgeReviews(reviews) {
  const box = $("#admin-age"); const head = $("#admin-age-head");
  if (!box) return;
  const open = reviews.filter((r) => r.status === "open").length;
  if (head) head.textContent = "Age reviews: accounts that said they're under 18" + (open ? ` · ${open} waiting` : "");
  box.innerHTML = reviews.length ? "" : "None. Accounts that say they're under 18 show up here.";
  reviews.forEach((r) => {
    const row = document.createElement("div");
    row.className = "admin-row msg" + (r.status === "open" ? " unread" : "");
    const when = (t) => (t ? new Date(t * 1000).toLocaleString() : "");
    const sigs = (r.signals || []).slice(0, 3).map((g) =>
      `<div class="admin-age-sig"><small>${escapeHtml(_AGE_WHERE[g.where] || g.where || "")} · ${escapeHtml(when(g.at))}</small>${_markMatch(g.excerpt, g.match)}</div>`).join("");
    const more = (r.signal_count || 0) > 3 ? `<div class="admin-row-sub">…and ${r.signal_count - 3} earlier</div>` : "";
    const fresh = r.status !== "open" && r.new_since_decision ? ` <span class="tag warn">${r.new_since_decision} new since your decision</span>` : "";
    const log = (r.log || []).slice(-3).map((l) => `<div class="admin-row-sub">↳ ${escapeHtml(l.by || "")}: ${escapeHtml(l.what || "")} · ${escapeHtml(when(l.at))}</div>`).join("");
    row.innerHTML =
      `<div class="admin-row-main"><b>@${escapeHtml(r.username || "?")}</b>` +
      ` <span class="tag ${r.status === "open" ? "warn" : "hold"}">${escapeHtml(_AGE_LABEL[r.status] || r.status || "")}</span>` +
      (r.suspended && r.status !== "suspended" ? ' <span class="tag warn">suspended</span>' : "") +
      (r.deleted ? ' <span class="tag">account deleted</span>' : "") + fresh +
      `<div class="admin-row-sub">${r.held ? "Limited to non-sexual stories, image tools paused" : "No limit on the account"}` +
      ` · first held ${escapeHtml(when(r.opened))}</div>${sigs}${more}${log}</div>`;
    const acts = document.createElement("div"); acts.className = "admin-row-acts";
    const mk = (txt, title, fn) => { const b = document.createElement("button"); b.className = "mini"; b.textContent = txt; b.title = title; b.onclick = fn; acts.appendChild(b); };
    const act = async (action, note) => {
      try { await api.ageReview(r.user_id, action, note); await renderAdminSafety(); renderAdminUsers(); }
      catch (e) { showToast("⚠️ " + e.message); }
    };
    if (r.deleted) { row.appendChild(acts); box.appendChild(row); return; }
    if (r.status !== "cleared") {
      mk("✓", "Clear: they're an adult. Lifts the limit (their earlier approval comes back)", async () => {
        const note = prompt(`Lift the limit on @${r.username}? Only if you're satisfied they're an adult.\nOptional note (kept on the review):`, "");
        if (note !== null) await act("clear", note);
      });
    }
    if (r.status === "open") {
      mk("🔒", "Keep restricted: stays non-sexual with image tools paused", async () => {
        const note = prompt("Optional note: why keep it restricted?", "");
        if (note !== null) await act("keep", note);
      });
    }
    if (r.status !== "suspended") {
      mk("⏸", "Suspend the account (signs them out)", async () => {
        if (!confirm(`Suspend @${r.username}? They're signed out and can't log in.`)) return;
        await act("suspend", "");
      });
    }
    if (r.status !== "open") mk("↺", "Reopen the review (holds the account again)", () => act("reopen", ""));
    mk("👁", "Peek into their world", () => peekWorld({ id: r.user_id, username: r.username }));
    row.appendChild(acts);
    box.appendChild(row);
  });
}

async function renderAdminUserReports() {
  const box = $("#admin-user-reports"); const head = $("#admin-user-reports-head");
  if (!box) return;
  box.textContent = "Loading…";
  try {
    const reps = (await api.adminUserReports()).reports || [];
    if (head) head.textContent = "User reports" + (reps.length ? ` · ${reps.length}` : "");
    box.innerHTML = reps.length ? "" : "No user reports.";
    reps.forEach((r) => {
      const row = document.createElement("div"); row.className = "admin-row";
      const when = r.created ? new Date(r.created * 1000).toLocaleString() : "";
      row.innerHTML =
        `<div class="admin-row-main"><b>@${escapeHtml(r.target_username || "?")}</b>` +
        `<div class="admin-row-sub">reported by @${escapeHtml(r.by || "?")}${when ? " · " + escapeHtml(when) : ""}</div>` +
        (r.reason ? `<div class="admin-msg-body">${escapeHtml(r.reason)}</div>` : "") + `</div>`;
      const acts = document.createElement("div"); acts.className = "admin-row-acts";
      const view = document.createElement("button");
      view.className = "mini"; view.textContent = "👤"; view.title = "View profile";
      view.onclick = () => { $("#admin-modal").classList.add("hidden"); openProfile(r.target_username); };
      acts.appendChild(view);
      row.appendChild(acts);
      box.appendChild(row);
    });
  } catch (e) { box.textContent = "⚠️ " + e.message; }
}

async function renderAdminShare() {
  const box = $("#admin-share"); const head = $("#admin-share-head");
  if (!box) return;
  box.textContent = "Loading…";
  try {
    const res = await api.adminShare();
    const cards = res.cards || [];
    const flagged = cards.filter((c) => c.reports > 0).length;
    if (head) head.textContent = "Shared cards" + (flagged ? ` · ${flagged} flagged` : "");
    box.innerHTML = cards.length ? "" : "No cards shared yet.";
    cards.forEach((c) => {
      const row = document.createElement("div");
      row.className = "admin-row" + (c.reports ? " unread" : "");
      row.innerHTML =
        `<div class="admin-row-main"><b>${escapeHtml(c.title || "Untitled")}</b>` +
        (c.nsfw ? ' <span class="tag warn">18+</span>' : "") +
        (c.hidden ? ' <span class="tag">hidden</span>' : "") +
        (c.reports ? ` <span class="tag warn">⚑ ${c.reports}</span>` : "") +
        `<div class="admin-row-sub">by @${escapeHtml(c.author || "anonymous")} · ${escapeHtml(c.char_name || "")} · ⇩ ${c.clones || 0}</div></div>`;
      const acts = document.createElement("div"); acts.className = "admin-row-acts";
      const hide = document.createElement("button");
      hide.className = "mini"; hide.textContent = c.hidden ? "👁" : "🙈";
      hide.title = c.hidden ? "Un-hide" : "Hide from browse";
      hide.onclick = async () => { try { await api.adminShareHide(c.id); await renderAdminShare(); } catch (e) { showToast("⚠️ " + e.message); } };
      acts.appendChild(hide);
      const del = document.createElement("button");
      del.className = "mini"; del.textContent = "🗑"; del.title = "Remove permanently";
      del.onclick = async () => {
        if (!confirm(`Remove “${c.title}” from the community for everyone?`)) return;
        try { await api.unpublishShare(c.id); await renderAdminShare(); } catch (e) { showToast("⚠️ " + e.message); }
      };
      acts.appendChild(del);
      row.appendChild(acts);
      box.appendChild(row);
    });
  } catch (e) { box.textContent = "Couldn't load shared cards."; }
}

async function renderAdminUsers() {
  const box = $("#admin-users"); box.textContent = "Loading…";
  try {
    const users = (await api.adminUsers()).users || [];
    box.innerHTML = users.length ? "" : "No accounts yet.";
    users.forEach((u) => {
      const row = document.createElement("div");
      row.className = "admin-row" + (u.suspended ? " suspended" : "");
      row.innerHTML =
        `<div class="admin-row-main"><b>${escapeHtml(u.username)}</b>` +
        (u.role === "admin" ? ' <span class="tag">admin</span>' : "") +
        (u.suspended ? ' <span class="tag warn">suspended</span>' : "") +
        (u.age_hold ? ' <span class="tag hold" title="Said they\'re under 18 — see Safety › Age reviews">age review</span>' : "") +
        `<div class="admin-row-sub">${u.characters} char · ${u.stories} stories</div></div>`;
      const acts = document.createElement("div"); acts.className = "admin-row-acts";
      if (u.role !== "admin") {
        const cont = document.createElement("button");
        cont.className = "mini"; cont.textContent = u.content_allowed ? "🔞" : "🚫";
        cont.title = u.content_allowed ? "Intimate content ON — click to turn off" : "Intimate content OFF — click to turn on";
        cont.onclick = async () => {
          try { await api.setContent(u.id, !u.content_allowed); await renderAdminUsers(); }
          catch (e) { showToast("⚠️ " + e.message); }
        };
        const peek = document.createElement("button");
        peek.className = "mini"; peek.textContent = "👁"; peek.title = "Peek into their world";
        peek.onclick = () => peekWorld(u);
        const susp = document.createElement("button");
        susp.className = "mini"; susp.textContent = u.suspended ? "▶" : "⏸";
        susp.title = u.suspended ? "Unsuspend" : "Suspend";
        susp.onclick = async () => {
          try { await api.suspendUser(u.id, !u.suspended); await renderAdminUsers(); }
          catch (e) { showToast("⚠️ " + e.message); }
        };
        const pw = document.createElement("button");
        pw.className = "mini"; pw.textContent = "🔑"; pw.title = "Reset password";
        pw.onclick = async () => {
          const np = prompt(`New password for @${u.username} (8+ chars). They'll be signed out and must log in with it.`);
          if (!np) return;
          try { await api.adminSetPassword(u.id, np); showToast("✓ Password reset for @" + u.username); }
          catch (e) { showToast("⚠️ " + e.message); }
        };
        acts.append(cont, peek, susp, pw);
      }
      row.appendChild(acts);
      box.appendChild(row);
    });
  } catch (e) { box.textContent = "⚠️ " + e.message; }
}

// Open signups: anyone can make an account without an invite, until the cap (if any) is hit.
function applySignupStatus(s) {
  const on = $("#admin-signup-open"), cap = $("#admin-signup-cap"), box = $("#admin-signup-status");
  if (!on || !box) return;
  on.checked = !!s.open;
  if (s.open || s.closed_reason === "cap") cap.value = s.cap;
  const n = s.joined || 0, plural = n === 1 ? "" : "s";
  box.textContent = s.open
    ? (s.cap ? `Open: ${n} of ${s.cap} new accounts so far.` : `Open: ${n} new account${plural} so far, no limit.`)
    : (s.closed_reason === "cap" ? `Closed by itself after ${n} new account${plural}. Invite codes still work.`
                                 : "Closed: new accounts need an invite code.");
  state.signupOpen = !!s.open;
}
async function renderAdminSignup() {
  const box = $("#admin-signup-status"); if (!box) return;
  try { applySignupStatus(await api.signupStatus()); } catch (e) { box.textContent = "⚠️ " + e.message; }
}
async function saveSignupGate() {
  const open = $("#admin-signup-open").checked;
  const cap = Math.max(0, parseInt($("#admin-signup-cap").value, 10) || 0);
  try {
    applySignupStatus(await api.setSignup({ open, cap }));
    showToast(open ? (state.signupOpen ? "Signups are open" : "That limit is already reached") : "Signups are closed");
  } catch (e) { showToast("⚠️ " + e.message); renderAdminSignup(); }
}

async function renderAdminInvites() {
  const box = $("#admin-invites"); box.textContent = "Loading…";
  try {
    const invites = (await api.listInvites()).invites || [];
    box.innerHTML = invites.length ? "" : "No invite codes yet.";
    const rank = (i) => (i.revoked ? 2 : i.used_by ? 1 : 0);
    invites.sort((a, b) => rank(a) - rank(b));
    invites.forEach((i) => {
      const status = i.revoked ? "revoked" : i.used_by ? "used" : "unused";
      const row = document.createElement("div"); row.className = "admin-row";
      row.innerHTML = `<div class="admin-row-main"><code>${escapeHtml(i.code)}</code> <span class="admin-row-sub">${status}</span></div>`;
      const acts = document.createElement("div"); acts.className = "admin-row-acts";
      if (status === "unused") {
        const copy = document.createElement("button");
        copy.className = "mini"; copy.textContent = "📋"; copy.title = "Copy";
        copy.onclick = async () => { try { await navigator.clipboard.writeText(i.code); showToast("Copied " + i.code); } catch {} };
        const rev = document.createElement("button");
        rev.className = "mini"; rev.textContent = "🗑"; rev.title = "Revoke";
        rev.onclick = async () => { try { await api.revokeInvite(i.code); await renderAdminInvites(); } catch (e) { showToast("⚠️ " + e.message); } };
        acts.append(copy, rev);
      }
      row.appendChild(acts);
      box.appendChild(row);
    });
  } catch (e) { box.textContent = "⚠️ " + e.message; }
}

// ---------- replying by email (Admin › Messages and removal requests) ----------
// The server sends the reply from the mail account set up on it (docs/EMAIL.md),
// and only ever to the address on the message being answered. Until that's set
// up, "Open in Gmail" opens the same reply in Gmail instead.
const _EMAIL_IN_TEXT = /[^@\s<>(),;:"[\]\\]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/;

// account: open it in that Google account (authuser), not the browser's first one,
// so a reply can't go out from a personal address by accident.
function gmailComposeUrl(to, subject, body, account) {
  return "https://mail.google.com/mail/?" + (account ? "authuser=" + encodeURIComponent(account) + "&" : "") +
    "view=cm&fs=1&to=" + encodeURIComponent(to) +
    "&su=" + encodeURIComponent(subject) + "&body=" + encodeURIComponent(body);
}

// o: { to, name, subject, mail: {configured, from}, send(subject, message), done() }
function openAdminReply(after, o) {
  document.querySelectorAll(".reply-box").forEach((b) => b.remove());
  const box = document.createElement("div");
  box.className = "reply-box";
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", "Reply by email");
  box.innerHTML =
    `<div class="reply-head"><b>Reply by email</b> <span class="reply-to"></span></div>` +
    `<label class="reply-field"><span>Subject</span><input class="reply-subject" type="text" maxlength="200" /></label>` +
    `<label class="reply-field"><span>Message</span><textarea class="reply-text" rows="7" maxlength="10000"></textarea></label>` +
    `<div class="reply-note"></div>` +
    `<div class="reply-acts"><button type="button" class="primary reply-send">Send</button>` +
    `<a class="reply-gmail hidden" target="_blank" rel="noopener">Open in Gmail ↗</a>` +
    `<button type="button" class="ghost reply-cancel">Cancel</button></div>`;
  const subj = box.querySelector(".reply-subject"), ta = box.querySelector(".reply-text");
  const note = box.querySelector(".reply-note"), send = box.querySelector(".reply-send");
  const gmail = box.querySelector(".reply-gmail");
  box.querySelector(".reply-to").textContent = "to " + (o.name ? `${o.name} <${o.to}>` : o.to);
  const first = (o.name || "").trim().split(/\s+/)[0];
  const greeting = first ? `Hi ${first},\n\n` : "Hi,\n\n";
  subj.value = o.subject;
  ta.value = greeting;
  const mail = o.mail || {};
  const syncGmail = () => { gmail.href = gmailComposeUrl(o.to, subj.value, ta.value, mail.account); };
  if (mail.configured) {
    note.textContent = `Sends from ${mail.from}, with their message quoted underneath.`;
  } else {
    note.textContent = "Email isn't set up on the server yet, so Send can't work. Use Open in Gmail for now" +
      (mail.account ? ` (it opens in ${mail.account})` : " (check the From line: it opens your browser's main Google account)") +
      "; the steps to send from here are in docs/EMAIL.md.";
    send.disabled = true;
    gmail.classList.remove("hidden");
    syncGmail();
    subj.oninput = syncGmail; ta.oninput = syncGmail;
  }
  const close = () => box.remove();
  box.querySelector(".reply-cancel").onclick = close;
  send.onclick = async () => {
    const message = ta.value.trim();
    if (!message || message === greeting.trim()) { note.textContent = "Write your reply first."; ta.focus(); return; }
    send.disabled = true; send.textContent = "Sending…";
    try {
      await o.send(subj.value.trim(), message);
      close();
      showToast("✉️ Reply sent to " + (o.name || o.to));
      if (o.done) await o.done();
    } catch (e) {
      note.textContent = "⚠️ " + e.message;
      send.disabled = false; send.textContent = "Send";
    }
  };
  box.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.stopPropagation(); close(); }
    else if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !send.disabled) { e.preventDefault(); send.click(); }
  });
  after.insertAdjacentElement("afterend", box);
  box.scrollIntoView({ block: "nearest" });
  ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
}

// Pitches for design or development work (sorted by the server, app/pitches.py, or moved
// by hand) wait in their own folder: out of the list and the unread count until shown.
let adminShowOffers = false;

async function renderAdminContacts() {
  const box = $("#admin-messages"); const head = $("#admin-messages-head");
  box.textContent = "Loading…";
  try {
    const res = await api.adminContacts();
    const all = res.messages || [];
    const offers = all.filter((m) => m.folder === "offers");
    if (!offers.length) adminShowOffers = false;
    const msgs = adminShowOffers ? offers : all.filter((m) => m.folder !== "offers");
    if (head) head.textContent = "Messages" + (res.unread ? ` · ${res.unread} new` : "");
    box.innerHTML = "";
    if (offers.length) {
      const bar = document.createElement("div");
      bar.className = "admin-row-sub admin-offers-bar";
      bar.textContent = adminShowOffers
        ? "💼 Work offers: pitches for design or development work. Their senders were told to apply through Upwork. "
        : `💼 ${offers.length} work offer${offers.length === 1 ? "" : "s"} kept out of the way · `;
      const tog = document.createElement("button");
      tog.className = "link-btn"; tog.id = "admin-offers-toggle";
      tog.textContent = adminShowOffers ? "Back to messages" : "Show";
      tog.onclick = () => { adminShowOffers = !adminShowOffers; renderAdminContacts(); };
      bar.appendChild(tog);
      box.appendChild(bar);
    }
    if (!msgs.length) box.appendChild(document.createTextNode(all.length ? "No other messages." : "No messages yet."));
    msgs.forEach((m) => {
      const offer = m.folder === "offers";
      const row = document.createElement("div");
      row.className = "admin-row msg" + (m.read ? "" : " unread");
      const when = m.created ? new Date(m.created * 1000).toLocaleString() : "";
      const who = [m.name, m.email].filter(Boolean).map(escapeHtml).join(" · ")
        || (m.from_user ? "@" + escapeHtml(m.from_user) : "anonymous");
      const replies = (m.replies || []).map((r) =>
        `<div class="admin-reply"><span class="admin-row-sub">↩ You replied · ${escapeHtml(new Date(r.at * 1000).toLocaleString())}</span>` +
        `<div class="admin-msg-body">${escapeHtml(r.message || "")}</div></div>`).join("");
      row.innerHTML =
        `<div class="admin-row-main"><b>${escapeHtml(m.topic || "Message")}</b>` +
        (offer ? ' <span class="tag">work offer</span>' : "") +
        (m.read ? "" : ' <span class="tag warn">new</span>') +
        ((m.replies || []).length ? ' <span class="tag">replied</span>' : "") +
        `<div class="admin-row-sub">${who}${when ? " · " + escapeHtml(when) : ""}</div>` +
        `<div class="admin-msg-body">${escapeHtml(m.message || "")}</div>${replies}</div>`;
      const acts = document.createElement("div"); acts.className = "admin-row-acts";
      if (!m.read) {
        const rd = document.createElement("button");
        rd.className = "mini"; rd.textContent = "✓"; rd.title = "Mark read";
        rd.onclick = async () => { try { await api.markContactRead(m.id); await renderAdminContacts(); } catch (e) { showToast("⚠️ " + e.message); } };
        acts.appendChild(rd);
      }
      if (m.email) {
        const rep = document.createElement("button");
        rep.className = "mini"; rep.textContent = "✉"; rep.title = "Reply by email";
        rep.onclick = () => openAdminReply(box, {
          to: m.email, name: m.name, subject: "Re: LANTERN — " + (m.topic || "your message"), mail: res.mail,
          send: (subject, message) => api.replyContact(m.id, { subject, message }),
          done: renderAdminContacts,
        });
        acts.appendChild(rep);
      }
      const mv = document.createElement("button");
      mv.className = "mini"; mv.textContent = offer ? "↩" : "💼";
      mv.title = offer ? "Not a work offer: back to messages" : "Work offer: move it out of the way";
      mv.onclick = async () => {
        try { await api.moveContact(m.id, offer ? "inbox" : "offers"); await renderAdminContacts(); } catch (e) { showToast("⚠️ " + e.message); }
      };
      acts.appendChild(mv);
      const del = document.createElement("button");
      del.className = "mini"; del.textContent = "🗑"; del.title = "Delete";
      del.onclick = async () => { try { await api.deleteContact(m.id); await renderAdminContacts(); } catch (e) { showToast("⚠️ " + e.message); } };
      acts.appendChild(del);
      row.appendChild(acts);
      box.appendChild(row);
    });
  } catch (e) { box.textContent = "⚠️ " + e.message; }
}

async function peekWorld(u) {
  const panel = $("#admin-peek");
  panel.classList.remove("hidden"); panel.textContent = "Loading…";
  try {
    const w = await api.peekWorld(u.id);
    const chars = (w.characters || []).map((c) => escapeHtml(c.name)).join(", ") || "—";
    const stories = (w.stories || []).map((s) =>
      `<li>${escapeHtml(s.title)} <span class="admin-row-sub">(${s.turns} turns)</span></li>`).join("") || "<li>—</li>";
    panel.innerHTML =
      `<div class="admin-peek-head">👁 ${escapeHtml(u.username)}'s world <button id="admin-peek-close" class="mini">✕</button></div>` +
      `<div class="admin-row-sub">Characters: ${chars}</div><ul class="admin-peek-list">${stories}</ul>`;
    $("#admin-peek-close").onclick = () => panel.classList.add("hidden");
  } catch (e) { panel.textContent = "⚠️ " + e.message; }
}

init();
