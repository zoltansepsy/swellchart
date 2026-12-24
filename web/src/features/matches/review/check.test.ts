/**
 * `check` against a model of the server, over every state the trade can be opened in, every choice
 * and every change made elsewhere meanwhile: nothing the member wrote is replaced or deleted
 * without being said.
 */
import { describe, expect, it } from 'vitest'

import {
  average,
  check,
  draftFor,
  notesFor,
  prefill,
  storedFor,
  storedOf,
  type Choice,
  type Stored,
} from './draft'
import type { Match, MatchFill } from '@/lib/matches'
import type { Plan } from '@/lib/plans'
import { firstOrder, match, matchFill, secondOrder } from '@/test/matchFixtures'
import { fixturePlan } from '@/test/planFixtures'

const STATES = [
  'proposed',
  'update',
  'confirmed',
  'none',
  'closed by hand',
  'left after a disconnect',
] as const
const CHOICES = ['same', 'with its own match', 'without a match', 'none'] as const
const CHANGES = ['nothing', 'notes', 'price', 'moved', 'undone'] as const
type State = (typeof STATES)[number]
type Change = (typeof CHANGES)[number]

const OWN = 103
const OTHER = 104
const BARE = 105
const ELSEWHERE = 106

/** What the server holds: each plan's journal entry from fills, and whose fills are linked. */
interface World {
  entries: Map<number, Stored>
  /** The plan the trade's opening fills are linked to. */
  holds: number | null
  state: State
}

const theirs = (): MatchFill[] => [matchFill({ exec_id: 'd', order_id: 'o-3', linked: true })]

function before(state: State): World {
  const entries = new Map<number, Stored>([
    [OTHER, { notes: 'Theirs', fill: 100_500, exit: 102_500 }],
  ])
  const holds = ['update', 'confirmed', 'closed by hand'].includes(state) ? OWN : null
  if (holds) {
    entries.set(OWN, { notes: 'Mine', fill: 101_000, exit: state === 'update' ? null : 103_500 })
  }
  if (state === 'left after a disconnect') {
    entries.set(OWN, { notes: 'Old', fill: 101_000, exit: 103_500 })
  }
  return { entries, holds, state }
}

function after(world: World, change: Change, target: number): World {
  const entries = new Map(world.entries)
  let { holds } = world
  const entry = entries.get(target)
  if (change === 'notes' && entry) entries.set(target, { ...entry, notes: 'From the phone' })
  if (change === 'price' && entry) entries.set(target, { ...entry, fill: 99_000 })
  if (change === 'moved') {
    if (holds) entries.delete(holds)
    holds = ELSEWHERE
    entries.set(ELSEWHERE, { notes: 'Phone', fill: 101_100, exit: null })
  }
  if (change === 'undone' && entry) {
    entries.delete(target)
    if (target === holds) holds = null
  }
  return { ...world, entries, holds }
}

const opening = (world: World): MatchFill[] => {
  const linked = world.holds !== null
  // With an `update`, the second order is new: neither linked nor part of the stored prices.
  return [...firstOrder(linked), { ...secondOrder(linked && world.state !== 'update') }]
}

/** GET /matches as the server would answer it. */
function listOf(world: World): Match[] {
  const fills = opening(world)
  const list: Match[] = []
  const stored = (id: number) => world.entries.get(id)
  if (world.holds !== null) {
    const entry = stored(world.holds)!
    const update = world.state === 'update' && world.holds === OWN
    list.push(
      match({
        plan_id: world.holds,
        state: update ? 'update' : 'confirmed',
        fills,
        qty: 0.12,
        fill_price: update ? average(fills) : entry.fill!,
        exit_price: update ? null : entry.exit,
        notes: entry.notes,
      }),
    )
  } else if (world.state !== 'none') {
    list.push(
      match({
        plan_id: OWN,
        fills,
        qty: 0.12,
        fill_price: average(fills),
        notes: stored(OWN)?.notes ?? null,
      }),
    )
  }
  const other = stored(OTHER)
  if (other) {
    list.push(
      match({
        plan_id: OTHER,
        state: 'confirmed',
        fills: theirs(),
        fill_price: other.fill!,
        exit_price: other.exit,
        notes: other.notes,
      }),
    )
  }
  return list
}

function planOf(world: World, id: number): Plan {
  const entry = world.entries.get(id)
  const byHand = world.state === 'closed by hand' && id === OWN
  const row = { id: 1, taken: true, notes: null, created_at: '2026-12-21T14:00:00Z' }
  return fixturePlan({
    id,
    journal: [
      ...(entry
        ? [
            {
              ...row,
              fill_price: entry.fill,
              exit_price: entry.exit,
              notes: entry.notes,
              from_fills: true,
            },
          ]
        : []),
      ...(byHand
        ? [{ ...row, id: 2, fill_price: null, exit_price: 104_500, from_fills: false }]
        : []),
    ],
  })
}

/** The dialog opened on `opened`, the choice made, nothing typed; then the world moved on. */
function run(state: State, picked: (typeof CHOICES)[number], change: Change, target: number) {
  const then = before(state)
  const now = after(then, change, target)
  const shown = listOf(then)
  const opened =
    state === 'none'
      ? match({ plan_id: null, state: 'none', fills: opening(then), qty: 0.12 })
      : shown.find((m) => m.plan_id === OWN)!
  const choice: Choice = {
    same: OWN,
    'with its own match': OTHER,
    'without a match': BARE,
    none: null,
  }[picked]
  const heldAt = storedFor(opened, choice, shown)
  const draft = draftFor(opened, choice, new Set(), heldAt ? [heldAt] : [])
  const all = listOf(now)
  const stored = choice === null ? null : storedOf(choice, all, planOf(now, choice))
  const start = prefill(opened, choice, draft, stored)
  const form = {
    fillPrice: start.fill,
    exitPrice: start.exit,
    notes: notesFor(
      opened,
      choice,
      (choice === opened.plan_id ? opened.notes : stored?.notes) ?? '',
      undefined,
    ),
  }
  const result = check({
    match: opened,
    choice,
    draft,
    all,
    none: [],
    plan: (id) => planOf(now, id),
    heldAt,
    sentBefore: null,
    form,
    decimals: 1,
  })
  return { then, now, choice, draft, form, result }
}

/** Stored things the request would replace or delete, by the server's rules. */
function lost({ now, choice, draft, form }: ReturnType<typeof run>): string[] {
  const named = draft.entry.map((f) => f.exec_id)
  const affected = new Set<number>()
  if (choice !== null) affected.add(choice)
  // A plan whose linked fills are named loses its entry.
  if (now.holds !== null && opening(now).some((f) => named.includes(f.exec_id))) {
    affected.add(now.holds)
  }
  if (now.entries.has(OTHER) && named.includes('d')) affected.add(OTHER)
  return [...affected].flatMap((id) => {
    const entry = now.entries.get(id)
    if (!entry) return []
    const sent = choice === null ? null : form
    const out: string[] = []
    if (entry.notes && !sent?.notes.includes(entry.notes)) out.push(`${id} notes ${entry.notes}`)
    if (entry.fill !== null && sent?.fillPrice !== entry.fill) out.push(`${id} fill ${entry.fill}`)
    if (entry.exit !== null && sent?.exitPrice !== entry.exit) out.push(`${id} exit ${entry.exit}`)
    return out
  })
}

const cases = STATES.flatMap((state) =>
  CHOICES.flatMap((choice) =>
    CHANGES.flatMap((change) =>
      (change === 'nothing' || change === 'moved' ? [OWN] : [OWN, OTHER]).map(
        (target) => [state, choice, change, target] as const,
      ),
    ),
  ),
)

describe('check', () => {
  it.each(cases)('%s, %s, %s on #%i: every loss is said', (state, choice, change, target) => {
    const tried = run(state, choice, change, target)
    const { block, losses } = tried.result
    const said = losses.flatMap((l) => [
      ...(l.notes !== null ? [`${l.plan} notes ${l.notes}`] : []),
      ...(l.fill !== null ? [`${l.plan} fill ${l.fill}`] : []),
      ...(l.exit !== null ? [`${l.plan} exit ${l.exit}`] : []),
    ])
    if (block === null) expect(said.sort()).toEqual(lost(tried).sort())
    // The trade answered or taken back elsewhere is read first, whatever is chosen.
    const answered = change === 'moved'
    const takenBack = change === 'undone' && target === tried.then.holds
    if (answered || takenBack) expect(block).toBe('changed')
  })

  it('blocks a plan closed by hand, and nothing else without a change', () => {
    for (const state of STATES) {
      for (const choice of CHOICES) {
        const closed = state === 'closed by hand' && choice === 'same'
        expect(run(state, choice, 'nothing', OWN).result.block).toBe(closed ? 'closedByHand' : null)
      }
    }
  })
})
