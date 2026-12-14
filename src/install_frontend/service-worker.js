const CACHE = 'oneshot-install-v3';
const HOME = new URL('index.html', self.registration.scope).href;
const ASSETS = ['manifest.json?v=2', 'icon-192.png?v=2', 'icon-512.png?v=2',
  'icon-maskable-512.png?v=2', 'apple-touch-icon.png?v=2']
  .map(name => new URL(name, self.registration.scope).href);

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const page = await fetch(HOME, {cache: 'reload'});
    if (!page.ok || !(await page.clone().text()).includes('data-oneshot-install')) {
      throw new Error('Oneshot install page is unavailable');
    }
    const cache = await caches.open(CACHE);
    await cache.addAll(ASSETS);
    await cache.put(HOME, page);
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(key => key.startsWith('oneshot-install-') && key !== CACHE)
      .map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', event => {
  if (event.request.method !== 'GET') return;
  const url = event.request.url;
  if (url === HOME && event.request.mode === 'navigate') {
    event.respondWith((async () => {
      const cache = await caches.open(CACHE);
      try {
        const page = await fetch(event.request);
        if (page.ok && (await page.clone().text()).includes('data-oneshot-install')) {
          await cache.put(HOME, page.clone());
          return page;
        }
        return (await cache.match(HOME)) || page;
      } catch (_) {
        return (await cache.match(HOME)) || Response.error();
      }
    })());
  } else if (ASSETS.includes(url)) {
    event.respondWith((async () => {
      const cache = await caches.open(CACHE);
      return (await cache.match(url)) || fetch(event.request);
    })());
  }
});
