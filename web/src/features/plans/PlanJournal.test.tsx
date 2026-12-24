import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { PlanCard } from '@/features/plans/PlanCard'
import type { Plan } from '@/lib/plans'
import { type FakeResponse, fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import {
  fixtureClosedPlan,
  fixturePlan,
  fixtureShortPlan,
  fixtureTakenPlan,
} from '@/test/planFixtures'
import { Providers } from '@/test/Providers'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

function show(...plans: Plan[]) {
  return render(
    <Providers>
      {plans.map((plan, i) => (
        <PlanCard key={i} plan={plan} variant="panel" />
      ))}
    </Providers>,
  )
}

/** As a turned phone does it: the card goes, and later a new one shows. */
function remount(view: ReturnType<typeof show>, plan: Plan = fixturePlan()) {
  view.unmount()
  return show(plan)
}

const click = (name: string | RegExp) => userEvent.click(screen.getByRole('button', { name }))
const notes = () => screen.getByRole('textbox', { name: 'Notes' })
const price = () => screen.getByRole('textbox', { name: /price \(perpetual\)/ })
const save = () => screen.getByRole('button', { name: 'Save' })

/** A journal request that answers when the test says so. */
function slowApi(path = '/plans/101/journal') {
  let answer: (response: FakeResponse) => void = () => {}
  const calls = fakeApi({
    [`POST ${path}`]: () => new Promise<FakeResponse>((done) => (answer = done)),
    'GET /plans/101': [200, fixturePlan()],
  })
  return {
    calls,
    posts: () => calls.filter((c) => c.method === 'POST'),
    answer: (response: FakeResponse) => act(async () => answer(response)),
  }
}

describe('a half-written journal entry', () => {
  it('comes back open with its values, without taking the focus', async () => {
    const view = show(fixturePlan())
    await click('Mark as taken')
    expect(price()).toHaveFocus()
    await userEvent.type(price(), '96950')
    await userEvent.type(notes(), 'half written')

    remount(view)

    expect(price()).toHaveValue('96950')
    expect(notes()).toHaveValue('half written')
    expect(document.body).toHaveFocus()
    expect(screen.getByRole('button', { name: 'Mark as taken' })).toHaveAttribute(
      'aria-expanded',
      'true',
    )
  })

  it('does not show on another plan', async () => {
    const view = show(fixturePlan())
    await click('Add a note')
    await userEvent.type(notes(), 'mine')
    remount(view, fixtureShortPlan())
    expect(screen.queryByRole('form')).not.toBeInTheDocument()
  })

  it.each([
    ['Cancel', () => click('Cancel')],
    ['Escape', () => userEvent.keyboard('{Escape}')],
    ["the action's own button", () => click('Add a note')],
    [
      'the dismiss question',
      async () => {
        await click('Dismiss')
        await click('Keep')
      },
    ],
  ])('is gone after %s', async (_, end) => {
    const view = show(fixturePlan())
    await click('Add a note')
    await userEvent.type(notes(), 'no longer wanted')
    await end()
    remount(view)
    expect(screen.queryByRole('form')).not.toBeInTheDocument()
  })

  it('is replaced by an empty one for another action', async () => {
    const view = show(fixturePlan())
    await click('Add a note')
    await userEvent.type(notes(), 'a note')
    await click('Mark as taken')
    expect(notes()).toHaveValue('')
    remount(view)
    expect(screen.getByRole('form', { name: 'Mark as taken' })).toBeInTheDocument()
    expect(notes()).toHaveValue('')
  })

  it('is gone once saved', async () => {
    fakeApi({ 'POST /plans/101/journal': [200, fixturePlan()] })
    const view = show(fixturePlan())
    await click('Add a note')
    await userEvent.type(notes(), 'saved')
    await click('Save')
    expect(await screen.findByText('Saved to the journal.')).toBeInTheDocument()
    remount(view)
    expect(screen.queryByRole('form')).not.toBeInTheDocument()
  })

  it('comes back locked while its request runs, and closes on success', async () => {
    const api = slowApi()
    const view = show(fixturePlan())
    await click('Add a note')
    await userEvent.type(notes(), 'on its way')
    await click('Save')

    remount(view)

    expect(save()).toHaveAttribute('aria-disabled', 'true')
    expect(notes()).toHaveAttribute('readonly')
    await click('Save')
    await click('Cancel')
    await click('Add a note')
    expect(notes()).toHaveValue('on its way')
    expect(api.posts()).toHaveLength(1)

    await api.answer([200, fixturePlan()])
    expect(screen.queryByRole('form')).not.toBeInTheDocument()
  })

  it('takes the failure of a request whose card is gone, and keeps its key', async () => {
    const api = slowApi()
    const view = show(fixturePlan())
    await click('Add a note')
    await userEvent.type(notes(), 'lost answer')
    await click('Save')
    remount(view)

    await api.answer([500])

    expect(screen.getByRole('alert')).toHaveTextContent('may have been saved')
    expect(notes()).toHaveValue('lost answer')
    await click('Save')
    await vi.waitFor(() => expect(api.posts()).toHaveLength(2))
    expect(api.posts()[1]!.path).toBe(api.posts()[0]!.path)

    await api.answer([500])
    await userEvent.type(notes(), ', edited')
    await click('Save')
    await vi.waitFor(() => expect(api.posts()).toHaveLength(3))
    expect(api.posts()[2]!.path).not.toBe(api.posts()[0]!.path)
  })

  it('stays when the plan was closed meanwhile', async () => {
    fakeApi({
      'POST /plans/103/journal': [409, { detail: 'This plan is already closed' }],
      'GET /plans/103': [200, fixtureClosedPlan({ id: 103 })],
    })
    const view = show(fixtureTakenPlan())
    await click('Log the exit')
    await userEvent.type(price(), '101350')
    remount(view, fixtureClosedPlan({ id: 103 }))

    expect(screen.getByRole('form', { name: 'Log the exit' })).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(
      'This plan was closed while you were writing.',
    )
    await click('Save')
    expect(await screen.findByRole('alert')).toHaveTextContent('This plan is already closed')
    expect(price()).toHaveValue('101350')
  })

  it('asks about a far price again, from the plan as it is now', async () => {
    const view = show(fixturePlan())
    await click('Mark as taken')
    await userEvent.type(price(), '9695{Enter}')
    expect(screen.getByRole('alert')).toHaveTextContent('from the plan’s entry')

    const again = remount(view)
    expect(screen.getByRole('alert')).toHaveTextContent('from the plan’s entry')

    const plan = fixturePlan()
    remount(again, { ...plan, entry: { ...plan.entry, price: { perp: 9700, spot: 9690 } } })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(price()).toHaveValue('9695')
  })
})

describe('two cards of one plan', () => {
  const cards = () => screen.getAllByRole('article').map((c) => within(c))

  it('show one entry and send it once', async () => {
    const api = slowApi()
    show(fixturePlan(), fixturePlan())
    const [first, second] = cards()
    await userEvent.click(first!.getByRole('button', { name: 'Add a note' }))
    expect(first!.getByRole('textbox', { name: 'Notes' })).toHaveFocus()
    await userEvent.type(first!.getByRole('textbox', { name: 'Notes' }), 'once')
    expect(second!.getByRole('textbox', { name: 'Notes' })).toHaveValue('once')

    await userEvent.click(first!.getByRole('button', { name: 'Save' }))
    await userEvent.click(second!.getByRole('button', { name: 'Save' }))
    expect(api.posts()).toHaveLength(1)

    await api.answer([200, fixturePlan()])
    expect(screen.queryByRole('form')).not.toBeInTheDocument()
  })

  it('give the focus to the one whose button was pressed last', async () => {
    show(fixturePlan(), fixturePlan())
    const [first, second] = cards()
    await userEvent.click(second!.getByRole('button', { name: 'Add a note' }))
    await userEvent.click(first!.getByRole('button', { name: 'Cancel' }))
    await userEvent.click(first!.getByRole('button', { name: 'Add a note' }))
    expect(first!.getByRole('textbox', { name: 'Notes' })).toHaveFocus()
  })
})
