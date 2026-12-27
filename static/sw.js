/* LANTERN service worker — offline shell + faster loads.
   Safe by design: /api/* is never cached; app.js/style.css carry a ?v= cache-bust
   so a new release is a new URL (never a stale script); navigations are
   network-first so the live app always wins when online. */
const CACHE = "lantern-v2";   // v2: drops copies of the old PayPal support page
const SHELL = [
  "/static/media/icon-192.png",
  "/static/media/icon-512.png",
  "/static/media/landing-poster.jpg",
];

self.addEventListener("install", (e) => {
  self.skipWaiting();
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL).catch(() => {})));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/")) return;              // always live

  // App shell: network-first so the live app wins online, cache as offline fallback.
  if (req.mode === "navigate") {
    e.respondWith(
      fetch(req)
        .then((r) => { const cp = r.clone(); caches.open(CACHE).then((c) => c.put(req, cp)); return r; })
        .catch(() => caches.match(req).then((m) => m || caches.match("/")))
    );
    return;
  }

  // Static assets (versioned): cache-first, then fill the cache.
  if (url.pathname.startsWith("/static/")) {
    e.respondWith(
      caches.match(req).then((m) => m || fetch(req).then((r) => {
        const cp = r.clone(); caches.open(CACHE).then((c) => c.put(req, cp)); return r;
      }))
    );
  }
});

// A check-in notification was tapped: bring LANTERN forward on that story.
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const hash = (e.notification.data && e.notification.data.hash) || "#/home";
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    for (const c of list) {
      if (new URL(c.url).origin === location.origin && "focus" in c) {
        c.postMessage({ type: "open", hash });
        return c.focus();
      }
    }
    return self.clients.openWindow("/" + hash);
  }));
});

// A push from the server (a check-in, or a test): always shown, as browsers require.
self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch { d = {}; }
  const opts = { body: d.body || "", tag: d.tag || "lantern", renotify: true, data: { hash: d.hash || "#/home" } };
  if (!d.discreet) opts.icon = "/static/media/icon-192.png";
  e.waitUntil(self.registration.showNotification(d.title || "New message", opts));
});

// The browser replaced this device's subscription: subscribe again and tell the server.
self.addEventListener("pushsubscriptionchange", (e) => {
  e.waitUntil((async () => {
    const k = await (await fetch("/api/push/key", { credentials: "same-origin" })).json();
    if (!k.enabled) return;
    const raw = atob((k.key + "=".repeat((4 - k.key.length % 4) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
    const sub = await self.registration.pushManager.subscribe({
      userVisibleOnly: true, applicationServerKey: Uint8Array.from(raw, (ch) => ch.charCodeAt(0)) });
    await fetch("/api/push/subscribe", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(sub.toJSON()) });
  })().catch(() => {}));
});
