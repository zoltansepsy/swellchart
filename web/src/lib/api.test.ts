import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api, ApiError } from '@/lib/api'
import { supabase } from '@/lib/supabase'

const JSON_TYPE = { 'content-type': 'application/json' }

describe('api', () => {
  const fetchMock = vi.fn<typeof fetch>()

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('returns the parsed JSON body', async () => {
    fetchMock.mockResolvedValue(new Response('{"a":1}', { status: 200, headers: JSON_TYPE }))
    await expect(api('/x')).resolves.toEqual({ a: 1 })
  })

  it('returns nothing for a 204 that still says application/json, as FastAPI sends it', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204, headers: JSON_TYPE }))
    await expect(api('/me/password-changed', { method: 'POST' })).resolves.toBeUndefined()
  })

  it('returns nothing for an empty 200 body labelled JSON', async () => {
    fetchMock.mockResolvedValue(new Response('', { status: 200, headers: JSON_TYPE }))
    await expect(api('/x')).resolves.toBeUndefined()
  })

  it('returns text for a body that is not JSON', async () => {
    fetchMock.mockResolvedValue(
      new Response('plain', { status: 200, headers: { 'content-type': 'text/plain' } }),
    )
    await expect(api('/x')).resolves.toBe('plain')
  })

  it('gives up on a session that does not come when the time limit passes', async () => {
    vi.spyOn(supabase.auth, 'getSession').mockReturnValue(new Promise(() => {}))
    const error = await api('/x', { signal: AbortSignal.timeout(20) }).catch((e: unknown) => e)
    expect((error as DOMException).name).toBe('TimeoutError')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('raises the API detail for an error', async () => {
    fetchMock.mockResolvedValue(
      new Response('{"detail":"Choose a new password first"}', { status: 409, headers: JSON_TYPE }),
    )
    const error = await api('/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).status).toBe(409)
    expect((error as ApiError).message).toBe('Choose a new password first')
  })

  it('raises a generic message for an error with an empty JSON-labelled body', async () => {
    fetchMock.mockResolvedValue(new Response('', { status: 502, headers: JSON_TYPE }))
    const error = await api('/x').catch((e: unknown) => e)
    expect((error as ApiError).status).toBe(502)
    expect((error as ApiError).message).toBe('API request failed with 502')
  })

  it('keeps the text of an error body labelled JSON that does not parse', async () => {
    fetchMock.mockResolvedValue(new Response('Bad gateway', { status: 502, headers: JSON_TYPE }))
    const error = await api('/x').catch((e: unknown) => e)
    expect((error as ApiError).message).toBe('Bad gateway')
  })
})
