// Static app shell only. Never retain API traffic, credentials or task content.
const CACHE = 'agentdeck-shell-1.0.0rc1';
const ASSETS = ["/", "/chat.css", "/chat.js", "/panels.js", "/connections.js", "/connections.css", "/style.css", "/app.js", "/icon.svg", "/deck.svg", "/icon-192.png",
                "/icons.js", "/review.js", "/sidebar.js", "/mobile.js",
                "/base.css", "/sidebar.css", "/review.css", "/mobile.css",
                "/icon-512.png", "/manifest.webmanifest"];
self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(c => c.addAll(ASSETS)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys
    .filter(k => k.startsWith('agentdeck-shell-') && k !== CACHE)
    .map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', event => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== self.location.origin || url.search ||
      !ASSETS.includes(url.pathname) || req.headers.has('Authorization')) return;
  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    let response;
    try {
      response = await fetch(req);
    } catch {
      return await cache.match(url.pathname) || Response.error();
    }
    if (response.ok && !response.redirected) {
      try { await cache.put(url.pathname, response.clone()); } catch { /* storage disabled */ }
    }
    return response;
  })());
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil(self.clients.matchAll({type:'window',includeUncontrolled:true}).then(list=>{
    const client = list.find(item=>new URL(item.url).origin===self.location.origin);
    if (client) return client.focus().then(()=>client.postMessage({open:'approvals'}));
    return self.clients.openWindow('/');
  }));
});
