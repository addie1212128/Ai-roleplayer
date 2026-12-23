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
  signup: (b) => jsend("/api/signup", "POST", b),
  login: (b) => jsend("/api/login", "POST", b),
  logout: () => jsend("/api/logout", "POST"),
  createInvite: () => jsend("/api/invites", "POST"),
  listInvites: () => jget("/api/invites"),
  revokeInvite: (code) => jsend(`/api/invites/${encodeURIComponent(code)}/revoke`, "POST"),
  adminUsers: () => jget("/api/admin/users"),
  suspendUser: (id, suspended) => jsend(`/api/admin/users/${id}/suspend`, "POST", { suspended }),
  setContent: (id, allowed) => jsend(`/api/admin/users/${id}/content`, "POST", { allowed }),
  peekWorld: (id) => jget(`/api/admin/users/${id}/world`),
  adminContacts: () => jget("/api/admin/contacts"),
  markContactRead: (id) => jsend(`/api/admin/contacts/${encodeURIComponent(id)}/read`, "POST"),
  deleteContact: (id) => jsend(`/api/admin/contacts/${encodeURIComponent(id)}`, "DELETE"),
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
  notifications: () => jget("/api/notifications"),
  markNotifsRead: () => jsend("/api/notifications/read", "POST"),
  favorites: () => jget("/api/favorites"),
  addFavorite: (kind, ref_id) => jsend("/api/favorites", "POST", { kind, ref_id }),
  removeFavorite: (kind, ref_id) => jsend(`/api/favorites/${kind}/${encodeURIComponent(ref_id)}`, "DELETE"),
  characters: () => jget("/api/characters"),
  saveCharacter: (c) => jsend(c.id ? `/api/characters/${c.id}` : "/api/characters", c.id ? "PUT" : "POST", c),
  deleteCharacter: (id) => fetch(`/api/characters/${id}`, { method: "DELETE", headers: authH() }),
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
  publishShare: (body) => jsend("/api/share", "POST", body),
  cloneShare: (id) => jsend(`/api/share/${id}/clone`, "POST"),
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
  if (entity && entity.avatar_image) return `<img class="av" src="${escapeHtml(entity.avatar_image)}" alt="" />`;
  return escapeHtml((entity && entity.avatar) || fallback);
}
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

function _speakBrowser(clean, btnEl) {
  if (!("speechSynthesis" in window)) return;
  try {
    const u = new SpeechSynthesisUtterance(clean);
    const v = _ttsVoice(); if (v) u.voice = v;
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
        body: JSON.stringify({ text: clean, character_id: charId || null }),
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
  return `<div class="ai-notice" role="note">${who}, not a person · Companion AI may not be suitable for minors · ` +
    `<a href="/safety" target="_blank" rel="noopener">Safety &amp; support</a></div>`;
}

function renderMessages() {
  const box = $("#messages");
  box.innerHTML = "";
  const msgs = state.story ? state.story.messages : [];
  if (!msgs || msgs.length === 0) {
    box.innerHTML = aiNoticeHtml() + `<div class="empty-state"><div class="big">${avatarHtml(currentCharacter())}</div><h2>The scene is set</h2><p>Say or do something to begin.</p></div>`;
    return;
  }
  const char = currentCharacter();
  box.insertAdjacentHTML("afterbegin", aiNoticeHtml());
  msgs.forEach((m, i) => box.appendChild(buildBubble(m, i, char, i === msgs.length - 1)));
  scrollToBottom();
  if (sceneOn()) renderScene();   // keep the visual-novel caption in sync
}

function buildBubble(m, i, char, isLast) {
  const wrap = document.createElement("div");
  wrap.className = `msg ${m.role === "user" ? "user" : "ai"}`;
  const who = document.createElement("div");
  who.className = "who";
  const speakerChar = (m.role === "assistant" && isGroupStory()) ? msgCharacter(m) : null;
  who.innerHTML = m.role === "user" ? "🧑" : avatarHtml(speakerChar || char);
  const col = document.createElement("div");
  col.className = "col";
  if (m.role === "assistant" && isGroupStory() && m.name) {
    const sp = document.createElement("div"); sp.className = "speaker"; sp.textContent = m.name;
    col.appendChild(sp);
  }
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.innerHTML = formatContent(m.content);
  col.appendChild(bubble);
  col.appendChild(buildControls(m, i, isLast, bubble));
  wrap.appendChild(who);
  wrap.appendChild(col);
  return wrap;
}

function buildControls(m, i, isLast, bubble) {
  const ctl = document.createElement("div");
  ctl.className = "msg-controls";
  const btn = (label, title, fn) => { const b = document.createElement("button"); b.textContent = label; b.title = title; b.onclick = fn; return b; };

  const isAssistant = m.role === "assistant";
  if (isAssistant && isLast) {
    const swipes = m.swipes || [m.content];
    const nav = document.createElement("span");
    nav.className = "swipe-nav";
    const left = btn("‹", "Previous version", () => swipe(i, -1));
    left.disabled = (m.swipe_id || 0) <= 0;
    const count = document.createElement("span");
    count.className = "count";
    count.textContent = `${(m.swipe_id || 0) + 1}/${swipes.length}`;
    const right = btn("›", "Next version / generate new", () => swipe(i, 1));
    nav.append(left, count, right);
    ctl.appendChild(nav);
    ctl.appendChild(btn("↻", "Regenerate", () => chatAction("regenerate")));
    ctl.appendChild(btn("🎬", "Guided regenerate — redo this reply with a note", () => startGuide(i, bubble)));
    ctl.appendChild(btn("↳", "Continue", () => chatAction("continue")));
  }
  if (isAssistant && ttsAvailable()) {
    const vc = isGroupStory() ? (msgCharacter(m) || currentCharacter()) : currentCharacter();
    const cid = vc ? vc.id : null;
    const sbtn = btn("🔊", "Read aloud", () => speak(m.content, sbtn, cid));   // click again to stop
    ctl.appendChild(sbtn);
  }
  ctl.appendChild(btn("📋", "Copy text", () => copyMessage(m)));
  ctl.appendChild(btn("✎", "Edit", () => startEdit(i, bubble)));
  ctl.appendChild(btn("🗑", "Delete from here", () => deleteFrom(i)));
  return ctl;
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
  const col = bubble.closest(".col");
  if (!col || col.querySelector(".guide-row")) return;   // already open
  const row = document.createElement("div");
  row.className = "guide-row";
  const input = document.createElement("input");
  input.type = "text";
  input.className = "guide-input";
  input.placeholder = "How should this reply change? (e.g. shorter, angrier, add a twist)…";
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

function scrollToBottom() { const m = $("#messages"); m.scrollTop = m.scrollHeight; }

// A versioned image URL (?v=updated) so a re-upload to the same story id busts
// the browser cache instead of showing the stale picture.
function bgUrl(story) {
  const url = story && story.background_image;
  if (!url) return "";
  const bust = story.updated ? ("?v=" + Math.floor(story.updated * 1000)) : "";
  return encodeURI(url) + bust;
}

// Paint the current story's scene background behind the chat, with a themed
// scrim layered on top so message text stays readable. Cleared when there's
// no image (or no open story).
function applyBackground() {
  const box = $("#messages");
  if (!box) return;
  const url = bgUrl(state.story);
  if (url) {
    box.style.backgroundImage = `linear-gradient(var(--bg-scrim), var(--bg-scrim)), url("${url}")`;
    box.classList.add("has-bg");
  } else {
    box.style.backgroundImage = "";
    box.classList.remove("has-bg");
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

function updateHeader() {
  const char = currentCharacter();
  const group = isGroupStory();
  $("#active-avatar").innerHTML = group ? "👥" : (char ? avatarHtml(char) : "🎭");
  $("#active-name").textContent = group ? (state.story.title || "Group scene")
    : (char ? char.name : (state.story ? state.story.title : "Pick a character to begin"));
  const open = !!state.story;
  const sub = $("#active-sub");
  if (sub) {
    const subText = group ? "Group scene"
      : (char ? String(char.traits || char.personality || char.description || "").replace(/\s+/g, " ").trim().slice(0, 90) : "");
    // Safety floor: an always-visible "AI" label whenever a story is open.
    sub.innerHTML = (open ? `<span class="ai-chip" title="LANTERN characters are AI, not people">AI</span> ` : "") + escapeHtml(subText);
  }
  if (!open) { const rem = $("#ai-reminder"); if (rem) rem.classList.add("hidden"); }
  $("#hub").classList.toggle("hidden", open);
  $("#messages").classList.toggle("hidden", !open);
  $("#edit-active-char").classList.toggle("hidden", !char);
  $("#memory-btn").classList.toggle("hidden", !open);
  $("#objectives-btn").classList.toggle("hidden", !open);
  $("#chapter-btn").classList.toggle("hidden", !open);
  $("#branch-btn").classList.toggle("hidden", !open);
  $("#settings-btn").classList.toggle("hidden", !open);
  const ctxBtn = $("#context-btn"); if (ctxBtn) ctxBtn.classList.toggle("hidden", !open);
  const scnBtn = $("#scene-btn"); if (scnBtn) scnBtn.classList.toggle("hidden", !open);
  $("#composer").classList.toggle("hidden", !open);
  $("#an-bar").classList.toggle("hidden", !open);
  if (open) {
    $("#an-input").value = (state.story.authors_note || {}).text || "";
    $("#mood-select").value = state.story.mood || "";
  } else {
    closeContext();
    setSceneMode(false);
  }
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

// ---------- inline edit ----------
function startEdit(i, bubble) {
  if (state.streaming) return;
  const m = state.story.messages[i];
  const ta = document.createElement("textarea");
  ta.value = m.content;
  ta.rows = Math.min(12, Math.max(2, m.content.split("\n").length));
  const save = document.createElement("button");
  save.className = "primary"; save.textContent = "Save";
  const cancel = document.createElement("button");
  cancel.className = "ghost"; cancel.textContent = "Cancel";
  const bar = document.createElement("div");
  bar.className = "msg-controls"; bar.style.opacity = 1;
  bar.append(save, cancel);
  bubble.replaceWith(ta);
  ta.after(bar);
  ta.focus();
  cancel.onclick = () => renderMessages();
  save.onclick = async () => {
    await api.editMessage(state.story.id, i, ta.value);
    await reloadStory();
  };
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
function showCrisisCard() { const c = $("#safety-card"); if (c) c.classList.remove("hidden"); }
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
function wireSafetyFloor() {
  const ok = $("#safety-card-ok"); if (ok) ok.onclick = () => hideCrisisCard(true);
  const rok = $("#ai-reminder-ok"); if (rok) rok.onclick = () => $("#ai-reminder").classList.add("hidden");
  setInterval(checkAiReminder, 60 * 1000);
}

// ---------- chat ----------
async function chatAction(action, userText, charId, note) {
  if (!state.story || state.streaming) return;
  noteAiActivity();
  if (!state.story.model) {
    await api.storyMeta(state.story.id, { model: state.model });
    state.story.model = state.model;
  }
  if (!state.story.model) { alert("Model not available. Build my-roleplayer (ollama create my-roleplayer -f roleplay.Modelfile) or set RP_MODEL to a model you have."); return; }

  // Optimistic UI for a freshly sent user line.
  if (action === "send") {
    state.story.messages.push({ role: "user", content: userText });
  }
  renderMessages();

  // Temp assistant bubble to stream into.
  const tmp = document.createElement("div");
  tmp.className = "msg ai";
  const char = currentCharacter();
  let tmpAvatar = char ? avatarHtml(char) : "🎭";
  if (isGroupStory()) {
    const sp = charId ? state.characters.find((c) => c.id === charId) : null;
    tmpAvatar = sp ? avatarHtml(sp) : "👥";
  }
  tmp.innerHTML = `<div class="who">${tmpAvatar}</div><div class="col"><div class="bubble cursor"></div></div>`;
  if ($(".empty-state")) renderMessages();  // clear any empty-state placeholder first
  $("#messages").appendChild(tmp);
  const tmpBubble = tmp.querySelector(".bubble");
  scrollToBottom();

  state.streaming = true; toggleSendStop(true);
  state.abort = new AbortController();
  let full = "";
  let errorMsg = null;
  let aborted = false;

  try {
    const resp = await fetch("/api/chat", {
      method: "POST", headers: authH({ "Content-Type": "application/json" }),
      body: JSON.stringify({ story_id: state.story.id, action, user_message: userText || null, char_id: charId || null, note: note || null, settings: {}, crisis_quiet: crisisQuiet() }),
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
        if (obj.token) { full += obj.token; tmpBubble.innerHTML = formatContent(stripThink(full)); scrollToBottom(); }
        else if (obj.safety === "crisis") showCrisisCard();
        else if (obj.error) { errorMsg = obj.error; tmpBubble.classList.remove("cursor"); tmpBubble.innerHTML = formatContent("⚠️ " + obj.error); }
        else if (obj.done) {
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
    else { errorMsg = e.message; tmpBubble.innerHTML = formatContent("⚠️ " + e.message); }
  } finally {
    state.streaming = false; state.abort = null; toggleSendStop(false);
    await reloadStory();          // re-sync from the server (source of truth)
    refreshStories();
    checkAiReminder();
    if (errorMsg) showToast("⚠️ " + errorMsg);
    // The server persists nothing on a failed OR stopped send, so give the
    // user their typed text back either way.
    if ((errorMsg || aborted) && action === "send" && userText) {
      const inp = $("#input"); inp.value = userText; inp.dispatchEvent(new Event("input"));
    }
    // Read the finished reply aloud if TTS is on.
    if (state.tts && !errorMsg && !aborted && state.story) {
      const last = state.story.messages[state.story.messages.length - 1];
      if (last && last.role === "assistant") {
        const vc = isGroupStory() ? (msgCharacter(last) || currentCharacter()) : currentCharacter();
        speak(last.content, null, vc ? vc.id : null);
      }
    }
  }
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
          if (obj.token) { full += obj.token; input.value = stripThink(full); input.dispatchEvent(new Event("input")); }
          else if (obj.error) errorMsg = obj.error;
          else if (obj.done && obj.text) { input.value = stripThink(obj.text); input.dispatchEvent(new Event("input")); }
        }
      }
    }
  } catch (e) { if (e.name !== "AbortError") errorMsg = e.message; }
  finally {
    state.streaming = false; state.abort = null; toggleSendStop(false); if (btn) btn.disabled = false;
    input.placeholder = "Write your action or dialogue…  (Enter to send, Shift+Enter for a new line)";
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
      const guide = document.querySelector(".guide-row");
      if (guide) { guide.remove(); return; }
      const modals = _openModals();
      if (modals.length) { modals[modals.length - 1].classList.add("hidden"); return; }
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
    if (e.key === "g") { if (_lastIsAssistant()) { e.preventDefault(); const b = $("#messages .msg.ai:last-child .bubble"); if (b) startGuide(i, b); } return; }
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
  if (b) b.textContent = state.tts ? "🔊 On" : "🔈 Off";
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
  $("#send-btn").classList.toggle("hidden", streaming);
  $("#stop-btn").classList.toggle("hidden", !streaming);
  $("#input").disabled = streaming;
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
}

// ---------- home hub (dashboard landing) ----------
function goHome() { navigate("#/home"); }

function hubSection(title, gridEl, actionEl) {
  const sec = document.createElement("div");
  sec.className = "hub-section";
  const head = document.createElement("div");
  head.className = "hub-h";
  head.textContent = title;
  if (actionEl) head.appendChild(actionEl);
  sec.append(head, gridEl);
  return sec;
}

// A story's cover art: its scene image, else the lead character's portrait,
// else a per-story coloured gradient (so cards never look flat/identical).
function _hashHue(str) {
  let h = 0; const s = String(str || "x");
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return h % 360;
}
function storyCoverStyle(s) {
  if (s.background_image) return { backgroundImage: `url("${encodeURI(s.background_image)}")` };
  const ch = (state.characters || []).find((c) => c.id === s.character_id);
  if (ch && ch.avatar_image) return { backgroundImage: `url("${encodeURI(ch.avatar_image)}")` };
  // Keep the fallback within LANTERN's violet→magenta band so cards stay on-brand.
  const hue = 234 + (_hashHue(s.id || s.title) % 92);   // ~234–326°
  return { background: `radial-gradient(120% 95% at 22% 12%, hsl(${hue} 52% 40% / .95), transparent 62%), `
    + `linear-gradient(150deg, hsl(${hue} 46% 26%), hsl(${hue + 26} 42% 14%))` };
}

function hubStoryGrid(list) {
  const grid = document.createElement("div");
  grid.className = "hub-grid";
  for (const s of list) {
    const c = document.createElement("div");
    c.className = "hub-card story-card" + (s.pinned ? " pinned" : "");
    const art = document.createElement("div");
    art.className = "sc-art";
    Object.assign(art.style, storyCoverStyle(s));
    const body = document.createElement("div");
    body.className = "sc-body";
    body.innerHTML =
      `<div class="hc-title">${s.pinned ? "📌 " : ""}${escapeHtml(s.title || "Untitled")}</div>` +
      `<div class="sc-meta"><span>👤 ${escapeHtml(s.character_name || "—")}</span>` +
      `<span>💬 ${(s.turns || 0).toLocaleString()}</span></div>`;
    const cont = document.createElement("button");
    cont.className = "primary sc-continue"; cont.textContent = "▶ Continue";
    cont.onclick = (e) => { e.stopPropagation(); openStory(s.id); };
    body.appendChild(cont);
    c.append(art, body);
    c.onclick = () => openStory(s.id);
    grid.appendChild(c);
  }
  return grid;
}

function hubCharGrid(list) {
  const grid = document.createElement("div");
  grid.className = "hub-grid";
  const add = document.createElement("div");
  add.className = "hub-card add-card";
  add.innerHTML = `<div class="hc-add">＋</div><div class="hc-title">Add New Character</div>` +
    `<div class="hc-sub">Create a new companion for your stories.</div>`;
  add.onclick = () => openCharModal(null);
  grid.appendChild(add);
  for (const ch of list) {
    const c = document.createElement("div");
    c.className = "hub-card char-card";
    c.innerHTML =
      `<div class="hc-av">${avatarHtml(ch)}</div>` +
      `<div class="hc-title">${escapeHtml(ch.name)}</div>` +
      `<div class="hc-sub">${escapeHtml(ch.description || "")}</div>`;
    c.onclick = () => startStoryWith(ch);
    grid.appendChild(c);
  }
  return grid;
}

// Pre-made roleplay starters — one-click curated scenarios.
function hubStarterGrid(list) {
  const grid = document.createElement("div");
  grid.className = "hub-grid";
  for (const s of list) {
    const c = document.createElement("div");
    c.className = "hub-card starter-card";
    c.innerHTML =
      `<div class="st-top"><span class="st-emoji">${escapeHtml(s.emoji || "✨")}</span>` +
      `<span class="st-genre">${escapeHtml(s.genre || "")}</span></div>` +
      `<div class="hc-title">${escapeHtml(s.title || "")}</div>` +
      `<div class="hc-sub">${escapeHtml(s.blurb || "")}</div>`;
    const go = document.createElement("button");
    go.className = "primary st-go"; go.textContent = "▶ Start";
    go.onclick = (e) => { e.stopPropagation(); startStarterById(s.id, go); };
    c.appendChild(go);
    c.onclick = () => startStarterById(s.id, go);
    grid.appendChild(c);
  }
  return grid;
}

async function startStarterById(id, btn) {
  let orig;
  if (btn) { btn.disabled = true; orig = btn.textContent; btn.textContent = "Starting…"; }
  try {
    const story = await api.startStarter(id);
    // a starter can add a character + world + items, so refresh those too
    await Promise.all([refreshStories(), refreshCharacters(), refreshLorebooks()]);
    await openStory(story.id);
  } catch (e) {
    showToast("⚠️ Couldn't start — " + (e.message || "try again"));
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = orig; }
  }
}

function renderHub() {
  const hub = $("#hub");
  if (!hub) return;
  hub.innerHTML = "";
  const stories = state.stories || [];
  const chars = state.characters || [];
  const totalTurns = stories.reduce((a, s) => a + (s.turns || 0), 0);

  const fmt = (n) => (n || 0).toLocaleString();
  const hero = document.createElement("div");
  hero.className = "hub-hero has-img";   // built-in banner, shipped with the app
  hero.style.backgroundImage =
    `linear-gradient(rgba(14,10,23,.5), rgba(14,10,23,.86)), url("/static/banner.jpg")`;
  hero.innerHTML =
    `<div class="hub-title">LANTERN</div>` +
    `<div class="hub-sub">Stories that remember you</div>` +
    `<div class="hub-stats">` +
      `<div class="stat"><span class="si">📖</span><b>${fmt(stories.length)}</b><span>Stories</span></div>` +
      `<div class="stat"><span class="si">👥</span><b>${fmt(chars.length)}</b><span>Characters</span></div>` +
      `<div class="stat"><span class="si">🏰</span><b>${fmt((state.lorebooks || []).length)}</b><span>Worlds</span></div>` +
      `<div class="stat"><span class="si">💬</span><b>${fmt(totalTurns)}</b><span>Messages</span></div>` +
    `</div>`;
  hub.appendChild(hero);

  if (stories.length) {
    const all = document.createElement("button");
    all.className = "hub-link"; all.textContent = "View all stories →";
    all.onclick = () => navigate("#/stories");
    hub.appendChild(hubSection("Continue your story", hubStoryGrid(stories.slice(0, 8)), all));
  }
  if ((state.starters || []).length) {
    hub.appendChild(hubSection("✨ Quick starts — jump right in", hubStarterGrid(state.starters)));
  }
  const manage = document.createElement("button");
  manage.className = "hub-link"; manage.textContent = "Manage characters →";
  manage.onclick = () => navigate("#/characters");
  hub.appendChild(hubSection("Your characters", hubCharGrid(chars), manage));
  maybeWelcome();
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
function renderTagBar() {
  const bar = $("#story-tags");
  if (!bar) return;
  const tags = [...new Set(state.stories.flatMap((s) => s.tags || []))].sort((a, b) => a.localeCompare(b));
  bar.innerHTML = "";
  if (!tags.length) { bar.classList.add("hidden"); state.storyTag = ""; return; }
  bar.classList.remove("hidden");
  const mk = (label, value, active) => {
    const chip = document.createElement("button");
    chip.className = "tag-chip" + (active ? " active" : "");
    chip.textContent = label;
    chip.onclick = () => { state.storyTag = active ? "" : value; renderStories(); };
    return chip;
  };
  bar.appendChild(mk("All", "", !state.storyTag));
  for (const t of tags) bar.appendChild(mk(t, t, state.storyTag === t));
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

function renderStories() {
  renderTagBar();
  renderWorldPicker();
  const cnt = $("#stories-count");
  if (cnt) { const n = state.stories.length; cnt.textContent = n ? `${n} ${n === 1 ? "story" : "stories"}` : ""; }
  const box = $("#story-list"); box.innerHTML = "";
  if (!state.stories.length) { box.innerHTML = `<div class="hint">No saved stories yet.</div>`; return; }
  const q = (state.storyQuery || "").trim().toLowerCase();
  const tag = state.storyTag || "";
  let list = state.stories;
  if (q) list = list.filter((s) =>
    (s.title || "").toLowerCase().includes(q) || (s.character_name || "").toLowerCase().includes(q));
  if (tag) list = list.filter((s) => (s.tags || []).includes(tag));
  if (state.activeWorld) list = list.filter((s) => (s.world || "") === state.activeWorld);
  if (!list.length) {
    const why = state.activeWorld ? `in “${escapeHtml(state.activeWorld)}”` : tag ? `tagged “${escapeHtml(tag)}”` : `match “${escapeHtml(q)}”`;
    box.innerHTML = `<div class="hint">No stories ${why}.</div>`; return;
  }
  for (const s of list) {
    const tagsSub = (s.tags && s.tags.length) ? " · " + s.tags.map((t) => "#" + t).join(" ") : "";
    box.appendChild(listItem({
      emoji: s.pinned ? "📌" : "📖", title: s.title,
      sub: `${s.character_name || ""} · ${s.turns} msgs${tagsSub}`,
      onClick: () => openStory(s.id),
      actions: [
        { label: s.pinned ? "★" : "☆", title: s.pinned ? "Unpin" : "Pin to top", cls: s.pinned ? "pin on" : "pin",
          fn: async () => { await api.storyMeta(s.id, { pinned: !s.pinned }); await refreshStories(); } },
        ...(state.accounts && state.me ? [{ label: isFaved("story", s.id) ? "⭐" : "☆",
          title: isFaved("story", s.id) ? "Unfavorite" : "Favorite", cls: isFaved("story", s.id) ? "fav on" : "fav",
          fn: async () => { await toggleFavorite("story", s.id); renderStories(); } }] : []),
        { label: "⤓", title: "Export JSON", fn: () => window.open(`/api/stories/${s.id}/export${tokenQ()}`, "_blank") },
        { label: "📝", title: "Export transcript (.md)", fn: () => window.open(`/api/stories/${s.id}/transcript${tokenQ()}`, "_blank") },
        { label: "🗑", title: "Delete", cls: "del", fn: async () => {
          if (!confirm(`Delete "${s.title}"?`)) return;
          await api.deleteStory(s.id);
          if (state.story && state.story.id === s.id) { state.story = null; renderMessages(); updateHeader(); }
          await refreshStories();
        } },
      ],
    }));
    if (state.story && s.id === state.story.id) box.lastChild.classList.add("active");
  }
}

function renderCharacters() {
  renderWorldPicker();
  const box = $("#character-list"); box.innerHTML = "";
  if (!state.characters.length) { box.innerHTML = `<div class="hint">No characters yet.</div>`; return; }
  let list = state.characters;
  // A world-scoped character shows in its world; a blank-world (global) one everywhere.
  if (state.activeWorld) list = list.filter((c) => !c.world || c.world === state.activeWorld);
  if (!list.length) { box.innerHTML = `<div class="hint">No characters in “${escapeHtml(state.activeWorld)}”.</div>`; return; }
  for (const c of list) {
    box.appendChild(listItem({
      emojiHtml: avatarHtml(c), title: c.name, sub: c.description || "",
      onClick: () => startStoryWith(c),
      actions: [
        { label: c.pinned ? "★" : "☆", title: c.pinned ? "Unpin" : "Pin to top", cls: c.pinned ? "pin on" : "pin",
          fn: async () => {
            // A character saved before the adults-only rule may need an age first — say so.
            try { await api.saveCharacter({ ...c, pinned: !c.pinned }); }
            catch (e) { showToast("⚠️ " + (e.message || "Couldn't pin")); }
            await refreshCharacters();
          } },
        { label: "✎", title: "Edit", fn: () => openCharModal(c) },
      ],
    }));
  }
}

function renderPersonas() {
  const box = $("#persona-list"); box.innerHTML = "";
  if (!state.personas.length) { box.innerHTML = `<div class="hint">None. Create one to tell the AI who you are.</div>`; return; }
  let list = state.personas;
  if (state.activeWorld) list = list.filter((p) => !p.world || p.world === state.activeWorld);
  if (!list.length) { box.innerHTML = `<div class="hint">No personas in “${escapeHtml(state.activeWorld)}”.</div>`; return; }
  for (const p of list) {
    const sub = [p.description, p.world].filter(Boolean).join(" · ");
    box.appendChild(listItem({ emoji: "🧑", title: p.name, sub, onClick: () => openPersonaModal(p) }));
  }
}

function renderLorebooks() {
  const box = $("#lore-list"); box.innerHTML = "";
  if (!state.lorebooks.length) { box.innerHTML = `<div class="hint">No worlds yet. A world holds the setting, rules &amp; NPCs your characters share.</div>`; return; }
  for (const b of state.lorebooks) {
    box.appendChild(listItem({ emoji: "📚", title: b.name, sub: `${(b.entries || []).length} entries`, onClick: () => openLoreModal(b) }));
  }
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
  if (!state.items.length) { box.innerHTML = `<div class="hint">No items yet. Define an object, outfit or companion once; the AI keeps it consistent whenever it comes up.</div>`; return; }
  let list = state.items;
  // A world-scoped item shows in its world; a blank-world (global) item shows everywhere.
  if (state.activeWorld) list = list.filter((it) => !it.world || it.world === state.activeWorld);
  if (!list.length) { box.innerHTML = `<div class="hint">No items in “${escapeHtml(state.activeWorld)}”.</div>`; return; }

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
  if (!state.groups.length) { box.innerHTML = `<div class="hint">No groups yet. Factions, families, guilds — the AI uses a member's group for their allegiances.</div>`; return; }
  let list = state.groups;
  if (state.activeWorld) list = list.filter((g) => !g.world || g.world === state.activeWorld);
  if (!list.length) { box.innerHTML = `<div class="hint">No groups in “${escapeHtml(state.activeWorld)}”.</div>`; return; }
  for (const g of list) {
    const n = (g.members || []).length;
    const sub = [g.type, `${n} member${n === 1 ? "" : "s"}`, g.world].filter(Boolean).join(" · ");
    box.appendChild(listItem({ emoji: "👥", title: g.name, sub, onClick: () => openSGroupModal(g) }));
  }
}

// ---------- locations (places a story happens in) ----------
function _locWorldsCollapsed() { try { return JSON.parse(localStorage.getItem("rp-loc-worlds") || "{}"); } catch (e) { return {}; } }
function _saveLocWorldsCollapsed(m) { try { localStorage.setItem("rp-loc-worlds", JSON.stringify(m)); } catch (e) {} }

function renderLocations() {
  const box = $("#location-list"); if (!box) return;
  box.innerHTML = "";
  if (!state.locations.length) { box.innerHTML = `<div class="hint">No places yet. Define a location once (a town, tavern, forest…) and the AI keeps it consistent whenever a scene is set there.</div>`; return; }
  let list = state.locations;
  if (state.activeWorld) list = list.filter((l) => !l.world || l.world === state.activeWorld);
  if (!list.length) { box.innerHTML = `<div class="hint">No places in “${escapeHtml(state.activeWorld)}”.</div>`; return; }

  const row = (l) => listItem({ emoji: "📍", title: l.name,
    sub: [l.type, l.world].filter(Boolean).join(" · "), onClick: () => openLocationModal(l) });

  if (state.activeWorld) { for (const l of list) box.appendChild(row(l)); return; }

  // "All worlds": group places by world, collapsible.
  const byWorld = new Map();
  for (const l of list) { const w = (l.world || "").trim(); if (!byWorld.has(w)) byWorld.set(w, []); byWorld.get(w).push(l); }
  const collapsed = _locWorldsCollapsed();
  const entries = [...byWorld.entries()].sort((a, b) => a[0] === "" ? 1 : b[0] === "" ? -1 : a[0].localeCompare(b[0]));
  for (const [w, items] of entries) {
    const isCol = !!collapsed[w];
    const head = document.createElement("div");
    head.className = "item-world" + (isCol ? " collapsed" : "");
    head.innerHTML = `<span class="if-caret">▾</span><span class="iw-name">${w ? "🌍 " + escapeHtml(w) : "🌍 Everywhere"}</span><span class="if-count">${items.length}</span>`;
    const wrap = document.createElement("div");
    wrap.className = "item-world-items" + (isCol ? " sec-hidden" : "");
    for (const l of items) wrap.appendChild(row(l));
    head.addEventListener("click", () => {
      const m = _locWorldsCollapsed(); m[w] = !m[w]; _saveLocWorldsCollapsed(m);
      head.classList.toggle("collapsed", !!m[w]); wrap.classList.toggle("sec-hidden", !!m[w]);
    });
    box.appendChild(head); box.appendChild(wrap);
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
  state.editingCharId = char ? char.id : null;
  $("#char-modal-title").textContent = char ? `Edit ${char.name}` : "New Character";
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
    "c-hard-limits": "hard_limits" };
  for (const [id, key] of Object.entries(pf)) $("#" + id).value = g(key);
  if (!char && state.activeWorld) $("#c-world").value = state.activeWorld;   // new character inherits the active world
  state.charLinksDraft = (char && Array.isArray(char.links)) ? char.links.map((l) => ({ ...l })) : [];
  renderCharLinks();
  const ds = (char && char.default_settings) || {};
  $("#c-def-temp").value = ds.temperature != null ? ds.temperature : "";
  $("#c-def-pred").value = ds.num_predict != null ? ds.num_predict : "";
  $("#char-delete").classList.toggle("hidden", !char);
  $("#char-export").classList.toggle("hidden", !char);
  $("#char-share").classList.toggle("hidden", !char);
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
  $("#lore-delete").classList.toggle("hidden", !book);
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
  if (!name) { alert("Name your world."); return; }
  state.loreDraft.name = name;
  state.loreDraft.setting = $("#l-setting").value.trim();
  state.loreDraft.rules = $("#l-rules").value.trim();
  state.loreDraft.npcs = $("#l-npcs").value.trim();
  try {
    await api.saveLorebook({ id: state.editingLoreId, ...state.loreDraft });
  } catch (e) { showToast("⚠️ Couldn't save world — " + (e.message || "try again")); return; }
  $("#lore-modal").classList.add("hidden");
  await refreshLorebooks();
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
  const label = (rel.status && rel.status.trim()) || affinityBand(aff);
  const pct = Math.round((aff + 100) / 2);                    // -100..100 -> 0..100
  const tone = aff <= -20 ? "cold" : (aff >= 20 ? "warm" : "neutral");
  badge.innerHTML = `<span class="rel-emoji">💗</span><span class="rel-label">${escapeHtml(label)}</span>` +
    `<span class="rel-bar ${tone}"><span class="rel-fill" style="width:${pct}%"></span></span>`;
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
const PAGES = ["home", "stories", "characters", "worlds", "images", "community", "preferences", "story"];
const PAGE_TITLES = { home: "Home", stories: "Stories", characters: "Characters", worlds: "Worlds",
  images: "Images", community: "Community", preferences: "Preferences" };
const PAGE_TABS = { characters: ["characters", "personas", "groups"], worlds: ["worlds", "items", "places"] };

function parseRoute(hash) {
  const parts = String(hash || "").replace(/^#\/?/, "").split("/").filter(Boolean)
    .map((p) => { try { return decodeURIComponent(p); } catch { return p; } });
  const page = parts[0] || "home";
  if (page === "story") return { page, id: parts[1] || "" };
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
  const navKey = page === "story" ? "stories" : page;   // a story lives under Stories
  document.querySelectorAll("#nav [data-nav]").forEach((a) => {
    const on = a.dataset.nav === navKey;
    a.classList.toggle("on", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  document.body.dataset.page = page;
  updateMobileTabs();
  closeMoreSheet();
  closeAccountMenu();
  const title = page === "story" ? ((state.story && state.story.title) || "Story") : PAGE_TITLES[page];
  document.title = (title ? title + " · " : "") + "LANTERN";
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
  if (r.page === "story") {
    if (!r.id) { navigate("#/stories", { replace: true }); return; }
    if (!state.story || state.story.id !== r.id) {
      try { await openStory(r.id); }
      catch (e) { if (seq === _routeSeq) { showToast("⚠️ That story couldn't be opened."); navigate("#/stories", { replace: true }); } return; }
      if (seq !== _routeSeq) return;
    }
    showPage("story");
    return;
  }
  leaveStory();
  showPage(r.page);
  onPageShown(r.page, r.tab);
}
function onPageShown(page, tab) {
  if (page === "home") renderHub();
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
function _isMobile() { return window.matchMedia("(max-width: 820px)").matches; }
function closeMoreSheet() {
  const s = $("#more-sheet"); if (s) s.classList.add("hidden");
  const b = document.querySelector('#mobile-tabs [data-mtab="more"]'); if (b) b.setAttribute("aria-expanded", "false");
}
function updateMobileTabs() {
  const page = (state.route && state.route.page) || "home";
  const key = page === "story" ? "stories" : page;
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

// --- Preferences (step 1: one page of grouped settings; search arrives later) ---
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
    if (sub) sub.textContent = state.me.content_allowed ? "Intimate content: on (approved)" : "Intimate content: off until an admin approves it";
  }
  document.querySelectorAll(".prefs-jump [data-jump]").forEach((a) => a.classList.toggle("on", a.dataset.jump === group));
  const target = group && $(`#prefs-${group}`);
  const pg = $("#page-preferences");
  if (target) target.scrollIntoView({ block: "start" }); else if (pg) pg.scrollTop = 0;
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
  on("#prefs-backup", () => window.open("/api/backup" + tokenQ(), "_blank"));
  on("#prefs-import-story", () => $("#import-story-file").click());
  on("#prefs-import-char", () => $("#import-file").click());
  on("#prefs-shortcuts", () => showShortcuts());
}

function wireShell() {
  window.addEventListener("hashchange", renderRoute);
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
  const b = $("#scene-btn"); if (b) { b.classList.toggle("on", on); b.setAttribute("aria-pressed", on ? "true" : "false"); }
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
  if (speaker && speaker.avatar_image) { pt.className = "scene-portrait"; pt.style.backgroundImage = `url("${encodeURI(speaker.avatar_image)}")`; pt.textContent = ""; }
  else { pt.className = "scene-portrait emoji"; pt.style.backgroundImage = ""; pt.textContent = (speaker && speaker.avatar) || "🎭"; }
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
    { icon: "🌐", title: "Community", sub: "Go to", run: go("#/community") },
    { icon: "⚙️", title: "Preferences", sub: "Go to", run: go("#/preferences") },
    { icon: "🎨", title: "Appearance — theme & palette", sub: "Preferences", run: go("#/preferences/appearance") },
    { icon: "🔊", title: "Voice — read aloud & voice library", sub: "Preferences", run: go("#/preferences/voice") },
    { icon: "🧠", title: "Model & AI status", sub: "Preferences", run: go("#/preferences/model") },
    { icon: "🌗", title: "Switch theme (system / dark / light)", sub: "Action", run: () => cycleTheme() },
    { icon: state.tts ? "🔇" : "🔈", title: state.tts ? "Stop reading replies aloud" : "Read replies aloud", sub: "Action", run: () => setTts(!state.tts) },
    { icon: "➕", title: "New character", sub: "Action", run: () => openCharModal(null) },
    { icon: "👥", title: "New group scene", sub: "Action", run: () => openGroupModal() },
    { icon: "🙂", title: "New persona", sub: "Action", run: () => openPersonaModal(null) },
    { icon: "🏰", title: "New world", sub: "Action", run: () => openLoreModal(null) },
    { icon: "📦", title: "New item", sub: "Action", run: () => openItemModal(null) },
    { icon: "📍", title: "New place", sub: "Action", run: () => openLocationModal(null) },
    { icon: "⬇", title: "Import a character card", sub: "Action", run: () => $("#import-file").click() },
    { icon: "⬆", title: "Import a story", sub: "Action", run: () => $("#import-story-file").click() },
    { icon: "💾", title: "Download a backup", sub: "Action", run: () => window.open("/api/backup" + tokenQ(), "_blank") },
    { icon: "⌨️", title: "Keyboard shortcuts", sub: "Help", run: () => showShortcuts() },
    { icon: "❓", title: "Help & guide", sub: "Help", run: () => window.open("/help", "_blank", "noopener") },
    { icon: "🛡️", title: "Safety & support", sub: "Help", run: () => window.open("/safety", "_blank", "noopener") },
    { icon: "💜", title: "Support LANTERN", sub: "Help", run: () => window.open("/donate", "_blank", "noopener") },
  ];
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
    items.push({ icon: ch.avatar_image ? "🎭" : (ch.avatar || "🎭"), title: ch.name, sub: "Start a chat", run: () => startStoryWith(ch) }));
  (state.stories || []).forEach((s) =>
    items.push({ icon: "💬", title: s.title || "Untitled", sub: (s.character_name ? s.character_name + " · " : "") + "Open story", run: () => openStory(s.id) }));
  return items;
}
function renderCmdk(q) {
  q = (q || "").trim().toLowerCase();
  let items = _cmdkIndex();
  if (q) items = items.filter((it) => (it.title + " " + it.sub).toLowerCase().includes(q));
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
  $("#s-varyopenings").checked = s.vary_openings !== false; // default on
  $("#s-scene").value = state.story.scene || "";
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
function setAiStatus(ok, sub) {
  const el = $("#ai-status");
  if (el) { el.classList.toggle("online", !!ok); el.classList.toggle("offline", !ok); }
  const s = $("#ai-status-sub"); if (s) s.textContent = sub;
  const ps = $("#prefs-model-status"); if (ps) ps.textContent = (ok ? "● " : "○ ") + sub;
}

async function refreshModels() {
  const res = await api.models();
  $("#ollama-banner").classList.toggle("hidden", res.ok);
  const sel = $("#model-select");
  sel.innerHTML = "";
  if (!res.ok || !res.models.length) {
    sel.innerHTML = `<option value="">— no models —</option>`;
    state.model = null;
    $("#model-hint").textContent = res.ok ? "Model not found — build my-roleplayer (see TRAINING.md) or set RP_MODEL." : "Ollama offline.";
    setAiStatus(res.ok, res.ok ? "Running — no models" : "Offline");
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
  setAiStatus(true, "Running (Ollama)");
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

async function loadCommunity() {
  const grid = $("#community-grid");
  grid.innerHTML = `<div class="hint" style="padding:20px">Loading…</div>`;
  try { _communityCards = await api.listShared(); }
  catch (e) { grid.innerHTML = ""; showToast("⚠️ Couldn't load community — " + (e.message || "")); return; }
  populateCommunityGenres();
  renderCommunityCards();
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
  const q = ($("#community-search") && $("#community-search").value || "").trim().toLowerCase();
  const sort = ($("#community-sort") && $("#community-sort").value) || "trending";
  const genre = ($("#community-genre") && $("#community-genre").value) || "";
  let list = _communityCards.filter((c) => showNsfw || !c.nsfw);
  if (genre) list = list.filter((c) => (c.genre || "") === genre);
  if (q) list = list.filter((c) =>
    (c.title || "").toLowerCase().includes(q) || (c.author || "").toLowerCase().includes(q) ||
    (c.blurb || "").toLowerCase().includes(q) || ((c.preview || {}).name || "").toLowerCase().includes(q));
  const score = (c) => (c.clones || 0) + (c.favorites || 0);
  list = list.slice().sort((a, b) =>
    sort === "new" ? (b.created || 0) - (a.created || 0) :
    sort === "cloned" ? (b.clones || 0) - (a.clones || 0) :
    (score(b) - score(a)) || ((b.created || 0) - (a.created || 0)));
  grid.innerHTML = "";
  $("#community-empty").classList.toggle("hidden", list.length > 0);
  for (const c of list) {
    const pv = c.preview || {};
    const card = document.createElement("div");
    card.className = "hub-card community-card";
    card.innerHTML =
      `<div class="st-top"><span class="st-emoji">${escapeHtml(pv.avatar || "🎭")}</span>` +
      `<span class="st-genre">${escapeHtml(c.genre || (c.has_world ? "World" : "Character"))}</span></div>` +
      `<div class="hc-title">${escapeHtml(c.title || "Untitled")}${c.nsfw ? ` <span class="tag warn">18+</span>` : ""}</div>` +
      `<div class="cc-author">by <span class="cc-author-link link" data-author="${escapeHtml(c.author || "")}">${escapeHtml(c.author || "anonymous")}</span> · ⇩ ${c.clones || 0}</div>` +
      `<div class="hc-sub">${escapeHtml(c.blurb || pv.description || "")}</div>`;
    const acts = document.createElement("div");
    acts.className = "cc-acts";
    const clone = document.createElement("button");
    clone.className = "primary"; clone.textContent = "⇩ Clone";
    clone.onclick = () => cloneSharedCard(c.id, clone);
    acts.appendChild(clone);
    const fav = document.createElement("button");
    fav.className = "ghost cc-fav"; fav.textContent = isFaved("card", c.id) ? "⭐" : "☆";
    fav.title = isFaved("card", c.id) ? "Unfavorite" : "Favorite";
    fav.onclick = async () => { const on = await toggleFavorite("card", c.id, fav); fav.textContent = on ? "⭐" : "☆"; fav.title = on ? "Unfavorite" : "Favorite"; };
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
  }
}

async function cloneSharedCard(id, btn) {
  if (btn) btn.disabled = true;
  try {
    const r = await api.cloneShare(id);
    await Promise.all([refreshCharacters(), refreshLorebooks(), refreshItems()]);
    showToast(`✓ Cloned “${r.name}” — it's in your characters now`);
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
    : `<button class="primary follow-btn${p.is_following ? " following" : ""}" id="pf-follow">${p.is_following ? "✓ Following" : "+ Follow"}</button>` +
      `<button class="ghost" id="pf-block">${p.blocked_by_me ? "Unblock" : "Block"}</button>` +
      `<button class="ghost" id="pf-report">⚑ Report</button>`;
  const chips = (arr, make) => arr.map(make).join("");
  const cardChip = (x) => { const pv = x.preview || {}; return `<div class="fav-chip"><span class="fc-emoji">${escapeHtml(pv.avatar || "🎭")}</span><span class="fc-title">${escapeHtml(x.title || "Untitled")}</span><span class="fc-by">by ${escapeHtml(x.author || "?")}</span></div>`; };
  const favCards = p.favorites_cards || [], favStories = p.favorites_stories || [], pub = p.published || [];
  let favHtml = "";
  if (favCards.length || favStories.length) {
    favHtml = `<div class="profile-section"><h4>⭐ Favorites</h4><div class="fav-chip-row">` +
      chips(favCards, cardChip) +
      chips(favStories, (s) => `<div class="fav-chip"><span class="fc-emoji">📖</span><span class="fc-title">${escapeHtml(s.title || "Untitled")}</span><span class="fc-by">your story</span></div>`) +
      `</div></div>`;
  } else if (p.is_me) {
    favHtml = `<div class="profile-section"><h4>⭐ Favorites</h4><p class="profile-empty">No favorites yet — tap ☆ on a story or a community card to add one.</p></div>`;
  }
  const pubHtml = pub.length
    ? `<div class="profile-section"><h4>🌐 Published (${pub.length})</h4><div class="fav-chip-row">` +
      chips(pub, (x) => { const pv = x.preview || {}; return `<div class="fav-chip"><span class="fc-emoji">${escapeHtml(pv.avatar || "🎭")}</span><span class="fc-title">${escapeHtml(x.title || "Untitled")}</span><span class="fc-by">⇩ ${x.clones || 0}</span></div>`; }) +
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
    `<div class="stat"><b>${c.interactions || 0}</b><span>Interactions</span></div>` +
    `<div class="stat"><b>${c.stories || 0}</b><span>Stories</span></div></div>` +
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

async function studioGenerate() {
  if (studio.busy) return;
  const prompt = $("#studio-prompt").value.trim();
  if (!prompt) { $("#studio-prompt").focus(); showToast("Describe what you want to see."); return; }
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

// --- notifications ---
const _NOTIF_ICON = { follow: "👤", favorite: "⭐", clone: "⇩" };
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
      if (n.actor) row.onclick = () => { $("#notif-modal").classList.add("hidden"); openProfile(n.actor); };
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

// Publish the character currently open in the editor.
function openPublishModal() {
  const char = state.characters.find((c) => c.id === state.editingCharId);
  if (!char) { showToast("Save the character first, then share it."); return; }
  $("#publish-char-name").textContent = char.name || "this character";
  $("#publish-title").value = char.name || "";
  $("#publish-blurb").value = (char.description || "").slice(0, 400);
  $("#publish-genre").value = "";
  $("#publish-nsfw").checked = false;
  $("#publish-confirm").checked = false;
  $("#publish-modal").classList.remove("hidden");
}

async function doPublish() {
  const char = state.characters.find((c) => c.id === state.editingCharId);
  if (!char) { showToast("No character selected."); return; }
  if (!$("#publish-confirm").checked) { showToast("Please tick the confirmation box to publish."); return; }
  const title = $("#publish-title").value.trim();
  if (!title) { showToast("Give your card a title."); return; }
  const btn = $("#publish-go"); const orig = btn.textContent; btn.disabled = true; btn.textContent = "Publishing…";
  try {
    await api.publishShare({ character_id: char.id, title,
      blurb: $("#publish-blurb").value.trim(), genre: $("#publish-genre").value.trim(),
      nsfw: $("#publish-nsfw").checked, confirm: true });
    $("#publish-modal").classList.add("hidden");
    showToast("✓ Shared to the community!");
  } catch (e) { showToast("⚠️ Publish failed — " + (e.message || "")); }
  finally { btn.disabled = false; btn.textContent = orig; }
}

// ---------- refreshers ----------
async function refreshModelsAll() { await refreshModels(); }
async function refreshCharacters() { state.characters = await api.characters(); renderCharacters(); renderHub(); updateHeader(); }
async function refreshStories() { state.stories = await api.stories(); renderStories(); renderHub(); }
async function refreshPersonas() { state.personas = await api.personas(); renderPersonas(); }
async function refreshLorebooks() { state.lorebooks = await api.lorebooks(); renderLorebooks(); renderHub(); }
async function refreshItems() { state.items = await api.items(); renderItems(); }
async function refreshGroups() { state.groups = await api.groups(); renderGroups(); }
async function refreshLocations() { state.locations = await api.locations(); renderLocations(); }
async function refreshStarters() { state.starters = await api.listStarters().catch(() => []); renderHub(); }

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
    if (ttsAvailable()) $("#tts-btn").classList.remove("hidden");
    setupTtsControls();
  }).catch(() => {});

  // story import / full backup
  $("#import-story-btn").onclick = () => $("#import-story-file").click();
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
  $("#backup-btn").onclick = () => window.open("/api/backup" + tokenQ(), "_blank");
  $("#story-search").addEventListener("input", (e) => { state.storyQuery = e.target.value; renderStories(); });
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
  $("#impersonate-btn").addEventListener("click", impersonate);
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
  $("#new-char-btn").onclick = () => openCharModal(null);
  { const enc = $("#empty-new-char"); if (enc) enc.onclick = () => openCharModal(null); }  // first-run CTA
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
  wireMobileTabs();
  wireCmdK();
  wireSafetyFloor();
  { const wc = $("#welcome-close"); if (wc) wc.onclick = () => $("#welcome-modal").classList.add("hidden"); }
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
  }
  $("#community-refresh").onclick = loadCommunity;
  { const cs = $("#community-search"); if (cs) cs.addEventListener("input", renderCommunityCards); }
  ["#community-sort", "#community-genre", "#community-nsfw"].forEach((s) => {
    const el = $(s); if (el) el.addEventListener("change", renderCommunityCards);
  });
  $("#community-nsfw").addEventListener("change", renderCommunityCards);
  $("#publish-cancel").onclick = () => $("#publish-modal").classList.add("hidden");
  $("#publish-go").onclick = doPublish;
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
  $("#import-char-btn").onclick = () => $("#import-file").click();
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
  $("#s-bg-clear").onclick = async () => {
    if (!state.story) return;
    if (!state.story.background_image) { renderBgPreview(); return; }
    try {
      const r = await api.clearBackground(state.story.id);
      if (!r.ok) throw new Error("server " + r.status);
      state.story = await r.json();
      renderBgPreview(); applyBackground(); refreshStories();
      showToast("🖼 Background removed");
    } catch (e) { showToast("⚠️ " + e.message); }
  };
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
    const text = input.value.trim();
    if (!text) return;
    input.value = ""; input.style.height = "auto";
    chatAction("send", text);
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

  // initial load — gated by auth when accounts mode is on
  (async () => {
    if (!(await ensureAuth())) return;   // shows the login overlay; stops until signed in
    await loadInitialData();
  })();
}

async function loadInitialData() {
  await refreshModels();
  await loadFavorites();   // so story / community stars render correct on first paint
  refreshNotifBadge();     // background: light up the 🔔 badge if anything's waiting
  api.imagesStatus().then((s) => { state.imagesEnabled = !!s.enabled; applyImagesEnabled(); }).catch(() => {});
  await Promise.all([refreshCharacters(), refreshStories(), refreshPersonas(), refreshLorebooks(), refreshItems(), refreshGroups(), refreshLocations(), refreshStarters()]);
  await renderRoute();   // land on whatever page the URL names (default: Home)
}

// ---------- accounts (dormant unless the server has LANTERN_ACCOUNTS on) ----------
async function ensureAuth() {
  let me;
  try { me = await api.me(); } catch { me = { accounts: false, user: null }; }
  state.accounts = !!me.accounts;
  state.me = me.user || null;
  updateAccountBar();
  if (me.accounts && !me.user) { showAuthOverlay(); return false; }
  hideAuthOverlay();
  return true;
}

function setAuthMode(mode) {
  state.authMode = mode;
  const signup = mode === "signup";
  $("#auth-title").textContent = signup ? "Create your account" : "Welcome back";
  $("#auth-submit").textContent = signup ? "Sign up" : "Log in";
  $("#auth-signup-only").style.display = signup ? "" : "none";
  $("#auth-toggle").textContent = signup ? "Have an account? Log in" : "Have an invite? Create an account";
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
  if (!state.authMode) setAuthMode("login");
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
  await Promise.all([renderAdminSafety(), renderAdminUsers(), renderAdminInvites(), renderAdminContacts(), renderAdminShare(), renderAdminUserReports()]);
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
    if (head) head.textContent = "Safety" + (open ? ` · ${open} removal request${open > 1 ? "s" : ""} open` : "");
    const ic = s.image_check || {};
    const check = !ic.enabled ? "Image generation is off."
      : !ic.reachable ? "Image pod unreachable — output check unknown."
      : ic.output_check ? `Image output check: on (threshold ${ic.threshold}).`
      : "⚠️ Image output check: OFF — update the image server on the pod.";
    if (st) st.textContent = `${check} Crisis cards shown: ${(s.crisis || {}).total || 0}.` +
      (s.blocklist ? " Custom blocklist: on." : "");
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
      if (t.contact && /@/.test(t.contact)) {
        mk("✉", "Email the requester", () => {
          window.location.href = "mailto:" + encodeURIComponent(t.contact) + "?subject=" + encodeURIComponent("LANTERN — your removal request " + t.id);
        });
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

async function renderAdminContacts() {
  const box = $("#admin-messages"); const head = $("#admin-messages-head");
  box.textContent = "Loading…";
  try {
    const res = await api.adminContacts();
    const msgs = res.messages || [];
    if (head) head.textContent = "Messages" + (res.unread ? ` · ${res.unread} new` : "");
    box.innerHTML = msgs.length ? "" : "No messages yet.";
    msgs.forEach((m) => {
      const row = document.createElement("div");
      row.className = "admin-row msg" + (m.read ? "" : " unread");
      const when = m.created ? new Date(m.created * 1000).toLocaleString() : "";
      const who = [m.name, m.email].filter(Boolean).map(escapeHtml).join(" · ")
        || (m.from_user ? "@" + escapeHtml(m.from_user) : "anonymous");
      row.innerHTML =
        `<div class="admin-row-main"><b>${escapeHtml(m.topic || "Message")}</b>` +
        (m.read ? "" : ' <span class="tag warn">new</span>') +
        `<div class="admin-row-sub">${who}${when ? " · " + escapeHtml(when) : ""}</div>` +
        `<div class="admin-msg-body">${escapeHtml(m.message || "")}</div></div>`;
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
        rep.onclick = () => {
          window.location.href = "mailto:" + encodeURIComponent(m.email) +
            "?subject=" + encodeURIComponent("Re: LANTERN — " + (m.topic || "your message"));
        };
        acts.appendChild(rep);
      }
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
