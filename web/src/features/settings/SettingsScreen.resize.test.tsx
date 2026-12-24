import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { notConnected, seedAccount } from '@/test/accountFixtures'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { setViewport } from '@/test/media'
import { SettingsHarness } from '@/test/SettingsHarness'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const TABLET = { width: 1024, height: 768 }
const PHONE = { width: 390, height: 844 }
const resize = (to: typeof TABLET) => act(() => setViewport(to))
const onPhone = () =>
  expect(screen.queryByRole('navigation', { name: 'Settings sections' })).toBeNull()
const onTablet = () => screen.getByRole('navigation', { name: 'Settings sections' })

describe('a window that crosses 768 px', () => {
  it.each([
    ['tablet', TABLET, PHONE],
    ['phone', PHONE, TABLET],
  ])('keeps unsaved text and errors, starting on a %s', async (_, from, to) => {
    setViewport(from)
    render(<SettingsHarness path="/settings/risk" />)
    const field = await screen.findByRole('textbox', { name: /^Max leverage/ })
    await userEvent.clear(field)
    await userEvent.type(field, '9999')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(field).toBeInvalid())
    const message = document.getElementById(
      field.getAttribute('aria-describedby')!.split(' ').at(-1)!,
    )!
    const error = message.textContent

    for (const size of [to, from]) {
      resize(size)
      if (size === PHONE) onPhone()
      else onTablet()
      expect(screen.getByRole('textbox', { name: /^Max leverage/ })).toBe(field)
      expect(field).toHaveValue('9999')
      expect(message).toBeInTheDocument()
      expect(message).toHaveTextContent(error)
    }
  })

  it('keeps the tab of the analysis settings', async () => {
    setViewport(TABLET)
    render(<SettingsHarness path="/settings/analysis" role="admin" />)
    // The section is loaded on first use.
    const tab = await screen.findByRole('tab', { name: /Waves/ }, { timeout: 10_000 })
    await userEvent.click(tab)
    for (const size of [PHONE, TABLET]) {
      resize(size)
      expect(screen.getByRole('tab', { name: /Waves/ })).toHaveAttribute('aria-selected', 'true')
    }
  })

  it('keeps what was typed in the Bybit key form, and it goes nowhere', async () => {
    // Obviously made up: never a real key or secret in a test.
    const key = 'TESTKEYTESTKEY1234'
    const secret = 'TESTSECRETTESTSECRET123456'
    const logs = (['log', 'info', 'warn', 'error', 'debug'] as const).map((level) =>
      vi.spyOn(console, level),
    )
    const calls = fakeApi({})
    setViewport(TABLET)
    render(
      <SettingsHarness
        path="/settings/bybit"
        seed={(c) => seedAccount(c, { account: notConnected })}
      />,
    )
    const keyField = await screen.findByLabelText<HTMLInputElement>('API key')
    const secretField = screen.getByLabelText<HTMLInputElement>('API secret')
    await userEvent.type(keyField, key)
    await userEvent.type(secretField, secret)
    for (const size of [PHONE, TABLET]) {
      resize(size)
      expect(screen.getByLabelText('API key')).toBe(keyField)
      expect(screen.getByLabelText('API secret')).toBe(secretField)
      expect(keyField).toHaveValue(key)
      expect(secretField).toHaveValue(secret)
    }
    const kept = [
      location.href,
      JSON.stringify({ ...localStorage }),
      JSON.stringify({ ...sessionStorage }),
      JSON.stringify(logs.map((l) => l.mock.calls)),
      JSON.stringify(calls),
    ]
    for (const value of [key, secret]) for (const text of kept) expect(text).not.toContain(value)
  })
})
