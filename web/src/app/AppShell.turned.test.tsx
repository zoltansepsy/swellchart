import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { AppShell } from '@/app/AppShell'
import { appScreens } from '@/app/router'
import { notConnected, seedAccount } from '@/test/accountFixtures'
import { resetStores } from '@/test/fixtures'
import { setViewport } from '@/test/media'
import { Providers } from '@/test/Providers'

vi.mock('@/features/live/useRealtimeEvents', () => ({ useRealtimeEvents: () => {} }))

beforeAll(() => import('@/features/settings/SettingsScreen'))
beforeEach(resetStores)

const PORTRAIT = { width: 390, height: 844, coarse: true }
const LANDSCAPE = { width: 844, height: 390, coarse: true }

describe('a phone turned on the settings', () => {
  it('keeps the Bybit key form and the bars', async () => {
    act(() => setViewport(PORTRAIT))
    render(
      <Providers
        path="/settings/bybit"
        screens={appScreens}
        seed={(c) => seedAccount(c, { account: notConnected })}
      >
        <AppShell />
      </Providers>,
    )
    // Obviously made up: never a real key or secret in a test.
    const key = await screen.findByLabelText<HTMLInputElement>('API key', {}, { timeout: 10_000 })
    const secret = screen.getByLabelText<HTMLInputElement>('API secret')
    await userEvent.type(key, 'TESTKEYTESTKEY1234')
    await userEvent.type(secret, 'TESTSECRETTESTSECRET123456')
    for (const size of [LANDSCAPE, PORTRAIT]) {
      await act(async () => setViewport(size))
      expect(screen.getByLabelText('API key')).toBe(key)
      expect(screen.getByLabelText('API secret')).toBe(secret)
      expect(key).toHaveValue('TESTKEYTESTKEY1234')
      expect(secret).toHaveValue('TESTSECRETTESTSECRET123456')
      expect(screen.getByRole('navigation', { name: 'Tabs' })).toBeInTheDocument()
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    }
  })
})
