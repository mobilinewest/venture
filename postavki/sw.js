/* Учёт Mobiline West © ООО «Mobiline West». Служебный модуль приложения (PWA):
   программа и каталог берутся из сети; если сеть пропала — показывается последняя загруженная версия программы. */
const CACHE = 'uchet-v3', SHELL = ['/', '/katalog.js', '/normy.js', '/manifest.webmanifest', '/icon-180.png', '/icon-192.png'];
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => Promise.all(SHELL.map(u => c.add(u).catch(() => {})))).catch(() => {})); self.skipWaiting(); });
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || u.pathname.startsWith('/api/')) return;   // данные — только с сервера
  e.respondWith(fetch(e.request).then(r => { if (r.ok && SHELL.includes(u.pathname)) { const c = r.clone(); caches.open(CACHE).then(x => x.put(e.request, c)); } return r; })
    .catch(() => caches.match(e.request)));
});
