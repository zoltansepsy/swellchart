import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { onlineManager, type QueryClient } from '@tanstack/react-query'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { BottomSheet } from '@/components/BottomSheet'
import { planKeys } from '@/features/plans/api'
import { PlanCard } from '@/features/plans/PlanCard'
import { connected, seedAccount } from '@/test/accountFixtures'
import { withFigure } from '@/test/calibrationFixtures'
import { queryKeys } from '@/lib/queryKeys'
import { fakeApi } from '@/test/fakeApi'
import { closedMatch, confirmedMatch, match, seedMatches, updateMatch } from '@/test/matchFixtures'
import { instruments, resetStores } from '@/test/fixtures'
import {
  fixtureArmedThrustPlan,
  fixtureClosedPlan,
  fixtureExpiredPlan,
  fixturePlan,
  fixtureReducedPlan,
  fixtureShortPlan,
  fixtureTakenPlan,
  fixtureThrustPlan,
  planPosition,
} from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { dueSoonReleases } from '@/test/releaseFixtures'
import { seedNoTrend } from '@/test/trendFixtures'
import { useCopilot } from '@/stores/copilot'
import { useMatchReview } from '@/stores/matchReview'
import { useUi } from '@/stores/ui'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

const NOW = Date.parse('2026-12-21T15:00:00Z')

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

function show(props: Partial<Parameters<typeof PlanCard>[0]> = {}) {
  return render(
    <Providers seed={seedNoTrend}>
      <PlanCard plan={fixturePlan()} variant="list" now={NOW} {...props} />
    </Providers>,
  )
}

const buttons = () => screen.getAllByRole('button').map((b) => b.textContent)
const click = (name: string | RegExp) => userEvent.click(screen.getByRole('button', { name }))

describe('PlanCard', () => {
  it('shows a measured figure only while there is one, and not on an ended plan', () => {
    const plain = show()
    expect(screen.getByRole('article').textContent).not.toContain('Calibrated')
    plain.unmount()
    const open = show({ plan: withFigure(fixturePlan()) })
    expect(screen.getByRole('article').textContent).toContain('Of 96 past plans')
    open.unmount()
    show({ plan: withFigure(fixtureClosedPlan()) })
    expect(screen.getByRole('article').textContent).not.toContain('Of 96 past plans')
  })

  it.each(['cross', 'portfolio'] as const)('names %s margin as it is', (mode) => {
    render(
      <Providers
        seed={(c) => {
          seedNoTrend(c)
          seedAccount(c, { account: connected({ margin_mode: mode }), positions: [] })
        }}
      >
        <PlanCard plan={fixturePlan()} variant="list" now={NOW} />
      </Providers>,
    )
    expect(screen.getByRole('article')).toHaveTextContent(
      `does not hold for your account: ${mode} margin`,
    )
  })

  it('says of every planned figure that it is the plan’s, beside a position', () => {
    render(
      <Providers
        seed={(c) => {
          seedNoTrend(c)
          seedAccount(c, { account: connected({ margin_mode: 'cross' }), positions: [] })
        }}
      >
        <PlanCard plan={fixtureTakenPlan({ position: planPosition() })} variant="list" now={NOW} />
      </Providers>,
    )
    const plan = screen.getByRole('heading', { name: 'The plan' }).closest('section')!
    const names = [...plan.querySelectorAll('dt')].map((dt) => dt.textContent)
    expect(names).toEqual([
      'Plan entry, limit order',
      'Plan stop',
      'Plan target 1',
      'Plan reward to risk',
      'Planned risk',
      'Plan size',
      'Plan liquidation',
      'Plan leverage',
    ])
    expect(plan).toHaveTextContent('budget, figured for isolated margin')
    expect(screen.getByRole('button', { name: 'Plan targets 2 and 3' })).toBeInTheDocument()
  })

  it('names the other market the same way all through its fold', () => {
    const cme = {
      ...instruments[0]!,
      key: 'BTC@cme-future',
      venue: 'cme' as const,
      symbol: 'BTC',
      kind: 'future' as const,
    }
    render(
      <Providers instruments={[...instruments, cme]} seed={seedNoTrend}>
        <PlanCard plan={fixturePlan({ analysis_instrument: cme.key })} variant="list" now={NOW} />
      </Providers>,
    )
    expect(screen.getByRole('button', { name: 'The same prices on CME' })).toBeInTheDocument()
    expect(screen.getByText('Price difference, perpetual minus CME')).toBeInTheDocument()
  })

  it('says that a release is close on a plan that is still open, not on an ended one', () => {
    const soon = (c: QueryClient) => c.setQueryData(queryKeys.releases, dueSoonReleases)
    const open = render(
      <Providers seed={soon}>
        <PlanCard plan={fixturePlan()} variant="list" now={NOW} />
      </Providers>,
    )
    expect(screen.getByText(/CPI in 40 minutes \(.*\): moves are larger/)).toBeInTheDocument()
    open.unmount()
    render(
      <Providers seed={soon}>
        <PlanCard plan={fixtureClosedPlan()} variant="list" now={NOW} />
      </Providers>,
    )
    expect(screen.queryByText(/moves are larger/)).toBeNull()
  })

  it('shows every field of the plan, with the perpetual and spot prices', () => {
    show()
    const card = screen.getByRole('article', { name: 'Long · Wave 3 after wave 2 · 1h' })
    const text = card.textContent
    for (const part of [
      'Long',
      'BTCUSDT perpetual',
      'Proposed',
      'Plan 101',
      'Wave 3 after wave 2, 1 hour candles',
      'Impulse up, Minor. Wave 2 in progress.',
      'was number 1 in the ranking and had a 41% share of it',
      '100% (up to 20 of them): a ranking, not a probability.',
      'Prices in USDT per BTC, on the perpetual.',
      'Entry, limit order96,980.0',
      'zone 95,950.0 to 97,640.0',
      'Stop94,950.02.09% below the entry',
      'Target 1101,200.04.35% above the entry, zone 101,200.0 to 101,900.0',
      'Reward to risk2.03 to 1to target 1, after fees and slippage',
      'Planned risk$99.821.00% of your $10,000.00',
      'Size0.047 BTCworth $4,558.06',
      '32.83% below the entry, 15.7 times as far as the stop',
      'assumes isolated margin',
      'Leverage3×$1,519.35 margin of $2,000.00 budget, isolated',
      '≈ 96,912.35',
      '≈ 94,882.35',
      'Invalid below 95,120.0',
      '≈ 101,132.35–101,832.35',
      '7.86% above the entry, 3.7 times the risk',
      'Confluence: 4h target zone',
      '+67.65 USDT',
      '$4.10 paid over 3 days at 0.0100% per 8 h',
      '$5.01',
      'Expires in 18 bars',
      'Analysis, not advice',
    ]) {
      expect(text).toContain(part)
    }
    expect(within(card).getByRole('img', { name: /^Risk ruler/ })).toBeInTheDocument()
  })

  it('"Explain" opens the copilot on the plan', async () => {
    show()
    await click('Explain')
    expect(useUi.getState().copilotOpen).toBe(true)
    const chat = useCopilot.getState()
    expect(chat.drafts[chat.active]!.topic).toEqual({
      kind: 'plan',
      id: '101',
      title: 'Long · Wave 3 after wave 2 · 1h',
    })
  })

  it('shows warnings and why the risk was reduced', () => {
    show({ plan: fixtureShortPlan() })
    const warnings = screen.getByRole('list', { name: 'Warnings' })
    expect(warnings).toHaveTextContent('Open gap beyond the stop.')
    expect(warnings).toHaveTextContent('Conflicting timeframe.')
    expect(warnings).toHaveTextContent('Against the larger trend.')
    expect(screen.getByText('3 things need your attention')).toBeInTheDocument()
  })

  it('explains a reduced size', () => {
    show({ plan: fixtureReducedPlan() })
    expect(screen.getByRole('article')).toHaveTextContent(
      'Requested 1.00%, reduced by your leverage cap',
    )
  })

  it('opens the management hints', async () => {
    show()
    expect(screen.queryByText(/Take 30–50%/)).toBeNull()
    await click(/How to manage it/)
    expect(screen.getByText(/Take 30–50%/)).toBeVisible()
  })

  it.each([
    [fixturePlan(), ['Mark as taken', 'Add a note', 'Dismiss']],
    [fixtureExpiredPlan(), ['Mark as taken', 'Add a note']],
    [fixtureTakenPlan(), ['Log a fill', 'Log the exit', 'Add a note']],
    [fixtureClosedPlan(), ['Add a note']],
  ])('offers what the status allows', (plan, expected) => {
    show({ plan })
    const offered = buttons().filter((b) =>
      ['Mark as taken', 'Log a fill', 'Log the exit', 'Add a note', 'Dismiss'].includes(b!),
    )
    expect(offered).toEqual(expected)
  })

  it('marks a plan taken with a fill and a note', async () => {
    const calls = fakeApi({
      'POST /plans/101/journal': [200, fixtureTakenPlan({ id: 101 })],
    })
    const changed = vi.fn()
    show({ onStatusChange: changed })
    await click('Mark as taken')
    const price = screen.getByLabelText('Price you paid, on the perpetual')
    expect(price).toHaveFocus()
    await userEvent.type(price, 'x')
    await click('Save')
    expect(screen.getByText('Could not read the price. Write it like 101350.5')).toBeInTheDocument()
    expect(price).toHaveAttribute('aria-invalid', 'true')
    expect(calls).toEqual([])
    await userEvent.clear(price)
    await userEvent.type(price, '96950')
    await userEvent.type(screen.getByLabelText('Notes'), 'went in')
    await click('Save')
    expect(await screen.findByText('Marked taken.')).toBeInTheDocument()
    expect(calls[0]?.body).toEqual({ taken: true, fill_price: 96950, notes: 'went in' })
    expect(changed).toHaveBeenCalledWith(
      expect.objectContaining({ status: 'taken' }),
      'Marked taken.',
    )
  })

  it.each([
    [fixturePlan(), false],
    [fixtureTakenPlan(), true],
  ])('sends a note as taken only on a taken plan', async (plan, taken) => {
    const calls = fakeApi({ [`POST /plans/${plan.id}/journal`]: [200, plan] })
    show({ plan })
    await click('Add a note')
    await userEvent.type(screen.getByLabelText('Notes'), 'hm')
    await click('Save')
    expect(await screen.findByText('Saved to the journal.')).toBeInTheDocument()
    expect(calls[0]?.body).toEqual({ taken, notes: 'hm' })
  })

  it('logs an exit', async () => {
    const calls = fakeApi({ 'POST /plans/103/journal': [200, fixtureClosedPlan({ id: 103 })] })
    show({ plan: fixtureTakenPlan() })
    await click('Log the exit')
    await userEvent.type(
      screen.getByLabelText('Price you sold at, on the perpetual'),
      '101,350{Enter}',
    )
    expect(await screen.findByText('Exit logged: the plan is closed.')).toBeInTheDocument()
    expect(calls[0]?.body).toEqual({ taken: true, exit_price: 101350 })
  })

  it('dismisses after a confirmation', async () => {
    const calls = fakeApi({
      'POST /plans/101/dismiss': [200, fixturePlan({ status: 'dismissed' })],
    })
    show()
    await click('Dismiss')
    expect(screen.getByRole('button', { name: 'Keep' })).toHaveFocus()
    await click('Dismiss plan')
    expect(await screen.findByText('Dismissed. It will not be proposed again.')).toBeInTheDocument()
    expect(calls[0]?.method).toBe('POST')
  })

  it("shows the API's sentence on a conflict", async () => {
    fakeApi({
      'POST /plans/103/journal': [409, { detail: 'This plan is already closed' }],
    })
    show({ plan: fixtureTakenPlan() })
    await click('Log the exit')
    await userEvent.type(
      screen.getByLabelText('Price you sold at, on the perpetual'),
      '101350{Enter}',
    )
    expect(await screen.findByRole('alert')).toHaveTextContent('This plan is already closed')
  })

  it('cancels with Escape and returns focus', async () => {
    show()
    await click('Add a note')
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByLabelText('Notes')).toBeNull()
    expect(screen.getByRole('button', { name: 'Add a note' })).toHaveFocus()
  })

  it('opens the count from View count', async () => {
    show()
    await click('View count')
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: 'scn-1' })
  })
})

describe('PlanCard after review', () => {
  it('names the side', () => {
    show({ plan: fixtureShortPlan() })
    expect(screen.getByRole('article')).toHaveAccessibleName(/^Short · /)
  })

  it('says the fees include slippage and are part of the risk', () => {
    show()
    expect(
      screen.getByText('Fees and slippage', { selector: 'dt' }).nextElementSibling,
    ).toHaveTextContent('$5.01At the stop, included in the planned risk')
  })

  it('counts the expiry down while the data does not change', () => {
    vi.useFakeTimers({ now: NOW })
    try {
      show({ now: undefined })
      expect(screen.getByRole('article')).toHaveTextContent('Expires in 18 bars')
      act(() => void vi.advanceTimersByTime(6 * 3_600_000))
      expect(screen.getByRole('article')).toHaveTextContent('Expires in 12 bars')
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows the number that will be saved', async () => {
    show({ plan: fixtureTakenPlan() })
    await click('Log the exit')
    const price = screen.getByLabelText('Price you sold at, on the perpetual')
    expect(price).not.toHaveAttribute('aria-describedby')
    await userEvent.type(price, '101350,5')
    expect(screen.getByText(/^Saves/)).toHaveTextContent('Saves 101,350.5')
    expect(price).toHaveAccessibleDescription('Saves 101,350.5')
  })

  it('asks before saving a price far from the entry', async () => {
    const calls = fakeApi({ 'POST /plans/103/journal': [200, fixtureClosedPlan({ id: 103 })] })
    show({ plan: fixtureTakenPlan() })
    await click('Log the exit')
    const price = screen.getByLabelText('Price you sold at, on the perpetual')
    await userEvent.type(price, '1,5{Enter}{Enter}')
    await click('Save')
    expect(screen.getByRole('alert')).toHaveTextContent('1.5 is 100% from the plan’s entry')
    expect(calls).toEqual([])
    // Another price asks again.
    await userEvent.type(price, '5')
    expect(screen.queryByRole('alert')).toBeNull()
    await userEvent.type(price, '{Enter}')
    await click('Save 1.55 anyway')
    expect(await screen.findByText('Exit logged: the plan is closed.')).toBeInTheDocument()
    expect(calls.map((c) => c.body)).toEqual([{ taken: true, exit_price: 1.55 }])
  })

  it('locks the form while it saves', async () => {
    const calls = fakeApi({ 'POST /plans/101/journal': () => new Promise(() => {}) })
    show()
    await click('Add a note')
    await userEvent.type(screen.getByLabelText('Notes'), 'hm')
    await click('Save')
    for (const name of ['Cancel', 'Save', 'Add a note']) {
      const button = screen.getByRole('button', { name })
      await vi.waitFor(() => expect(button).toHaveAttribute('aria-disabled', 'true'))
      // `disabled` would drop the focus to the page.
      expect(button).not.toBeDisabled()
    }
    expect(screen.getByLabelText('Notes')).toHaveAttribute('readonly')
    await click('Cancel')
    await click('Add a note')
    await userEvent.type(screen.getByLabelText('Notes'), '{Escape}')
    expect(screen.getByLabelText('Notes')).toBeInTheDocument()
    expect(calls).toHaveLength(1)
  })

  it('locks the confirmation while it dismisses', async () => {
    fakeApi({ 'POST /plans/101/dismiss': () => new Promise(() => {}) })
    show()
    await click('Dismiss')
    await click('Dismiss plan')
    await vi.waitFor(() =>
      expect(screen.getByRole('button', { name: 'Keep' })).toHaveAttribute('aria-disabled', 'true'),
    )
    expect(screen.getByRole('button', { name: 'Dismiss plan' })).toHaveFocus()
    await click('Keep')
    await userEvent.keyboard('{Escape}')
    expect(screen.getByRole('button', { name: 'Keep' })).toBeInTheDocument()
  })

  it.each([
    ['Add a note', 'Notes'],
    ['Dismiss', null],
  ])('closes the form, not the phone sheet, on Escape (%s)', async (action, field) => {
    const onOpenChange = vi.fn()
    render(
      <Providers seed={seedNoTrend}>
        <BottomSheet open onOpenChange={onOpenChange} title="Plan">
          <PlanCard plan={fixturePlan()} variant="panel" now={NOW} />
        </BottomSheet>
      </Providers>,
    )
    await click(action)
    if (field) expect(screen.getByLabelText(field)).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(onOpenChange).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: /^(Cancel|Keep)$/ })).toBeNull()
    // Outside a form Escape still closes the sheet.
    await userEvent.keyboard('{Escape}')
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })
})

describe('PlanCard: one write per press', () => {
  afterEach(() => {
    onlineManager.setOnline(true)
    vi.restoreAllMocks()
  })

  // Both clicks land before React has rendered the request as pending.
  const twice = (name: string | RegExp) => {
    const button = screen.getByRole('button', { name })
    act(() => {
      fireEvent.click(button)
      fireEvent.click(button)
    })
  }
  const settled = () => act(() => new Promise((done) => setTimeout(done, 20)))
  const hang = () => new Promise<never>(() => {})

  it.each([
    ['Save', '96950'],
    ['Save 1.5 anyway', '1.5'],
  ])('posts once on a double click of %s', async (name, price) => {
    const calls = fakeApi({ 'POST /plans/103/journal': hang })
    show({ plan: fixtureTakenPlan() })
    await click('Log a fill')
    await userEvent.type(screen.getByLabelText('Price you paid, on the perpetual'), price)
    if (name !== 'Save') await click('Save')
    twice(name)
    await settled()
    expect(calls).toHaveLength(1)
  })

  it('dismisses once on a double click', async () => {
    const calls = fakeApi({ 'POST /plans/101/dismiss': hang })
    show()
    await click('Dismiss')
    twice('Dismiss plan')
    await settled()
    expect(calls).toHaveLength(1)
  })

  it('takes a second press once the first has failed', async () => {
    const calls = fakeApi({ 'POST /plans/101/journal': [500], 'GET /plans/101': [200, {}] })
    show()
    await click('Add a note')
    await userEvent.type(screen.getByLabelText('Notes'), 'hm')
    await click('Save')
    await screen.findByRole('alert')
    await click('Save')
    await vi.waitFor(() => expect(calls.filter((c) => c.method === 'POST')).toHaveLength(2))
  })

  it('sends a second try of the same entry under the same key, an edited one under another', async () => {
    const calls = fakeApi({ 'POST /plans/101/journal': [500], 'GET /plans/101': [200, {}] })
    const posts = () => calls.filter((c) => c.method === 'POST')
    const saveAgain = async (sent: number) => {
      await vi.waitFor(() =>
        expect(screen.getByRole('button', { name: 'Save' })).not.toHaveAttribute('aria-disabled'),
      )
      await click('Save')
      await vi.waitFor(() => expect(posts()).toHaveLength(sent))
    }
    show()
    await click('Add a note')
    await userEvent.type(screen.getByLabelText('Notes'), 'hm')
    await click('Save')
    await screen.findByRole('alert')
    await saveAgain(2)
    await screen.findByRole('alert')
    await userEvent.type(screen.getByLabelText('Notes'), ' more')
    await saveAgain(3)
    const [first, repeat, edited] = posts().map((c) => c.path)
    expect(first).toMatch(/^\/plans\/101\/journal\?key=[0-9a-f-]{36}$/)
    expect(repeat).toBe(first)
    expect(edited).not.toBe(first)
  })

  it('ignores Escape in the sheet while a request runs, wherever the focus is', async () => {
    fakeApi({ 'POST /plans/101/journal': hang })
    const onOpenChange = vi.fn()
    render(
      <Providers seed={seedNoTrend}>
        <BottomSheet open onOpenChange={onOpenChange} title="Plan">
          <PlanCard plan={fixturePlan()} variant="panel" now={NOW} />
        </BottomSheet>
      </Providers>,
    )
    await click('Add a note')
    await userEvent.type(screen.getByLabelText('Notes'), 'hm')
    await click('Save')
    await vi.waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toHaveAttribute('aria-disabled'),
    )
    screen.getByRole('button', { name: 'Close' }).focus()
    await userEvent.keyboard('{Escape}')
    expect(onOpenChange).not.toHaveBeenCalled()
  })

  async function saveNote() {
    await click('Add a note')
    await userEvent.type(screen.getByLabelText('Notes'), 'hm')
    await click('Save')
    return screen.findByRole('alert')
  }

  it('says after a lost connection that it may have been saved, with the plan read again', async () => {
    const stored = fixtureTakenPlan({ id: 101 })
    fakeApi({
      'POST /plans/101/journal': () => {
        throw new TypeError('Failed to fetch')
      },
      'GET /plans/101': [200, stored],
    })
    let client: QueryClient
    render(
      <Providers
        seed={(c) => {
          client = c
          seedNoTrend(c)
        }}
      >
        <PlanCard plan={fixturePlan()} variant="list" now={NOW} />
      </Providers>,
    )
    expect(await saveNote()).toHaveTextContent(
      'No clear answer came from the server, so this may have been saved. Saving again while this form is open is safe: the same entry is stored once.',
    )
    expect(client!.getQueryData(planKeys.one('101'))).toEqual(stored)
    expect(screen.getByLabelText('Notes')).toHaveValue('hm')
  })

  it('fails at once when offline, and does not send later', async () => {
    const calls = fakeApi({})
    onlineManager.setOnline(false)
    show()
    expect(await saveNote()).toHaveTextContent('may have been saved')
    onlineManager.setOnline(true)
    await settled()
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  })

  it('gives a request up after its timeout', async () => {
    const giveUp = new AbortController()
    const timeout = vi.spyOn(AbortSignal, 'timeout').mockReturnValue(giveUp.signal)
    vi.stubGlobal(
      'fetch',
      vi.fn(
        (_: string, init?: RequestInit) =>
          new Promise((_, reject) => {
            init?.signal?.addEventListener('abort', () => reject(init.signal?.reason))
            if (init?.method !== 'POST') reject(new TypeError('Failed to fetch'))
          }),
      ),
    )
    show()
    await click('Add a note')
    await userEvent.type(screen.getByLabelText('Notes'), 'hm')
    await click('Save')
    await settled()
    expect(timeout).toHaveBeenCalledWith(20_000)
    act(() => giveUp.abort(new DOMException('too slow', 'TimeoutError')))
    expect(await screen.findByRole('alert')).toHaveTextContent('may have been saved')
  })

  it('says how to write a price it cannot read, and refuses more than 8 decimals', async () => {
    show({ plan: fixtureTakenPlan() })
    await click('Log the exit')
    const price = screen.getByLabelText('Price you sold at, on the perpetual')
    await userEvent.type(price, '$101,350{Enter}')
    expect(screen.getByText('Could not read the price. Write it like 101350.5')).toBeVisible()
    await userEvent.clear(price)
    await userEvent.type(price, '0,000000001{Enter}')
    expect(screen.getByText('At most 8 decimals')).toBeVisible()
    expect(screen.queryByText(/^Saves/)).toBeNull()
    expect(screen.queryByRole('button', { name: /anyway/ })).toBeNull()
  })
})

describe('PlanCard with an entry that moves', () => {
  const text = () => screen.getByRole('article').textContent

  it('says how long the price holds and what comes next', () => {
    show({ plan: fixtureThrustPlan() })
    expect(text()).toContain('Entry, stop order97,400.0moves every bar')
    expect(text()).toMatch(/follows the B–D line: this price until \d\d:00, then 97,360\.0/)
    expect(text()).toMatch(/First 97,480\.0 at \d\d:00/)
    expect(text()).toContain('Target 1102,000.04.72% above the entry')
  })

  it('has no next price in the last bar', () => {
    const plan = fixtureThrustPlan()
    const line = plan.entry.line!
    const last = { ...line, at: line.levels.at(-1)!.at }
    show({ plan: { ...plan, entry: { ...plan.entry, line: last } } })
    expect(text()).toMatch(/this price until 22 Dec \d\d:00/)
    expect(text()).not.toContain(', then ')
  })

  it('names the bar an armed or ended plan’s price is from', () => {
    const view = show({ plan: fixtureArmedThrustPlan() })
    expect(text()).toMatch(/The entry is the B–D line at the \d\d:00 bar, which reached it/)
    expect(text()).not.toContain('follows the B–D line')
    view.unmount()
    const taken = show({ plan: fixtureThrustPlan({ status: 'taken' }) })
    expect(text()).toMatch(/The entry is the B–D line at the \d\d:00 bar, where it stopped moving/)
    taken.unmount()
    show({ plan: fixtureThrustPlan({ status: 'expired' }) })
    expect(text()).toMatch(/The entry is the B–D line at the \d\d:00 bar, where it stopped moving/)
  })
})

describe('PlanCard: the Bybit trade', () => {
  const journal = fixtureTakenPlan().journal
  const matched = fixtureTakenPlan({
    journal: [{ ...journal[0]!, from_fills: true }, journal[1]!],
  })

  const card = (matches: Parameters<typeof seedMatches>[1] | null, plan = matched) =>
    render(
      <Providers
        seed={(c) => {
          seedNoTrend(c)
          if (matches) seedMatches(c, matches)
        }}
      >
        <PlanCard plan={plan} variant="panel" now={NOW} />
      </Providers>,
    )

  it.each([
    ['proposed', match({ plan_id: 103 }), 'This Bybit trade looks like this plan.'],
    ['updated', updateMatch(), 'More fills came in for this trade.'],
    ['closed', closedMatch(), 'This trade is closed at Bybit. Confirm its exit.'],
  ])('offers a %s match for review', async (_, m, text) => {
    card([m])
    expect(screen.getByText(text)).toBeInTheDocument()
    await click(/^Review:/)
    expect(useMatchReview.getState().match).toEqual(m)
  })

  it('has no box for a confirmed match, and can change it from the journal', async () => {
    const m = confirmedMatch()
    card([m])
    expect(screen.queryByRole('button', { name: /^Review/ })).not.toBeInTheDocument()
    expect(screen.getByText('From your Bybit fills')).toBeInTheDocument()
    await click('Change the match')
    expect(useMatchReview.getState().match).toEqual(m)
  })

  it.each([
    ['no match', []],
    ['no account', null],
  ])('offers no change with %s', (_, matches) => {
    card(matches)
    expect(screen.getByText('From your Bybit fills')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Change the match' })).not.toBeInTheDocument()
  })
})
