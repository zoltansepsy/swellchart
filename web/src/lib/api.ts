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
  const { data } = await supabase.auth.getSession()
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')
  if (init.body !== undefined) headers.set('Content-Type', 'application/json')
  if (data.session) headers.set('Authorization', `Bearer ${data.session.access_token}`)

  const response = await fetch(`${env.apiUrl}${path}`, { ...init, headers })
  const body: unknown = response.headers.get('content-type')?.includes('json')
    ? await response.json()
    : await response.text()
  if (!response.ok) {
    const detail =
      typeof body === 'object' && body !== null && 'detail' in body ? body.detail : body
    throw new ApiError(response.status, detail)
  }
  return body as T
}
