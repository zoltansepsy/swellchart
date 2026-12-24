import { env } from '@/lib/env'
import { supabase } from '@/lib/supabase'

export class ApiError extends Error {
  readonly status: number
  readonly detail: unknown

  constructor(status: number, detail: unknown) {
    super(typeof detail === 'string' ? detail : `API request failed with ${status}`)
    this.status = status
    this.detail = detail
  }
}

/** Calls the Swellchart API with the signed-in user's Supabase access token. */
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  // The token may need a refresh, which can hang: the request's time limit covers that too.
  const { data } = await unlessAborted(supabase.auth.getSession(), init.signal)
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')
  if (init.body !== undefined) headers.set('Content-Type', 'application/json')
  if (data.session) headers.set('Authorization', `Bearer ${data.session.access_token}`)

  const response = await fetch(`${env.apiUrl}${path}`, { ...init, headers })
  const body = await readBody(response)
  if (!response.ok) {
    const detail =
      typeof body === 'object' && body !== null && 'detail' in body ? body.detail : body
    throw new ApiError(response.status, detail)
  }
  return body as T
}

/** `promise`, unless `signal` aborts first: then rejects with its reason, as `fetch` does. */
function unlessAborted<T>(promise: Promise<T>, signal?: AbortSignal | null): Promise<T> {
  if (!signal) return promise
  return new Promise<T>((resolve, reject) => {
    const abort = () => reject(signal.reason as Error)
    if (signal.aborted) abort()
    else signal.addEventListener('abort', abort, { once: true })
    promise.then(resolve, reject).finally(() => signal.removeEventListener('abort', abort))
  })
}

/**
 * The response body: parsed JSON, else text, else undefined when there is none. A 204 from the API
 * still carries `content-type: application/json` (FastAPI sets it on every response), so the
 * content type alone does not mean there is JSON to parse.
 */
async function readBody(response: Response): Promise<unknown> {
  const text = await response.text()
  if (response.status === 204 || text === '') return undefined
  if (!response.headers.get('content-type')?.includes('json')) return text
  try {
    return JSON.parse(text) as unknown
  } catch {
    return text
  }
}
