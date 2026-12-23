import { vi } from 'vitest'

export type FakeResponse = [status: number, body?: unknown]
export type FakeHandler = (call: {
  body: unknown
  path: string
}) => FakeResponse | Promise<FakeResponse>

export interface FakeCall {
  method: string
  path: string
  body: unknown
}

/** As the real fetch: an aborted request rejects, whatever the server does later. */
function untilAborted<T>(answer: T | Promise<T>, signal?: AbortSignal | null): Promise<T> {
  if (!signal) return Promise.resolve(answer)
  return new Promise<T>((resolve, reject) => {
    const abort = () => reject(new DOMException('Aborted', 'AbortError'))
    if (signal.aborted) abort()
    else signal.addEventListener('abort', abort, { once: true })
    Promise.resolve(answer).then(resolve, reject)
  })
}

/**
 * Stubs `fetch` for the API client. Handlers are keyed "METHOD /path" with the path as sent
 * (so an encoded key stays encoded). A journal entry's `key` is random: a handler without a query
 * also matches a path whose only parameter is `key`. Returns the calls made, with the full path.
 * Undo with vi.unstubAllGlobals().
 */
export function fakeApi(handlers: Record<string, FakeHandler | FakeResponse>) {
  const calls: FakeCall[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const url = new URL(
        typeof input === 'string' ? input : input instanceof URL ? input.href : input.url,
      )
      const method = (init.method ?? 'GET').toUpperCase()
      const body = typeof init.body === 'string' ? JSON.parse(init.body) : undefined
      const path = url.pathname + url.search
      calls.push({ method, path, body })
      const keyOnly = url.searchParams.size === 1 && url.searchParams.has('key')
      const handler =
        handlers[`${method} ${path}`] ??
        (keyOnly ? handlers[`${method} ${url.pathname}`] : undefined)
      if (!handler) throw new TypeError(`fakeApi: no handler for ${method} ${path}`)
      const answer = typeof handler === 'function' ? handler({ body, path }) : handler
      const [status, payload] = await untilAborted(answer, init.signal)
      if (status === 204 || payload === undefined) return new Response(null, { status })
      return new Response(JSON.stringify(payload), {
        status,
        headers: { 'content-type': 'application/json' },
      })
    }),
  )
  return calls
}
