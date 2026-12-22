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

/**
 * Stubs `fetch` for the API client. Handlers are keyed "METHOD /path" with the path as sent
 * (so an encoded key stays encoded). Returns the calls made. Undo with vi.unstubAllGlobals().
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
      const handler = handlers[`${method} ${path}`]
      if (!handler) throw new TypeError(`fakeApi: no handler for ${method} ${path}`)
      const [status, payload] =
        typeof handler === 'function' ? await handler({ body, path }) : handler
      if (status === 204 || payload === undefined) return new Response(null, { status })
      return new Response(JSON.stringify(payload), {
        status,
        headers: { 'content-type': 'application/json' },
      })
    }),
  )
  return calls
}
