// Lets the installed page open without a connection, showing the last forecasts it loaded.
// Always asks the network first, so nobody sees an old forecast while online. Map tiles are not kept.
const CACHE = "snowstake-1";
const SHELL = ["./", "point.js", "sync.js", "snow.js", "manifest.webmanifest", "icon-192.png"];
self.addEventListener("install", e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener("activate", e => e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith("snowstake-") && k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url), home = new URL("./", self.location);
  if (e.request.method !== "GET" || !url.href.startsWith(home.href) && !url.href.endsWith("/info.json") || url.origin !== home.origin) return;
  if (url.pathname.includes("/data/any/") && url.pathname.endsWith(".bin")) return;   // many and large; the browser keeps some itself
  const key = e.request.mode === "navigate" ? home.href : url.origin + url.pathname;   // one copy, whatever follows the "?"
  e.respondWith((async () => {
    try {
      const got = await fetch(e.request);
      if (got.ok) { const copy = got.clone(); e.waitUntil(caches.open(CACHE).then(c => c.put(key, copy)).catch(() => {})); }
      return got;
    } catch (error) {
      const kept = await (await caches.open(CACHE)).match(key);
      if (kept) return kept;
      throw error;
    }
  })());
});
