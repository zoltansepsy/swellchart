import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { connected, firstCheck, notConnected } from '@/test/accountFixtures'
import { fakeApi, type FakeResponse } from '@/test/fakeApi'
import { BybitKeyForm } from './BybitKeyForm'

// Obviously made up: never a real key or secret in a test.
const KEY = 'TESTKEYTESTKEY1234'
const SECRET = 'TESTSECRETTESTSECRET123456'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  localStorage.clear()
  sessionStorage.clear()
})

function renderForm() {
  const client = new QueryClient()
  const onSaved = vi.fn()
  render(
    <QueryClientProvider client={client}>
      <BybitKeyForm onSaved={onSaved} />
    </QueryClientProvider>,
  )
  const key = screen.getByLabelText<HTMLInputElement>('API key')
  const secret = screen.getByLabelText<HTMLInputElement>('API secret')
  return { client, onSaved, key, secret }
}

async function paste(user: ReturnType<typeof userEvent.setup>, input: HTMLElement, value: string) {
  await user.click(input)
  await user.paste(value)
}

/** Neither value is anywhere the page or the browser keeps things. */
function expectNowhere(client: QueryClient, ...values: string[]) {
  const kept = [
    document.body.innerHTML,
    ...[...document.querySelectorAll('input')].map((i) => i.value),
    JSON.stringify(
      client
        .getQueryCache()
        .getAll()
        .map((q) => [q.queryKey, q.state.data, String(q.state.error)]),
    ),
    JSON.stringify({ ...localStorage }),
    JSON.stringify({ ...sessionStorage }),
    location.href,
  ]
  for (const value of values) for (const text of kept) expect(text).not.toContain(value)
  expect(client.getMutationCache().getAll()).toHaveLength(0)
}

describe('BybitKeyForm', () => {
  it('empties the secret before the request and keeps neither value', async () => {
    let answer: (r: FakeResponse) => void = () => {}
    const calls = fakeApi({
      'PUT /account/key': () => new Promise<FakeResponse>((resolve) => (answer = resolve)),
    })
    const user = userEvent.setup()
    const { client, onSaved, key, secret } = renderForm()
    await paste(user, key, `  ${KEY} `)
    await paste(user, secret, ` ${SECRET}  `)
    await user.click(screen.getByRole('button', { name: 'Connect' }))

    expect(await screen.findByRole('button', { name: 'Connecting…' })).toBeDisabled()
    expect(secret.value).toBe('')
    expectNowhere(client, SECRET)

    await waitFor(() => expect(calls).toHaveLength(1))
    answer([202, firstCheck()])
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(key.value).toBe('')
    expect(calls).toEqual([
      {
        method: 'PUT',
        path: '/account/key',
        body: { api_key: KEY, api_secret: SECRET, label: null },
      },
    ])
    expectNowhere(client, KEY, SECRET)
  })

  it.each<[string, FakeResponse | 'offline', RegExp]>([
    ['422', [422, { detail: 'Only system-generated keys work.' }], /system-generated keys work\./],
    ['503', [503, { detail: 'Bybit connection is not set up on the server yet' }], /yet\. The/],
    ['a network error', 'offline', /Paste it again/],
  ])('after %s the secret is gone and the key stays', async (_, response, said) => {
    const logged = vi.spyOn(console, 'error')
    fakeApi({
      'GET /account': [200, notConnected],
      'PUT /account/key':
        response === 'offline' ? () => Promise.reject(new TypeError('Failed to fetch')) : response,
    })
    const user = userEvent.setup()
    const { client, onSaved, key, secret } = renderForm()
    await paste(user, key, KEY)
    await paste(user, secret, SECRET)
    await user.click(screen.getByRole('button', { name: 'Connect' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(said)
    expect(alert).toHaveTextContent('Paste it again to retry.')
    expect(secret.value).toBe('')
    expect(secret).toHaveFocus()
    expect(key.value).toBe(KEY)
    expect(onSaved).not.toHaveBeenCalled()
    for (const call of logged.mock.calls) {
      expect(String(call)).not.toContain(SECRET)
      expect(String(call)).not.toContain(KEY)
    }
    expectNowhere(client, SECRET)
  })

  it.each([
    ['API key', 'short', SECRET, 0],
    ['API secret', KEY, 'has a space in the middle of it', 1],
  ])('sends nothing when the %s is mistyped', async (name, k, s, index) => {
    const calls = fakeApi({})
    const user = userEvent.setup()
    const { key, secret } = renderForm()
    await paste(user, key, k)
    await paste(user, secret, s)
    await user.click(screen.getByRole('button', { name: 'Connect' }))

    const field = [key, secret][index]!
    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(field).toHaveAccessibleDescription(new RegExp(`Paste the ${name}`))
    expect(field).toHaveFocus()
    expect(screen.getByRole('alert')).toHaveTextContent(`Paste the ${name}`)
    expect([key.value, secret.value]).toEqual([k, s])
    expect(calls).toHaveLength(0)
  })

  it('has no field a password manager or a URL could take', () => {
    const { key, secret } = renderForm()
    for (const input of [key, secret]) {
      expect(input).not.toHaveAttribute('name')
      expect(input).toHaveAttribute('type', 'text')
      expect(input).toHaveAttribute('autocomplete', 'off')
      expect(input).toHaveAttribute('spellcheck', 'false')
    }
    expect(secret).toHaveClass('secret-text')
    expect(document.querySelector('form')).toHaveAttribute('method', 'post')
  })

  it('sends once when submitted twice', async () => {
    const calls = fakeApi({ 'PUT /account/key': [202, connected()] })
    const user = userEvent.setup()
    const { key, secret } = renderForm()
    await paste(user, key, KEY)
    await paste(user, secret, SECRET)
    const form = document.querySelector('form')!
    fireEvent.submit(form)
    fireEvent.submit(form)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Connect' })).toBeEnabled())
    expect(calls).toHaveLength(1)
  })
})
