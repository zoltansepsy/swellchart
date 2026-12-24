import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fetchEarly } from '@/app/earlyData'
import { MemberGate } from '@/features/auth/RequireAuth'
import { useInstruments } from '@/features/instruments/instruments'
import { clearCacheOnUserChange, queryClient } from '@/lib/query'
import { queryKeys } from '@/lib/queryKeys'
import { supabase } from '@/lib/supabase'
import { instruments, member } from '@/test/fixtures'

const base64url = (value: unknown) =>
  btoa(JSON.stringify(value)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')

/** A session where supabase-js keeps it, as it would be after a sign-in. */
function store({ aal = 'aal2', expiresIn = 3600 } = {}) {
  const expiresAt = Math.floor(Date.now() / 1000) + expiresIn
  const token = [{ alg: 'HS256' }, { sub: member.user_id, aal, exp: expiresAt }, 'signature']
  localStorage.setItem(
    supabase.auth['storageKey'],
    JSON.stringify({
      access_token: token.map(base64url).join('.'),
      refresh_token: 'refresh',
      token_type: 'bearer',
      expires_in: expiresIn,
      expires_at: expiresAt,
      user: { id: member.user_id },
    }),
  )
}

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

describe('fetchEarly', () => {
  const fetchMock = vi.fn<typeof fetch>()
  const answers: Record<string, () => Response> = {}
  const asked = () => fetchMock.mock.calls.map(([url]) => new URL(String(url)).pathname).sort()
  // The app's own defaults, so that a failure is retried as it is there.
  const appClient = () =>
    new QueryClient({
      defaultOptions: { queries: { ...queryClient.getDefaultOptions().queries, retryDelay: 0 } },
    })

  beforeEach(() => {
    answers['/me'] = () => json(200, member)
    answers['/instruments'] = () => json(200, instruments)
    fetchMock.mockReset()
    fetchMock.mockImplementation(async (url) => {
      const answer = answers[new URL(String(url)).pathname]
      return answer ? answer() : new Response(null, { status: 204 })
    })
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => vi.unstubAllGlobals())

  function Watchlist() {
    const list = useInstruments()
    if (list.isError) return <p role="alert">{list.error.message}</p>
    return <h1>{list.data ? `${list.data.length} instruments` : 'loading'}</h1>
  }

  function renderApp(client: QueryClient) {
    const router = createMemoryRouter(
      [{ element: <MemberGate />, children: [{ path: '/', element: <Watchlist /> }] }],
      { initialEntries: ['/'] },
    )
    render(
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    )
  }

  async function quiet(client: QueryClient) {
    // api() reads the session before it fetches: give that its turns.
    await new Promise((resolve) => setTimeout(resolve, 20))
    await waitFor(() => expect(client.isFetching()).toBe(0))
  }

  it.each([
    ['nobody is signed in', () => {}, '/chart'],
    ['the second factor is missing', () => store({ aal: 'aal1' }), '/chart'],
    ['the session has expired', () => store({ expiresIn: -60 }), '/chart'],
    ['the session is about to be refreshed', () => store({ expiresIn: 60 }), '/chart'],
    ['the visitor is on the sign-in page', () => store(), '/sign-in'],
    [
      'what is stored is not a session',
      () => localStorage.setItem(supabase.auth['storageKey'], '{"access_token":"x"'),
      '/chart',
    ],
  ])('asks for nothing when %s', async (_, arrange, path) => {
    arrange()
    const client = appClient()
    fetchEarly(client, path)
    await quiet(client)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('asks once for each, and the screens use the answers', async () => {
    store()
    const client = appClient()
    fetchEarly(client, '/chart')
    renderApp(client)
    expect(
      await screen.findByRole('heading', { name: `${instruments.length} instruments` }),
    ).toBeInTheDocument()
    await quiet(client)
    expect(asked()).toEqual(['/instruments', '/me'])
  })

  it('asks once for each when the screens mount after the answers', async () => {
    store()
    const client = appClient()
    fetchEarly(client, '/')
    await quiet(client)
    renderApp(client)
    expect(screen.getByRole('heading', { name: /instruments/ })).toBeInTheDocument()
    await quiet(client)
    expect(asked()).toEqual(['/instruments', '/me'])
  })

  it('sends the session with the request', async () => {
    store()
    const client = appClient()
    fetchEarly(client, '/chart')
    await quiet(client)
    const headers = fetchMock.mock.calls[0]![1]!.headers as Headers
    expect(headers.get('Authorization')).toMatch(/^Bearer ey/)
  })

  it('leaves a 401 to the gate, which offers to sign in again', async () => {
    answers['/me'] = () => json(401, { detail: 'Sign in required' })
    store()
    const client = appClient()
    fetchEarly(client, '/chart')
    await quiet(client)
    renderApp(client)
    expect(await screen.findByRole('heading', { name: 'Signed out' })).toBeInTheDocument()
  })

  it('retries a server error as the screen would', async () => {
    let failures = 1
    answers['/instruments'] = () => (failures-- > 0 ? json(503, {}) : json(200, instruments))
    store()
    const client = appClient()
    fetchEarly(client, '/chart')
    renderApp(client)
    expect(
      await screen.findByRole('heading', { name: `${instruments.length} instruments` }),
    ).toBeInTheDocument()
  })

  it('leaves the screen its error state when the request keeps failing', async () => {
    answers['/instruments'] = () => json(500, { detail: 'broken' })
    store()
    const client = appClient()
    fetchEarly(client, '/chart')
    await quiet(client)
    renderApp(client)
    expect(await screen.findByRole('alert')).toHaveTextContent('broken')
  })

  it('keeps nothing of the member after sign-out', async () => {
    store()
    const client = appClient()
    fetchEarly(client, '/chart')
    const stop = clearCacheOnUserChange(client)
    await quiet(client)
    expect(client.getQueryData(queryKeys.me)).toEqual(member)
    await supabase.auth.signOut()
    await waitFor(() => expect(client.getQueryCache().getAll()).toEqual([]))
    stop()
  })
})
