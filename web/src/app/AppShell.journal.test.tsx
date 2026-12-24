import type { QueryClient } from '@tanstack/react-query'
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { AppShell } from '@/app/AppShell'
import { planKeys } from '@/features/plans/api'
import { planListQuery } from '@/features/plans/filters'
import { PlansScreen } from '@/features/plans/PlansScreen'
import type { PlanList } from '@/lib/plans'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { setViewport } from '@/test/media'
import { fixtureClosedPlan, seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'

vi.mock('@/features/live/useRealtimeEvents', () => ({ useRealtimeEvents: () => {} }))
vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeAll(() => import('@/features/plans/PlanDetails'))
beforeEach(() => {
  resetStores()
  useUi.setState({ instrument: 'BTCUSDT@binance-spot' })
})
afterEach(() => vi.unstubAllGlobals())

const closed = fixtureClosedPlan({ id: 103 })

// The list and the details of one plan side by side: both show its form.
describe.each([
  ['sheet', { width: 390, height: 844, coarse: true }, 'dialog'],
  ['inspector', { width: 1440, height: 900 }, 'complementary'],
] as const)('a journal form ended in the %s beside the Plans list', (_, size, role) => {
  let client: QueryClient

  async function typeInDetails() {
    act(() => setViewport(size))
    render(
      <Providers
        path="/plans?status=taken"
        screens={[{ path: 'plans', element: <PlansScreen /> }]}
        seed={(c) => {
          client = c
          seedPlanQueries(c)
        }}
      >
        <AppShell />
      </Providers>,
    )
    await act(async () => useUi.getState().select({ kind: 'plan', id: '103' }))
    const name = role === 'complementary' ? { name: 'Inspector' } : {}
    const details = within(await screen.findByRole(role, name))
    await userEvent.click(await details.findByRole('button', { name: 'Log the exit' }))
    await userEvent.type(details.getByLabelText('Exit price (perpetual)'), '101350')
    return details
  }

  /** The plan closes and leaves the filter; the list keeps the card for its form. */
  function leaveTheList() {
    const key = planKeys.list(planListQuery('taken'))
    act(() => {
      client.setQueryData(planKeys.one('103'), closed)
      client.setQueryData(key, { ...client.getQueryData<PlanList>(key)!, plans: [] })
    })
    expect(listed()).toHaveLength(1)
  }

  // The sheet hides the page behind it, so these look past `aria-hidden`.
  const heading = () => screen.getByRole('heading', { level: 1, hidden: true })
  const listed = () =>
    within(screen.getByRole('main', { hidden: true })).queryAllByRole('article', { hidden: true })

  it('leaves the focus there after a save', async () => {
    fakeApi({ 'POST /plans/103/journal': [200, closed] })
    const details = await typeInDetails()
    // As after a lost answer: the entry was stored, and the reload dropped the plan from "Taken".
    leaveTheList()
    await userEvent.click(details.getByRole('button', { name: 'Save' }))

    await vi.waitFor(() => expect(listed()).toHaveLength(0))
    expect(heading()).not.toHaveFocus()
    expect(details.getByText('Exit logged: the plan is closed.')).toHaveFocus()
  })

  it('leaves the focus there after a cancel', async () => {
    fakeApi({ 'GET /plans/103': [200, closed] })
    const details = await typeInDetails()
    leaveTheList()
    await userEvent.click(details.getByRole('button', { name: 'Cancel' }))

    await vi.waitFor(() => expect(listed()).toHaveLength(0))
    expect(heading()).not.toHaveFocus()
    expect(document.activeElement).toBeInstanceOf(HTMLElement)
    expect(screen.getByRole(role, role === 'dialog' ? {} : { name: 'Inspector' })).toContainElement(
      document.activeElement as HTMLElement,
    )
  })
})
