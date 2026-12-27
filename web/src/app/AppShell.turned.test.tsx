import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { AppShell } from '@/app/AppShell'
import { appScreens } from '@/app/router'
import { PlansScreen } from '@/features/plans/PlansScreen'
import { notConnected, seedAccount } from '@/test/accountFixtures'
import { resetStores } from '@/test/fixtures'
import { setViewport } from '@/test/media'
import { seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'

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

const DESKTOP = { width: 1440, height: 900 }
const TABLET = { width: 1024, height: 768 }
const NARROW = { width: 700, height: 900 }

describe('a half-written journal entry under a changing layout', () => {
  beforeAll(() => import('@/features/plans/PlanDetails'))

  function show(path: string, size: Parameters<typeof setViewport>[0]) {
    useUi.setState({ instrument: 'BTCUSDT@binance-spot' })
    act(() => setViewport(size))
    render(
      <Providers
        path={path}
        screens={[
          { path: 'chart', element: <p>chart</p> },
          { path: 'plans', element: <PlansScreen /> },
        ]}
        seed={seedPlanQueries}
      >
        <AppShell />
      </Providers>,
    )
  }

  const turn = (size: Parameters<typeof setViewport>[0]) => act(async () => setViewport(size))
  const form = () => screen.queryByRole('form', { name: 'Log the exit' })

  async function type(root = screen.getByRole('main')) {
    const scope = within(root)
    await userEvent.click(await scope.findByRole('button', { name: 'Log the exit' }))
    await userEvent.type(scope.getByLabelText('Price you sold at, on the perpetual'), '101350,5')
    await userEvent.type(scope.getByLabelText('Notes'), 'half written')
  }

  async function expectKept() {
    expect(await screen.findByLabelText('Price you sold at, on the perpetual')).toHaveValue(
      '101350,5',
    )
    expect(screen.getByLabelText('Notes')).toHaveValue('half written')
  }

  const select = () => act(async () => useUi.getState().select({ kind: 'plan', id: '103' }))

  it('is still in the Plans list, under its filter, after a turn', async () => {
    show('/plans?status=taken', PORTRAIT)
    await type()
    await turn(LANDSCAPE)
    expect(form()).not.toBeInTheDocument()
    await turn(PORTRAIT)
    expect(screen.getByRole('radio', { name: 'Taken' })).toHaveAttribute('aria-checked', 'true')
    await expectKept()
  })

  it('is in the sheet again after a turn, which leaves the sheet closed', async () => {
    show('/chart', PORTRAIT)
    await select()
    await type(await screen.findByRole('dialog'))
    await turn(LANDSCAPE)
    await turn(PORTRAIT)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await select()
    await expectKept()
  })

  it('follows the plan from the inspector to the side panel and the sheet', async () => {
    show('/chart', DESKTOP)
    await select()
    await type(await screen.findByRole('complementary', { name: 'Details' }))
    await turn(TABLET)
    await act(async () => useUi.getState().setSidePanel('details'))
    await expectKept()
    await turn(NARROW)
    await select()
    await expectKept()
  })
})
