/* LANTERN service worker — offline shell + faster loads.
   Safe by design: /api/* is never cached; app.js/style.css carry a ?v= cache-bust
   so a new release is a new URL (never a stale script); navigations are
   network-first so the live app always wins when online. */
const CACHE = "lantern-v1";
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
