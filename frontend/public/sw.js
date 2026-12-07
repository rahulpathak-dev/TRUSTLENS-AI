const CACHE_NAME = 'trustlens-shell-v1';
const OFFLINE_URL = '/offline.html';
const ICON_URLS = ['/icons/icon-192.png', '/icons/icon-512.png'];

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    await cache.addAll([OFFLINE_URL, ...ICON_URLS]);
    try {
      const shellResponse = await fetch('/', { cache: 'reload' });
      if (!shellResponse.ok) throw new Error('App shell request failed.');
      const shellHtml = await shellResponse.clone().text();
      await cache.put('/', shellResponse);
      const assetPaths = Array.from(
        shellHtml.matchAll(/(?:src|href)="([^"]+_next\/static\/[^"]+)"/g),
        (match) => match[1],
      );
      for (const assetPath of new Set(assetPaths)) {
        const assetUrl = new URL(assetPath, self.location.origin);
        if (assetUrl.origin === self.location.origin && assetUrl.pathname.startsWith('/_next/static/')) {
          const assetResponse = await fetch(assetUrl);
          if (assetResponse.ok) await cache.put(assetUrl, assetResponse);
        }
      }
    } catch (error) {
      console.warn('TrustLens offline app shell could not be fully cached.', error);
    }
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const cacheNames = await caches.keys();
    await Promise.all(cacheNames
      .filter((name) => name.startsWith('trustlens-shell-') && name !== CACHE_NAME)
      .map((name) => caches.delete(name)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;

  const requestUrl = new URL(request.url);
  if (requestUrl.origin !== self.location.origin || requestUrl.pathname.startsWith('/api/')) return;

  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).catch(async () => {
      const cache = await caches.open(CACHE_NAME);
      if (requestUrl.pathname === '/') {
        return (await cache.match('/')) || (await cache.match(OFFLINE_URL));
      }
      return (await cache.match(OFFLINE_URL));
    }));
    return;
  }

  const cacheable = requestUrl.pathname.startsWith('/_next/static/')
    || requestUrl.pathname.startsWith('/icons/')
    || requestUrl.pathname === OFFLINE_URL
    || requestUrl.pathname === '/manifest.webmanifest';
  if (!cacheable) return;

  event.respondWith((async () => {
    const cache = await caches.open(CACHE_NAME);
    const cached = await cache.match(request);
    if (cached) return cached;
    const response = await fetch(request);
    if (response.ok) await cache.put(request, response.clone());
    return response;
  })());
});
