/* GitHub App Hub – static PWA service worker (fast 3G/4G/5G) */
const CACHE = "gh-hub-static-v30";
const SHELL = ["./index.html", "./style.css", "./static_site.js", "./auth.js", "./ai_site.js", "./courses_site.js", "./manifest.json",
               "./icon-192.png", "./icon-512.png"];
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).catch(() => {}).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  const p = url.pathname;
  // Stale-while-revalidate para ativos estáticos e índices compactos (instantâneo no 3G/4G/5G)
  const swr = p.endsWith("apps-index.json") || p.endsWith("ai-index.json") || p.endsWith("courses.json") || p.endsWith("stats.json")
    || p.endsWith("firebase-config.json") || p.endsWith(".css") || p.endsWith(".js") || p.endsWith(".png");
  if (swr) {
    e.respondWith(
      caches.open(CACHE).then((cache) => cache.match(req, { ignoreSearch: true }).then((cached) => {
        const net = fetch(req).then((res) => {
          if (res && res.ok) cache.put(req, res.clone()).catch(() => {});
          return res;
        }).catch(() => cached || new Response("", { status: 504, statusText: "offline" }));
        return cached || net;
      }))
    );
    return;
  }
  const fresh = req.mode === "navigate" || p.endsWith(".json") || p.endsWith(".html");
  e.respondWith(
    fetch(req, fresh ? { cache: "no-store" } : undefined).then((res) => {
      if (res && res.ok) {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => {});
      }
      return res;
    }).catch(() => caches.match(req, { ignoreSearch: true }).then((m) => {
      if (m) return m;
      if (req.mode === "navigate") return caches.match("./index.html");
      return new Response("", { status: 504, statusText: "offline" });
    }))
  );
});
