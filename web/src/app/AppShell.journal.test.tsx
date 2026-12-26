import type { QueryClient } from '@tanstack/react-query'
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { AppShell } from '@/app/AppShell'
import { planKeys } from '@/features/plans/api'
import { planListQuery } from '@/features/plans/filters'
import { PlanDetails } from '@/features/plans/PlanDetails'
import { PlansScreen } from '@/features/plans/PlansScreen'
import type { PlanList } from '@/lib/plans'
import { fakeApi, type FakeResponse } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { setViewport } from '@/test/media'
import {
  fixtureClosedPlan,
  fixturePlan,
  fixtureTakenPlan,
  seedPlanQueries,
} from '@/test/planFixtures'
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
    const name = role === 'complementary' ? { name: 'Details' } : {}
    const details = within(await screen.findByRole(role, name))
    await userEvent.click(await details.findByRole('button', { name: 'Log the exit' }))
    await userEvent.type(details.getByLabelText('Price you sold at, on the perpetual'), '101350')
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
    expect(screen.getByRole(role, role === 'dialog' ? {} : { name: 'Details' })).toContainElement(
      document.activeElement as HTMLElement,
    )
  })
})

const PHONE = { width: 390, height: 844, coarse: true }
const LANDSCAPE = { width: 844, height: 390, coarse: true }
const DESKTOP = { width: 1440, height: 900 }

/** A journal request that answers when the test says so. */
function slowApi(id: number) {
  let answer: (response: FakeResponse) => void = () => {}
  fakeApi({
    [`POST /plans/${id}/journal`]: () => new Promise<FakeResponse>((done) => (answer = done)),
  })
  return (response: FakeResponse) => act(async () => answer(response))
}

let cache: QueryClient

function showPlans(path: string, size: Parameters<typeof setViewport>[0]) {
  act(() => setViewport(size))
  render(
    <Providers
      path={path}
      screens={[
        { path: 'plans', element: <PlansScreen /> },
        { path: 'chart', element: <p>chart</p> },
      ]}
      seed={(c) => {
        cache = c
        seedPlanQueries(c)
      }}
    >
      <AppShell />
    </Providers>,
  )
}

const listCard = (id: number) => {
  const main = within(screen.getByRole('main', { hidden: true }))
  const cards = main.getAllByRole('article', { hidden: true })
  return within(cards.find((c) => c.textContent.includes(`Plan ${id}`))!)
}

describe.each([
  ['sheet', PHONE, 'dialog'],
  ['inspector', DESKTOP, 'complementary'],
] as const)('a card that sent, with the member in the %s form', (_, size, role) => {
  it('leaves the focus there when the answer comes', async () => {
    const answer = slowApi(103)
    showPlans('/plans?status=taken', size)
    const list = listCard(103)
    await userEvent.click(list.getByRole('button', { name: 'Add a note' }))
    await userEvent.type(list.getByLabelText('Notes'), 'from the list')
    await userEvent.click(list.getByRole('button', { name: 'Save' }))
    await act(async () => useUi.getState().select({ kind: 'plan', id: '103' }))
    const name = role === 'complementary' ? { name: 'Details' } : {}
    const details = within(await screen.findByRole(role, name))
    await userEvent.click(await details.findByLabelText('Notes'))

    await answer([200, fixtureTakenPlan()])

    expect(screen.queryByRole('form', { hidden: true })).not.toBeInTheDocument()
    expect(screen.getByRole(role, name)).toContainElement(document.activeElement as HTMLElement)
  })
})

describe.each([
  ['Log the exit', 103, 'all', fixtureClosedPlan({ id: 103 })],
  ['Log the exit', 103, 'taken', fixtureClosedPlan({ id: 103 })],
  ['Mark as taken', 101, 'all', fixturePlan({ status: 'taken' })],
  ['Mark as taken', 101, 'open', fixturePlan({ status: 'taken' })],
] as const)('"%s" answered after a turn, plan %i under "%s"', (action, id, filter, saved) => {
  it('keeps the focus on the page', async () => {
    const answer = slowApi(id)
    showPlans(filter === 'open' ? '/plans' : `/plans?status=${filter}`, PHONE)
    await userEvent.click(listCard(id).getByRole('button', { name: action }))
    await userEvent.type(listCard(id).getByLabelText(/on the perpetual/), '97000')
    await userEvent.click(listCard(id).getByRole('button', { name: 'Save' }))
    await act(async () => setViewport(LANDSCAPE))
    await act(async () => setViewport(PHONE))
    await userEvent.click(listCard(id).getByLabelText('Notes'))

    await answer([200, saved])

    expect(listCard(id).queryByRole('form')).not.toBeInTheDocument()
    expect(listCard(id).getByRole('button', { name: 'Add a note' })).toHaveFocus()
    if (filter === 'all') return
    // The reload drops the plan from the filter.
    const key = planKeys.list(planListQuery(filter))
    act(() => {
      const page = cache.getQueryData<PlanList>(key)!
      cache.setQueryData(key, { ...page, plans: page.plans.filter((p) => p.id !== id) })
    })
    await vi.waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveFocus())
  })
})

describe.each([
  ['Log the exit', 103, fixtureClosedPlan({ id: 103 }), 'Exit logged: the plan is closed.'],
  ['Mark as taken', 101, fixturePlan({ status: 'taken' }), 'Marked taken.'],
] as const)('"%s" in the only card of plan %i', (action, id, saved, message) => {
  it('puts the focus on the "Saved" line, as the button is gone', async () => {
    fakeApi({ [`POST /plans/${id}/journal`]: [200, saved] })
    render(
      <Providers seed={seedPlanQueries}>
        <PlanDetails id={String(id)} />
      </Providers>,
    )
    await userEvent.click(screen.getByRole('button', { name: action }))
    await userEvent.type(screen.getByLabelText(/on the perpetual/), '97000{Enter}')

    expect(await screen.findByText(message)).toHaveFocus()
    expect(screen.queryByRole('button', { name: action })).not.toBeInTheDocument()
  })
})
