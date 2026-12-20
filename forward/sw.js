// Takes the place of the old page's sw.js: forgets its copies and itself
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith("snowstake-")).map(k => caches.delete(k)))).then(() => self.registration.unregister())));
