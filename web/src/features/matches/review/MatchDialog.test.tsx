import type { QueryClient } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useEffect, useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { BottomSheet } from '@/components/BottomSheet'
import { accountKeys } from '@/features/account/queries'
import { MatchDialogHost } from '@/features/matches/MatchDialogHost'
// The host loads it lazily: loaded here, the first test does not wait for that on a busy machine.
import '@/features/matches/review/MatchDialog'
import { matchKeys } from '@/features/matches/queries'
import { planKeys } from '@/features/plans/api'
import type { Match, MatchChanged, Matches } from '@/lib/matches'
import type { Journal } from '@/lib/plans'
import { queryKeys } from '@/lib/queryKeys'
import { fakeApi, type FakeResponse } from '@/test/fakeApi'
import { member, resetStores } from '@/test/fixtures'
import {
  closedMatch,
  confirmedMatch,
  exitFill,
  firstOrder,
  match,
  matchFill,
  matchList,
  secondOrder,
  seedMatches,
  twoOrders,
  updateMatch,
} from '@/test/matchFixtures'
import { fixturePlan, fixtureTakenPlan, seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { useMatchReview } from '@/stores/matchReview'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const plans = () => [fixturePlan(), fixturePlan({ id: 104 }), fixtureTakenPlan()]
const changed = (id: number, status: 'taken' | 'closed' = 'taken'): MatchChanged => ({
  plan: fixturePlan({ id, status }),
  left: null,
})

let client: QueryClient

interface Server {
  post?: FakeResponse | (() => Promise<FakeResponse>)
  list?: () => Match[] | Promise<Match[]>
}

/** The dialog open on `open`, the list holding `list`. */
async function show(
  open: Match,
  list: Match[] = [open],
  { post = [200, changed(open.plan_id ?? 101)], list: later }: Server = {},
  wrap = (node: React.ReactNode) => node,
) {
  const calls = fakeApi({
    'GET /matches': async () => [200, matchList(later ? await later() : list)],
    'POST /matches': typeof post === 'function' ? post : () => post,
    'GET /plans/101': [200, fixturePlan()],
    'GET /plans/103': [200, fixtureTakenPlan()],
    'GET /plans/104': [200, fixturePlan({ id: 104 })],
  })
  render(
    <Providers
      seed={(c) => {
        client = c
        seedPlanQueries(c, { plans: plans() })
        seedMatches(c, list)
      }}
    >
      {wrap(<MatchDialogHost />)}
    </Providers>,
  )
  act(() => useMatchReview.getState().open(open))
  const dialog = await screen.findByRole('dialog', { name: /trade|match/i })
  const posts = () => calls.filter((c) => c.method === 'POST').map((c) => c.body)
  return { dialog, calls, posts }
}

const user = () => userEvent.setup()
const button = (name: string | RegExp) => screen.getByRole('button', { name })
const entry = () => screen.getByLabelText<HTMLInputElement>('Entry price')
const box = (name: RegExp) => screen.getByRole<HTMLInputElement>('checkbox', { name })
const radio = (name: RegExp | string) => screen.getByRole('radio', { name })
const listed = () => client.getQueryData<Matches>(matchKeys.list)!.matches

describe('MatchDialog', () => {
  it('sends exactly the fills shown, with the price the field shows', async () => {
    const { dialog, posts } = await show(twoOrders())
    expect(dialog).toHaveTextContent('Long BTCUSDT · 0.12 BTC · opened')
    expect(dialog).toHaveTextContent('Confirming links exactly these 3 fills to the plan.')
    expect(dialog).toHaveTextContent('Plan #101 will be marked taken')
    expect(entry().value).toBe('101279.167')
    await user().click(button('Confirm'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()).toEqual([
      {
        plan_id: 101,
        fills: ['a', 'b', 'c'],
        exit_fills: [],
        fill_price: 101_279.167,
        exit_price: null,
        notes: null,
      },
    ])
  })

  it('leaves out an order: the average and the body follow', async () => {
    const { posts } = await show(twoOrders())
    await user().click(box(/0\.04 BTC/))
    expect(entry().value).toBe('101218.75')
    expect(screen.getByText(/An order you leave out is not linked/)).toBeInTheDocument()
    await user().click(button('Confirm'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()[0]).toMatchObject({ fills: ['a', 'b'], fill_price: 101_218.75 })
  })

  it('keeps a price the member typed when the orders change', async () => {
    const { posts } = await show(twoOrders())
    await user().clear(entry())
    await user().type(entry(), '101,000')
    await user().click(box(/0\.04 BTC/))
    await user().click(button('Confirm'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()[0]).toMatchObject({ fill_price: 101_000 })
  })

  it('refuses a price it cannot read, and sends nothing', async () => {
    const { posts } = await show(match())
    await user().clear(entry())
    await user().type(entry(), 'abc')
    await user().click(button('Confirm'))
    expect(screen.getByRole('alert')).toHaveTextContent('Could not read the price')
    expect(posts()).toEqual([])
  })

  it('says why an order stays ticked', async () => {
    await show(match({ fills: [...firstOrder(), secondOrder()] }))
    await user().click(box(/0\.04 BTC/))
    await user().click(box(/0\.08 BTC/))
    expect(screen.getByRole('alert')).toHaveTextContent('Choose at least one order.')
    expect(box(/0\.08 BTC/)).toBeChecked()
  })

  it('keeps a linked order for the match’s own plan', async () => {
    await show(updateMatch())
    await user().click(box(/0\.08 BTC/))
    expect(screen.getByRole('alert')).toHaveTextContent('Keep an order that is already')
    expect(box(/0\.08 BTC/)).toBeChecked()
    expect(screen.getByText('New')).toBeInTheDocument()
  })

  it('moves the linked orders together to another plan', async () => {
    const open = confirmedMatch({ other_plans: [104] })
    const { posts } = await show(open, [open], { post: [200, changed(104)] })
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    expect(screen.getByText(/they move together/)).toBeInTheDocument()
    expect(screen.getByRole('status', { name: '' })).toBeDefined()
    await user().click(box(/0\.08 BTC/))
    expect(screen.getByRole('alert')).toHaveTextContent('Choose at least one order.')
    await user().click(button('Save the change'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()[0]).toMatchObject({ plan_id: 104, fills: ['a', 'b', 'c'] })
  })

  it('names the fills the chosen plan already has, and shows them', async () => {
    const open = match({ fills: [secondOrder()], other_plans: [104] })
    const theirs = confirmedMatch({ plan_id: 104, fills: firstOrder(true), notes: 'Theirs' })
    const { dialog, posts } = await show(open, [open, theirs], { post: [200, changed(104)] })
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    expect(screen.getByRole('heading', { name: 'Already with plan #104' })).toBeInTheDocument()
    expect(dialog).toHaveTextContent('It already holds 2 other fills of this trade.')
    expect(screen.getByLabelText('Notes')).toHaveValue('Theirs')
    await user().click(button('Confirm'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()[0]).toMatchObject({ plan_id: 104, fills: ['a', 'b', 'c'], notes: 'Theirs' })
  })

  it('sends only the fills for none of my plans, and says what goes', async () => {
    const open = closedMatch()
    const { dialog, posts } = await show(open, [open], {
      post: [200, { plan: null, left: fixturePlan({ id: 103, status: 'proposed' }) }],
    })
    await user().click(radio('None of my plans'))
    expect(dialog).toHaveTextContent('Plan #103 loses this match: the journal entry')
    expect(screen.queryByLabelText('Entry price')).not.toBeInTheDocument()
    await user().click(button('Remove the match'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()).toEqual([{ plan_id: null, fills: ['a', 'b', 'c'] }])
    expect(screen.getByText(/belong to none of your plans\. Plan #103 is proposed again\./))
  })

  it.each<[string, FakeResponse, RegExp, string]>([
    [
      '409',
      [409, { detail: 'These fills are older than the plan' }],
      /older than/,
      'Show what is known now',
    ],
    ['gone fills', [404, { detail: 'Fill not found' }], /no longer stored/, 'Close'],
    ['gone plan', [404, { detail: 'Plan not found' }], /no longer exists/, 'Confirm'],
    ['no answer', [503, { detail: 'down' }], /may have been saved/, 'Confirm'],
    ['another', [400, { detail: 'No.' }], /No\./, 'Confirm'],
  ])('after %s', async (_, post, text, name) => {
    await show(match(), [match()], { post })
    await user().click(button('Confirm'))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(text)
    expect(screen.getAllByRole('button', { name }).length).toBeGreaterThan(0)
    if (name === 'Close') {
      expect(screen.queryByRole('button', { name: 'Confirm' })).not.toBeInTheDocument()
    }
  })

  it('reads the match again after a refusal', async () => {
    const open = match()
    let list: Match[] = [open]
    await show(open, list, {
      post: [409, { detail: 'No.' }],
      list: () => list,
    })
    list = [twoOrders()]
    await user().click(button('Confirm'))
    await user().click(await screen.findByRole('button', { name: 'Show what is known now' }))
    await waitFor(() => expect(entry().value).toBe('101279.167'))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('sends once on a double click, and Escape does nothing meanwhile', async () => {
    let answer: (r: FakeResponse) => void = () => {}
    const { posts } = await show(match(), [match()], {
      post: () => new Promise<FakeResponse>((resolve) => (answer = resolve)),
    })
    const confirm = button('Confirm')
    act(() => {
      fireEvent.click(confirm)
      fireEvent.click(confirm)
    })
    await waitFor(() => expect(posts()).toHaveLength(1))
    await user().keyboard('{Escape}')
    await user().click(button('Close'))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(entry()).toHaveAttribute('readonly')
    expect(button('Confirm')).toHaveAttribute('aria-disabled', 'true')
    act(() => answer([200, changed(101)]))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()).toHaveLength(1)
  })

  it('keeps what the member saw when a fill arrives, until they include it', async () => {
    const { dialog, posts } = await show(match())
    act(() => void client.setQueryData(matchKeys.list, matchList([twoOrders()])))
    await waitFor(() =>
      expect(dialog).toHaveTextContent('1 more fill has arrived: 0.04 BTC at 101,400.0.'),
    )
    expect(entry().value).toBe('101218.75')
    await user().type(screen.getByLabelText('Notes'), 'kept')
    await user().click(button('Include it'))
    expect(entry().value).toBe('101279.167')
    expect(screen.getByLabelText('Notes')).toHaveValue('kept')
    await user().click(button('Confirm'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()[0]).toMatchObject({ fills: ['a', 'b', 'c'], notes: 'kept' })
  })

  it('still shows the chosen plan when a newer copy no longer offers it', async () => {
    await show(match({ other_plans: [104] }))
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    act(() => void client.setQueryData(matchKeys.list, matchList([twoOrders()])))
    await user().click(await screen.findByRole('button', { name: 'Include it' }))
    expect(radio(/#104/)).toBeChecked()
  })

  it('says when the position was closed meanwhile, and shows the exit', async () => {
    await show(match())
    act(
      () =>
        void client.setQueryData(
          matchKeys.list,
          matchList([match({ exit_fills: [exitFill()], exit_price: 104_000 })]),
        ),
    )
    await user().click(await screen.findByRole('button', { name: 'Show the exit' }))
    expect(screen.getByLabelText<HTMLInputElement>('Exit price').value).toBe('104000')
  })

  it('says when the trade was changed elsewhere', async () => {
    await show(match())
    act(() => void client.setQueryData(matchKeys.list, matchList([])))
    expect(await screen.findByText(/changed elsewhere meanwhile/)).toBeInTheDocument()
  })

  it('confirms the old account note', async () => {
    const open = match()
    await show(open)
    act(() => void client.setQueryData(matchKeys.list, matchList([open], { stale: true })))
    expect(await screen.findByText(/Your Bybit account was last read/)).toBeInTheDocument()
  })

  it('offers to change what was saved: after a confirm', async () => {
    // The server holds what was sent.
    let list: Match[] = [twoOrders()]
    const { posts } = await show(twoOrders(), list, {
      post: async () => {
        list = [confirmedMatch({ plan_id: 101, notes: null, fill_price: 101_279.167 })]
        return [200, changed(101)]
      },
      list: () => list,
    })
    await user().click(button('Confirm'))
    expect(await screen.findByRole('heading', { name: 'Saved' })).toHaveFocus()
    expect(screen.getByRole('dialog')).toHaveTextContent(
      'Plan #101 is now taken. Entry 101,279.167 for 0.12 BTC.',
    )
    await user().click(button('Change this'))
    expect(screen.getByRole('heading', { name: 'Change this match' })).toHaveFocus()
    expect(radio(/#101/)).toBeChecked()
    expect(screen.queryByText(/changed elsewhere/)).not.toBeInTheDocument()
    await user().click(button('Save the change'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()[1]).toEqual(posts()[0])
  })

  it('offers to change what was saved: after a move', async () => {
    const open = confirmedMatch({ other_plans: [104] })
    let list: Match[] = [open]
    let plan = 103
    const { posts } = await show(open, list, {
      post: async () => {
        plan = plan === 103 ? 104 : 103
        list = [{ ...open, plan_id: plan, other_plans: [plan === 104 ? 103 : 104] }]
        list[0]!.fill_price = 101_279.167
        return [
          200,
          {
            plan: fixturePlan({ id: plan, status: 'taken' }),
            left: fixturePlan({ id: plan === 104 ? 103 : 104, status: 'proposed' }),
          },
        ]
      },
      list: () => list,
    })
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    await user().click(button('Save the change'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(screen.getByRole('dialog')).toHaveTextContent(
      'Plan #104 has the match now. Plan #103 is proposed again.',
    )
    await user().click(button('Change this'))
    expect(radio(/#104/)).toBeChecked()
    await user().click(radio(/#103/))
    await user().click(button('Save the change'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()[1]).toMatchObject({ plan_id: 103, fills: ['a', 'b', 'c'] })
  })

  it('offers to change what was saved: after "none", with the prices of the old plan', async () => {
    const open = closedMatch({ fill_price: 101_000 })
    // The server drops the match with the first save.
    let list: Match[] = [open]
    const { posts } = await show(open, list, {
      post: async () => {
        list = []
        return [200, { plan: null, left: fixturePlan({ id: 103 }) }]
      },
      list: () => list,
    })
    await user().click(radio('None of my plans'))
    await user().click(button('Remove the match'))
    await screen.findByRole('heading', { name: 'Saved' })
    await user().click(button('Change this'))
    expect(
      screen.getByRole('heading', { name: 'Choose a plan for this trade' }),
    ).toBeInTheDocument()
    expect(screen.queryByText(/changed elsewhere/)).not.toBeInTheDocument()
    expect(screen.queryByRole('radio', { checked: true })).not.toBeInTheDocument()
    await user().click(button('Confirm'))
    expect(screen.getByRole('alert')).toHaveTextContent('Choose a plan.')
    await user().click(radio(/#103/))
    expect(entry().value).toBe('101000')
    await user().click(button('Confirm'))
    await waitFor(() => expect(posts()).toHaveLength(2))
    expect(posts()[1]).toEqual({
      plan_id: 103,
      fills: ['a', 'b', 'c'],
      exit_fills: ['x'],
      fill_price: 101_000,
      exit_price: 104_000,
      notes: 'Filled in one go; stop is in.',
    })
  })

  it('shows five more plans on request', async () => {
    const open = match({ other_plans: [102, 103, 104, 105, 106, 107, 108, 109] })
    await show(open)
    expect(screen.getAllByRole('radio')).toHaveLength(5)
    await user().click(button('Show 5 more plans'))
    expect(screen.getAllByRole('radio')).toHaveLength(10)
    expect(radio(/#105/)).toHaveFocus()
  })

  it('goes on to the next trade', async () => {
    const open = match()
    const next = match({ plan_id: 104, fills: [secondOrder()], opened_at: secondOrder().ts })
    await show(open, [open, next])
    await user().click(button('Confirm'))
    await user().click(await screen.findByRole('button', { name: 'Next trade (1 left)' }))
    expect(screen.getByRole('heading', { name: 'Is this trade one of your plans?' })).toHaveFocus()
    expect(radio(/#104/)).toBeChecked()
  })

  it('writes nothing when the answer arrives after another user signed in', async () => {
    let answer: (r: FakeResponse) => void = () => {}
    await show(match(), [match()], {
      post: () => new Promise<FakeResponse>((resolve) => (answer = resolve)),
    })
    await user().click(button('Confirm'))
    act(() => {
      client.setQueryData(queryKeys.me, { ...member, user_id: 'someone-else' })
      client.setQueryData(accountKeys.fills, { executions: [], next: null })
      client.setQueryData(planKeys.one('101'), fixturePlan({ note: 'theirs' }))
    })
    await act(async () => answer([200, changed(101)]))
    await waitFor(() => expect(client.isMutating()).toBe(0))
    expect(client.getQueryData(planKeys.one('101'))).toMatchObject({ status: 'proposed' })
    expect(client.getQueryData(accountKeys.fills)).toBeDefined()
    expect(listed()).toHaveLength(1)
  })

  it('gives the focus back to what opened it', async () => {
    fakeApi({ 'GET /plans/101': [200, fixturePlan()] })
    render(
      <Providers
        seed={(c) => {
          seedPlanQueries(c, { plans: plans() })
          seedMatches(c, [match()])
        }}
      >
        <button onClick={() => useMatchReview.getState().open(match())}>opener</button>
        <MatchDialogHost />
      </Providers>,
    )
    await user().click(button('opener'))
    await screen.findByRole('dialog')
    await user().click(button('Later'))
    await waitFor(() => expect(button('opener')).toHaveFocus())
  })

  describe('over the bottom sheet, without a click first', () => {
    let confirmed = () => {}
    /** A plan in the sheet, whose "Review" goes away once the trade is confirmed. */
    function Sheet() {
      const [opener, setOpener] = useState(true)
      useEffect(() => void (confirmed = () => setOpener(false)), [])
      return (
        <BottomSheet open onOpenChange={() => {}} title="Plan">
          {opener ? <button>Review</button> : <p>plan</p>}
        </BottomSheet>
      )
    }

    it('takes the focus, and leaves it on the sheet when the opener is gone', async () => {
      const calls = fakeApi({
        'GET /matches': [200, matchList([match()])],
        'POST /matches': [200, changed(101)],
        'GET /plans/101': [200, fixturePlan()],
      })
      render(
        <Providers
          seed={(c) => {
            seedPlanQueries(c, { plans: plans() })
            seedMatches(c, [match()])
          }}
        >
          <Sheet />
          <MatchDialogHost />
        </Providers>,
      )
      button('Review').focus()
      act(() => useMatchReview.getState().open(match()))
      const title = await screen.findByRole('heading', { name: /one of your plans/ })
      await waitFor(() => expect(title).toHaveFocus())
      await user().tab()
      expect(screen.getByRole('dialog', { name: /trade/ })).toContainElement(
        document.activeElement as HTMLElement,
      )
      act(() => confirmed())
      await user().click(button('Confirm'))
      await screen.findByRole('heading', { name: 'Saved' })
      expect(calls.some((c) => c.method === 'POST')).toBe(true)
      await user().keyboard('{Escape}')
      await waitFor(() => expect(document.querySelector('[data-bottom-sheet]')).toHaveFocus())
    })
  })

  /** Lets a request that should not be made be made. */
  const settle = () => act(() => new Promise<void>((done) => setTimeout(done, 20)))
  const send = () => fireEvent.submit(document.querySelector('form')!)
  const arrive = (matches: Match[]) =>
    act(() => void client.setQueryData(matchKeys.list, matchList(matches)))
  const elsewhere = () => confirmedMatch({ plan_id: 104, fills: firstOrder(true), notes: 'Phone' })
  const journal = (over: Partial<Journal> = {}): Journal => ({
    id: 9,
    taken: true,
    fill_price: 101_000,
    exit_price: null,
    notes: null,
    created_at: '2026-12-21T14:00:00Z',
    from_fills: true,
    ...over,
  })

  describe('a trade stored elsewhere for another plan', () => {
    const blocked = async (posts: () => unknown[]) => {
      expect(await screen.findByText(/changed elsewhere meanwhile/)).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /Confirm|None of|Remove|Save/ })).toBeNull()
      send()
      await settle()
      expect(posts()).toHaveLength(0)
    }

    it('is not confirmed over', async () => {
      const { posts } = await show(match())
      arrive([elsewhere()])
      await blocked(posts)
    })

    it('is not taken away by "none of my plans"', async () => {
      const { dialog, posts } = await show(match())
      await user().click(radio('None of my plans'))
      arrive([elsewhere()])
      await blocked(posts)
      expect(dialog).not.toHaveTextContent('No journal changes')
    })

    it('is noticed by a copy without a plan', async () => {
      const { posts } = await show(match({ plan_id: null, state: 'none' }), [])
      await user().click(radio('None of my plans'))
      arrive([elsewhere()])
      await blocked(posts)
    })
  })

  it('keeps the edited prices of a match that moves to another plan', async () => {
    const open = confirmedMatch({ other_plans: [104], fill_price: 101_000, exit_price: 103_500 })
    const { dialog, posts } = await show(open, [open], { post: [200, changed(104)] })
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    expect(entry().value).toBe('101000')
    expect(screen.getByLabelText('Exit price')).toHaveValue('103500')
    expect(dialog).not.toHaveTextContent('Confirming deletes')
    await user().click(button('Save the change'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()[0]).toMatchObject({ plan_id: 104, fill_price: 101_000, exit_price: 103_500 })
  })

  it('says which prices go when the other plan has its own', async () => {
    const open = confirmedMatch({ other_plans: [104], fill_price: 101_111, exit_price: 103_500 })
    const { dialog } = await show(open)
    act(() =>
      client.setQueryData(
        planKeys.one('104'),
        fixturePlan({ id: 104, journal: [journal({ exit_price: 102_000 })] }),
      ),
    )
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    await waitFor(() => expect(entry().value).toBe('101000'))
    expect(dialog).toHaveTextContent(
      'deletes from plan #103’s journal:Removes entry price 101,111.0Removes exit price 103,500.0',
    )
  })

  it('takes the other plan’s notes from the list, not from an older copy of the plan', async () => {
    const open = match({ fills: [secondOrder()], other_plans: [104] })
    const theirs = confirmedMatch({ plan_id: 104, fills: firstOrder(true), notes: 'New' })
    await show(open, [open, theirs])
    act(() =>
      client.setQueryData(
        planKeys.one('104'),
        fixturePlan({ id: 104, journal: [journal({ notes: 'Old' })] }),
      ),
    )
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    expect(screen.getByLabelText('Notes')).toHaveValue('New')
  })

  it.each([
    ['notes', { notes: 'Edited' }],
    ['price', { fill_price: 100_500 }],
  ])('reads again when the chosen plan’s %s change elsewhere', async (_, change) => {
    const open = match({ fills: [secondOrder()], other_plans: [104] })
    const theirs = confirmedMatch({ plan_id: 104, fills: firstOrder(true), notes: 'Theirs' })
    const { posts } = await show(open, [open, theirs])
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    arrive([open, { ...theirs, ...change }])
    expect(await screen.findByText(/changed elsewhere meanwhile/)).toBeInTheDocument()
    send()
    await settle()
    expect(posts()).toEqual([])
  })

  it.each([
    ['notes', { notes: 'Edited' }],
    ['entry price', { fill_price: 100_500 }],
  ])('reads again when the match’s own %s changed elsewhere', async (_, change) => {
    const open = confirmedMatch()
    const { posts } = await show(open)
    arrive([{ ...open, ...change }])
    expect(await screen.findByText(/changed elsewhere meanwhile/)).toBeInTheDocument()
    send()
    await settle()
    expect(posts()).toEqual([])
  })

  it('goes on saying which notes are replaced while the member types', async () => {
    const phone = 'x'.repeat(1_500)
    const open = match()
    let list: Match[] = [open]
    const { dialog } = await show(open, list, {
      post: [409, { detail: 'No.' }],
      list: () => list,
    })
    fireEvent.change(screen.getByLabelText('Notes'), { target: { value: 'y'.repeat(600) } })
    list = [confirmedMatch({ plan_id: 101, fills: firstOrder(true), notes: phone })]
    await user().click(button('Confirm'))
    await user().click(await screen.findByRole('button', { name: 'Show what is known now' }))
    await screen.findByRole('heading', { name: 'Change this match' })
    expect(dialog).toHaveTextContent(phone)
    await user().type(screen.getByLabelText('Notes'), 'z')
    expect(dialog).toHaveTextContent(phone)
  })

  it('takes no typing while the list is read again', async () => {
    let read: () => void = () => {}
    let slow = false
    await show(match(), [match()], {
      post: [409, { detail: 'No.' }],
      list: () =>
        slow ? new Promise<Match[]>((done) => (read = () => done([match()]))) : [match()],
    })
    await user().type(screen.getByLabelText('Notes'), 'first')
    await user().click(button('Confirm'))
    const again = await screen.findByRole('button', { name: 'Show what is known now' })
    slow = true
    await user().click(again)
    expect(screen.getByLabelText('Notes')).toHaveAttribute('readonly')
    await user().type(screen.getByLabelText('Notes'), ' second')
    expect(screen.getByLabelText('Notes')).toHaveValue('first')
    act(() => read())
    await waitFor(() => expect(screen.getByLabelText('Notes')).not.toHaveAttribute('readonly'))
  })

  it('goes on knowing its own save after the member types', async () => {
    let list: Match[] = [match()]
    await show(match(), list, {
      post: async () => {
        list = [match({ state: 'confirmed', fills: firstOrder(true) })]
        return [503, { detail: 'down' }]
      },
      list: () => list,
    })
    await user().click(button('Confirm'))
    expect(await screen.findByText('This was saved.')).toBeInTheDocument()
    await user().type(screen.getByLabelText('Notes'), 'x')
    expect(screen.getByText('This was saved.')).toBeInTheDocument()
    expect(screen.queryByText(/changed elsewhere/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Confirm|Save/ })).not.toBeInTheDocument()
  })

  it('knows "none of my plans" was saved from the list of trades without a plan', async () => {
    let saved = false
    fakeApi({
      'GET /matches': () => [
        200,
        saved
          ? { ...matchList([]), none: [match({ plan_id: null, state: 'none' })] }
          : matchList([match()]),
      ],
      'POST /matches': () => {
        saved = true
        return [503, { detail: 'down' }]
      },
      'GET /plans/101': [200, fixturePlan()],
    })
    render(
      <Providers
        seed={(c) => {
          seedPlanQueries(c, { plans: plans() })
          seedMatches(c, [match()])
        }}
      >
        <MatchDialogHost />
      </Providers>,
    )
    act(() => useMatchReview.getState().open(match()))
    await user().click(await screen.findByRole('radio', { name: 'None of my plans' }))
    await user().click(button('None of my plans'))
    expect(await screen.findByText('This was saved.')).toBeInTheDocument()
    expect(screen.queryByText(/changed elsewhere|may have been saved/)).not.toBeInTheDocument()
  })

  it('asks for a plan again when it could not be read, and sends nothing until then', async () => {
    const open = match({ plan_id: 110 })
    let reads = 0
    const calls = fakeApi({
      'GET /matches': [200, matchList([open])],
      'GET /plans/110': () => {
        reads += 1
        return [503, { detail: 'down' }]
      },
    })
    let held!: QueryClient
    const client_isIdle = () => held.isFetching() === 0
    render(
      <Providers
        seed={(c) => {
          held = c
          seedMatches(c, [open])
        }}
      >
        <MatchDialogHost />
      </Providers>,
    )
    act(() => useMatchReview.getState().open(open))
    await screen.findByRole('dialog')
    // The query retries once by itself.
    await waitFor(() => expect(reads).toBeGreaterThan(0))
    await waitFor(() => expect(client_isIdle()).toBe(true))
    const before = reads
    await user().click(button('Confirm'))
    expect(screen.getByRole('alert')).toHaveTextContent('Plan #110 is not loaded yet.')
    await waitFor(() => expect(reads).toBeGreaterThan(before))
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  describe('after "none of my plans" and "Change this"', () => {
    const undo = async (second: FakeResponse) => {
      let list: Match[] = [match()]
      let posted = 0
      const shown = await show(match(), list, {
        post: async () => {
          posted += 1
          if (posted > 1) return second
          list = []
          return [200, { plan: null, left: null }]
        },
        list: () => list,
      })
      await user().type(screen.getByLabelText('Notes'), 'Kept')
      await user().click(radio('None of my plans'))
      await user().click(button('None of my plans'))
      await user().click(await screen.findByRole('button', { name: 'Change this' }))
      await user().click(radio(/#101/))
      return shown
    }

    it('still holds what was typed', async () => {
      await undo([200, changed(101)])
      expect(screen.getByLabelText('Notes')).toHaveValue('Kept')
    })

    it('can be tried again after a refusal', async () => {
      await undo([409, { detail: 'This plan is already closed in its journal' }])
      await user().click(button('Confirm'))
      await user().click(await screen.findByRole('button', { name: 'Show what is known now' }))
      await screen.findByRole('heading', { name: 'Choose a plan for this trade' })
      expect(radio(/#101/)).not.toBeChecked()
      expect(button('Confirm')).toBeInTheDocument()
    })
  })

  it('says what a price is replaced with, and Enter shows that before it sends', async () => {
    const open = confirmedMatch()
    const { dialog, posts } = await show(open)
    await user().clear(entry())
    await user().type(entry(), '101,000{Enter}')
    expect(dialog).toHaveTextContent('Replaces entry price 101,279.167 with 101,000.0')
    const list = screen.getByText(/Confirming changes/).closest('[tabindex]') as HTMLElement
    expect(list).toHaveFocus()
    expect(button('Save the change')).toHaveAccessibleDescription(/Replaces entry price/)
    await settle()
    expect(posts()).toEqual([])
    await user().keyboard('{Enter}')
    await waitFor(() => expect(posts()).toHaveLength(1))
  })

  it('does not move a match whose plan could not be read', async () => {
    const open = updateMatch({ other_plans: [104] })
    const calls = fakeApi({
      'GET /matches': [200, matchList([open])],
      'GET /plans/103': [503, { detail: 'down' }],
      'GET /plans/104': [200, fixturePlan({ id: 104 })],
    })
    render(
      <Providers seed={(c) => seedMatches(c, [open])}>
        <MatchDialogHost />
      </Providers>,
    )
    act(() => useMatchReview.getState().open(open))
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    await user().click(button('Confirm'))
    expect(screen.getByRole('alert')).toHaveTextContent('Plan #103 is not loaded yet.')
    await settle()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('claims no loss for a match that only offers one of the fills', async () => {
    const open = updateMatch()
    const offers = updateMatch({
      plan_id: 104,
      fills: [matchFill({ linked: true }), secondOrder()],
    })
    offers.fills[0] = matchFill({ exec_id: 'd', order_id: 'o-3', linked: true })
    const { dialog } = await show(open, [open, offers])
    await user().click(box(/0\.08 BTC/).closest('label')!)
    await user().click(radio('None of my plans'))
    expect(dialog).not.toHaveTextContent('plan #104’s journal')
  })

  it('can be closed while the list is read again, and then ignores the answer', async () => {
    let read: () => void = () => {}
    let slow = false
    await show(match(), [match()], {
      post: [409, { detail: 'No.' }],
      list: () =>
        slow ? new Promise<Match[]>((done) => (read = () => done([match()]))) : [match()],
    })
    await user().click(button('Confirm'))
    const again = await screen.findByRole('button', { name: 'Show what is known now' })
    slow = true
    await user().click(again)
    expect(again).toHaveAttribute('aria-busy', 'true')
    await user().click(button('Later'))
    expect(useMatchReview.getState().match).toBeNull()
    act(() => read())
  })

  it('says nothing of elsewhere while its own save runs', async () => {
    let answer: (r: FakeResponse) => void = () => {}
    await show(match(), [match()], {
      post: () => new Promise<FakeResponse>((resolve) => (answer = resolve)),
    })
    await user().click(button('Confirm'))
    arrive([match({ state: 'confirmed', fills: firstOrder(true) })])
    await settle()
    expect(screen.queryByText(/changed elsewhere|was saved/)).not.toBeInTheDocument()
    expect(button('Confirm')).toBeInTheDocument()
    act(() => answer([200, changed(101)]))
    await screen.findByRole('heading', { name: 'Saved' })
  })

  it('reads again when a stored match is taken back and no longer proposed for its plan', async () => {
    const open = confirmedMatch()
    await show(open)
    arrive([match({ plan_id: 104, fills: open.fills.map((f) => ({ ...f, linked: false })) })])
    expect(await screen.findByText(/changed elsewhere meanwhile/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save the change' })).not.toBeInTheDocument()
  })

  it('keeps the notes of a match that joins a plan with none', async () => {
    const open = confirmedMatch({ other_plans: [104], notes: 'Mine' })
    const { posts } = await show(open, [open], { post: [200, changed(104)] })
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    expect(screen.getByLabelText('Notes')).toHaveValue('Mine')
    await user().click(button('Save the change'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()[0]).toMatchObject({ plan_id: 104, notes: 'Mine' })
  })

  it('keeps both notes: the chosen plan’s and the typed ones', async () => {
    const open = match({ fills: [secondOrder()], other_plans: [104] })
    const theirs = confirmedMatch({ plan_id: 104, fills: firstOrder(true), notes: 'Theirs' })
    const { posts } = await show(open, [open, theirs], { post: [200, changed(104)] })
    await user().type(screen.getByLabelText('Notes'), 'Typed')
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    expect(screen.getByLabelText('Notes')).toHaveValue('Theirs\n\nTyped')
    // And the other plan's notes do not travel on to another choice.
    await user().click(radio(/#101/))
    expect(screen.getByLabelText('Notes')).toHaveValue('Typed')
    await user().click(radio(/#104/))
    await user().click(button('Confirm'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()[0]).toMatchObject({ notes: 'Theirs\n\nTyped' })
  })

  it('says which notes are replaced when both do not fit', async () => {
    const long = 'x'.repeat(1_500)
    const mine = 'y'.repeat(600)
    const open = confirmedMatch({ other_plans: [104], notes: mine })
    const theirs = confirmedMatch({
      plan_id: 104,
      fills: [matchFill({ exec_id: 'd', order_id: 'o-3', linked: true })],
      notes: long,
    })
    const { dialog } = await show(open, [open, theirs])
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    expect(screen.getByLabelText('Notes')).toHaveValue(mine)
    expect(dialog).toHaveTextContent('Confirming changes plan #104’s journal:')
    expect(dialog).toHaveTextContent(long)
  })

  it('takes only the linked fills of the held match, as they were when it was chosen', async () => {
    const open = match({ fills: [secondOrder()], other_plans: [104] })
    const offered = matchFill({ exec_id: 'n', order_id: 'o-3' })
    const theirs = updateMatch({ plan_id: 104, fills: [...firstOrder(true), offered], notes: null })
    const { dialog, posts } = await show(open, [open, theirs], { post: [200, changed(104)] })
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    expect(dialog).toHaveTextContent('It already holds 2 other fills of this trade.')
    const more = matchFill({ exec_id: 'm', order_id: 'o-4' })
    const later = updateMatch({
      plan_id: 104,
      fills: [...firstOrder(true), offered, more],
      notes: null,
    })
    act(() => void client.setQueryData(matchKeys.list, matchList([open, later])))
    await user().click(button('Confirm'))
    await screen.findByRole('heading', { name: 'Saved' })
    expect(posts()[0]).toMatchObject({ fills: ['a', 'b', 'c'] })
  })

  it('does not overwrite an answer given elsewhere', async () => {
    const { posts } = await show(match())
    const phone = match({ state: 'confirmed', fills: firstOrder(true), notes: 'From the phone' })
    act(() => void client.setQueryData(matchKeys.list, matchList([phone])))
    expect(await screen.findByText(/changed elsewhere meanwhile/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Confirm' })).not.toBeInTheDocument()
    fireEvent.submit(entry().closest('form')!)
    expect(posts()).toEqual([])
  })

  it('keeps what was typed when the list is read again', async () => {
    const open = match()
    let list: Match[] = [open]
    await show(open, list, { post: [409, { detail: 'No.' }], list: () => list })
    await user().type(screen.getByLabelText('Notes'), 'A long note')
    await user().clear(entry())
    await user().type(entry(), '101,000')
    list = [match({ state: 'confirmed', fills: firstOrder(true), notes: 'From the phone' })]
    await user().click(button('Confirm'))
    await user().click(await screen.findByRole('button', { name: 'Show what is known now' }))
    await screen.findByRole('heading', { name: 'Change this match' })
    expect(screen.getByLabelText('Notes')).toHaveValue('From the phone\n\nA long note')
    expect(entry().value).toBe('101,000')
  })

  describe('a proposal for a plan whose journal entry survived', () => {
    const kept = fixturePlan({
      journal: [
        {
          id: 9,
          taken: true,
          fill_price: 101_000,
          exit_price: 103_500,
          notes: null,
          created_at: '2026-12-21T14:00:00Z',
          from_fills: true,
        },
      ],
    })
    const open = async () => {
      const shown = await show(match())
      act(() => client.setQueryData(planKeys.one('101'), kept))
      await waitFor(() => expect(entry().value).toBe('101000'))
      return shown
    }

    it('starts from the stored prices, and says what they are', async () => {
      const { dialog, posts } = await open()
      expect(screen.getByLabelText('Exit price')).toHaveValue('103500')
      expect(dialog).not.toHaveTextContent('Confirming changes')
      expect(dialog).toHaveTextContent('will be marked closed')
      await user().click(button('Confirm'))
      await screen.findByRole('heading', { name: 'Saved' })
      expect(posts()[0]).toMatchObject({
        fill_price: 101_000,
        exit_price: 103_500,
        exit_fills: [],
      })
    })

    it('says so before the stored exit price goes', async () => {
      const { dialog, posts } = await open()
      await user().clear(screen.getByLabelText('Exit price'))
      expect(dialog).toHaveTextContent('changes plan #101’s journal:Removes exit price 103,500.0')
      await user().click(button('Confirm'))
      await screen.findByRole('heading', { name: 'Saved' })
      expect(posts()[0]).toMatchObject({ exit_price: null })
    })
  })

  it('offers only other choices for a plan closed by hand', async () => {
    const open = confirmedMatch()
    const { dialog } = await show(open)
    act(() =>
      client.setQueryData(
        planKeys.one('103'),
        fixtureTakenPlan({
          journal: [
            {
              id: 9,
              taken: true,
              fill_price: null,
              exit_price: 103_500,
              notes: null,
              created_at: '2026-12-21T14:00:00Z',
              from_fills: false,
            },
          ],
        }),
      ),
    )
    await waitFor(() => expect(dialog).toHaveTextContent('already closed in its journal, by hand'))
    expect(screen.queryByLabelText('Entry price')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save the change' })).not.toBeInTheDocument()
    await user().click(radio('None of my plans'))
    expect(button('Remove the match')).toBeInTheDocument()
  })

  it('knows its own save when the answer got lost', async () => {
    const open = confirmedMatch({ other_plans: [104] })
    let list: Match[] = [open]
    await show(open, list, {
      post: async () => {
        list = [{ ...open, plan_id: 104, other_plans: [103], fill_price: 101_279.167 }]
        return [503, { detail: 'down' }]
      },
      list: () => list,
    })
    await user().click(await screen.findByRole('radio', { name: /#104/ }))
    await user().click(button('Save the change'))
    expect(await screen.findByText('This was saved.')).toBeInTheDocument()
    expect(screen.queryByText(/changed elsewhere|may have been saved/)).not.toBeInTheDocument()
  })

  it('words an order the member left out as such', async () => {
    let list: Match[] = [twoOrders()]
    await show(twoOrders(), list, {
      post: async () => {
        list = [updateMatch({ plan_id: 101, notes: null, fill_price: 101_279.16666666667 })]
        return [200, changed(101)]
      },
      list: () => list,
    })
    await user().click(box(/0\.04 BTC/))
    await user().click(button('Confirm'))
    await user().click(await screen.findByRole('button', { name: 'Change this' }))
    expect(await screen.findByText(/You left out 1 fill/)).toBeInTheDocument()
    expect(screen.queryByText(/has arrived/)).not.toBeInTheDocument()
    await user().click(button('Include it'))
    expect(screen.getByRole('heading', { name: /more fills/ })).toHaveFocus()
  })

  it('marks the new fills of an order that is partly in the match', async () => {
    const [a, b] = firstOrder()
    await show(updateMatch({ fills: [{ ...a!, linked: true }, b!] }))
    expect(screen.getByText('1 new fill')).toBeInTheDocument()
    expect(screen.getAllByText('New')).toHaveLength(1)
  })

  it('ties a price error to its field', async () => {
    await show(match())
    await user().clear(entry())
    await user().click(button('Confirm'))
    expect(entry()).toHaveAccessibleDescription('Enter a price above 0')
  })

  it('takes Escape for itself over the bottom sheet', async () => {
    const onOpenChange = vi.fn()
    const { dialog } = await show(match(), [match()], {}, (node) => (
      <>
        <BottomSheet open onOpenChange={onOpenChange} title="Plan">
          <p>plan</p>
        </BottomSheet>
        {node}
      </>
    ))
    await user().click(within(dialog).getByRole('radio', { name: 'None of my plans' }))
    await user().keyboard('{Escape}')
    await waitFor(() => expect(useMatchReview.getState().match).toBeNull())
    expect(onOpenChange).not.toHaveBeenCalled()
  })
})
