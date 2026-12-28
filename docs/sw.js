/* GitHub App Hub – static PWA service worker */
const CACHE = "gh-hub-static-v12";
const SHELL = ["./index.html", "./style.css", "./static_site.js", "./ai_site.js", "./manifest.json",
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
  // rede primeiro, sem cache HTTP, para uma visita nunca ver catálogo velho
  const fresh = req.mode === "navigate" || url.pathname.endsWith(".json") || url.pathname.endsWith(".html");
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
