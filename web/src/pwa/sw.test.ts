// @vitest-environment node
/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'

import { beforeEach, describe, expect, it, vi } from 'vitest'

const source = readFileSync(new URL('../../public/sw.js', import.meta.url), 'utf8')
const ORIGIN = 'https://app.test'

type Listener = (event: unknown) => void

interface FakeRequest {
  url: string
  method: string
  mode: string
}
const req = (path: string, init: Partial<FakeRequest> = {}): FakeRequest => ({
  url: path.startsWith('http') ? path : ORIGIN + path,
  method: 'GET',
  mode: 'cors',
  ...init,
})
const href = (key: string | FakeRequest) =>
  typeof key === 'string' ? new URL(key, ORIGIN).href : key.url

function okResponse(body = 'x', type: ResponseType = 'basic', contentType = 'text/html') {
  const response = new Response(body, { status: 200, headers: { 'content-type': contentType } })
  Object.defineProperty(response, 'type', { value: type })
  return response
}

/** A Map-backed CacheStorage. Insertion order stands for age. */
function fakeCaches() {
  const stores = new Map<string, Map<string, Response>>()
  const open = async (name: string) => {
    if (!stores.has(name)) stores.set(name, new Map())
    const store = stores.get(name)!
    return {
      match: async (key: string | FakeRequest) => store.get(href(key))?.clone(),
      // As the real one: what is put again moves to the end.
      put: async (key: string | FakeRequest, response: Response) => {
        store.delete(href(key))
        store.set(href(key), response)
      },
      keys: async () => [...store.keys()].map((url) => ({ url })),
      delete: async (key: string | FakeRequest) => store.delete(href(key)),
    }
  }
  return {
    stores,
    open,
    keys: async () => [...stores.keys()],
    delete: async (name: string) => stores.delete(name),
  }
}

function load(fetchImpl: (request: FakeRequest) => Promise<Response>) {
  const listeners = new Map<string, Listener>()
  const skipWaiting = vi.fn()
  const claim = vi.fn()
  const caches = fakeCaches()
  const fetchMock = vi.fn(fetchImpl)
  const self = {
    location: new URL(ORIGIN + '/'),
    addEventListener: (type: string, fn: Listener) => listeners.set(type, fn),
    skipWaiting,
    clients: { claim },
  }
  runInNewContext(source, { self, caches, fetch: fetchMock, URL, Response })
  const fetchEvent = async (request: FakeRequest) => {
    let responded: Promise<Response> | undefined
    const event = {
      request,
      waitUntil: () => {},
      respondWith: (p: Promise<Response>) => {
        responded = Promise.resolve(p)
      },
    }
    listeners.get('fetch')!(event)
    return { handled: responded !== undefined, response: responded && (await responded) }
  }
  return { listeners, skipWaiting, claim, caches, fetchMock, fetchEvent, self }
}

describe('service worker', () => {
  let sw: ReturnType<typeof load>
  beforeEach(() => {
    sw = load(async () => okResponse('network'))
  })

  it('activates at once on install, and on activate drops other caches and claims clients', async () => {
    sw.listeners.get('install')!({})
    expect(sw.skipWaiting).toHaveBeenCalled()
    await sw.caches.open('swellchart-shell-v0')
    await sw.caches.open('swellchart-shell-v1')
    let waited: Promise<unknown> | undefined
    sw.listeners.get('activate')!({ waitUntil: (p: Promise<unknown>) => (waited = p) })
    await waited
    expect([...sw.caches.stores.keys()]).toEqual(['swellchart-shell-v1'])
    expect(sw.claim).toHaveBeenCalled()
  })

  it('leaves cross-origin requests (API, Supabase) to the network', async () => {
    for (const url of ['https://api.example.com/plans', 'https://abc.supabase.co/rest/v1/x']) {
      expect((await sw.fetchEvent(req(url))).handled).toBe(false)
    }
  })

  it('leaves other methods and same-origin non-asset paths alone', async () => {
    expect((await sw.fetchEvent(req('/api/plans', { method: 'POST' }))).handled).toBe(false)
    expect((await sw.fetchEvent(req('/api/plans'))).handled).toBe(false)
    expect((await sw.fetchEvent(req('/assets/x.js', { method: 'POST' }))).handled).toBe(false)
    expect(sw.caches.stores.size).toBe(0)
  })

  it('serves the network shell on navigation and keeps a copy under /', async () => {
    const { handled, response } = await sw.fetchEvent(req('/gaps', { mode: 'navigate' }))
    expect(handled).toBe(true)
    expect(await response!.text()).toBe('network')
    expect([...sw.caches.stores.get('swellchart-shell-v1')!.keys()]).toEqual([ORIGIN + '/'])
  })

  it('serves the cached shell when the network is down', async () => {
    await sw.fetchEvent(req('/gaps', { mode: 'navigate' }))
    sw.fetchMock.mockRejectedValue(new TypeError('offline'))
    const { response } = await sw.fetchEvent(req('/plans', { mode: 'navigate' }))
    expect(await response!.text()).toBe('network')
  })

  it('answers with an error when offline and nothing is cached', async () => {
    sw.fetchMock.mockRejectedValue(new TypeError('offline'))
    const { response } = await sw.fetchEvent(req('/', { mode: 'navigate' }))
    expect(response!.type).toBe('error')
  })

  it('does not keep a file opened in a tab (not HTML) as the offline shell', async () => {
    sw.fetchMock.mockResolvedValue(okResponse('{}', 'basic', 'application/manifest+json'))
    await sw.fetchEvent(req('/manifest.webmanifest', { mode: 'navigate' }))
    expect(sw.caches.stores.get('swellchart-shell-v1')?.size ?? 0).toBe(0)
  })

  it('does not cache redirects or error pages as the shell', async () => {
    sw.fetchMock.mockResolvedValue(new Response('no', { status: 500 }))
    await sw.fetchEvent(req('/', { mode: 'navigate' }))
    sw.fetchMock.mockResolvedValue(okResponse('x', 'opaque'))
    await sw.fetchEvent(req('/', { mode: 'navigate' }))
    expect(sw.caches.stores.get('swellchart-shell-v1')?.size ?? 0).toBe(0)
  })

  it('serves hashed assets from the cache after the first fetch', async () => {
    await sw.fetchEvent(req('/assets/app-1.js'))
    const second = await sw.fetchEvent(req('/assets/app-1.js'))
    expect(await second.response!.text()).toBe('network')
    expect(sw.fetchMock).toHaveBeenCalledTimes(1)
  })

  it('does not cache a failed asset', async () => {
    sw.fetchMock.mockResolvedValue(new Response('no', { status: 404 }))
    await sw.fetchEvent(req('/assets/missing.js'))
    expect(sw.caches.stores.get('swellchart-shell-v1')?.size ?? 0).toBe(0)
  })

  it('drops the file unused for longest, not the one stored first', async () => {
    const fetchAsset = (name: string) => sw.fetchEvent(req(`/assets/${name}.js`))
    await fetchAsset('style')
    for (let i = 0; i < 149; i++) {
      sw.fetchMock.mockResolvedValue(okResponse(String(i)))
      await fetchAsset(`chunk-${i}`)
    }
    await fetchAsset('style')
    sw.fetchMock.mockResolvedValue(okResponse('new'))
    await fetchAsset('next')
    const kept = [...sw.caches.stores.get('swellchart-shell-v1')!.keys()]
    expect(kept).toContain(`${ORIGIN}/assets/style.js`)
    expect(kept).not.toContain(`${ORIGIN}/assets/chunk-0.js`)
  })

  it('keeps at most 150 assets, dropping the oldest', async () => {
    for (let i = 0; i < 155; i++) {
      sw.fetchMock.mockResolvedValue(okResponse(String(i)))
      await sw.fetchEvent(req(`/assets/chunk-${i}.js`))
    }
    const kept = [...sw.caches.stores.get('swellchart-shell-v1')!.keys()]
    expect(kept).toHaveLength(150)
    expect(kept[0]).toBe(`${ORIGIN}/assets/chunk-5.js`)
    expect(kept.at(-1)).toBe(`${ORIGIN}/assets/chunk-154.js`)
  })
})
