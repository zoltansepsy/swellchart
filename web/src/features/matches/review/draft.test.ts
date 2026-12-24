import { describe, expect, it } from 'vitest'

import {
  average,
  changesSince,
  draftFor,
  fieldText,
  matchBody,
  notesFor,
  ordersOf,
  removesMatch,
  savedMatch,
  shownPrice,
  storedOf,
  tickedOrders,
  withSaved,
} from '@/features/matches/review/draft'
import { effectText } from './messages'
import { fixturePlan } from '@/test/planFixtures'
import type { Match, MatchFill } from '@/lib/matches'
import {
  closedMatch,
  confirmedMatch,
  exitFill,
  firstOrder,
  match,
  matchFill,
  secondOrder,
  twoOrders,
  updateMatch,
} from '@/test/matchFixtures'

const none = new Set<string>()
const ids = (fills: readonly MatchFill[]) => fills.map((f) => f.exec_id)
describe('orders and prices', () => {
  it('groups by order, oldest first, with their averages', () => {
    const orders = ordersOf(twoOrders({ fills: [secondOrder(), ...firstOrder()] }))
    expect(orders.map((o) => [o.id, o.qty, ids(o.fills), o.linked])).toEqual([
      ['o-1', 0.08, ['a', 'b'], false],
      ['o-2', 0.04, ['c'], false],
    ])
    expect(orders[0]!.price).toBeCloseTo(101_218.75, 6)
    expect(average(twoOrders().fills)).toBeCloseTo(101_279.1667, 3)
  })

  it('rounds only what has more than 8 decimals', () => {
    expect(shownPrice(101_279.16666666667, 1)).toBe(101_279.167)
    expect(shownPrice(101_250.5, 1)).toBe(101_250.5)
    expect(shownPrice(0.123456789, 8)).toBe(0.12345679)
    expect(fieldText(101_279.167)).toBe('101279.167')
    expect(fieldText(100)).toBe('100')
    expect(fieldText(0.00000012)).toBe('0.00000012')
  })
})

describe('draftFor', () => {
  it('takes the match as it is', () => {
    const d = draftFor(twoOrders(), 101, none, [])
    expect(ids(d.entry)).toEqual(['a', 'b', 'c'])
    expect(d.fillPrice).toBe(twoOrders().fill_price)
    expect(d.exitPrice).toBeNull()
  })

  it('works the price out again when an order is left out', () => {
    const d = draftFor(twoOrders(), 101, new Set(['o-2']), [])
    expect(ids(d.entry)).toEqual(['a', 'b'])
    expect(d.fillPrice).toBeCloseTo(101_218.75, 6)
  })

  it('keeps an edited stored price while all of its fills are named, also for another plan', () => {
    const m = confirmedMatch({ fill_price: 101_000 })
    expect(draftFor(m, 103, none, [m]).fillPrice).toBe(101_000)
    expect(draftFor(m, 104, none, [m]).fillPrice).toBe(101_000)
    expect(draftFor(m, 104, new Set(['o-2']), [m]).fillPrice).toBe(101_000)
    // A proposal stores nothing, so there is nothing to carry over.
    const offered = twoOrders({ fill_price: 101_000 })
    expect(draftFor(offered, 104, none, [offered]).fillPrice).toBeCloseTo(101_279.1667, 3)
  })

  it('keeps a stored exit price without exit fills', () => {
    const m = confirmedMatch({ exit_price: 103_000 })
    expect(draftFor(m, 103, none, [m]).exitPrice).toBe(103_000)
  })

  it('names the fills the chosen plan already has, without doubles', () => {
    const opened = match({ plan_id: 101, fills: [secondOrder(), firstOrder()[0]!] })
    const theirs = confirmedMatch({ plan_id: 104, fills: [...firstOrder(true)] })
    const d = draftFor(opened, 104, none, [opened, theirs])
    expect(d.held).toEqual(theirs)
    expect(ids(d.entry)).toEqual(['a', 'b', 'c'])
    expect(d.fillPrice).toBeCloseTo(101_279.1667, 3)
  })

  it('ignores a proposal of the chosen plan, and a match on another side', () => {
    const opened = match()
    const proposal = match({ plan_id: 104, fills: [secondOrder()] })
    expect(draftFor(opened, 104, none, [proposal]).held).toBeNull()
    const short = confirmedMatch({ plan_id: 104, side: 'short' })
    expect(draftFor(opened, 104, none, [short]).held).toBeNull()
  })

  it('leaves out exits from before the first ticked entry', () => {
    const early = exitFill({ exec_id: 'w', ts: secondOrder().ts, order_id: 'o-8' })
    const m = closedMatch({ exit_fills: [{ ...early, ts: matchFill().ts }, exitFill()] })
    const d = draftFor(m, 103, new Set(['o-1']), [])
    expect(ids(d.entry)).toEqual(['c'])
    expect(ids(d.exit)).toEqual(['x'])
  })

  it('takes no exit for none of my plans', () => {
    expect(draftFor(closedMatch(), null, none, []).exit).toEqual([])
  })

  it('moves the linked orders together for another plan or none', () => {
    const m = updateMatch()
    expect([...tickedOrders(m, 104, new Set(['o-1']))]).toEqual(['o-2'])
    const two = confirmedMatch()
    expect([...tickedOrders(two, 104, new Set(['o-1']))].sort()).toEqual(['o-1', 'o-2'])
    expect([...tickedOrders(two, 103, new Set(['o-1']))]).toEqual(['o-2'])
    expect([...tickedOrders(two, null, new Set(['o-1', 'o-2']))]).toEqual([])
  })

  it('knows when "none" removes a stored match', () => {
    const removes = (m: Match, left = none) => removesMatch(m, draftFor(m, null, left, []))
    expect(removes(match())).toBe(false)
    expect(removes(updateMatch())).toBe(true)
    expect(removes(updateMatch(), new Set(['o-1']))).toBe(false)
  })
})

describe('matchBody', () => {
  const form = { fillPrice: 101_279.167, exitPrice: null, notes: '  ' }

  it('sends the fills of the draft, with prices and notes', () => {
    const d = draftFor(closedMatch(), 103, none, [])
    expect(matchBody(d, 103, { ...form, exitPrice: 104_000, notes: ' ok ' })).toEqual({
      plan_id: 103,
      fills: ['a', 'b', 'c'],
      exit_fills: ['x'],
      fill_price: 101_279.167,
      exit_price: 104_000,
      notes: 'ok',
    })
  })

  it('sends only fills and no plan for none', () => {
    const d = draftFor(closedMatch(), null, none, [])
    expect(matchBody(d, null, form)).toEqual({ plan_id: null, fills: ['a', 'b', 'c'] })
  })
})

describe('changesSince', () => {
  const opened = match()

  it('finds a new fill', () => {
    const now = twoOrders()
    expect(ids(changesSince(opened, [now]).fills)).toEqual(['c'])
  })

  it('finds that the position was closed', () => {
    const now = match({ exit_fills: [exitFill()], exit_price: 104_000 })
    expect(changesSince(opened, [now])).toMatchObject({ closed: true, gone: false })
  })

  it('says it is gone, also when the plan has another trade now', () => {
    expect(changesSince(opened, []).gone).toBe(true)
    expect(changesSince(opened, [match({ fills: [matchFill({ exec_id: 'z' })] })]).gone).toBe(true)
  })

  it('never says so for a trade without a plan', () => {
    const m = match({ plan_id: null, state: 'none' })
    expect(changesSince(m, []).gone).toBe(false)
  })
})

describe('changesSince: what a member stored', () => {
  it('counts a price only where the fills are the same', () => {
    const opened = closedMatch()
    expect(changesSince(opened, [{ ...opened, exit_price: 103_000 }]).edited).toBe(true)
    // A closing fill Bybit lists late moves the average by itself.
    const late = { ...opened, exit_fills: [exitFill(), exitFill({ exec_id: 'y' })] }
    expect(changesSince(opened, [{ ...late, exit_price: 103_000 }]).edited).toBe(false)
  })
})

describe('storedOf', () => {
  it('takes a confirmed match’s prices from the list, not from an older copy of the plan', () => {
    const row = { id: 1, taken: true, notes: null, created_at: '2026-12-21T14:00:00Z' }
    const older = fixturePlan({
      id: 103,
      journal: [{ ...row, fill_price: 90_000, exit_price: 91_000, from_fills: true }],
    })
    const listed = confirmedMatch({ fill_price: 101_000, exit_price: 103_000 })
    expect(storedOf(103, [listed], older)).toMatchObject({ fill: 101_000, exit: 103_000 })
  })
})

describe('notesFor', () => {
  it('keeps the own notes typed on before the match lost its plan', () => {
    const typed = { text: 'Mine\n\nnext', plan: 103, from: 103, theirs: 'Mine' }
    expect(notesFor(match({ plan_id: null }), 103, '', typed)).toBe('Mine\n\nnext')
  })

  it('does not say a text twice', () => {
    const typed = { text: 'Typed', plan: 101, from: 104, theirs: '' }
    expect(notesFor(match(), 101, 'Theirs\n\nTyped', typed)).toBe('Theirs\n\nTyped')
  })
})

describe('savedMatch', () => {
  const save = (m: Match, choice: number | null, fillPrice = 101_279.167) => {
    const d = draftFor(m, choice, none, [m])
    return savedMatch(m, d, choice, { fillPrice, exitPrice: d.exitPrice, notes: m.notes ?? '' })
  }

  it('is the confirmed match after a confirm', () => {
    const saved = save(twoOrders({ other_plans: [104] }), 101)
    expect(saved).toMatchObject({
      plan_id: 101,
      state: 'confirmed',
      fill_price: 101_279.167,
      other_plans: [104],
    })
    expect(saved.fills.every((f) => f.linked)).toBe(true)
  })

  it('puts the old plan first after a move', () => {
    const saved = save(confirmedMatch({ other_plans: [104, 105] }), 105)
    expect(saved).toMatchObject({ plan_id: 105, other_plans: [103, 104] })
  })

  it('keeps the prices and notes for the old plan after "none", so they come back', () => {
    const m = closedMatch({ fill_price: 101_000, other_plans: [104] })
    const saved = save(m, null)
    expect(saved).toMatchObject({ plan_id: null, state: 'none', other_plans: [103, 104] })
    expect(saved.fills.some((f) => f.linked)).toBe(false)
    const back = draftFor(saved, 103, none, [])
    expect(back.fillPrice).toBe(101_000)
    expect(
      matchBody(back, 103, {
        fillPrice: back.fillPrice,
        exitPrice: back.exitPrice,
        notes: saved.notes!,
      }),
    ).toEqual({
      plan_id: 103,
      fills: ['a', 'b', 'c'],
      exit_fills: ['x'],
      fill_price: 101_000,
      exit_price: 104_000,
      notes: 'Filled in one go; stop is in.',
    })
  })
})

describe('withSaved', () => {
  it('replaces what shares a fill, the chosen plan’s match and the left one', () => {
    const open = match({ fills: [secondOrder()] })
    const theirs = confirmedMatch({ plan_id: 104, fills: firstOrder(true) })
    const other = match({ plan_id: 105, fills: [matchFill({ exec_id: 'z' })] })
    const saved = confirmedMatch({ plan_id: 104 })
    expect(
      withSaved([open, theirs, other], saved, null)
        .map((m) => m.plan_id)
        .sort(),
    ).toEqual([104, 105])
    const gone = savedMatch(open, draftFor(open, null, none, []), null, {
      fillPrice: 1,
      exitPrice: null,
      notes: '',
    })
    expect(withSaved([open, other], gone, 105)).toEqual([])
  })
})

describe('effectText', () => {
  it('does not say a closed plan will be marked closed', () => {
    const m = closedMatch()
    const draft = draftFor(m, 103, none, [m])
    expect(effectText(m, draft, 103, 'closed')).toBe('Plan #103’s journal will hold these prices.')
    expect(effectText(m, draft, 103, 'taken')).toContain('will be marked closed')
  })
})
