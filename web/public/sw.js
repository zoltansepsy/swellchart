// The service worker of the app shell. It makes the app installable and lets the shell open
// offline. It caches only the HTML shell and the hashed build files under /assets/. Every other
// request (the API, Supabase, exchanges, any other path or method) goes straight to the network
// and is never stored, so one user's data can never be served to another on a shared browser.
// To retire it, deploy a sw.js that unregisters itself.

const CACHE = 'swellchart-shell-v1'
const MAX_ASSETS = 150

/** 'shell' | 'asset' | null. Only these two are ever cached. */
function cacheRule(request, origin) {
  if (request.method !== 'GET') return null
  const url = new URL(request.url)
  if (url.origin !== origin) return null
  if (request.mode === 'navigate') return 'shell'
  if (url.pathname.startsWith('/assets/')) return 'asset'
  return null
}

// Network first, so a new deploy shows at once; the cached copy is only for being offline.
async function networkFirstShell(request) {
  const cache = await caches.open(CACHE)
  try {
    const response = await fetch(request)
    const html = (response.headers.get('content-type') ?? '').startsWith('text/html')
    // Only a real HTML page is the offline shell, not a file that happens to be opened in a tab.
    if (response.ok && response.type === 'basic' && !response.redirected && html) {
      await cache.put('/', response.clone())
    }
    return response
  } catch {
    return (await cache.match('/')) ?? Response.error()
  }
}

// Hashed files never change, so a cached copy is always right.
async function cacheFirstAsset(event) {
  const { request } = event
  const cache = await caches.open(CACHE)
  const hit = await cache.match(request)
  if (hit) {
    // Stored again, it moves to the end of the list: the file unused for longest is dropped first.
    event.waitUntil(cache.put(request, hit.clone()))
    return hit
  }
  const response = await fetch(request)
  if (response.ok) {
    await cache.put(request, response.clone())
    const keys = await cache.keys()
    const assets = keys.filter((key) => new URL(key.url).pathname.startsWith('/assets/'))
    for (const key of assets.slice(0, Math.max(0, assets.length - MAX_ASSETS))) {
      await cache.delete(key)
    }
  }
  return response
}

self.addEventListener('install', () => self.skipWaiting())

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(names.filter((name) => name !== CACHE).map((n) => caches.delete(n))),
      )
      .then(() => self.clients.claim()),
  )
})

self.addEventListener('fetch', (event) => {
  const rule = cacheRule(event.request, self.location.origin)
  if (rule === 'shell') event.respondWith(networkFirstShell(event.request))
  else if (rule === 'asset') event.respondWith(cacheFirstAsset(event))
  // Anything else: no respondWith, so the browser handles it as if there were no worker.
})
